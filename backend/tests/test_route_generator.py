"""Unit tests for pure geometry, dedup, and scoring helpers in route_generator.

No network: these functions never call OSRM or other HTTP services.
"""

from __future__ import annotations

import pytest

from app.services.route_generator import (
    _dedupe_anchor_bearing_buckets,
    _max_segment_km,
    _max_segment_threshold_km,
    _overlap_ratio,
    _score_loop,
)
from app.utils.geo import haversine_km


def _pt(lng: float, lat: float) -> list[float]:
    return [lng, lat]


def _anchor(*, bearing: float, dist: float, kind: str, name: str) -> dict:
    return {
        "name": name,
        "lat": 1.35,
        "lng": 103.82,
        "bearing_deg": bearing,
        "start_dist_km": dist,
        "kind": kind,
    }


# ─────────────────────────────────────────────────────────────
# _overlap_ratio
# ─────────────────────────────────────────────────────────────


class TestOverlapRatio:
    def test_short_polyline_is_fully_overlapped(self) -> None:
        assert _overlap_ratio([]) == 1.0
        assert _overlap_ratio([_pt(0.0, 0.0)]) == 1.0
        assert _overlap_ratio([_pt(0.0, 0.0), _pt(1.0, 0.0)]) == 1.0

    def test_unique_segments_have_zero_overlap(self) -> None:
        # Open path of distinct edges: no repeated (unordered) segment keys.
        polyline = [_pt(0.0, 0.0), _pt(1.0, 0.0), _pt(1.0, 1.0), _pt(0.0, 1.0)]
        assert _overlap_ratio(polyline) == 0.0

    def test_out_and_back_counts_as_half_overlap(self) -> None:
        # A→B then B→A hashes to the same unordered segment key, so 1 of 2
        # segments is a repeat.
        polyline = [_pt(103.8, 1.3), _pt(103.81, 1.3), _pt(103.8, 1.3)]
        assert _overlap_ratio(polyline) == pytest.approx(0.5)

    def test_retracing_is_weighted_by_distance_and_independent_of_sampling(self) -> None:
        a, b, c = _pt(0.0, 0.0), _pt(1.0, 0.0), _pt(1.0, 1.0)
        side = haversine_km(0, 0, 0, 1)
        diagonal = haversine_km(0, 0, 1, 1)
        expected = 2 * side / (4 * side + diagonal)
        assert _overlap_ratio([a, b, c, a, b, c]) == pytest.approx(expected)
        mid = _pt(0.5, 0.0)
        assert _overlap_ratio([a, mid, b, c, a, mid, b, c]) == pytest.approx(expected)

    def test_rounding_collapses_near_duplicate_vertices(self) -> None:
        a, b, near_a = _pt(103.8, 1.3), _pt(103.81, 1.3), _pt(103.800004, 1.3)
        assert _overlap_ratio([a, b, near_a]) == pytest.approx(0.5, abs=0.001)

    def test_zero_length_geometry_is_fully_penalized(self) -> None:
        assert _overlap_ratio([_pt(103.8, 1.3)] * 3) == 1.0


# ─────────────────────────────────────────────────────────────
# bearing-bucket dedup
# ─────────────────────────────────────────────────────────────


class TestDedupeAnchorBearingBuckets:
    def test_prefers_seed_places_over_directional(self) -> None:
        directional = _anchor(bearing=10.0, dist=0.5, kind="directional", name="dir")
        seed = _anchor(bearing=11.0, dist=0.8, kind="seed_place", name="seed")
        picked = _dedupe_anchor_bearing_buckets([directional, seed], max_anchors=4)
        assert picked[0]["name"] == "seed"

    def test_skips_same_bucket_until_half_capacity(self) -> None:
        # 22.5° buckets: 0–22.4 share bucket 0. max_anchors=4 → skip dupes
        # while len(picked) < 2.
        same_bucket = [
            _anchor(bearing=1.0, dist=0.4, kind="seed_place", name="a"),
            _anchor(bearing=10.0, dist=0.5, kind="seed_place", name="b"),
            _anchor(bearing=20.0, dist=0.6, kind="seed_place", name="c"),
        ]
        picked = _dedupe_anchor_bearing_buckets(same_bucket, max_anchors=4)
        assert [a["name"] for a in picked] == ["a"]

    def test_allows_same_bucket_after_half_capacity(self) -> None:
        anchors = [
            _anchor(bearing=0.0, dist=0.4, kind="seed_place", name="n"),
            _anchor(bearing=90.0, dist=0.4, kind="seed_place", name="e"),
            _anchor(bearing=5.0, dist=0.5, kind="seed_place", name="n2"),
        ]
        picked = _dedupe_anchor_bearing_buckets(anchors, max_anchors=4)
        names = [a["name"] for a in picked]
        assert names == ["n", "e", "n2"]

    def test_caps_at_max_anchors(self) -> None:
        anchors = [
            _anchor(bearing=float(i * 23), dist=0.4 + i * 0.01, kind="seed_place", name=f"a{i}")
            for i in range(20)
        ]
        picked = _dedupe_anchor_bearing_buckets(anchors, max_anchors=8)
        assert len(picked) == 8

    def test_empty_input(self) -> None:
        assert _dedupe_anchor_bearing_buckets([]) == []


