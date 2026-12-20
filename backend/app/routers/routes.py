import asyncio
import io
import logging
import os
import uuid

import gpxpy
import gpxpy.gpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.models.poi import POI
from app.models.route import GPXRequest, MultiRouteResponse, POIDiscoveryRequest, RouteRequest, RouteResponse
from app.services import overpass, route_generator
from app.services.elevation_service import enrich_routes_with_effort

logger = logging.getLogger(__name__)
router = APIRouter()

ENABLE_POIS = os.getenv("ENABLE_POIS", "false").lower() == "true"
WALK_SPEED_KMH = 5.0
CYCLE_SPEED_KMH = 15.0
MIN_DISTANCE_KM = 3.0
MAX_WALK_DISTANCE_KM = 50.0
MAX_CYCLE_DISTANCE_KM = 100.0
MAX_FITNESS_ROUTES = 4
GENERATION_TIMEOUT_S = float(os.getenv("GENERATION_TIMEOUT_S", "18"))
PLACES_TIMEOUT_S = float(os.getenv("PLACES_TIMEOUT_S", "6"))
_generation_slots = asyncio.Semaphore(20)
ROUTE_DUPLICATE_SIMILARITY_THRESHOLD = 0.88
ROUTE_SELECTION_SIMILARITY_THRESHOLD = 0.82


def _target_distance_for_duration(mode: str, target_duration_minutes: int) -> float:
    speed = CYCLE_SPEED_KMH if mode == "cycle" else WALK_SPEED_KMH
    # Short bike trips lose a larger share of time to crossings and turns.
    moving_minutes = target_duration_minutes - 6 if mode == "cycle" else target_duration_minutes
    return max(speed * moving_minutes / 60.0, MIN_DISTANCE_KM)


def _route_point_signature(route: dict) -> set[tuple[float, float]]:
    # OSRM gives full road geometry. Sampling every nth vertex makes almost
    # identical routes appear different when one extra vertex shifts the phase.
    return {tuple(point) for point in route["polyline"]}


def _route_similarity_ratio(sig_a: set, sig_b: set) -> float:
    if not sig_a or not sig_b:
        return 0.0
    return len(sig_a & sig_b) / max(len(sig_a), len(sig_b))


def _shortlist(routes: list[dict], limit: int) -> list[dict]:
    # Generator order includes distance, overlap and anchor spread. Keep that
    # order within each tier, using less diverse options only to fill gaps.
    selected = []
    signatures = []
    backup = []
    for route in routes:
        signature = _route_point_signature(route)
        similarity = max((_route_similarity_ratio(signature, other) for other in signatures), default=0)
        if similarity >= ROUTE_DUPLICATE_SIMILARITY_THRESHOLD:
            continue
        if similarity >= ROUTE_SELECTION_SIMILARITY_THRESHOLD:
            backup.append((route, signature))
            continue
        selected.append(route)
        signatures.append(signature)
        if len(selected) == limit:
            return selected
    for route, signature in backup:
        if any(
            _route_similarity_ratio(signature, other) >= ROUTE_DUPLICATE_SIMILARITY_THRESHOLD for other in signatures
        ):
            continue
        selected.append(route)
        signatures.append(signature)
        if len(selected) == limit:
            break
    return selected


def _route_effort_score(
    route: dict,
    elevation_gain_m: float | None,
    mode: str,
) -> float:
    gain_factor = 10.0 if mode == "walk" else 6.0
    distance_km = float(route.get("distance_km", 0.0))
    gain_km = (float(elevation_gain_m) / 1000.0) if elevation_gain_m is not None else 0.0
    return distance_km + gain_km * gain_factor


def _apply_relative_effort_labels(
    routes: list[dict],
    effort_results: list[tuple[float | None, str]],
    mode: str,
) -> list[tuple[float | None, str]]:
    if not routes:
        return []
    if len(routes) == 1:
        elevation_gain_m, _ = effort_results[0]
        return [(elevation_gain_m, "Balanced")]

    ranked = sorted(
        [
            (
                idx,
                _route_effort_score(route, effort[0], mode),
                effort[0],
            )
            for idx, (route, effort) in enumerate(zip(routes, effort_results))
        ],
        key=lambda item: item[1],
    )

    count = len(ranked)
    easy_count = max(1, round(count / 3))
    hard_count = max(1, round(count / 3))
    medium_start = easy_count
    hard_start = max(medium_start, count - hard_count)

    labels_by_idx: dict[int, tuple[float | None, str]] = {}
    for rank, (idx, score, elevation_gain_m) in enumerate(ranked):
        if rank < medium_start:
            label = "Easier"
        elif rank >= hard_start:
            label = "Tougher"
        else:
            label = "Balanced"
        labels_by_idx[idx] = (elevation_gain_m, label)

    labeled = [labels_by_idx[idx] for idx in range(len(routes))]
    logger.info(
        "fitness_relative_effort_labels: scores=%s",
        [round(score, 2) for _, score, _ in ranked],
    )
    return labeled


