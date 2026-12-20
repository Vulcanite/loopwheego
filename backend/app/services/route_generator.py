"""Generate loops through seed and directional anchors with OSRM, or route directly via stops."""

from __future__ import annotations

import asyncio
import logging
import math
import os
from itertools import chain, zip_longest
from typing import Any

import httpx

from app.services import cached_places
from app.services.external_endpoints import (
    TLS_CONTEXT,
    get_osrm_candidates,
    is_base_url_temporarily_unhealthy,
    mark_base_url_unhealthy,
    should_fallback_on_error,
)
from app.utils.geo import haversine_km as _haversine_km

logger = logging.getLogger(__name__)

ROUTE_TIMEOUT_S = float(os.getenv("ROUTE_TIMEOUT_S", "45"))

_MIN_LOOP_KM = 0.8
_MAX_ANCHORS = 16
_MAX_PAIR_CANDIDATES = 40
_MIN_ANGULAR_SEP_DEG = 35.0


class OSRMServiceUnavailable(RuntimeError):
    """Raised when no configured OSRM service can answer a routing request."""


# ─────────────────────────────────────────────────────────────
# Geometry helpers
# ─────────────────────────────────────────────────────────────


def _bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dlng = math.radians(lng2 - lng1)

    y = math.sin(dlng) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dlng)
    brng = math.degrees(math.atan2(y, x))
    return (brng + 360.0) % 360.0


