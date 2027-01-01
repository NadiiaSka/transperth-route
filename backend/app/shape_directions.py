"""Build directions from the road edges a bus drives along its GTFS shape."""

import math
import re
from dataclasses import dataclass, replace

from . import osrm
from .config import settings
from .schemas import DirectionCandidate, DirectionRow, DirectionsTable, RoutePattern
from .steps import _format_table_distance, _is_station, _short_road_name
from .valhalla import decode_polyline

# "8", "41" or "H12": a route number rather than a street name.
_ROUTE_NUMBER = re.compile(r"[A-Z]{0,2}\d+")
# Valhalla edge uses that may be bus station access lanes; "road" never is.
_SERVICE_USES = {"service_road", "driveway", "parking_aisle", "busway", "bus_only"}


@dataclass
class RoadSegment:
    road: str | None
    distance_m: float
    start_m: float
    end_m: float
    maneuver: str = "turn"
    exit_number: int | None = None
    previous_road_continues: bool = False
    valid: bool = True
    reason: str = ""
    connected: bool = True
    service: bool = False


class ShapeLine:
    def __init__(self, points: list[tuple[float, float]]):
        if len(points) < 2:
            raise ValueError("A route shape needs at least two points")
        self.points = points
        self.distances = [0.0]
        for a, b in zip(points, points[1:]):
            self.distances.append(self.distances[-1] + osrm._distance_m(a, b))
        if not self.distances[-1]:
            raise ValueError("A route shape must have a nonzero length")

    @property
    def length(self) -> float:
        return self.distances[-1]

    def point_at(self, distance: float) -> tuple[float, float]:
        distance = min(max(distance, 0), self.length)
        for i, end in enumerate(self.distances[1:]):
            start = self.distances[i]
            if end >= distance and end > start:
                fraction = (distance - start) / (end - start)
                a, b = self.points[i], self.points[i + 1]
                return (a[0] + fraction * (b[0] - a[0]), a[1] + fraction * (b[1] - a[1]))
        return self.points[-1]

    def project(self, point: tuple[float, float], minimum: float, maximum: float) -> tuple[float, float]:
        lat, lon = point
        lon_scale = 111_320 * math.cos(math.radians(lat))
        best_distance = math.inf
        best_position = minimum
        for i, (start, end) in enumerate(zip(self.points, self.points[1:])):
            before, after = self.distances[i], self.distances[i + 1]
            if after < minimum or before > maximum or after == before:
                continue
            ax, ay = (start[1] - lon) * lon_scale, (start[0] - lat) * 111_320
            bx, by = (end[1] - lon) * lon_scale, (end[0] - lat) * 111_320
            dx, dy = bx - ax, by - ay
            length_squared = dx * dx + dy * dy
            if not length_squared:
                continue
            low = max(0.0, (minimum - before) / (after - before))
            high = min(1.0, (maximum - before) / (after - before))
            if low > high:
                continue
            fraction = max(low, min(high, -(ax * dx + ay * dy) / length_squared))
            distance = math.hypot(ax + fraction * dx, ay + fraction * dy)
            if distance < best_distance:
                best_distance = distance
                best_position = before + fraction * (after - before)
        return best_position, best_distance

    def locate(self, point: tuple[float, float], start: float) -> tuple[float, float]:
        """Project onto the first stretch at or after start that passes near the point.

        Searching outwards stops loops and out-and-back routes from jumping ahead
        to a later visit of the same place.
        """
        window = settings.shape_search_window_m
        while True:
            position, error = self.project(point, start, start + window)
            if error <= settings.max_matched_geometry_deviation_m or start + window >= self.length:
                return position, error
            window *= 2

    def follow(self, line: list[tuple[float, float]], start: float) -> tuple[float, float, float]:
        """Walk a road line along the shape: (start, end, largest distance from the shape)."""
        spacing = settings.max_matched_geometry_deviation_m / 2
        first, max_error = self.locate(line[0], start)
        position = first
        for a, b in zip(line, line[1:]):
            parts = max(1, math.ceil(osrm._distance_m(a, b) / spacing))
            for i in range(1, parts + 1):
                sample = (a[0] + (b[0] - a[0]) * i / parts, a[1] + (b[1] - a[1]) * i / parts)
                position, error = self.project(
                    sample, position, position + settings.shape_search_window_m
                )
                max_error = max(max_error, error)
        return first, position, max_error

    def turn_angle(self, start: float, end: float | None = None) -> float | None:
        """Heading change from just before start to just after end; positive is right."""
        end = start if end is None else end
        window = settings.turn_lookaround_m
        if start < window or self.length - end < window:
            return None
        before, entry = self.point_at(start - window), self.point_at(start)
        exit_point, after = self.point_at(end), self.point_at(end + window)
        incoming = osrm._bearing([before[1], before[0]], [entry[1], entry[0]])
        outgoing = osrm._bearing([exit_point[1], exit_point[0]], [after[1], after[0]])
        return (outgoing - incoming + 540) % 360 - 180


