"""Compare matching benchmark JSONL runs and write a Markdown report to stdout."""

import argparse
import json
import math
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from statistics import mean, median

STOP_M = 120
ENDPOINT_M = 150
DUPLICATE = 0.88
REGRESSION_PP = 5


def usable(route):
    return route["stop_error_m"] <= STOP_M and route["endpoint_error_m"] <= ENDPOINT_M


def distinct(row):
    # Overlap values are in the same pair order as benchmark.quality.
    routes = row.get("routes", [])
    pairs = combinations(range(len(routes)), 2)
    overlap = dict(zip(pairs, row["overlap"], strict=True))
    picked = []
    for i, route in enumerate(routes):
        if usable(route) and all(overlap[j, i] < DUPLICATE for j in picked):
            picked.append(i)
    return len(picked)


def read_runs(path, version, features):
    groups = defaultdict(list)
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            row["options"] = distinct(row) if row["status"] == 200 else 0
            for index, route in enumerate(row.get("routes", []), 1):
                coords = route.pop("polyline")
                if features is not None and row["run"] == 1:
                    features.append({
                        "type": "Feature",
                        "properties": {"version": version, "trip": row["name"], "load": row["load"],
                                       "option": index, "usable": usable(route),
                                       "distance_km": route.get("distance_km"),
                                       "duration_minutes": route.get("duration_minutes"),
                                       "retraced_pct": 100 * route["retraced"],
                                       "target_error_pct": route.get("error_pct"),
                                       "stop_error_m": route["stop_error_m"],
                                       "endpoint_error_m": route["endpoint_error_m"]},
                        "geometry": {"type": "LineString", "coordinates": coords},
                    })
            groups[row["load"], row["name"]].append(row)
    return groups


def summary(rows):
    times = sorted(row["seconds"] for row in rows)
    ok = sum(bool(row["options"]) for row in rows)
    failures = Counter(str(row["status"]) if row["status"] != 200 else "empty" if not row.get("routes") else "invalid"
                       for row in rows if not row["options"])
    counts = ", ".join(f"{key} × {n}" for key, n in sorted(failures.items())) or "none"
    p95 = times[math.ceil(0.95 * len(times)) - 1]
    calls = [sum(row[k] for row in rows) for k in ("osrm", "unique", "elevation")]
    degraded = sum(bool(row.get("places_unavailable")) for row in rows)
    return (f"{ok}/{len(rows)} usable, failures {counts}. "
            f"Seconds p50 {median(times):.2f}, p95 {p95:.2f}, max {max(times):.2f}. "
            f"OSRM {calls[0]} ({calls[1]} unique within requests), elevation {calls[2]}. Places unavailable × {degraded}.")


def metrics(rows):
    choices = [row["routes"] for row in rows if row.get("routes")]
    first = [routes[0] for routes in choices]
    errors = [abs(route["error_pct"]) for route in first if "error_pct" in route]
    best = [min(abs(r["error_pct"]) for r in routes) for routes in choices if "error_pct" in routes[0]]
    reached, suggested = [], []
    for row in rows:
        requested = set(row["request"].get("poi_categories", []))
        if requested and row.get("routes") and not row.get("places_unavailable"):
            route = row["routes"][0]
            reached.append(len(requested.intersection(route["visited"])))
            suggested.append(len(requested.intersection(p["category"] for p in route["pois"])))
    differences = [route["error"] for route in first if "error" in route]
    return {
        "usable": sum(bool(row["options"]) for row in rows),
        "seconds": median(row["seconds"] for row in rows),
        "slowest": max(row["seconds"] for row in rows),
        "calls": max(row["osrm"] for row in rows),
        "options": mean(row["options"] for row in rows),
        "error": mean(errors) if errors else None,
        "best": mean(best) if best else None,
        "under": mean(max(-diff, 0) for diff in differences) if differences else None,
        "over": mean(max(diff, 0) for diff in differences) if differences else None,
        "retrace": 100 * mean(route["retraced"] for route in first) if first else None,
        "reached": mean(reached) if reached else None,
        "suggested": mean(suggested) if suggested else None,
    }