def _angular_sep_deg(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def _offset_point(lat: float, lng: float, north_m: float, east_m: float) -> tuple[float, float]:
    lat_rad = math.radians(lat)
    cos_lat = max(math.cos(lat_rad), 1e-6)
    m_per_deg_lat = 111_320.0
    m_per_deg_lng = 111_320.0 * cos_lat
    out_lat = lat + (north_m / m_per_deg_lat)
    out_lng = lng + (east_m / m_per_deg_lng)
    return out_lat, out_lng


def _max_segment_km(polyline: list[list[float]]) -> float:
    if len(polyline) < 2:
        return 0.0
    return max(
        _haversine_km(
            float(polyline[idx][1]),
            float(polyline[idx][0]),
            float(polyline[idx + 1][1]),
            float(polyline[idx + 1][0]),
        )
        for idx in range(len(polyline) - 1)
    )


def _max_segment_threshold_km(mode: str, target_distance_km: float) -> float:
    if mode == "cycle":
        return max(1.6, min(4.0, target_distance_km * 0.05))
    return max(0.9, min(2.2, target_distance_km * 0.04))


def _segment_key(a: list[float], b: list[float], places: int = 5) -> tuple[tuple[float, float], tuple[float, float]]:
    p1 = (round(float(a[0]), places), round(float(a[1]), places))
    p2 = (round(float(b[0]), places), round(float(b[1]), places))
    return tuple(sorted((p1, p2)))


def _overlap_ratio(polyline: list[list[float]]) -> float:
    if len(polyline) < 3:
        return 1.0

    # Vertex spacing varies dramatically between straight roads and bends.
    # Charge each traversal after the first by its length in either direction.
    seen = set()
    total = repeated = 0.0
    for a, b in zip(polyline, polyline[1:]):
        length = _haversine_km(a[1], a[0], b[1], b[0])
        total += length
        key = _segment_key(a, b)
        if key in seen:
            repeated += length
        seen.add(key)
    return repeated / total if total else 1.0


# ─────────────────────────────────────────────────────────────
# Seed places / anchors
# ─────────────────────────────────────────────────────────────


def _load_seed_places() -> list[dict[str, Any]]:
    return cached_places.load_cached_places()


def _seed_place_anchors(
    start_lat: float,
    start_lng: float,
    distance_km: float,
) -> list[dict[str, Any]]:
    """
    For short loops, keep anchors tight.
    """
    d = max(distance_km, _MIN_LOOP_KM)

    if d <= 3.5:
        lower = 0.10 * d
        upper = 0.45 * d
    elif d <= 6.0:
        lower = 0.12 * d
        upper = 0.55 * d
    else:
        lower = 0.15 * d
        upper = 0.70 * d

    lower = max(0.18, lower)
    upper = max(lower + 0.20, upper)

    seeds = _load_seed_places()
    candidates: list[dict[str, Any]] = []

    for p in seeds:
        dist = _haversine_km(start_lat, start_lng, p["lat"], p["lng"])
        if dist < lower or dist > upper:
            continue

        bearing = _bearing_deg(start_lat, start_lng, p["lat"], p["lng"])
        candidates.append(
            {
                **p,
                "start_dist_km": dist,
                "bearing_deg": bearing,
                "kind": "seed_place",
            }
        )

    mid = (lower + upper) / 2.0
    candidates.sort(key=lambda x: abs(x["start_dist_km"] - mid))
    return candidates


def _directional_anchors(
    start_lat: float,
    start_lng: float,
    distance_km: float,
) -> list[dict[str, Any]]:
    """
    Synthetic candidate anchors in several directions.
    These are candidate anchors for loop construction, not forced circle points.
    """
    d = max(distance_km, _MIN_LOOP_KM)

    if d <= 3.5:
        rings_km = [
            max(0.22, 0.16 * d),
            max(0.38, 0.26 * d),
        ]
    elif d <= 6.0:
        rings_km = [
            max(0.35, 0.18 * d),
            max(0.55, 0.32 * d),
        ]
    else:
        rings_km = [
            max(0.55, 0.20 * d),
            max(0.90, 0.36 * d),
        ]

    angles_deg = [0, 45, 90, 135, 180, 225, 270, 315]
    anchors: list[dict[str, Any]] = []

    for ring_idx, radius_km in enumerate(rings_km, start=1):
        radius_m = radius_km * 1000.0
        for angle in angles_deg:
            theta = math.radians(angle)
            north_m = radius_m * math.cos(theta)
            east_m = radius_m * math.sin(theta)
            lat, lng = _offset_point(start_lat, start_lng, north_m, east_m)

            anchors.append(
                {
                    "id": f"dir-r{ring_idx}-{angle}",
                    "name": f"dir-r{ring_idx}-{angle}",
                    "lat": lat,
                    "lng": lng,
                    "category": "directional",
                    "start_dist_km": radius_km,
                    "bearing_deg": float(angle),
                    "kind": "directional",
                }
            )

    return anchors


def _dedupe_anchor_bearing_buckets(
    anchors: list[dict[str, Any]],
    max_anchors: int = _MAX_ANCHORS,
) -> list[dict[str, Any]]:
    picked: list[dict[str, Any]] = []
    used_buckets: set[int] = set()

    def sort_key(a: dict[str, Any]) -> tuple[int, float]:
        kind_rank = 0 if a.get("kind") == "seed_place" else 1
        return (kind_rank, float(a["start_dist_km"]))

    for a in sorted(anchors, key=sort_key):
        bucket = int(float(a["bearing_deg"]) // 22.5)
        if bucket in used_buckets and len(picked) < max_anchors // 2:
            continue
        used_buckets.add(bucket)
        picked.append(a)
        if len(picked) >= max_anchors:
            return picked

    return picked[:max_anchors]


def _generate_candidate_anchors(
    start_lat: float,
    start_lng: float,
    distance_km: float,
) -> list[dict[str, Any]]:
    seed = _seed_place_anchors(start_lat, start_lng, distance_km)
    directional = _directional_anchors(start_lat, start_lng, distance_km)
    merged = seed + directional
    return _dedupe_anchor_bearing_buckets(merged, _MAX_ANCHORS)


def _triangle_estimate_km(
    start_lat: float,
    start_lng: float,
    a: dict[str, Any],
    b: dict[str, Any],
) -> float:
    sa = _haversine_km(start_lat, start_lng, float(a["lat"]), float(a["lng"]))
    ab = _haversine_km(float(a["lat"]), float(a["lng"]), float(b["lat"]), float(b["lng"]))
    bs = _haversine_km(float(b["lat"]), float(b["lng"]), start_lat, start_lng)
    return sa + ab + bs


def _candidate_anchor_pairs(
    start_lat: float,
    start_lng: float,
    anchors: list[dict[str, Any]],
    target_distance_km: float,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    pairs: list[tuple[dict[str, Any], dict[str, Any], float]] = []

    for i in range(len(anchors)):
        for j in range(i + 1, len(anchors)):
            a = anchors[i]
            b = anchors[j]

            sep = _angular_sep_deg(float(a["bearing_deg"]), float(b["bearing_deg"]))
            if sep < _MIN_ANGULAR_SEP_DEG:
                continue

            ab_km = _haversine_km(
                float(a["lat"]),
                float(a["lng"]),
                float(b["lat"]),
                float(b["lng"]),
            )
            if ab_km < 0.18:
                continue

            approx = _triangle_estimate_km(start_lat, start_lng, a, b)

            # Pre-routing filter: keep only pairs whose straight-line triangle
            # is plausibly close to the requested loop size.
            if approx < 0.45 * target_distance_km:
                continue
            if approx > 0.95 * target_distance_km:
                continue

            seed_bonus = 0.0
            if a.get("kind") == "seed_place":
                seed_bonus -= 8.0
            if b.get("kind") == "seed_place":
                seed_bonus -= 8.0

            distance_hint = abs(approx - (0.72 * target_distance_km)) * 10.0
            score_hint = distance_hint + abs(sep - 120) / 4 + seed_bonus
            pairs.append((a, b, score_hint))

    pairs.sort(key=lambda x: x[2])
    return [(a, b) for a, b, _ in pairs[:_MAX_PAIR_CANDIDATES]]


# ─────────────────────────────────────────────────────────────
# Scoring
# ─────────────────────────────────────────────────────────────


def _score_loop(*, polyline: list[list[float]], actual: float, target: float) -> float:
    """Lower is better. Actual and target are both km or both minutes.

    Anything within 5% of the target is close enough that doubling back matters
    more. Beyond that, each extra 1% off costs as much as 2.5% doubling back.
    """
    error = abs(actual / target - 1)
    return 100 * _overlap_ratio(polyline) + 50 * error + 200 * max(0.0, error - 0.05)


# ─────────────────────────────────────────────────────────────
# Candidate construction
# ─────────────────────────────────────────────────────────────

_OSRM_CALL_BUDGET = 60
_osrm_semaphore = asyncio.Semaphore(10)
Point = tuple[float, float]
Pair = tuple[dict[str, Any], dict[str, Any]]


def _osrm_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=ROUTE_TIMEOUT_S, trust_env=False, verify=TLS_CONTEXT)


async def _request_osrm_json(
    client: httpx.AsyncClient, endpoints: list[tuple[str, str]], path: str
) -> dict[str, Any] | None:
    for base_url, profile in endpoints:
        if is_base_url_temporarily_unhealthy(base_url):
            continue
        try:
            async with _osrm_semaphore:
                response = await client.get(base_url + path.format(profile=profile))
            if response.status_code >= 500:
                response.raise_for_status()
            data = response.json()
            # OSRM may return a normal "no route" answer with HTTP 400.
            code = data.get("code") if isinstance(data, dict) else None
            if response.status_code in (200, 400) and code in ("NoRoute", "NoTrips", "NoSegment"):
                return None
            response.raise_for_status()
            if code != "Ok":
                raise ValueError("Unexpected routing response")
            data["_resolved_profile"] = profile
            return data
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("OSRM request failed for %s (%s)", profile, type(exc).__name__)
            if not should_fallback_on_error(exc):
                break
            mark_base_url_unhealthy(base_url)
    raise OSRMServiceUnavailable("No routing service could answer the request.")


def _read_route(route: dict, source: str) -> dict:
    distance = float(route["distance"]) / 1000
    duration = float(route["duration"]) / 60
    points = [[float(lng), float(lat)] for lng, lat in route["geometry"]["coordinates"]]
    if (
        not 0 <= distance < math.inf
        or not 0 <= duration < math.inf
        or len(points) < 2
        or any(not (-180 <= lng <= 180 and -90 <= lat <= 90) for lng, lat in points)
    ):
        raise ValueError("Invalid routing data")
    return {"polyline": points, "distance_km": distance, "duration_minutes": round(duration), "source": source}


def _visits_stops(polyline: list, waypoints: list[Point]) -> bool:
    return all(
        cached_places.distance_to_polyline_km({"lng": lng, "lat": lat}, polyline) <= 0.12 for lng, lat in waypoints
    )


def _short_loop_pairs(lat: float, lng: float, target: float, timed: bool) -> list[list[Pair]]:
    # Nearby anchors often snap to opposite sides of a park or waterway.
    # Try narrower triangles in all directions, including between compass points.
    rings = []
    if target > 3.5 or timed:
        rings.append((0.11, 45, 0))
    rings.append((0.26, 45, 0))
    if target <= 3.5 or timed:
        rings.extend([(0.17, 90, 22.5), (0.17, 90, 0)])
    rings.append((0.23, 45, 22.5))
    groups = []
    for radius, spread, offset in rings:
        anchors = []
        for bearing in range(-45, 315, 45):
            theta = math.radians(bearing + offset)
            meters = target * radius * 1000
            y, x = _offset_point(lat, lng, meters * math.cos(theta), meters * math.sin(theta))
            anchors.append({"lng": x, "lat": y})
        groups.append([(a, anchors[(i + spread // 45) % len(anchors)]) for i, a in enumerate(anchors)])
    return groups


def _sample_pairs(pairs: list[Pair], count: int) -> list[Pair]:
    if count <= 1 or count >= len(pairs):
        return pairs[:count]
    return [pairs[round(i * (len(pairs) - 1) / (count - 1))] for i in range(count)]


def _loop_pairs(lat: float, lng: float, target: float, limit: int, timed: bool = False) -> list[Pair]:
    # Interleave radii so the budget isn't spent on a single neighbourhood.
    groups = []
    for scale in (1.0, 0.8, 1.2):
        radius = target * scale
        anchors = _generate_candidate_anchors(lat, lng, radius)
        groups.append(_candidate_anchor_pairs(lat, lng, anchors, radius))
    groups.append(_candidate_anchor_pairs(lat, lng, _directional_anchors(lat, lng, target), target))
    # Duration alone is a weak predictor of radius. Sample all radii evenly.
    if timed and target <= 6:
        groups.extend(_short_loop_pairs(lat, lng, target, timed))
    unique = {}
    for pair in chain.from_iterable(zip_longest(*groups)):
        if pair is None:
            continue
        a, b = pair
        unique.setdefault((a["lng"], a["lat"], b["lng"], b["lat"]), pair)
        if len(unique) >= _OSRM_CALL_BUDGET:
            break
    ranked = list(unique.values())
    if timed or target > 6:
        return ranked[:limit]

    # Keep the leading pairs and sample the rest across all ranks. Taking only
    # the top pairs loses many useful directions in dense neighbourhoods.
    compact = [pair for ring in _short_loop_pairs(lat, lng, target, timed) for pair in ring]
    slots = round(limit * len(compact) / _OSRM_CALL_BUDGET)
    keep = min(8, limit - slots)
    selected = ranked[:keep] + _sample_pairs(ranked[keep:], limit - slots - keep)
    selected.extend(_sample_pairs(compact, slots))
    unique.clear()
    for a, b in selected + ranked:
        unique.setdefault((a["lng"], a["lat"], b["lng"], b["lat"]), (a, b))
    return list(unique.values())[:limit]


async def _build_one_candidate(
    client: httpx.AsyncClient,
    endpoints: list[tuple[str, str]],
    start: Point,
    pair: Pair | None,
    target: float,
    mode: str,
    stops: list[Point],
    target_minutes: int | None = None,
) -> dict | None:
    if pair:
        a, b = pair
        points = [start, (a["lng"], a["lat"]), (b["lng"], b["lat"]), *stops]
        service, options, source = "trip", "roundtrip=true&source=first&destination=last", "trip_loop"
    else:
        points = [start, *stops, start]
        service, options, source = "route", "continue_straight=false", "route_waypoint_loop"
    coords = ";".join(f"{lng},{lat}" for lng, lat in points)
    data = await _request_osrm_json(
        client, endpoints, f"/{service}/v1/{{profile}}/{coords}?{options}&geometries=geojson&overview=full&steps=false"
    )
    if data is None:
        return None
    route = _read_route(data[service + "s"][0], f"osrm_{data['_resolved_profile']}_{source}")
    distance = route["distance_km"]
    actual = route["duration_minutes"] if target_minutes else distance
    goal = target_minutes or target
    if not 0.70 * goal <= actual <= 1.35 * goal:
        return None
    polyline = route["polyline"]
    if _max_segment_km(polyline) > _max_segment_threshold_km(mode, target):
        return None
    if not _visits_stops(polyline, stops):
        return None
    route["_score"] = _score_loop(
        polyline=polyline,
        actual=actual,
        target=goal,
    )
    route["distance_km"] = round(distance, 2)
    return route


async def generate_loop_variants(
    start_lng: float,
    start_lat: float,
    distance_km: float,
    mode: str = "walk",
    waypoints: list[Point] | None = None,
    target_duration_minutes: int | None = None,
) -> list[dict]:
    endpoints = get_osrm_candidates(mode)
    if not endpoints:
        raise OSRMServiceUnavailable("No healthy routing endpoints.")
    # Reserve a call for each possible fallback and the direct waypoint loop.
    limit = _OSRM_CALL_BUDGET // len(endpoints)
    jobs: list[Pair | None] = [None] if waypoints else []
    jobs.extend(_loop_pairs(start_lat, start_lng, distance_km, limit - len(jobs), bool(target_duration_minutes)))
    pending = iter(enumerate(jobs))
    results = [None] * len(jobs)
    malformed = 0

    async def worker() -> None:
        nonlocal malformed
        for index, pair in pending:
            try:
                results[index] = await _build_one_candidate(
                    client,
                    endpoints,
                    (start_lng, start_lat),
                    pair,
                    distance_km,
                    mode,
                    waypoints or [],
                    target_duration_minutes,
                )
            except (IndexError, KeyError, TypeError, ValueError, OverflowError):
                malformed += 1
                logger.warning("Skipping malformed OSRM loop", exc_info=True)

    async with _osrm_client() as client:
        try:
            async with asyncio.TaskGroup() as group:
                for _ in range(min(4, len(jobs))):
                    group.create_task(worker())
        except* OSRMServiceUnavailable as errors:
            raise errors.exceptions[0] from None

    routes = [route for route in results if route]
    if not routes and malformed:
        raise OSRMServiceUnavailable("Routing returned malformed loops.")
    return sorted(routes, key=lambda route: route["_score"])


async def generate_a2b(
    start_lng: float,
    start_lat: float,
    end_lng: float,
    end_lat: float,
    mode: str = "walk",
    waypoints: list[Point] | None = None,
) -> list[dict]:
    points = [(start_lng, start_lat), *(waypoints or []), (end_lng, end_lat)]
    coords = ";".join(f"{lng},{lat}" for lng, lat in points)
    async with _osrm_client() as client:
        data = await _request_osrm_json(
            client,
            get_osrm_candidates(mode),
            f"/route/v1/{{profile}}/{coords}?geometries=geojson&overview=full&steps=false&alternatives=true",
        )
    if data is None:
        return []
    if not isinstance(data.get("routes"), list) or not data["routes"]:
        raise OSRMServiceUnavailable("Missing alternatives in routing response.")
    routes = []
    malformed = False
    for raw in data["routes"]:
        try:
            route = _read_route(raw, f"osrm_{data['_resolved_profile']}_a2b")
        except (IndexError, KeyError, TypeError, ValueError, OverflowError):
            malformed = True
            logger.warning("Skipping malformed OSRM alternative", exc_info=True)
            continue
        if _max_segment_km(route["polyline"]) > _max_segment_threshold_km(mode, route["distance_km"]):
            continue
        if _visits_stops(route["polyline"], waypoints or []):
            route["distance_km"] = round(route["distance_km"], 2)
            routes.append(route)
    if malformed and not routes:
        raise OSRMServiceUnavailable("Routing returned malformed alternatives.")
    return routes
