import math
import hashlib

import httpx

from .config import settings
from .schemas import (
    Leg,
    Maneuver,
    MatchCoordinate,
    MatchTracepoint,
    PatternStop,
    ShapeMatchDiagnostics,
    ShapeMatchSegment,
)

_ROUNDABOUT = {"roundabout", "rotary", "roundabout turn"}
_MATCH_CACHE: dict[tuple[str, str], dict] = {}

# Shared client: a fresh httpx.Client per call costs ~400 ms on Windows
# (trust_env registry proxy lookup), and keep-alive avoids reconnecting.
_client = httpx.Client(trust_env=False)


def _bearing(a: list[float], b: list[float]) -> float:
    """Compass bearing from [lon, lat] point a to b, degrees 0-360."""
    lat1, lat2 = math.radians(a[1]), math.radians(b[1])
    dlon = math.radians(b[0] - a[0])
    x = math.sin(dlon) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def _roundabout_turn(steps: list[dict], index: int) -> str | None:
    """L/R from geometry: approach heading vs departure heading.

    Compass bearings increase clockwise, so a positive delta means the
    driver steered right. OSRM's maneuver modifier/bearings sit on the
    circle itself and don't reflect the overall direction change.
    """
    geom = steps[index].get("geometry", {}).get("coordinates", [])
    if len(geom) < 2:
        return None
    if index > 0:
        prev = steps[index - 1].get("geometry", {}).get("coordinates", [])
    else:
        prev = []
    approach_pts = prev[-2:] if len(prev) >= 2 else geom[:2]
    approach = _bearing(approach_pts[0], approach_pts[-1])
    departure = _bearing(geom[-2], geom[-1])
    delta = (departure - approach + 540) % 360 - 180
    if delta >= 35:
        return "R"
    if delta <= -35:
        return "L"
    return None


def _coords(stops: list[PatternStop]) -> str:
    return ";".join(f"{s.lon:.6f},{s.lat:.6f}" for s in stops)


def get_legs(stops: list[PatternStop]) -> list[Leg]:
    """Road-level maneuvers between consecutive stops, from OSRM."""
    if len(stops) < 2:
        return []
    resp = _client.get(
        f"{settings.osrm_url}/route/v1/driving/{_coords(stops)}",
        params={
            "steps": "true",
            "overview": "false",
            "continue_straight": "true",
            "geometries": "geojson",
        },
        timeout=30,
    )
    data = resp.json()
    if resp.status_code != 200 or data.get("code") != "Ok":
        raise RuntimeError(f"OSRM error: {data.get('code')} {data.get('message', '')}")

    legs = []
    for i, leg in enumerate(data["routes"][0]["legs"]):
        steps = [
            Maneuver(
                type=s["maneuver"]["type"],
                modifier=s["maneuver"].get("modifier"),
                road=s.get("name") or None,
                roundabout_exit=s["maneuver"].get("exit"),
                distance_m=round(s["distance"]),
                roundabout_turn=(
                    _roundabout_turn(leg["steps"], si)
                    if s["maneuver"]["type"] in _ROUNDABOUT
                    else None
                ),
            )
            for si, s in enumerate(leg["steps"])
            # "arrive" markers carry no driving action between stops.
            if s["maneuver"]["type"] != "arrive"
        ]
        legs.append(
            Leg(
                from_stop=stops[i].stop_name,
                to_stop=stops[i + 1].stop_name,
                from_sequence=stops[i].sequence,
                to_sequence=stops[i + 1].sequence,
                distance_m=round(leg["distance"]),
                steps=steps,
            )
        )
    return legs


def _shape_hash(shape: list[tuple[float, float]]) -> str:
    encoded = repr(shape).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _match_request(chunk: list[tuple[float, float]]) -> dict:
    coords = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in chunk)
    resp = _client.get(
        f"{settings.osrm_url}/match/v1/driving/{coords}",
        params={"steps": "true", "overview": "full", "geometries": "geojson", "gaps": "ignore"},
        timeout=60,
    )
    data = resp.json()
    if resp.status_code != 200 or data.get("code") != "Ok":
        raise RuntimeError(f"OSRM match error: {data.get('code')} {data.get('message', '')}")
    return data


