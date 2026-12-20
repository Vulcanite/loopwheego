import asyncio
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

import httpx
from fastapi import HTTPException

from app.models.poi import POI
from app.services.external_endpoints import TLS_CONTEXT
from app.utils.geo import haversine_km, haversine_m, point_to_segment_km

logger = logging.getLogger(__name__)

OVERPASS_URL = os.getenv("OVERPASS_URL", "http://localhost:12345/api/interpreter")

# Singapore bounding box
_SG_BBOX = (1.13, 103.60, 1.48, 104.05)

ALL_EXPLORER_CATEGORIES = [
    "parks", "nature", "waterfront", "monuments", "heritage",
    "museums", "viewpoints", "hawker_centres", "cafes", "arts",
]

# ─────────────────────────────────────────────
# Category → OSM tag filter mapping
# ─────────────────────────────────────────────

_CATEGORY_OSM_FILTERS: dict[str, list[str]] = {
    "parks":         ['["leisure"="park"]', '["leisure"="garden"]'],
    "nature":        ['["leisure"="nature_reserve"]', '["natural"~"wood|beach|grassland|wetland|scrub"]'],
    "waterfront":    ['["natural"="beach"]', '["amenity"="pier"]', '["waterway"="promenade"]'],
    "monuments":     ['["historic"~"monument|memorial|landmark"]', '["tourism"="attraction"]'],
    "heritage":      ['["historic"~"building|site|ruins|fort|castle|yes"]'],
    "museums":       ['["tourism"="museum"]'],
    "viewpoints":    ['["tourism"="viewpoint"]'],
    "hawker_centres":['["amenity"="food_court"]', '["amenity"="marketplace"]'],
    "cafes":         ['["amenity"="cafe"]'],
    "arts":          ['["tourism"="gallery"]', '["amenity"="arts_centre"]', '["tourism"="artwork"]'],
}

_DURATION_BY_CATEGORY: dict[str, int] = {
    "parks": 20, "waterfront": 15, "monuments": 15, "heritage": 20,
    "museums": 25, "viewpoints": 10, "hawker_centres": 30, "cafes": 20,
    "arts": 20, "nature": 20,
}


def _osm_tags_to_category(tags: dict[str, str], requested: set[str]) -> str | None:
    tourism  = tags.get("tourism", "")
    historic = tags.get("historic", "")
    amenity  = tags.get("amenity", "")
    leisure  = tags.get("leisure", "")
    natural  = tags.get("natural", "")
    waterway = tags.get("waterway", "")

    checks: list[tuple[str, bool]] = [
        ("museums",         tourism == "museum"),
        ("viewpoints",      tourism == "viewpoint"),
        ("arts",            tourism in ("gallery", "artwork")),
        ("arts",            amenity == "arts_centre"),
        ("monuments",       historic in ("monument", "memorial", "landmark")),
        ("monuments",       tourism == "attraction"),
        ("heritage",        historic in ("building", "site", "ruins", "fort", "castle", "yes")),
        ("cafes",           amenity == "cafe"),
        ("hawker_centres",  amenity in ("food_court", "marketplace")),
        ("waterfront",      natural == "beach" or amenity == "pier" or waterway == "promenade"),
        ("parks",           leisure in ("park", "garden")),
        ("nature",          leisure == "nature_reserve"),
        ("nature",          natural in ("wood", "grassland", "wetland", "scrub")),
    ]
    for category, match in checks:
        if match and category in requested:
            return category
    return None


def _osm_prominence(tags: dict[str, str]) -> float:
    score = 5.0
    if tags.get("wikipedia"):
        score += 3.0
    if tags.get("wikidata"):
        score += 2.0
    if tags.get("heritage"):
        score += 1.5
    if tags.get("tourism") in ("attraction", "museum", "viewpoint"):
        score += 1.0
    return min(score, 10.0)