# ─────────────────────────────────────────────────────────────
# _max_segment_km / threshold
# ─────────────────────────────────────────────────────────────


class TestMaxSegment:
    def test_short_polyline_is_zero(self) -> None:
        assert _max_segment_km([]) == 0.0
        assert _max_segment_km([_pt(103.8, 1.3)]) == 0.0

    def test_matches_haversine_of_longest_edge(self) -> None:
        a = _pt(103.80, 1.30)
        b = _pt(103.81, 1.30)
        c = _pt(103.81, 1.40)  # ~11 km north, the jump
        polyline = [a, b, c]
        expected = haversine_km(a[1], a[0], c[1], c[0])
        # Longest edge is b→c, not a→c.
        expected_bc = haversine_km(b[1], b[0], c[1], c[0])
        assert _max_segment_km(polyline) == pytest.approx(expected_bc)
        assert expected_bc > expected * 0.5

    def test_walk_threshold_floors_and_caps(self) -> None:
        # max(0.9, min(2.2, target * 0.04))
        assert _max_segment_threshold_km("walk", 5.0) == pytest.approx(0.9)
        assert _max_segment_threshold_km("walk", 50.0) == pytest.approx(2.0)
        assert _max_segment_threshold_km("walk", 200.0) == pytest.approx(2.2)

    def test_cycle_threshold_floors_and_caps(self) -> None:
        # max(1.6, min(4.0, target * 0.05))
        assert _max_segment_threshold_km("cycle", 5.0) == pytest.approx(1.6)
        assert _max_segment_threshold_km("cycle", 50.0) == pytest.approx(2.5)
        assert _max_segment_threshold_km("cycle", 200.0) == pytest.approx(4.0)

    def test_implausible_jump_exceeds_walk_threshold(self) -> None:
        a = _pt(103.80, 1.30)
        b = _pt(103.80, 1.35)  # ~5.5 km, well above the 0.9 km walk floor
        jump = _max_segment_km([a, b])
        assert jump > _max_segment_threshold_km("walk", 5.0)


# ─────────────────────────────────────────────────────────────
# _score_loop
# ─────────────────────────────────────────────────────────────


LOOP = [_pt(103.80, 1.30), _pt(103.81, 1.30), _pt(103.81, 1.31), _pt(103.80, 1.30)]
OUT_AND_BACK = [_pt(103.80, 1.30), _pt(103.81, 1.30), _pt(103.80, 1.30)]


class TestScoreLoop:
    def test_clean_loop_within_five_percent_beats_exact_out_and_back(self) -> None:
        clean = _score_loop(polyline=LOOP, actual=4.75, target=5)
        assert clean < _score_loop(polyline=OUT_AND_BACK, actual=5, target=5)

    def test_closer_wins_when_equally_clean(self) -> None:
        scores = [_score_loop(polyline=LOOP, actual=value, target=90) for value in (90, 88, 84, 75)]
        assert scores == sorted(scores)

    def test_large_miss_is_not_rescued_by_a_clean_loop(self) -> None:
        # One segment in five is retraced.
        slight = [*LOOP, _pt(103.79, 1.30), _pt(103.80, 1.30)]
        assert 0 < _overlap_ratio(slight) < 0.2
        assert _score_loop(polyline=slight, actual=5, target=5) < _score_loop(polyline=LOOP, actual=6, target=5)
