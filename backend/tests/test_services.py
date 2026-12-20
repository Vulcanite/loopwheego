import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.routers import geocode, places
from app.security import require_proxy_auth
from app.services import cached_places, elevation_service, external_endpoints, overpass

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("value", ["", "  ", "replace_with_a_long_random_secret"])
def test_proxy_fails_closed_at_startup_and_request_time(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_PROXY_SECRET", value)
    with pytest.raises(RuntimeError, match="API_PROXY_SECRET"), TestClient(app):
        pass
    with pytest.raises(HTTPException) as caught:
        asyncio.run(require_proxy_auth(value))
    assert caught.value.status_code == 503


def test_proxy_rejects_bad_headers(monkeypatch):
    monkeypatch.setenv("API_PROXY_SECRET", "test-secret")
    for token in [None, "wrong", "héllo"]:
        with pytest.raises(HTTPException) as caught:
            asyncio.run(require_proxy_auth(token))
        assert caught.value.status_code == 401
    asyncio.run(require_proxy_auth("test-secret"))


def test_dotenv_loaded_before_router_imports(tmp_path):
    shutil.copytree(ROOT / "app", tmp_path / "app", ignore=shutil.ignore_patterns("data", "__pycache__"))
    (tmp_path / ".env").write_text("ENABLE_POIS=true\nELEVATION_BATCH_SIZE=31\n")
    env = os.environ.copy()
    env.pop("ENABLE_POIS", None)
    env.pop("ELEVATION_BATCH_SIZE", None)
    subprocess.run([sys.executable, "-c", (
        "from app.main import routes; from app.services import elevation_service; "
        "assert routes.ENABLE_POIS and elevation_service.ELEVATION_BATCH_SIZE == 31"
    )], cwd=tmp_path, env=env, check=True)


def test_private_setup(tmp_path):
    # Stop before Docker, virtualenv creation or server startup.
    script = (ROOT / "setup.sh").read_text().split("# 3. Docker services")[0]
    path = tmp_path / "setup.sh"
    path.write_text(script)
    env_file = tmp_path / ".env"
    for _ in range(2):
        subprocess.run(["bash", path, "--no-docker"], check=True)
        assert env_file.stat().st_mode & 0o777 == 0o600
        assert any(line.startswith("API_PROXY_SECRET=") and len(line) > 40 for line in env_file.read_text().splitlines())
        env_file.chmod(0o644)


@pytest.mark.parametrize("broken", [None, "foot", "bicycle", "status"])
def test_health_probes_required_services(monkeypatch, broken):
    monkeypatch.setenv("API_PROXY_SECRET", "test-secret")
    seen = []

    async def get(client, url):
        seen.append(url)
        if broken and broken in url:
            raise httpx.ReadTimeout("offline")
        req = httpx.Request("GET", url)
        if url.endswith("/status"):
            return httpx.Response(200, request=req, text="OK\n")
        return httpx.Response(200, request=req, json={"code": "Ok", "waypoints": [{}]})

    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == (503 if broken else 200)
        assert len(seen) == 3


def test_geocode_outage_never_forwards_to_public_search(monkeypatch):
    monkeypatch.setenv("NOMINATIM_BASE_URL", "http://localhost:8080")
    monkeypatch.setattr(external_endpoints, "_unhealthy_until", {})
    get = AsyncMock(side_effect=httpx.ConnectError("unavailable"))
    monkeypatch.setattr(httpx.AsyncClient, "get", get)
    for _ in range(2):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(geocode.search_places("Bishan"))
        assert caught.value.status_code == 502
    assert get.await_count == 1
    assert get.await_args.args[0] == "http://localhost:8080/search"


def test_places_fallback_reload_and_public_shape(tmp_path, monkeypatch):
    monkeypatch.setattr(cached_places, "_data_dir", lambda: tmp_path)
    cache = tmp_path / "singapore_places_cached.json"
    fallback = tmp_path / "singapore_places.json"
    place = {"id": "1", "lat": 1.30, "lng": 103.82, "name": "Park", "_prominence": 8}
    cache.write_text("{")
    with pytest.raises(HTTPException) as caught:
        asyncio.run(places.get_suggested_places())
    assert caught.value.status_code == 503
    fallback.write_text(json.dumps([place]))
    rows = asyncio.run(places.get_suggested_places())
    assert "_prominence" not in rows[0]
    rows[0]["name"] = "changed"
    assert cached_places.load_cached_places()[0]["name"] == "Park"
    cache.write_text(json.dumps([{**place, "name": "New park"}]))
    assert cached_places.load_cached_places()[0]["name"] == "New park"


@pytest.fixture(autouse=True)
def fresh_overpass_cache(monkeypatch):
    monkeypatch.setattr(overpass, "_queries", {})


def test_identical_overpass_queries_share_one_request(monkeypatch):
    async def run():
        calls = []

        async def fetch(query):
            calls.append(query)
            await asyncio.sleep(0.02)
            return [{"id": len(calls)}]

        monkeypatch.setattr(overpass, "_fetch_elements", fetch)
        impatient = asyncio.create_task(asyncio.wait_for(overpass._query_elements("a"), 0.005))
        answers = await asyncio.gather(*(overpass._query_elements("a") for _ in range(3)))
        assert isinstance((await asyncio.gather(impatient, return_exceptions=True))[0], TimeoutError)
        assert answers == [[{"id": 1}]] * 3
        assert await overpass._query_elements("a") == [{"id": 1}]
        await overpass._query_elements("b")
        assert calls == ["a", "b"]
        overpass._queries["a"].expires = 0.0
        await overpass._query_elements("a")
        assert calls == ["a", "b", "a"]

    asyncio.run(run())


def test_overpass_cancels_and_forgets_lookup_when_last_waiter_leaves(monkeypatch):
    async def run():
        started = asyncio.Event()
        closed = asyncio.Event()

        async def fetch(query):
            started.set()
            try:
                await asyncio.Future()
            finally:
                await asyncio.sleep(0)
                closed.set()

        monkeypatch.setattr(overpass, "_fetch_elements", fetch)
        first, last = [asyncio.create_task(overpass._query_elements("a")) for _ in range(2)]
        await started.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert not closed.is_set()
        last.cancel()
        with pytest.raises(asyncio.CancelledError):
            await last
        assert closed.is_set()
        assert "a" not in overpass._queries
        monkeypatch.setattr(overpass, "_fetch_elements", AsyncMock(return_value=[{"id": 2}]))
        assert await overpass._query_elements("a") == [{"id": 2}]

    asyncio.run(run())


def test_overpass_cache_drops_failures_and_stays_bounded(monkeypatch):
    async def run():
        fetch = AsyncMock(side_effect=[HTTPException(502), [{"id": 1}]])
        monkeypatch.setattr(overpass, "_fetch_elements", fetch)
        with pytest.raises(HTTPException):
            await overpass._query_elements("a")
        assert await overpass._query_elements("a") == [{"id": 1}]
        fetch.side_effect = None
        fetch.return_value = []
        for i in range(overpass._QUERY_CACHE_SIZE + 5):
            await overpass._query_elements(str(i))
        assert len(overpass._queries) == overpass._QUERY_CACHE_SIZE

    asyncio.run(run())


@pytest.mark.parametrize("payload", [{"remark": "timeout", "elements": []}, {}, None])
def test_overpass_outage_is_not_an_empty_result(monkeypatch, payload):
    response = httpx.Response(200, request=httpx.Request("POST", "http://local"), json=payload)
    monkeypatch.setattr(httpx.AsyncClient, "post", AsyncMock(return_value=response))
    with pytest.raises(HTTPException) as caught:
        asyncio.run(overpass.fetch_pois_for_explorer_routes([{"polyline": [[103.80, 1.30], [103.81, 1.30]]}], ["parks"]))
    assert caught.value.status_code == 502


def test_explorer_stable_identity_and_segment_filter(monkeypatch):
    point = {"lat": 1.304, "lon": 103.82, "id": 10, "type": "node", "tags": {"name": "Park", "leisure": "park"}}
    rows = [point, point, {**point, "type": "way"}, {**point, "id": 11, "lat": 1.40}]
    monkeypatch.setattr(overpass, "_query_elements", AsyncMock(return_value=rows))
    routes = [{"polyline": [[103.81, 1.30], [103.83, 1.30]]}]
    for _ in range(2):
        result = asyncio.run(overpass.fetch_pois_for_explorer_routes(routes, ["parks"], corridor_km=0.5))
        assert [poi.id for poi in result[0]] == ["osm:node:10", "osm:way:10"]
    grid = overpass._segment_index(routes[0]["polyline"], 0.5)
    assert (int(103.82 * 200), int(1.40 * 200)) not in grid


def test_bad_route_does_not_break_elevation_for_siblings(monkeypatch):
    monkeypatch.setattr(elevation_service, "_fetch_elevations", AsyncMock(return_value=[1, 11]))
    good = {"polyline": [[103.81, 1.30], [103.82, 1.30]], "distance_km": 6}
    bad = {"polyline": [[], []], "distance_km": 6}
    assert asyncio.run(elevation_service.enrich_routes_with_effort([bad, good], "walk")) == [
        (None, "Moderate"), (10, "Moderate")
    ]


def test_retry_missing_batch_keeps_previous_samples(monkeypatch):
    monkeypatch.setattr(elevation_service, "ELEVATION_BATCH_SIZE", 1)
    fetch = AsyncMock(side_effect=[[4], None, [6]])
    monkeypatch.setattr(elevation_service, "_fetch_elevation_batch", fetch)
    points = [(103.81, 1.30), (103.82, 1.30)]
    assert asyncio.run(elevation_service._fetch_elevations(None, points)) == [4, 6]
    assert fetch.await_count == 3


def test_elevation_outage_waiting_for_slot_degrades_to_distance(monkeypatch):
    monkeypatch.setattr(elevation_service, "_elevation_slots", asyncio.Semaphore(0))
    monkeypatch.setattr(elevation_service, "ELEVATION_TIMEOUT_S", 0.01)
    route = {"polyline": [[103.81, 1.30], [103.82, 1.30]], "distance_km": 6}
    assert asyncio.run(elevation_service.enrich_routes_with_effort([route], "walk")) == [(None, "Moderate")]


def test_explorer_keeps_on_route_categories_before_prominent_detours(monkeypatch):
    def point(i, lat, historic, **tags):
        return dict(id=i, lat=lat, lon=103.82, tags=dict(name=str(i), historic=historic, **tags))

    rows = [point(1, 1.304, "monument", wikipedia="Popular"), point(2, 1.3001, "monument"),
            point(3, 1.3002, "building"), point(4, 1.3003, "monument")]
    monkeypatch.setattr(overpass, "_query_elements", AsyncMock(return_value=rows))
    routes = [{"polyline": [[103.81, 1.30], [103.83, 1.30]]}]
    result = asyncio.run(overpass.fetch_pois_for_explorer_routes(routes, ["heritage", "monuments"], max_per_route=2))
    assert [p.name for p in result[0]] == ["2", "3"]
