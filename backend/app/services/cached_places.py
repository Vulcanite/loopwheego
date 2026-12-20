from __future__ import annotations

import functools
import json
import logging
from pathlib import Path
from typing import Any

from app.utils.geo import point_to_segment_km

logger = logging.getLogger(__name__)


def _data_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "data"


def load_cached_places() -> list[dict[str, Any]]:
    for name in ("singapore_places_cached.json", "singapore_places.json"):
        path = _data_dir() / name
        try:
            stat = path.stat()
            places = _read_places(path, stat.st_ino, stat.st_mtime_ns, stat.st_size)
            if places:
                return [place.copy() for place in places]
        except OSError:
            logger.warning("Cannot open places file %s", name)
    return []


@functools.lru_cache(maxsize=2)
def _read_places(path: Path, inode: int, mtime_ns: int, size: int) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Expected an array")
    except ValueError:
        logger.warning("Invalid places file %s", path.name)
        return []

    out: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            lat, lng = float(item["lat"]), float(item["lng"])
            if not (1.13 <= lat <= 1.48 and 103.60 <= lng <= 104.05 and item["id"] and item["name"]):
                continue
            out.append(
                {
                    "id": str(item["id"]),
                    "name": str(item["name"]),
                    "lat": lat,
                    "lng": lng,
                    "category": str(item.get("category", "parks")),
                    "description": str(item.get("description", "")).strip(),
                }
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return out


def distance_to_polyline_km(
    place: dict[str, Any],
    polyline: list[list[float]] | list[tuple[float, float]],
) -> float:
    if not polyline or len(polyline) < 2:
        return float("inf")

    return min(
        point_to_segment_km(
            float(place["lat"]),
            float(place["lng"]),
            float(polyline[idx][1]),
            float(polyline[idx][0]),
            float(polyline[idx + 1][1]),
            float(polyline[idx + 1][0]),
        )
        for idx in range(len(polyline) - 1)
    )