def flags(before, after, rows):
    if before["usable"] > after["usable"]:
        yield "lost trips"
    if after["usable"] < len(rows):
        yield "unusable"
    if after["options"] < before["options"]:
        yield "fewer options"
    if any(row.get("places_unavailable") for row in rows):
        yield "places unavailable"
    for key in ["reached", "suggested"]:
        if before[key] is not None and after[key] is not None and after[key] < before[key]:
            yield f"fewer categories {key}"
    for key in ["error", "retrace"]:
        if before[key] is not None and after[key] is not None and after[key] - before[key] > REGRESSION_PP:
            yield f"worse {key}"
    routes = [route for row in rows for route in row.get("routes", [])]
    if any(route["stop_error_m"] > STOP_M for route in routes):
        yield "missed stop"
    if any(route["endpoint_error_m"] > ENDPOINT_M for route in routes):
        yield "missed endpoint"
    if any(max(row["overlap"], default=0) >= DUPLICATE for row in rows):
        yield "duplicates"
    if after["calls"] > 60:
        yield "call budget"
    if any(row["seconds"] > 20 for row in rows):
        yield "over 20s"


def report(before, after):
    def signature(groups):
        return Counter((key, r["run"], json.dumps(r["request"], sort_keys=True))
                       for key, rows in groups.items() for r in rows)

    if not before or signature(before) != signature(after):
        raise ValueError("Need matching trips, request settings, loads and repeat counts")
    print("# Route comparison\n")
    for load in sorted({key[0] for key in before}):
        print(f"## Concurrency {load}\n")
        for label, groups in (("Before", before), ("After", after)):
            feasible = [r for (level, name), rows in groups.items() if level == load and name != "Impossible"
                        for r in rows]
            for warm, phase in [(True, "warmup"), (False, "measured")]:
                subset = [r for r in feasible if (r["run"] == 0) == warm]
                if subset:
                    print(f"- {label} {phase} — {summary(subset)}")
            impossible = [r for r in groups.get((load, "Impossible"), []) if r["run"]]
            if impossible:
                rejected = sum(r["status"] == 200 and r.get("routes") == [] for r in impossible)
                print(f"- {label} impossible trip — {rejected}/{len(impossible)} returned no routes as expected.")
        print("\nBefore → after, excluding warmup. Error is mean absolute target error. "
              "Under and over are mean shortfall and excess on the first route, in km or minutes, counting zero for the opposite direction. "
              "Retrace and requested category counts use the first route. "
              "Reached means within 100 m. Suggested includes all returned places. Outages are excluded from category means.\n")
        print("| Trip | Usable | Median s | Slowest s | Max OSRM | Mean options | First error % | Best error % | Under | Over | Retrace % | Reached | Suggested | Review |")
        print("|" + "---|" * 14)
        for key in sorted(before):
            if key[0] != load or key[1] == "Impossible":
                continue
            old, new = ([r for r in groups[key] if r["run"]] for groups in (before, after))
            if not new:
                raise ValueError("At least one measured repeat is required")
            a, b = metrics(old), metrics(new)

            def fmt(value):
                return "—" if value is None else str(round(value, 2))

            pairs = [f"{fmt(a[k])} → {fmt(b[k])}" for k in a]
            print("|", " | ".join([key[1], *pairs, ", ".join(flags(a, b, new))]), "|")
        print()
        for key in sorted(before):
            if key[0] == load and key[1].startswith("A2B/"):
                for label, groups in (("Before", before), ("After", after)):
                    first = [r["routes"][0] for r in groups[key] if r["run"] and r.get("routes")]
                    if first:
                        km = mean(r["distance_km"] for r in first)
                        minutes = mean(r["duration_minutes"] for r in first)
                        print(f"- {label} {key[1]} first route averaged {km:.2f} km and {minutes:.1f} min.")
        print()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--geojson", type=Path, help="Export all alternatives from the first measured run")
    args = parser.parse_args()
    features = [] if args.geojson else None
    before = read_runs(args.before, "before", features)
    after = read_runs(args.after, "after", features)
    report(before, after)
    if args.geojson:
        args.geojson.write_text(json.dumps({"type": "FeatureCollection", "features": features}))


if __name__ == "__main__":
    main()
