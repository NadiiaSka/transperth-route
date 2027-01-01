"""Map-match a whole GTFS shape with Valhalla's bus costing."""

from functools import lru_cache

import httpx

from .config import settings

_client = httpx.Client(trust_env=False)
# Valhalla codes for "no road near the shape" and "could not match".
_OFF_MAP_CODES = {171, 443, 444}


def decode_polyline(encoded: str) -> list[tuple[float, float]]:
    """Decode Valhalla's six-decimal polyline into (lat, lon) points."""
    values, value, shift = [], 0, 0
    for char in encoded:
        byte = ord(char) - 63
        value |= (byte & 0x1F) << shift
        shift += 5
        if byte < 0x20:
            values.append(~(value >> 1) if value & 1 else value >> 1)
            value, shift = 0, 0
    points, lat, lon = [], 0, 0
    for delta_lat, delta_lon in zip(values[::2], values[1::2]):
        lat += delta_lat
        lon += delta_lon
        points.append((lat / 1e6, lon / 1e6))
    return points


def trace_shape(shape: list[tuple[float, float]]) -> dict:
    """Return Valhalla's trace_attributes response for the ordered shape."""
    if len(shape) < 2:
        raise ValueError("A route shape needs at least two points")
    return _trace_cached(tuple(shape), settings.timetable_version, settings.valhalla_url)


@lru_cache(maxsize=32)
def _trace_cached(
    shape: tuple[tuple[float, float], ...], timetable_version: str, url: str
) -> dict:
    response = _client.post(
        f"{url}/trace_attributes",
        headers=(
            {"x-vercel-protection-bypass": settings.valhalla_bypass_secret}
            if settings.valhalla_bypass_secret else {}
        ),
        json={
            "shape": [{"lat": lat, "lon": lon} for lat, lon in shape],
            "costing": "bus",
            "shape_match": "map_snap",
        },
        timeout=120,
    )
    data = response.json()
    if response.status_code != 200 or "edges" not in data:
        if data.get("error_code") in _OFF_MAP_CODES:
            raise RuntimeError("This route could not be matched; it may be outside the loaded road map.")
        raise RuntimeError(f"Valhalla error: {data.get('error_code')} {data.get('error', '')}")
    return data
