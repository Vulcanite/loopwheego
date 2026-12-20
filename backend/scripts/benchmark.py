"""Run from the backend root with python -m scripts.benchmark > /tmp/routes.jsonl.

Uses the actual FastAPI handler in-process, with HTTP restricted to local containers.
Run the same script on both revisions. Keep the JSONL outside the repository.
"""

import argparse
import asyncio
import json
import logging
import os
import secrets
import time
from contextvars import ContextVar
from itertools import combinations
from unittest.mock import patch

import httpx

from app.utils.geo import haversine_km, point_to_segment_km

STARTS = {
    "Marina Bay": (103.8545, 1.2868),
    "East Coast": (103.9125, 1.3008),
    "Punggol": (103.9024, 1.4052),
    "Bukit Timah": (103.7766, 1.3417),
    "Woodlands": (103.7865, 1.4367),
    "Jurong": (103.7422, 1.3331),
    "Tampines": (103.9452, 1.3530),
    "Sentosa": (103.8198, 1.2519),
    "Bishan": (103.8480, 1.3507),
    "Toa Payoh": (103.8471, 1.3326),
}
GARDENS = (103.8159, 1.3138)
calls = ContextVar("calls")


def cases():
    for area, (lng, lat) in STARTS.items():
        for mode, distances in [("walk", [3, 5, 10]), ("cycle", [5, 10, 20])]:
            for km in distances:
                yield f"{area}/{mode}/{km}", dict(start_lng=lng, start_lat=lat, mode=mode, distance_km=km)
    start = dict(start_lng=GARDENS[0], start_lat=GARDENS[1])
    for mode in ("walk", "cycle"):
        yield f"Gardens/{mode}", dict(**start, mode=mode, distance_km=5)
        yield f"A2B/{mode}", dict(**start, mode=mode, routeType="a2b", end_lng=103.8471, end_lat=1.3326)
        explorer = dict(**start, mode=mode, appMode="explorer", poi_categories=["monuments", "heritage"])
        yield f"Time/{mode}", dict(**explorer, target_duration_minutes=90)
        yield f"Stops/{mode}", dict(**explorer, distance_km=5, waypoints=[[103.8146, 1.3112]], max_routes=1)
    for area, (lng, lat) in {**STARTS, "Gardens": GARDENS}.items():
        origin = dict(start_lng=lng, start_lat=lat, mode="cycle")
        yield f"{area}/cycle/3", dict(**origin, distance_km=3)
        yield f"{area}/cycle/18min", dict(
            **origin, appMode="explorer", poi_categories=["monuments", "heritage"], target_duration_minutes=18
        )

    for mode, durations in [("walk", [40, 60, 180]), ("cycle", [30, 60, 180])]:
        explorer = dict(**start, mode=mode, appMode="explorer", poi_categories=["monuments", "heritage"])
        for minutes in durations:
            yield f"Time/{mode}/{minutes}", dict(**explorer, target_duration_minutes=minutes)
        yield f"Short/{mode}", dict(**explorer, distance_km=3)
        # Replay actual suggestions from the 90-minute baseline. Keep the coordinates
        # fixed even when a different first choice changes the available suggestions.
        stop = [103.8174937, 1.3101143] if mode == "walk" else [103.8408112, 1.2979396]
        yield f"Add/{mode}", dict(**explorer, target_duration_minutes=90, waypoints=[stop], max_routes=1)
        yield f"Multi/{mode}", dict(**explorer, distance_km=5,
                                    waypoints=[[103.8146, 1.3112], [103.8159691, 1.3170381]], max_routes=1)
    yield "Impossible", dict(**start, distance_km=3, waypoints=[[103.9452, 1.3530]])


def segments(line):
    edges = {}
    length = 0
    for a, b in zip(line, line[1:]):
        distance = haversine_km(a[1], a[0], b[1], b[0])
        length += distance
        edges[tuple(sorted((tuple(a), tuple(b))))] = distance
    return edges, length


