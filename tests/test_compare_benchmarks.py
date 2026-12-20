import json
import sys

import pytest

from scripts import compare_benchmarks as compare


def trip(**changes):
    route = dict(polyline=[[103.8, 1.3], [103.801, 1.301]], endpoint_error_m=0, stop_error_m=0,
                 retraced=0.1, error_pct=-2)
    return dict(dict(name="Trip", load=1, run=1, request={"distance_km": 3}, routes=[route],
                     overlap=[], status=200, osrm=50, unique=40, elevation=1, seconds=2), **changes)


def test_distinct_and_regression_thresholds():
    first = trip()["routes"][0]
    second = dict(first, stop_error_m=120, endpoint_error_m=150)
    old = trip(routes=[first, second], overlap=[0.87])
    assert compare.distinct(old) == 2
    assert compare.distinct(dict(old, overlap=[0.88])) == 1
    new = trip(routes=[dict(first, retraced=.16, error_pct=-8), dict(second, stop_error_m=121, endpoint_error_m=151)],
               overlap=[.9])
    for row in (old, new):
        row["options"] = compare.distinct(row)
    assert new["options"] == 1
    assert set(compare.flags(compare.metrics([old]), compare.metrics([new]), [new])) == {
        "missed stop", "missed endpoint", "duplicates", "worse error", "worse retrace", "fewer options"
    }


def test_runs_stay_comparable(tmp_path, capsys, monkeypatch):
    old, new, lines = (tmp_path / name for name in ["old", "new", "lines.geojson"])
    for path, second in ((old, trip(run=2)), (new, trip(run=2, routes=[], status=503, seconds=3))):
        rows = [trip(run=0, seconds=120), trip(), second, trip(name="Impossible", routes=[])]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    monkeypatch.setattr(sys, "argv", ["compare", str(old), str(new), "--geojson", str(lines)])
    compare.main()
    out = capsys.readouterr().out
    assert "After measured — 1/2 usable, failures 503 × 1. Seconds p50 2.50, p95 3.00, max 3.00" in out
    assert "lost trips" in out
    assert "1/1 returned no routes as expected" in out
    features = json.loads(lines.read_text())["features"]
    assert [f["properties"]["version"] for f in features] == ["before", "after"]
    assert features[0]["geometry"]["coordinates"] == trip()["routes"][0]["polyline"]


def test_reject_different_inputs():
    with pytest.raises(ValueError, match="matching"):
        compare.report({(1, "Trip"): [trip()]}, {(1, "Trip"): [trip(request={"distance_km": 5})]})


def test_explorer_coverage_distinguishes_empty_from_unavailable():
    row = trip(request={"poi_categories": ["heritage", "monuments"]}, options=1)
    route = row["routes"][0]
    route.update(visited=["heritage"], pois=[{"category": c} for c in ["heritage", "heritage", "monuments", "food"]])
    old = compare.metrics([row])
    assert (old["reached"], old["suggested"]) == (1, 2)
    route.update(visited=[], pois=[])
    empty = compare.metrics([row])
    assert (empty["reached"], empty["suggested"]) == (0, 0)
    assert set(compare.flags(old, empty, [row])) == {"fewer categories reached", "fewer categories suggested"}
    row["places_unavailable"] = True
    degraded = compare.metrics([row])
    assert degraded["reached"] is degraded["suggested"] is None
    assert list(compare.flags(old, degraded, [row])) == ["places unavailable"]
    assert "Places unavailable × 1" in compare.summary([row])


def test_benchmark_matrix():
    from scripts.benchmark import cases

    trips = list(cases())
    requests = dict(trips)
    assert len(requests) == len(trips) == 103
    assert sum(name.endswith("/cycle/18min") for name in requests) == 11
    assert sum(name.endswith("/cycle/3") for name in requests) == 11
    for mode in ("walk", "cycle"):
        assert requests[f"Short/{mode}"]["distance_km"] == 3
        assert len(requests[f"Multi/{mode}"]["waypoints"]) == 2
        reroute = requests[f"Add/{mode}"]
        assert len(reroute["waypoints"]) == 1
        assert reroute["target_duration_minutes"] == 90


def test_signed_errors_do_not_cancel():
    rows = [trip(options=1), trip(options=1)]
    for row, delta in zip(rows, [-0.3, 0.6], strict=True):
        row["routes"][0]["error"] = delta
    result = compare.metrics(rows)
    assert result["under"] == pytest.approx(0.15)
    assert result["over"] == pytest.approx(0.30)


def test_road_mix_counts_repeated_edges_and_marks_ambiguous_matches(tmp_path):
    from scripts import cycling_mix

    a, b, c = [103.81, 1.3], [103.82, 1.3], [103.83, 1.3]
    row = trip(request={"mode": "cycle"}, routes=[{"polyline": [a, b, a]}])
    path = tmp_path / "rides.jsonl"
    path.write_text(json.dumps(row) + "\n")
    lengths = cycling_mix.rides(path)["Trip"]
    assert 2.2 < lengths[cycling_mix.edge(b, a)] < 2.3

    def way(points, highway):
        return "\x1e" + json.dumps(dict(geometry=dict(type="LineString", coordinates=points),
                                       properties=dict(highway=highway)))

    stream = [way([a, b, c], "cycleway"), way([b, a], "residential")]
    ab, bc = cycling_mix.edge(a, b), cycling_mix.edge(b, c)
    assert cycling_mix.edge([103.8100005, 1.3], b) == cycling_mix.edge([103.810001, 1.3], b)
    assert cycling_mix.classify(stream, {ab, bc}) == {ab: "Unclassified", bc: "Path"}
    assert cycling_mix.road_type("primary_link") == "Major"
    assert cycling_mix.road_type("service") == "Local"
    assert cycling_mix.road_type("unclassified") == "Unclassified"