def _road_name(names: list[str], previous: str | None) -> str | None:
    """Pick one stable street name; a route number is used only if there is no name."""
    streets = [name for name in names if not _ROUTE_NUMBER.fullmatch(name)]
    candidates = streets or names
    if previous in candidates:
        return previous
    return (candidates or [None])[0]


def _exits(edge: dict) -> list[dict]:
    """Other branches at the edge's end that a vehicle can drive into."""
    return [
        branch for branch in edge.get("end_node", {}).get("intersecting_edges", [])
        if branch.get("driveability") in ("forward", "both")
    ]


def _ends_road(edge: dict) -> bool:
    """True at a T junction: side roads exist but nothing carries straight ahead."""
    branches = [
        branch for branch in edge.get("end_node", {}).get("intersecting_edges", [])
        if branch.get("use") == "road"
    ]
    return bool(branches) and all(
        abs((branch["begin_heading"] - edge["end_heading"] + 540) % 360 - 180)
        > settings.turn_angle_degrees
        for branch in branches
    )


def matched_segments(shape: ShapeLine, trace: dict) -> tuple[list[RoadSegment], list[str]]:
    """Turn matched edges into named road segments positioned along the shape.

    Roundabouts, turn channels and unnamed edges are not roads of their own: the
    turn is measured from the end of the road in to the start of the road out.
    """
    line = decode_polyline(trace["shape"])
    segments: list[RoadSegment] = []
    warnings: list[str] = []
    omitted_roads: dict[str, str] = {}
    disconnected_roads: dict[str, str] = {}
    if any(point.get("type") == "unmatched" for point in trace.get("matched_points", [])):
        warnings.append("Some shape points could not be matched to the road network.")

    progress = 0.0
    connected = True
    total = 0.0
    previous_edge: dict | None = None
    named_edge: dict | None = None
    previous_name: str | None = None
    continues = ends_road = False
    roundabout_exits: int | None = None
    unnamed_m = 0.0
    for edge in trace["edges"]:
        length = edge.get("length", 0) * 1000
        total += length
        points = line[edge["begin_shape_index"]:edge["end_shape_index"] + 1]
        if not points:
            continue
        start, end, error = shape.follow(points, progress)
        valid = error <= settings.max_matched_geometry_deviation_m
        edge_name = _road_name(edge.get("names") or [], previous_name) or "unnamed road section"
        if not valid:
            omitted_roads.setdefault(edge_name.casefold(), edge_name)
        if start - progress > settings.max_matched_geometry_deviation_m:
            connected = False
            disconnected_roads.setdefault(edge_name.casefold(), edge_name)
        if valid:
            progress = end

        roundabout = edge.get("roundabout", False)
        name = None
        if not roundabout and edge.get("use") != "turn_channel":
            name = _road_name(edge.get("names") or [], previous_name)
        # A slip road with only a route number is an unnamed ramp.
        if edge.get("use") == "ramp" and name and _ROUTE_NUMBER.fullmatch(name):
            name = None

        if roundabout:
            if roundabout_exits is None:
                roundabout_exits = 0
            elif previous_edge and previous_edge.get("roundabout"):
                roundabout_exits += len(_exits(previous_edge))
        elif name is None and edge.get("use") != "ramp":
            unnamed_m += length

        previous_edge = edge
        if name is None:
            connected = connected and valid
            continue

        # Junction facts are judged where the previous road was left, and
        # kept while the bus stays on the same road.
        if named_edge and name != previous_name:
            # A real junction: the old road carries on without the bus, or the
            # new road also goes another way, so this is not just a rename.
            continues = any(
                branch.get("from_edge_name_consistency") for branch in _exits(named_edge)
            ) or any(
                branch.get("to_edge_name_consistency")
                for branch in named_edge.get("end_node", {}).get("intersecting_edges", [])
            )
            ends_road = _ends_road(named_edge)
        if unnamed_m > settings.station_access_lane_max_m and segments:
            warnings.append("Some matched roads have no name or road number.")
        if roundabout_exits is not None:
            maneuver = "roundabout"
        else:
            maneuver = "end of road" if ends_road else "turn"
        segments.append(RoadSegment(
            road=name,
            distance_m=length,
            start_m=start,
            end_m=end,
            maneuver=maneuver,
            exit_number=None if roundabout_exits is None else roundabout_exits + 1,
            previous_road_continues=continues,
            valid=valid,
            reason="" if valid else f"Matched road is {error:.0f} m from the shape.",
            connected=connected,
            service=edge.get("use") in _SERVICE_USES,
        ))
        named_edge, previous_name = edge, name
        connected = valid
        roundabout_exits = None
        unnamed_m = 0.0

    if disconnected_roads:
        warnings.append(
            "Some matched road sections are disconnected along the shape: "
            + ", ".join(disconnected_roads.values())
            + "."
        )
    if omitted_roads:
        warnings.append(
            "Some matched roads do not follow the shape and were omitted: "
            + ", ".join(omitted_roads.values())
            + "."
        )
    if abs(total - shape.length) > shape.length * settings.matched_length_tolerance_ratio:
        warnings.append("Matched length differs from the shape length by more than the allowed tolerance.")
    return segments, list(dict.fromkeys(warnings))