async def _build_route_responses(
    routes: list[dict],
    effort_results: list[tuple[float | None, str]],
    route_pois: list[list[POI]] | None = None,
    app_mode: str = "fitness",
) -> list[RouteResponse]:
    out: list[RouteResponse] = []
    for idx, (route, (elevation_gain_m, effort_label)) in enumerate(zip(routes, effort_results), start=1):
        polyline = route["polyline"]
        distance_km = float(route["distance_km"])
        duration_minutes = int(route["duration_minutes"])
        source = str(route.get("source", "unknown"))
        pl_tuples = [(float(pt[0]), float(pt[1])) for pt in polyline]
        pois = route_pois[idx - 1] if route_pois and idx - 1 < len(route_pois) else []
        response_elevation_gain_m = None if app_mode == "explorer" else elevation_gain_m
        response_effort_label = None if app_mode == "explorer" else effort_label
        logger.info(
            "Generated route %d: source=%s distance_km=%.2f duration_minutes=%d elevation_gain_m=%s label=%s",
            idx,
            source,
            distance_km,
            duration_minutes,
            "None" if response_elevation_gain_m is None else round(float(response_elevation_gain_m), 1),
            response_effort_label,
        )
        out.append(
            RouteResponse(
                polyline=pl_tuples,
                distance_km=distance_km,
                duration_minutes=duration_minutes,
                pois=pois,
                source=source,
                elevation_gain_m=response_elevation_gain_m,
                effort_label=response_effort_label,
                label=response_effort_label,
            )
        )
    return out


async def _build_pois(
    polyline: list[list[float]],
) -> list[POI]:

    if not ENABLE_POIS:
        return []

    raw_pois = await overpass.fetch_pois_along_route(polyline, max_pois=5)
    logger.info("Overpass returned %d raw POIs.", len(raw_pois))

    if not raw_pois:
        return []

    enriched = [{**p, "narration": "", "duration_suggested_minutes": 5} for p in raw_pois]

    pois_out: list[POI] = []
    for p in enriched:
        try:
            dur = int(p.get("duration_suggested_minutes", 5))
        except (TypeError, ValueError):
            dur = 5

        narr = p.get("narration", "")
        if not isinstance(narr, str):
            narr = ""

        pois_out.append(
            POI(
                id=str(uuid.uuid4()),
                name=str(p["name"]),
                lat=float(p["lat"]),
                lng=float(p["lng"]),
                category=str(p["category"]),
                narration=narr,
                duration_suggested_minutes=dur,
            )
        )

    return pois_out


async def _build_explorer_route_pois(
    routes: list[dict],
    poi_categories: list[str] | None,
    *,
    loop_mode: bool = False,
) -> tuple[list[dict], list[list[POI]]]:
    if not routes:
        return [], []

    categories = poi_categories or []
    corridor_km = 0.6 if loop_mode else 0.35
    per_route_pois = await overpass.fetch_pois_for_explorer_routes(
        routes,
        categories=categories,
        max_per_route=8,
        corridor_km=corridor_km,
    )

    ranked: list[tuple[float, dict, list[POI]]] = []
    for route, pois in zip(routes, per_route_pois):
        source = str(route.get("source", "unknown"))
        score = float(len(pois)) + len({p.category for p in pois}) * 0.5
        logger.info(
            "explorer_route_pois: source=%s mode=%s pois=%s total=%d score=%.2f",
            source,
            "loop_area" if loop_mode else "route_corridor",
            [p.name for p in pois],
            len(pois),
            score,
        )
        ranked.append((score, route, pois))

    # Loop order already reflects the requested distance or duration and retracing.
    if not loop_mode:
        ranked.sort(key=lambda item: (-item[0], abs(float(item[1].get("distance_km", 0.0)))))
    return [route for _, route, _ in ranked], [pois for _, _, pois in ranked]


@router.post("/discover-pois", response_model=list[POI])
async def discover_pois(body: POIDiscoveryRequest) -> list[POI]:
    if not ENABLE_POIS:
        return []
    try:
        pois = await _build_pois(polyline=body.polyline)
        return pois
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("POI discovery failed")
        raise HTTPException(
            status_code=502,
            detail="Could not discover places for this route.",
        ) from exc