def _matched_chunks(shape: list[tuple[float, float]]) -> dict:
    if len(shape) <= 100:
        return _match_request(shape)

    chunks = []
    start = 0
    while start < len(shape):
        chunk = shape[start:start + 100]
        chunks.append(chunk)
        if start + 100 >= len(shape):
            break
        start += 90

    matchings = []
    tracepoints = []
    for chunk in chunks:
        data = _match_request(chunk)
        matchings.extend(data.get("matchings", []))
        tracepoints.extend(data.get("tracepoints", []))
    return {
        "code": "Ok",
        "matchings": matchings,
        "tracepoints": tracepoints,
    }


def _get_match_data(
    shape: list[tuple[float, float]],
    cache_key: str | None,
) -> dict:
    shape_key = cache_key or _shape_hash(shape)
    timetable_key = settings.timetable_version or "shape-data"
    key = (shape_key, _shape_hash(shape) + ":" + timetable_key)
    cached = _MATCH_CACHE.get(key)
    if cached is not None:
        return cached
    data = _matched_chunks(shape)
    _MATCH_CACHE[key] = data
    return data


def match_shape(
    shape: list[tuple[float, float]],
    cache_key: str | None = None,
) -> list[Maneuver]:
    """Get road maneuvers while following the whole GTFS route geometry."""
    if len(shape) < 2:
        return []
    data = _get_match_data(shape, cache_key)

    maneuvers = []
    seen: set[tuple] = set()
    for matching in data["matchings"]:
        for leg in matching["legs"]:
            leg_steps = leg["steps"]
            for si, step in enumerate(leg_steps):
                if step["maneuver"]["type"] == "arrive":
                    continue
                location = step["maneuver"].get("location")
                lon = location[0] if location else None
                lat = location[1] if location else None
                roundabout_turn = (
                    _roundabout_turn(leg_steps, si)
                    if step["maneuver"]["type"] in _ROUNDABOUT
                    else None
                )
                maneuver = Maneuver(
                    type=step["maneuver"]["type"],
                    modifier=step["maneuver"].get("modifier"),
                    road=step.get("name") or None,
                    roundabout_exit=step["maneuver"].get("exit"),
                    distance_m=round(step["distance"]),
                    lat=lat,
                    lon=lon,
                    roundabout_turn=roundabout_turn,
                )
                identity = (
                    maneuver.type,
                    maneuver.modifier,
                    maneuver.road,
                    maneuver.roundabout_exit,
                    maneuver.lat,
                    maneuver.lon,
                )
                if identity not in seen:
                    seen.add(identity)
                    maneuvers.append(maneuver)
    return maneuvers


def _distance_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def _distance_to_shape(point: tuple[float, float], shape: list[tuple[float, float]]) -> float:
    lat, lon = point
    lon_scale = 111_320 * math.cos(math.radians(lat))
    nearest = math.inf
    for start, end in zip(shape, shape[1:]):
        ax, ay = (start[1] - lon) * lon_scale, (start[0] - lat) * 111_320
        bx, by = (end[1] - lon) * lon_scale, (end[0] - lat) * 111_320
        dx, dy = bx - ax, by - ay
        length_squared = dx * dx + dy * dy
        fraction = 0 if length_squared == 0 else max(0, min(1, -(ax * dx + ay * dy) / length_squared))
        nearest = min(nearest, math.hypot(ax + fraction * dx, ay + fraction * dy))
    return nearest