def _ordinal(number: int) -> str:
    suffix = "th" if 10 <= number % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _join_same_roads(shape: ShapeLine, segments: list[RoadSegment]) -> list[RoadSegment]:
    joined: list[RoadSegment] = []
    for segment in segments:
        if joined and segment.valid and segment.connected and segment.road and joined[-1].valid:
            previous = joined[-1]
            angle = shape.turn_angle(min(previous.end_m, segment.start_m), segment.start_m)
            if (
                previous.road
                and previous.road.casefold() == segment.road.casefold()
                and (angle is None or abs(angle) < 150)
            ):
                joined[-1] = replace(
                    previous,
                    distance_m=previous.distance_m + segment.distance_m,
                    end_m=segment.end_m,
                    service=previous.service and segment.service,
                )
                continue
        joined.append(segment)
    return joined


def _drop_short_pieces(segments: list[RoadSegment]) -> tuple[list[RoadSegment], list[RoadSegment]]:
    """Split off pieces too short for a row, keeping their junction facts on the next road."""
    kept: list[RoadSegment] = []
    dropped: list[RoadSegment] = []
    pending: list[RoadSegment] = []
    for segment in segments:
        if segment.valid and segment.distance_m < settings.min_road_segment_m:
            pending.append(segment)
            dropped.append(segment)
            continue
        roundabout = next((p for p in pending if p.maneuver == "roundabout"), None)
        if roundabout and segment.maneuver != "roundabout":
            segment = replace(segment, maneuver="roundabout", exit_number=roundabout.exit_number)
        kept.append(replace(
            segment,
            connected=segment.connected and all(p.connected for p in pending),
            previous_road_continues=segment.previous_road_continues
            or any(p.previous_road_continues for p in pending),
        ))
        pending = []
    return kept, dropped


