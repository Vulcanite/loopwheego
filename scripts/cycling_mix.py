"""Estimate first-choice cycling road mix from local OSM highway centerlines."""

import argparse
import json
from collections import Counter
from pathlib import Path

from app.utils.geo import haversine_km

TYPES = ("Path", "Local", "Major", "Unclassified")


def road_type(highway):
    if highway in {"cycleway", "path", "footway", "pedestrian", "bridleway"}:
        return "Path"
    if highway in {"residential", "living_street", "service"}:
        return "Local"
    if highway.removesuffix("_link") in {"motorway", "trunk", "primary", "secondary", "tertiary"}:
        return "Major"
    return "Unclassified"


def edge(a, b):
    # OSRM rounds Singapore coordinates half up to six decimals. Python round uses ties to even.
    return tuple(sorted(tuple(int(v * 1_000_000 + 0.5) for v in point) for point in (a, b)))


def rides(path):
    result = {}
    with path.open() as stream:
        for line in stream:
            row = json.loads(line)
            if row["load"] != 1 or row["run"] != 1 or row["request"].get("mode") != "cycle" or not row.get("routes"):
                continue
            points = row["routes"][0]["polyline"]
            lengths = Counter()
            for a, b in zip(points, points[1:]):
                lengths[edge(a, b)] += haversine_km(a[1], a[0], b[1], b[0])
            result[row["name"]] = lengths
    return result


def classify(stream, wanted):
    labels = {}
    for line in stream:
        feature = json.loads(line.lstrip("\x1e"))
        highway = feature["properties"].get("highway")
        if not highway or feature["geometry"]["type"] != "LineString":
            continue
        kind = road_type(highway)
        points = feature["geometry"]["coordinates"]
        for a, b in zip(points, points[1:]):
            key = edge(a, b)
            if key in wanted:
                labels[key] = kind if labels.get(key, kind) == kind else "Unclassified"
    return labels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("roads", type=Path, help="osmium export in GeoJSON sequence format")
    args = parser.parse_args()
    old, new = rides(args.before), rides(args.after)
    wanted = {key for trips in (old, new) for ride in trips.values() for key in ride}
    with args.roads.open() as stream:
        labels = classify(stream, wanted)
    print("# Cycling road mix\n")
    print(
        "Share of distance by OSM highway tag on the first measured serial ride. "
        "Totals use matching trips only. Road classes do not measure traffic or safety.\n"
    )
    print("| Trip | Version | km | Path % | Local % | Major % | Unclassified % |")
    print("|---|---|---|---|---|---|---|")
    for name in [*sorted(old.keys() | new.keys()), None]:
        for version, trips in [("Before", old), ("After", new)]:
            if name and name not in trips:
                continue
            mix = Counter()
            for trip in [name] if name else sorted(old.keys() & new.keys()):
                for key, km in trips[trip].items():
                    mix[labels.get(key, "Unclassified")] += km
            total = mix.total()
            shares = [f"{100 * mix[k] / total:.1f}" if total else "—" for k in TYPES]
            print("|", " | ".join([name or "Matched rides", version, f"{total:.2f}", *shares]), "|")


if __name__ == "__main__":
    main()