def quality(body, routes):
    start = [body["start_lng"], body["start_lat"]]
    end = [body["end_lng"], body["end_lat"]] if "end_lng" in body else start
    signatures = []
    for route in routes:
        line = route["polyline"]
        edges, length = segments(line)
        signatures.append(edges)
        route["retraced"] = 1 - sum(edges.values()) / length if length else 1
        route["endpoint_error_m"] = max(
            1000 * haversine_km(a[1], a[0], b[1], b[0]) for a, b in [(start, line[0]), (end, line[-1])]
        )

        def offset(lng, lat):
            return min(1000 * point_to_segment_km(lat, lng, a[1], a[0], b[1], b[0]) for a, b in zip(line, line[1:]))

        route["stop_error_m"] = max((offset(*p) for p in body.get("waypoints", [])), default=0)
        route["visited"] = sorted({p["category"] for p in route["pois"] if offset(p["lng"], p["lat"]) <= 100})
        for key, field in [("distance_km", "distance_km"), ("target_duration_minutes", "duration_minutes")]:
            if key in body:
                route["error"] = route[field] - body[key]
                route["error_pct"] = 100 * route["error"] / body[key]
    return [
        sum(a[k] for k in a.keys() & b.keys()) / max(sum(a.values()), sum(b.values()), 1e-9)
        for a, b in combinations(signatures, 2)
    ]


async def run(repeats, load):
    from app.main import app

    original = httpx.AsyncClient.send

    async def local_only(client, request, **kwargs):
        if request.url.host not in {"localhost", "127.0.0.1"}:
            raise RuntimeError("Benchmark requires local services")
        calls.get().append(request.url)
        return await original(client, request, **kwargs)

    async def measure(case):
        name, body = case
        urls = []
        calls.set(urls)
        started = time.monotonic()
        response = await client.post("/routes/generate-variants", json=body)
        elapsed = time.monotonic() - started
        osrm = [str(u) for u in urls if u.port in (5000, 5001)]
        return dict(
            name=name,
            request=body,
            status=response.status_code,
            seconds=elapsed,
            osrm=len(osrm),
            unique=len(set(osrm)),
            elevation=sum(u.port == 2999 for u in urls),
            **response.json(),
        )

    trips = list(cases())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://localhost",
        headers={"X-LoopWheeGo-Proxy-Token": os.environ["API_PROXY_SECRET"]},
    ) as client:
        with patch.object(httpx.AsyncClient, "send", local_only):
            for i in range(repeats + 1):
                # Warm both profiles once before the three full passes.
                groups = [[trip] for trip in (trips if i else (trips[0], trips[3]))]
                if load:
                    mix = trips[::6][:8] + trips[5:60:6][:8] + trips[61:63] + trips[65:67]
                    groups = [[mix[j % len(mix)] for j in range(load)]]
                for group in groups:
                    rows = await asyncio.gather(*(measure(case) for case in group))
                    for row in rows:
                        row["overlap"] = quality(row["request"], row.get("routes", []))
                        print(json.dumps(dict(run=i, load=load or 1, **row)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3, help="measured runs after warmup (run 0)")
    parser.add_argument("--load", type=int, default=0, help="simultaneous requests instead of the serial suite")
    args = parser.parse_args()
    logging.basicConfig(level=logging.ERROR)
    os.environ.update(
        API_PROXY_SECRET=secrets.token_hex(32),
        ALLOW_PUBLIC_OSRM_FALLBACK="false",
        OSRM_FOOT_URL="http://127.0.0.1:5000",
        OSRM_BIKE_URL="http://127.0.0.1:5001",
        ELEVATION_API_URL="http://127.0.0.1:2999/v1/srtm30m",
        OVERPASS_URL="http://127.0.0.1:12345/api/interpreter",
    )
    asyncio.run(run(args.repeats, args.load))