def build_shape_table(
    pattern: RoutePattern,
    segments: list[RoadSegment],
    warnings: list[str],
    *,
    debug: bool = False,
) -> DirectionsTable:
    shape = ShapeLine(pattern.shape)
    rows: list[DirectionRow] = []
    candidates: list[DirectionCandidate] = []
    row_candidates: list[DirectionCandidate] = []
    previous: RoadSegment | None = None
    last_row_m = 0.0
    table_warnings = list(warnings)
    starts_at_station = bool(pattern.stops) and _is_station(pattern.stops[0].stop_name)
    ends_at_station = bool(pattern.stops) and _is_station(pattern.stops[-1].stop_name)
    lane_m = settings.station_access_lane_max_m
    station_turn: str | None = None
    # Distance of the newest row, reused if it leads into a station.
    last_distance: str | None = None

    def side(angle: float | None) -> str:
        if angle is None or abs(angle) <= settings.turn_angle_degrees:
            return ""
        return "R" if angle > 0 else "L"

    def record(segment: RoadSegment, angle: float | None, kept: bool, reason: str) -> None:
        candidates.append(DirectionCandidate(
            road=segment.road,
            distance_m=round(segment.distance_m, 1),
            angle_degrees=round(angle, 1) if angle is not None else None,
            kept=kept,
            reason=reason,
        ))

    def is_access_lane(segment: RoadSegment) -> bool:
        return segment.service and segment.distance_m < lane_m

    roads = _join_same_roads(shape, segments)
    if starts_at_station:
        while roads and is_access_lane(roads[0]) and roads[0].start_m < lane_m:
            record(roads.pop(0), None, False, "Station access lane.")
    if ends_at_station:
        while len(roads) > 1 and is_access_lane(roads[-1]) and roads[-1].end_m > shape.length - lane_m:
            lane = roads.pop()
            angle = shape.turn_angle(min(roads[-1].end_m, lane.start_m), lane.start_m)
            station_turn = side(angle) or station_turn
            record(lane, angle, False, "Station access lane.")
    roads, short = _drop_short_pieces(roads)
    for segment in short:
        record(segment, None, False, "Too short for its own row.")

    for segment in _join_same_roads(shape, roads):
        if not segment.road or not segment.valid:
            record(segment, None, False, segment.reason or "Road name is unavailable.")
            continue
        turn_from = previous.end_m if previous and segment.connected else segment.start_m
        angle = shape.turn_angle(min(turn_from, segment.start_m), segment.start_m)
        is_uturn = angle is not None and abs(angle) >= 150
        if previous is None:
            turn = side(angle) if starts_at_station else "-"
            details = f"{turn} from Bus Stn".strip() if starts_at_station else "Start"
            if not turn:
                table_warnings.append(
                    "The shape does not show which way the bus turns out of the station; check the first row."
                )
            reason = "First road."
        elif segment.road.casefold() == previous.road.casefold() and not is_uturn:
            record(segment, angle, False, "Same road.")
            previous = segment
            continue
        else:
            distance = _format_table_distance(round(max(0, segment.start_m - last_row_m)))
            turned = angle is not None and (
                is_uturn
                or abs(angle) > settings.turn_angle_degrees
                or (segment.previous_road_continues and abs(angle) > settings.min_gentle_turn_degrees)
            )
            if not segment.connected or angle is None:
                turn, details = "", distance
                table_warnings.append("Some turns could not be determined from the shape.")
                reason = "The turn onto this road is unknown."
            elif not turned:
                turn, details = "-", f"{distance}, Straight"
                reason = "Road name changes; the bus goes straight on."
            else:
                turn = "U" if is_uturn else ("R" if angle > 0 else "L")
                if turn == "U":
                    details = f"{distance}, U-turn"
                elif segment.maneuver == "roundabout":
                    details = f"{distance}, RB {turn}"
                    if segment.exit_number:
                        details = f"{distance}, RB {_ordinal(segment.exit_number)} {turn}"
                elif segment.maneuver == "end of road":
                    details = f"{distance}, to End {turn}"
                else:
                    details = f"{distance}, {turn}"
                reason = "Shape shows a turn onto this road."
            last_distance = None if turn == "U" else distance
        rows.append(DirectionRow(turn=turn, street=_short_road_name(segment.road), details=details))
        last_row_m = segment.start_m
        previous = segment
        record(segment, angle, True, reason)
        row_candidates.append(candidates[-1])

    if ends_at_station and last_distance and previous:
        into = station_turn or side(shape.turn_angle(previous.end_m))
        if into:
            turn = rows[-1].turn
            if turn in ("L", "R"):
                rows[-1].details = f"{last_distance} {turn}, then {into} to Stn"
            else:
                rows[-1].details = f"{rows[-1].details}, then {into} to Stn"
    index = 0
    while index + 1 < len(rows):
        if (rows[index].street.casefold(), rows[index + 1].street.casefold()) == ("road c", "road a"):
            rows[index:index + 2] = [DirectionRow(turn="L", street="EQBS", details="to stand A3")]
            for candidate in row_candidates[index:index + 2]:
                candidate.kept = False
                candidate.reason = "Replaced with the EQBS to stand A3 row."
            row_candidates[index:index + 2] = [row_candidates[index]]
            table_warnings.append(
                "Road C and Road A were replaced with EQBS to stand A3; verify this instruction."
            )
        index += 1
    if not pattern.stops:
        table_warnings.append("Start and end stops are unavailable.")
    return DirectionsTable(
        title=pattern.variant.route_number,
        **{"from": f"from {pattern.stops[0].stop_name}" if pattern.stops else "from"},
        rows=rows,
        to=pattern.stops[-1].stop_name if pattern.stops else "",
        warnings=list(dict.fromkeys(table_warnings)),
        debug=candidates if debug else None,
    )