def _segment_index(polyline: list, corridor_km: float) -> dict:
    # 0.005 degree cells (~550 m). 110 km/degree is a conservative lower bound
    # on both axes in Singapore. Expand each segment before indexing, so POIs
    # near a cell edge or in the middle of a long segment are never dropped.
    padding = corridor_km / 110
    grid = defaultdict(list)
    for (x1, y1), (x2, y2) in zip(polyline, polyline[1:]):
        segment = y1, x1, y2, x2
        for x in range(int((min(x1, x2) - padding) * 200), int((max(x1, x2) + padding) * 200) + 1):
            for y in range(int((min(y1, y2) - padding) * 200), int((max(y1, y2) + padding) * 200) + 1):
                grid[x, y].append(segment)
    return grid


# Overpass rejects a query repeated within seconds, so identical lookups share one
# request and its answer. The map data behind it only changes on a refresh.
_QUERY_TTL_S = 600
_QUERY_CACHE_SIZE = 64


@dataclass
class _Lookup:
    expires: float
    task: asyncio.Task[list[dict]]
    waiters: int = 0


_queries: dict[str, _Lookup] = {}


async def _query_elements(query: str) -> list[dict]:
    lookup = _queries.get(query)
    if lookup is None or lookup.expires <= time.monotonic():
        lookup = _Lookup(time.monotonic() + _QUERY_TTL_S, asyncio.create_task(_fetch_elements(query)))
        _queries.pop(query, None)
        _queries[query] = lookup
        if len(_queries) > _QUERY_CACHE_SIZE:
            del _queries[next(iter(_queries))]

    lookup.waiters += 1
    task = lookup.task
    try:
        # One caller timing out must not cancel the lookup for the others.
        return await asyncio.shield(task)
    finally:
        lookup.waiters -= 1
        abandoned = not lookup.waiters and not task.done()
        failed = task.done() and (task.cancelled() or task.exception() is not None)
        # An expired or evicted lookup may already have a replacement.
        if (abandoned or failed) and _queries.get(query) is lookup:
            del _queries[query]
        if abandoned:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def _fetch_elements(query: str) -> list[dict]:
    async with httpx.AsyncClient(trust_env=False, verify=TLS_CONTEXT, timeout=30.0) as client:
        try:
            response = await client.post(
                OVERPASS_URL, content=query, headers={"Content-Type": "text/plain; charset=utf-8"}
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or data.get("remark") or not isinstance(data.get("elements"), list):
                raise ValueError("Overpass returned incomplete results")
            return data["elements"]
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Overpass lookup failed: %s", type(exc).__name__)
            raise HTTPException(502, "Place discovery unavailable. Please try again later.") from exc


def _select_spatially_distributed(
    candidates: list[dict[str, Any]], max_n: int, min_spacing_km: float = 0.25
) -> list[dict[str, Any]]:
    # Candidates are ordered by proximity tier and prominence. Reserve a
    # representative of each requested category within 100 m before filling
    # the remaining slots with suggestions spread along the route.
    reached = {}
    for place in candidates:
        if place["_dist_km"] <= 0.1:
            reached.setdefault(place["category"], place)
    selected = list(reached.values())[:max_n]
    deferred = []
    for place in candidates:
        if len(selected) >= max_n:
            break
        if reached.get(place["category"]) is place:
            continue
        if any(haversine_km(place["lat"], place["lng"], s["lat"], s["lng"]) < min_spacing_km for s in selected):
            deferred.append(place)
        else:
            selected.append(place)
    selected.extend(deferred[:max_n - len(selected)])
    return selected


def _polyline_bbox(
    polyline: list[list[float]] | list[tuple[float, float]],
    buffer_deg: float = 0.012,
) -> tuple[float, float, float, float]:
    lats = [float(p[1]) for p in polyline]
    lngs = [float(p[0]) for p in polyline]
    return (
        min(lats) - buffer_deg,
        min(lngs) - buffer_deg,
        max(lats) + buffer_deg,
        max(lngs) + buffer_deg,
    )


def _build_overpass_query(
    min_lat: float, min_lng: float, max_lat: float, max_lng: float,
    categories: list[str],
) -> str:
    bbox = f"{min_lat:.6f},{min_lng:.6f},{max_lat:.6f},{max_lng:.6f}"
    parts: list[str] = []
    seen_filters: set[str] = set()
    for cat in categories:
        for filt in _CATEGORY_OSM_FILTERS.get(cat, []):
            if filt in seen_filters:
                continue
            seen_filters.add(filt)
            parts.append(f'  node{filt}({bbox});')
            parts.append(f'  way{filt}({bbox});')
    if not parts:
        return ""
    body = "\n".join(parts)
    return f'[out:json][timeout:30];\n(\n{body}\n);\nout center;'


async def fetch_pois_for_explorer_routes(
    routes: list[dict],
    categories: list[str],
    max_per_route: int = 8,
    corridor_km: float = 0.5,
) -> list[list[POI]]:
    """
    Fetch POIs from Overpass once for all routes combined bbox.
    Returns per-route POI lists, each spatially distributed.
    """
    if not routes or not categories:
        return [[] for _ in routes]

    all_polylines = [route.get("polyline") or [] for route in routes]
    combined_poly = [pt for pl in all_polylines for pt in pl]
    if not combined_poly:
        return [[] for _ in routes]

    min_lat, min_lng, max_lat, max_lng = _polyline_bbox(combined_poly, buffer_deg=0.012)
    sg_min_lat, sg_min_lng, sg_max_lat, sg_max_lng = _SG_BBOX
    min_lat = max(min_lat, sg_min_lat)
    min_lng = max(min_lng, sg_min_lng)
    max_lat = min(max_lat, sg_max_lat)
    max_lng = min(max_lng, sg_max_lng)
    query = _build_overpass_query(min_lat, min_lng, max_lat, max_lng, categories)
    if not query:
        return [[] for _ in routes]

    requested_set = set(categories)
    raw_pool: list[dict[str, Any]] = []

    seen_ids: set[str] = set()
    for el in await _query_elements(query):
        if not isinstance(el, dict) or el.get("id") is None:
            continue
        eid = f"osm:{el.get('type', 'node')}:{el['id']}"
        if eid in seen_ids:
            continue
        tags = el.get("tags") or {}
        name = tags.get("name")
        if not name:
            continue
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lng is None:
            continue
        category = _osm_tags_to_category(tags, requested_set)
        if not category:
            continue
        seen_ids.add(eid)
        raw_pool.append({
            "id": eid,
            "name": str(name),
            "lat": float(lat),
            "lng": float(lng),
            "category": category,
            "tags": tags,
            "_prominence": _osm_prominence(tags),
        })

    logger.info("Overpass explorer: %d named POIs in bbox for categories=%s", len(raw_pool), categories)

    result: list[list[POI]] = []
    for route in routes:
        polyline = route.get("polyline") or []
        if not polyline:
            result.append([])
            continue

        scored: list[dict[str, Any]] = []
        grid = _segment_index(polyline, corridor_km)
        for idx, poi in enumerate(raw_pool):
            if idx % 64 == 0:
                await asyncio.sleep(0)  # Allow cancellation and other requests between batches.
            lat, lng = poi["lat"], poi["lng"]
            segments = grid.get((int(lng * 200), int(lat * 200)))
            if not segments:
                continue
            dist_km = min(point_to_segment_km(lat, lng, *segment) for segment in segments)
            if dist_km > corridor_km:
                continue
            score = poi["_prominence"] * 1.8 - dist_km * 5.0
            scored.append({**poi, "_score": score, "_dist_km": dist_km})

        scored.sort(key=lambda x: (x["_dist_km"] > 0.1, -x["_score"], x["_dist_km"]))
        selected = _select_spatially_distributed(scored, max_per_route, min_spacing_km=0.25)

        pois: list[POI] = []
        for p in selected:
            pois.append(POI(
                id=p["id"],
                name=p["name"],
                lat=p["lat"],
                lng=p["lng"],
                category=p["category"],
                narration="",
                duration_suggested_minutes=_DURATION_BY_CATEGORY.get(p["category"], 15),
            ))
        result.append(pois)

    logger.info(
        "Overpass explorer per-route POI counts: %s",
        [len(pois) for pois in result],
    )
    return result


async def fetch_suggested_places() -> list[dict[str, Any]]:
    """
    Fetch all named explorer POIs across Singapore for the map preview dots.
    Called once when the user enters explorer mode.
    """
    min_lat, min_lng, max_lat, max_lng = _SG_BBOX
    bbox = f"{min_lat},{min_lng},{max_lat},{max_lng}"

    _WAY_CATS = {"parks", "nature", "heritage", "arts"}

    parts: list[str] = []
    seen_filters: set[str] = set()
    for cat in ALL_EXPLORER_CATEGORIES:
        for filt in _CATEGORY_OSM_FILTERS.get(cat, []):
            if filt in seen_filters:
                continue
            seen_filters.add(filt)
            name_filt = filt + '["name"]'
            parts.append(f'  node{name_filt}({bbox});')
            if cat in _WAY_CATS:
                parts.append(f'  way{name_filt}({bbox});')

    query = "[out:json][timeout:60][maxsize:134217728];\n(\n" + "\n".join(parts) + "\n);\nout center qt;"

    requested_set = set(ALL_EXPLORER_CATEGORIES)
    seen_ids: set[int] = set()
    out: list[dict[str, Any]] = []

    for el in await _query_elements(query):
        eid = el.get("id")
        if eid in seen_ids:
            continue
        tags = el.get("tags") or {}
        name = tags.get("name")
        if not name:
            continue
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lng = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None or lng is None:
            continue
        category = _osm_tags_to_category(tags, requested_set)
        if not category:
            continue
        seen_ids.add(eid)
        out.append({
            "id": str(eid),
            "name": str(name),
            "lat": float(lat),
            "lng": float(lng),
            "category": category,
            "description": tags.get("description", ""),
            "_prominence": _osm_prominence(tags),
        })

    logger.info("Overpass suggested places: %d results", len(out))
    return out


# ─────────────────────────────────────────────
# Legacy: fetch POIs along a single route (fitness mode / discover-pois endpoint)
# ─────────────────────────────────────────────

def _derive_category(tags: dict[str, str]) -> str:
    if tags.get("tourism"):
        return f"tourism:{tags['tourism']}"
    if tags.get("historic"):
        return f"historic:{tags['historic']}"
    if tags.get("leisure") == "park":
        return "leisure:park"
    if tags.get("amenity") == "cafe":
        return "amenity:cafe"
    if tags.get("natural") == "peak":
        return "natural:peak"
    return "poi"


async def fetch_pois_along_route(
    polyline: list, max_pois: int = 8
) -> list[dict[str, Any]]:
    if not polyline or len(polyline) < 2:
        return []

    mid_idx = len(polyline) // 2
    mid_lng, mid_lat = float(polyline[mid_idx][0]), float(polyline[mid_idx][1])

    query = f"""[out:json][timeout:25];
    (
      node["tourism"](around:1000,{mid_lat},{mid_lng});
      node["historic"](around:1000,{mid_lat},{mid_lng});
      node["leisure"="park"](around:1000,{mid_lat},{mid_lng});
      node["amenity"="cafe"](around:1000,{mid_lat},{mid_lng});
    );
    out body;"""

    seen: dict[int, dict[str, Any]] = {}

    for el in await _query_elements(query):
        nid = el.get("id")
        tags = el.get("tags") or {}
        name = tags.get("name")
        if not name or nid in seen:
            continue
        seen[nid] = {
            "osm_id": str(nid),
            "name": str(name),
            "lat": float(el["lat"]),
            "lng": float(el["lon"]),
            "category": _derive_category(tags),
            "tags": {k: str(v) for k, v in tags.items()},
        }

    candidates = list(seen.values())
    if len(candidates) <= max_pois:
        return candidates

    selected: list[dict[str, Any]] = [candidates[0]]
    remaining = candidates[1:]
    while len(selected) < max_pois and remaining:
        best: dict[str, Any] | None = None
        best_score = -1.0
        for c in remaining:
            score = min(haversine_m(c["lat"], c["lng"], s["lat"], s["lng"]) for s in selected)
            if score > best_score:
                best_score = score
                best = c
        if best is not None:
            selected.append(best)
            remaining = [x for x in remaining if x is not best]
    return selected
