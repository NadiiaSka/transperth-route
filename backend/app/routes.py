import json

import httpx
from fastapi import APIRouter, HTTPException, Query, Response

from . import osrm, valhalla
from .ai import reword
from .db import pool
from .signals import annotate_turn_signals, signals_along_shape
from .schemas import (
    DriverStep,
    DirectionsTable,
    Leg,
    PatternStop,
    RoutePattern,
    RouteVariant,
    ShapeMatchDiagnostics,
)
from .steps import build_steps
from .shape_directions import ShapeLine, build_shape_table, matched_segments

router = APIRouter(prefix="/api")

# One row per distinct (route, direction, headsign, shape), with its most common trip as sample.
VARIANTS_SQL = """
SELECT r.route_id,
       r.route_short_name AS route_number,
       r.agency_id,
       t.direction_id,
       t.trip_headsign AS headsign,
       t.shape_id,
       count(*) AS trip_count,
    min(t.trip_id) AS sample_trip_id,
    (SELECT s.stop_name
     FROM stop_times st JOIN stops s USING (stop_id)
     WHERE st.trip_id = min(t.trip_id)
     ORDER BY st.stop_sequence ASC LIMIT 1) AS origin_stop,
    (SELECT s.stop_name
     FROM stop_times st JOIN stops s USING (stop_id)
     WHERE st.trip_id = min(t.trip_id)
     ORDER BY st.stop_sequence DESC LIMIT 1) AS destination_stop
FROM routes r
JOIN trips t USING (route_id)
WHERE r.route_short_name = %(number)s
GROUP BY r.route_id, r.route_short_name, r.agency_id, t.direction_id, t.trip_headsign, t.shape_id
ORDER BY r.route_id, t.direction_id, trip_count DESC
"""


@router.get("/routes", response_model=list[RouteVariant])
def find_routes(number: str = Query(min_length=1, max_length=10)):
    with pool.connection() as conn:
        rows = conn.execute(VARIANTS_SQL, {"number": number.strip()}).fetchall()
    if not rows:
        raise HTTPException(404, f"No bus route found for '{number}'")
    return rows


@router.get("/trips/{trip_id}/pattern", response_model=RoutePattern)
def trip_pattern(trip_id: str):
    with pool.connection() as conn:
        variant = conn.execute(
            VARIANTS_SQL.replace(
                "WHERE r.route_short_name = %(number)s",
                "WHERE t.shape_id IS NOT DISTINCT FROM (SELECT shape_id FROM trips WHERE trip_id = %(trip_id)s)"
                " AND t.route_id = (SELECT route_id FROM trips WHERE trip_id = %(trip_id)s)",
            ),
            {"trip_id": trip_id},
        ).fetchone()
        if not variant:
            raise HTTPException(404, "Trip not found")

        stops = conn.execute(
            """
            SELECT st.stop_sequence AS sequence, st.stop_id, s.stop_code, s.stop_name,
                   ST_Y(s.geom) AS lat, ST_X(s.geom) AS lon, st.arrival_time
            FROM stop_times st
            JOIN stops s USING (stop_id)
            WHERE st.trip_id = %(trip_id)s
            ORDER BY st.stop_sequence
            """,
            {"trip_id": trip_id},
        ).fetchall()

        shape = conn.execute(
            "SELECT lat, lon FROM shape_points WHERE shape_id = %(sid)s ORDER BY seq",
            {"sid": variant["shape_id"]},
        ).fetchall()

    return RoutePattern(
        variant=RouteVariant(**{**variant, "sample_trip_id": trip_id}),
        stops=[PatternStop(**s) for s in stops],
        shape=[(p["lat"], p["lon"]) for p in shape],
    )


@router.get("/trips/{trip_id}/maneuvers", response_model=list[Leg])
def trip_maneuvers(trip_id: str):
    pattern = trip_pattern(trip_id)
    try:
        return osrm.get_legs(pattern.stops)
    except (RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(502, f"Routing service failed: {e}")


@router.get("/trips/{trip_id}/match-diagnostics", response_model=ShapeMatchDiagnostics)
def trip_match_diagnostics(trip_id: str):
    pattern = trip_pattern(trip_id)
    try:
        return osrm.diagnose_shape_match(pattern.shape)
    except (RuntimeError, httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"Routing service failed: {e}")


@router.get("/trips/{trip_id}/steps", response_model=list[DriverStep])
def trip_steps(trip_id: str, response: Response, ai: bool = True):
    pattern = trip_pattern(trip_id)
    try:
        maneuvers = osrm.match_shape(
            pattern.shape,
            cache_key=pattern.variant.shape_id,
        )
        diagnostics = osrm.diagnose_shape_match(
            pattern.shape,
            cache_key=pattern.variant.shape_id,
        )
        if diagnostics.warnings:
            response.headers["X-Route-Warnings"] = json.dumps(diagnostics.warnings)
    except (RuntimeError, httpx.HTTPError) as e:
        raise HTTPException(502, f"Routing service failed: {e}")
    steps = build_steps(maneuvers)
    steps = annotate_turn_signals(steps, signals_along_shape(pattern.variant.shape_id))
    return reword(steps) if ai else steps


@router.get(
    "/trips/{trip_id}/directions-table",
    response_model=DirectionsTable,
    response_model_exclude_none=True,
)
def trip_directions_table(trip_id: str, debug: bool = False):
    pattern = trip_pattern(trip_id)
    try:
        shape = ShapeLine(pattern.shape)
        segments, warnings = matched_segments(shape, valhalla.trace_shape(pattern.shape))
        return build_shape_table(pattern, segments, warnings, debug=debug)
    except (RuntimeError, httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, f"Routing service failed: {e}")