async def _generate_routes(body: RouteRequest) -> MultiRouteResponse:
    explorer = body.appMode == "explorer"
    loop = body.routeType == "loop"
    if explorer and not body.poi_categories:
        raise HTTPException(status_code=400, detail="Explorer routes require at least one POI category.")
    limit = body.max_routes or (3 if explorer else MAX_FITNESS_ROUTES)

    if loop:
        target = body.distance_km
        if explorer and (target is None) == (body.target_duration_minutes is None):
            raise HTTPException(
                status_code=400, detail="Explorer loops require exactly one of distance_km or target_duration_minutes."
            )
        if body.target_duration_minutes is not None:
            target = _target_distance_for_duration(body.mode, body.target_duration_minutes)
        maximum = MAX_CYCLE_DISTANCE_KM if body.mode == "cycle" else MAX_WALK_DISTANCE_KM
        if target is None or not MIN_DISTANCE_KM <= target <= maximum:
            raise HTTPException(
                status_code=400, detail=f"Choose a distance between {MIN_DISTANCE_KM:g} and {maximum:g} km."
            )
        candidates = await route_generator.generate_loop_variants(
            body.start_lng,
            body.start_lat,
            target,
            mode=body.mode,
            waypoints=body.waypoints,
            target_duration_minutes=body.target_duration_minutes,
        )
        if not explorer:
            tolerance = target * 0.12
            acceptable = [route for route in candidates if abs(route["distance_km"] - target) <= tolerance]
            candidates = acceptable or candidates
        routes = _shortlist(candidates, limit)
    else:
        if body.end_lng is None or body.end_lat is None:
            raise HTTPException(status_code=400, detail="A to B requires an end point.")
        routes = await route_generator.generate_a2b(
            body.start_lng, body.start_lat, body.end_lng, body.end_lat, mode=body.mode, waypoints=body.waypoints
        )

    route_pois = None
    places_unavailable = False
    if explorer:
        try:
            async with asyncio.timeout(PLACES_TIMEOUT_S):
                routes, route_pois = await _build_explorer_route_pois(routes, body.poi_categories, loop_mode=loop)
        except (HTTPException, TimeoutError):
            logger.warning("Places lookup failed, returning Explorer routes without places")
            route_pois = [[] for _ in routes]
            places_unavailable = True
        routes, route_pois = routes[:limit], route_pois[:limit]
        efforts = [(None, "Balanced") for _ in routes]
    else:
        routes = routes[:limit]
        efforts = await enrich_routes_with_effort(routes, mode=body.mode) if routes else []
        efforts = _apply_relative_effort_labels(routes, efforts, body.mode)
    return MultiRouteResponse(
        routes=await _build_route_responses(routes, efforts, route_pois, body.appMode),
        places_unavailable=places_unavailable,
    )


@router.post("/generate-variants", response_model=MultiRouteResponse)
async def generate_route_variants(body: RouteRequest) -> MultiRouteResponse:
    if _generation_slots.locked():
        raise HTTPException(
            status_code=503, detail="Routing is busy. Please try again shortly.", headers={"Retry-After": "5"}
        )
    try:
        async with _generation_slots, asyncio.timeout(GENERATION_TIMEOUT_S):
            return await _generate_routes(body)
    except TimeoutError as exc:
        logger.warning("Route generation deadline exceeded")
        raise HTTPException(status_code=504, detail="Route generation timed out. Please try again.") from exc
    except HTTPException:
        raise
    except route_generator.OSRMServiceUnavailable as exc:
        logger.warning("route_generation_osrm_unavailable: %r", exc)
        raise HTTPException(
            status_code=502,
            detail="Routing service unavailable. Kindly try again later.",
        ) from exc
    except Exception as exc:
        logger.exception("Route generation failed")
        raise HTTPException(
            status_code=502,
            detail="Route generation failed. Kindly try again later.",
        ) from exc


@router.post("/export/gpx")
async def export_gpx(body: GPXRequest) -> StreamingResponse:
    gpx = gpxpy.gpx.GPX()
    gpx_track = gpxpy.gpx.GPXTrack()
    gpx_track.name = body.route_name
    segment = gpxpy.gpx.GPXTrackSegment()

    for lng, lat in body.polyline:
        segment.points.append(gpxpy.gpx.GPXTrackPoint(latitude=float(lat), longitude=float(lng)))

    gpx_track.segments.append(segment)
    gpx.tracks.append(gpx_track)

    for poi in body.pois:
        wp = gpxpy.gpx.GPXWaypoint(
            latitude=float(poi.lat),
            longitude=float(poi.lng),
            name=poi.name,
            description=poi.narration or "",
        )
        gpx.waypoints.append(wp)

    xml = gpx.to_xml()
    buf = io.BytesIO(xml.encode("utf-8"))
    buf.seek(0)

    headers = {
        "Content-Disposition": 'attachment; filename="loopwheego_route.gpx"',
    }

    return StreamingResponse(
        buf,
        media_type="application/gpx+xml",
        headers=headers,
    )