def diagnose_shape_match(
    shape: list[tuple[float, float]],
    cache_key: str | None = None,
) -> ShapeMatchDiagnostics:
    """Return OSRM's snaps and compare its matched geometry with the GTFS line."""
    if len(shape) < 2:
        raise ValueError("A route shape needs at least two points")
    data = _get_match_data(shape, cache_key)

    tracepoints = []
    snap_distances = []
    for index, (point, matched) in enumerate(zip(shape, data["tracepoints"])):
        snapped = None
        snap_distance = None
        if matched is not None:
            snapped = MatchCoordinate(lat=matched["location"][1], lon=matched["location"][0])
            snap_distance = _distance_m(point, (snapped.lat, snapped.lon))
            snap_distances.append(snap_distance)
        tracepoints.append(
            MatchTracepoint(
                input_index=index,
                input=MatchCoordinate(lat=point[0], lon=point[1]),
                snapped=snapped,
                snap_distance_m=round(snap_distance, 1) if snap_distance is not None else None,
                matching_index=matched.get("matchings_index") if matched is not None else None,
                waypoint_index=matched.get("waypoint_index") if matched is not None else None,
            )
        )

    matchings = []
    matched_geometry = []
    for matching in data["matchings"]:
        geometry = [
            MatchCoordinate(lat=lat, lon=lon)
            for lon, lat in matching["geometry"]["coordinates"]
        ]
        matched_geometry.extend((point.lat, point.lon) for point in geometry)
        segment_deviations = [
            _distance_to_shape((point.lat, point.lon), shape)
            for point in geometry
        ]
        sorted_segment_deviations = sorted(segment_deviations)
        segment_p95_index = max(0, math.ceil(len(sorted_segment_deviations) * 0.95) - 1)
        streets = []
        for leg in matching["legs"]:
            for step in leg["steps"]:
                name = step.get("name")
                if name and (not streets or streets[-1] != name):
                    streets.append(name)
        matchings.append(
            ShapeMatchSegment(
                confidence=matching["confidence"],
                distance_m=round(matching["distance"], 1),
                p95_geometry_deviation_m=round(sorted_segment_deviations[segment_p95_index], 1)
                if sorted_segment_deviations
                else None,
                max_geometry_deviation_m=round(max(segment_deviations), 1)
                if segment_deviations
                else None,
                streets=streets,
                geometry=geometry,
            )
        )

    gtfs_length = sum(_distance_m(a, b) for a, b in zip(shape, shape[1:]))
    matched_length = sum(matching.distance_m for matching in matchings)
    deviations = [
        _distance_to_shape(point, shape)
        for point in matched_geometry[:: max(1, len(matched_geometry) // 500)]
    ]
    sorted_deviations = sorted(deviations)
    p95_index = max(0, math.ceil(len(sorted_deviations) * 0.95) - 1)

    length_ratio = matched_length / gtfs_length if gtfs_length else None
    max_geometry_deviation = max(deviations) if deviations else None
    warnings = []
    if length_ratio is not None and abs(length_ratio - 1) > settings.matched_length_tolerance_ratio:
        warnings.append(
            f"Matched length differs from shape length by {abs(length_ratio - 1) * 100:.1f}% "
            f"(limit {settings.matched_length_tolerance_ratio * 100:.0f}%)."
        )
    if (
        max_geometry_deviation is not None
        and max_geometry_deviation > settings.max_matched_geometry_deviation_m
    ):
        warnings.append(
            f"Matched geometry reaches {max_geometry_deviation:.1f} m from the shape "
            f"(limit {settings.max_matched_geometry_deviation_m:.0f} m)."
        )

    return ShapeMatchDiagnostics(
        input_point_count=len(shape),
        matched_point_count=len(snap_distances),
        unmatched_point_count=len(shape) - len(snap_distances),
        matching_count=len(matchings),
        gtfs_length_m=round(gtfs_length, 1),
        matched_length_m=round(matched_length, 1),
        length_ratio=round(length_ratio, 3) if length_ratio is not None else None,
        mean_snap_distance_m=round(sum(snap_distances) / len(snap_distances), 1)
        if snap_distances
        else None,
        p95_snap_distance_m=round(
            sorted(snap_distances)[max(0, math.ceil(len(snap_distances) * 0.95) - 1)], 1
        )
        if snap_distances
        else None,
        p95_geometry_deviation_m=round(sorted_deviations[p95_index], 1)
        if sorted_deviations
        else None,
        max_geometry_deviation_m=round(max_geometry_deviation, 1) if max_geometry_deviation is not None else None,
        tracepoints=tracepoints,
        matchings=matchings,
        warnings=warnings,
    )
