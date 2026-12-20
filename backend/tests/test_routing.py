"""Exercise the complete routing pipeline without contacting map services."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.models.route import RouteRequest
from app.routers import routes
from app.services import route_generator as generator

START = (103.8159, 1.3138)
END = (103.8169, 1.3148)


def request(**options):
    return RouteRequest(start_lng=START[0], start_lat=START[1], **options)


def trip(i=0, minutes=60, distance=5000):
    return {
        "distance": distance,
        "duration": minutes * 60,
        "geometry": {"coordinates": [START, (START[0] + i / 10000, START[1]), END, START]},
    }


@pytest.fixture(autouse=True)
def local_dependencies(monkeypatch):
    monkeypatch.setattr(generator, "get_osrm_candidates", lambda _: [("http://osrm", "foot")])
    monkeypatch.setattr(generator, "mark_base_url_unhealthy", lambda _: None)
    monkeypatch.setattr(generator, "_osrm_semaphore", asyncio.Semaphore(10))
    monkeypatch.setattr(
        routes, "enrich_routes_with_effort", AsyncMock(side_effect=lambda rs, mode: [(5, "")] * len(rs))
    )
    monkeypatch.setattr(
        routes.overpass, "fetch_pois_for_explorer_routes", AsyncMock(side_effect=lambda rs, **kw: [[] for _ in rs])
    )


def mock_osrm(monkeypatch, handler):
    monkeypatch.setattr(generator, "_osrm_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))


@pytest.mark.parametrize("stops", [None, [END]])
def test_call_budget_and_elevation_shortlist(monkeypatch, stops):
    calls = []

    def handle(req):
        calls.append(req.url)
        key = "trips" if req.url.path.startswith("/trip") else "routes"
        return httpx.Response(200, json={"code": "Ok", key: [trip(len(calls))]})

    mock_osrm(monkeypatch, handle)
    result = asyncio.run(routes.generate_route_variants(request(distance_km=5, waypoints=stops)))
    assert 4 < len(calls) <= 60
    assert len(set(calls)) == len(calls)
    assert len(result.routes) == 4
    assert len(routes.enrich_routes_with_effort.await_args.args[0]) == 4


def test_failure_joins_workers_before_client_closes(monkeypatch):
    started = asyncio.Event()
    finished = []

    async def handle(req):
        if not started.is_set():
            started.set()
            await asyncio.sleep(0)
            return httpx.Response(503)
        try:
            await asyncio.sleep(5)
        finally:
            finished.append("cancelled")

    class Client(httpx.AsyncClient):
        async def __aexit__(self, *args):
            finished.append("closed")
            await super().__aexit__(*args)

    monkeypatch.setattr(generator, "_osrm_client", lambda: Client(transport=httpx.MockTransport(handle)))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes.generate_route_variants(request(distance_km=5)))
    assert exc.value.status_code == 502
    assert finished == ["cancelled"] * 3 + ["closed"]


@pytest.mark.parametrize(
    "status,payload,expected",
    [
        (400, {"code": "InvalidQuery"}, 502),
        (200, {"code": "Ok", "routes": []}, 502),
        (200, {"code": "Ok", "routes": [{}]}, 502),
        (200, {"code": "Error"}, 502),
        (400, {"code": "NoRoute"}, 200),
        (200, {"code": "NoTrips"}, 200),
    ],
)
def test_service_errors(monkeypatch, status, payload, expected):
    mock_osrm(monkeypatch, lambda req: httpx.Response(status, json=payload))
    body = request(routeType="a2b", end_lng=END[0], end_lat=END[1])
    if expected == 200:
        assert asyncio.run(routes.generate_route_variants(body)).routes == []
    else:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(routes.generate_route_variants(body))
        assert exc.value.status_code == expected


def test_logged_unexpected_failure(monkeypatch, caplog):
    monkeypatch.setattr(routes, "_generate_routes", AsyncMock(side_effect=KeyError("internal")))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes.generate_route_variants(request(distance_km=5)))
    assert exc.value.status_code == 502
    assert "internal" not in exc.value.detail
    assert "Route generation failed" in caplog.text


def test_explorer_a2b_limits_after_ranking_and_skips_malformed(monkeypatch):
    alternatives = [{}, trip(minutes=61), trip(minutes=62, distance=4800)]
    mock_osrm(monkeypatch, lambda req: httpx.Response(200, json={"code": "Ok", "routes": alternatives}))
    body = request(
        routeType="a2b", end_lng=END[0], end_lat=END[1], appMode="explorer", max_routes=1, poi_categories=["parks"]
    )
    result = asyncio.run(routes.generate_route_variants(body))
    assert [route.duration_minutes for route in result.routes] == [62]


@pytest.mark.parametrize(
    "mode,minutes,valid",
    [
        ("walk", 39, False),
        ("walk", 40, True),
        ("cycle", 17, False),
        ("cycle", 18, True),
        ("cycle", 360, True),
    ],
)
def test_duration_limits(mode, minutes, valid):
    if valid:
        request(appMode="explorer", mode=mode, target_duration_minutes=minutes)
    else:
        with pytest.raises(ValidationError, match="target_duration_minutes"):
            request(appMode="explorer", mode=mode, target_duration_minutes=minutes)


def test_duration_only_for_explorer_loops():
    for options in ({"distance_km": 5}, {"appMode": "explorer", "routeType": "a2b"}):
        with pytest.raises(ValidationError, match="target_duration_minutes"):
            request(target_duration_minutes=90, **options)


def test_duration_uses_routed_minutes(monkeypatch):
    assert routes._target_distance_for_duration("walk", 90) == 7.5
    answers = iter([trip(minutes=79, distance=7500), trip(minutes=90, distance=7600)])

    def handle(req):
        return httpx.Response(200, json={"code": "Ok", "trips": [next(answers, trip(minutes=80, distance=7450))]})

    mock_osrm(monkeypatch, handle)
    body = request(appMode="explorer", max_routes=1, target_duration_minutes=90, poi_categories=["parks"])
    result = asyncio.run(routes.generate_route_variants(body))
    assert result.routes[0].duration_minutes == 90


def test_short_cycle_uses_routed_time_for_eligibility_and_order(monkeypatch):
    # Slower urban trips may be shorter than the distance used to place anchors.
    answers = iter([trip(1, minutes=18, distance=1950), trip(2, minutes=20, distance=1850)])
    mock_osrm(
        monkeypatch,
        lambda req: httpx.Response(200, json={"code": "Ok", "trips": [next(answers, trip(minutes=26, distance=3000))]}),
    )
    body = request(appMode="explorer", mode="cycle", target_duration_minutes=18, poi_categories=["parks"])
    result = asyncio.run(routes.generate_route_variants(body))
    assert [route.duration_minutes for route in result.routes] == [18, 20]


@pytest.mark.parametrize("limit", [0, 1, 29, 30, 59, 60])
def test_short_pairs_respect_budget_reserved_for_stops_and_fallbacks(limit):
    pairs = generator._loop_pairs(START[1], START[0], 3, limit, timed=True)
    keys = {(a["lng"], a["lat"], b["lng"], b["lat"]) for a, b in pairs}
    assert len(pairs) == len(keys) == limit


def test_short_loops_include_nearby_anchors_in_each_quadrant():
    pairs = generator._loop_pairs(START[1], START[0], 3, 60, timed=True)
    near = [
        (anchor["lng"] - START[0], anchor["lat"] - START[1])
        for pair in pairs
        for anchor in pair
        if generator._haversine_km(START[1], START[0], anchor["lat"], anchor["lng"]) < 0.35
    ]
    assert {(x > 0, y > 0) for x, y in near if x and y} == {(True, True), (True, False), (False, True), (False, False)}


@pytest.mark.parametrize("distance", [1500, 5000, 7500])
def test_single_waypoint_loop_obeys_band_and_common_scoring(monkeypatch, distance):
    mock_osrm(monkeypatch, lambda req: httpx.Response(200, json={"code": "Ok", "routes": [trip(distance=distance)]}))
    monkeypatch.setattr(generator, "_loop_pairs", lambda *args: [])
    monkeypatch.setattr(generator, "_score_loop", lambda **kwargs: 42)
    answers = asyncio.run(generator.generate_loop_variants(*START, 5, waypoints=[END]))
    assert [r["_score"] for r in answers] == ([42] if distance == 5000 else [])


def test_distinct_subset_and_four_fallback_options(monkeypatch):
    assert routes._route_similarity_ratio({1, 2}, {1, 2, 3, 4}) == 0.5
    candidates = [
        dict(polyline=trip(i)["geometry"]["coordinates"], distance_km=6, duration_minutes=72) for i in range(1, 6)
    ]
    monkeypatch.setattr(generator, "generate_loop_variants", AsyncMock(return_value=[candidates[0], *candidates]))
    result = asyncio.run(routes.generate_route_variants(request(distance_km=5)))
    assert len(result.routes) == len({tuple(route.polyline) for route in result.routes}) == 4


def test_busy_deadline_and_recovery(monkeypatch):
    async def run():
        started = asyncio.Event()

        async def blocked(body):
            started.set()
            await asyncio.sleep(5)

        monkeypatch.setattr(routes, "_generate_routes", blocked)
        monkeypatch.setattr(routes, "GENERATION_TIMEOUT_S", 0.05)
        body = request(distance_km=5)
        ongoing = [asyncio.create_task(routes.generate_route_variants(body)) for _ in range(20)]
        await started.wait()
        with pytest.raises(HTTPException) as exc:
            await routes.generate_route_variants(body)
        assert exc.value.status_code == 503
        results = await asyncio.gather(*ongoing, return_exceptions=True)
        assert all(isinstance(error, HTTPException) and error.status_code == 504 for error in results)
        assert not routes._generation_slots.locked()

    asyncio.run(run())


def test_budget_includes_fallback_http_requests(monkeypatch):
    calls = []
    monkeypatch.setattr(
        generator, "get_osrm_candidates", lambda _: [("http://first", "foot"), ("http://second", "walk")]
    )

    def handle(req):
        calls.append(req.url)
        if req.url.host == "first":
            raise httpx.ConnectError("unavailable")
        return httpx.Response(200, json={"code": "Ok", "trips": [trip()]})

    mock_osrm(monkeypatch, handle)
    result = asyncio.run(routes.generate_route_variants(request(distance_km=5)))
    assert len(result.routes) == 1
    assert 2 <= len(calls) <= 60
    assert {url.host for url in calls} == {"first", "second"}


@pytest.mark.parametrize("kind", ["a2b", "loop"])
def test_reject_missed_stops(monkeypatch, kind):
    def handle(req):
        return httpx.Response(200, json={"code": "Ok", "trips": [trip()], "routes": [trip()]})

    mock_osrm(monkeypatch, handle)
    body = request(routeType=kind, end_lng=END[0], end_lat=END[1], distance_km=5, waypoints=[(103.9, 1.3)])
    result = asyncio.run(routes.generate_route_variants(body))
    assert result.routes == []
    routes.enrich_routes_with_effort.assert_not_awaited()


def test_discovery_logs_unexpected_failure(monkeypatch, caplog):
    from app.models.route import POIDiscoveryRequest

    monkeypatch.setattr(routes, "ENABLE_POIS", True)
    monkeypatch.setattr(routes, "_build_pois", AsyncMock(side_effect=KeyError("internal")))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(routes.discover_pois(POIDiscoveryRequest(polyline=[START, END])))
    assert exc.value.status_code == 502
    assert "POI discovery failed" in caplog.text


def test_time_target_prefers_clean_loop_over_exact_minutes(monkeypatch):
    out_and_back = trip(minutes=90, distance=7500)
    out_and_back["geometry"]["coordinates"] = [START, END, START]
    answers = iter([out_and_back, trip(1, minutes=87, distance=7300)])
    mock_osrm(
        monkeypatch,
        lambda req: httpx.Response(200, json={"code": "Ok", "trips": [next(answers, out_and_back)]}),
    )
    body = request(appMode="explorer", max_routes=1, target_duration_minutes=90, poi_categories=["parks"])
    result = asyncio.run(routes.generate_route_variants(body))
    assert result.routes[0].duration_minutes == 87


@pytest.mark.parametrize("failure", ["error", "slow"])
def test_explorer_keeps_routes_when_places_fail(monkeypatch, failure):
    async def lookup(*args, **kwargs):
        if failure == "slow":
            await asyncio.sleep(5)
        raise HTTPException(502, "Place discovery unavailable.")

    monkeypatch.setattr(routes, "PLACES_TIMEOUT_S", 0.05)
    monkeypatch.setattr(routes.overpass, "fetch_pois_for_explorer_routes", lookup)
    mock_osrm(monkeypatch, lambda req: httpx.Response(200, json={"code": "Ok", "trips": [trip()]}))
    body = request(appMode="explorer", distance_km=5, poi_categories=["parks"])
    result = asyncio.run(routes.generate_route_variants(body))
    assert result.places_unavailable
    assert len(result.routes) == 1 and result.routes[0].pois == []


def test_best_fitness_loop_is_shown_first_even_when_it_is_longer(monkeypatch):
    shorter = trip(distance=4900)
    shorter["geometry"]["coordinates"] = [START, END, START]
    answers = iter([shorter, trip(1, distance=5100)])
    mock_osrm(monkeypatch, lambda req: httpx.Response(200, json={"code": "Ok", "trips": [next(answers, shorter)]}))
    result = asyncio.run(routes.generate_route_variants(request(distance_km=5)))
    assert [(route.distance_km, route.effort_label) for route in result.routes] == [(5.1, "Tougher"), (4.9, "Easier")]
