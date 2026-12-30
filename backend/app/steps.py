"""Build driver table rows from OSRM legs; the server owns structure, the AI only rewords."""
import re

from .schemas import (
    DirectionRow,
    DirectionsTable,
    DriverStep,
    Maneuver,
    RoutePattern,
)

_ROUNDABOUT = {"roundabout", "rotary", "roundabout turn"}
_EXIT = {"exit roundabout", "exit rotary"}


def _turn_code(modifier: str | None) -> str | None:
    if modifier == "uturn":
        return "U"
    if modifier and modifier.endswith("left"):
        return "L"
    if modifier and modifier.endswith("right"):
        return "R"
    return None


def _roundabout_turn_code(
    geometry_turn: str | None, exit_no: int | None
) -> str | None:
    """L/R for a roundabout exit, from the driver's seat.

    Prefers the geometry-based turn computed in osrm.get_legs (approach vs
    departure heading). When geometry is unavailable or near-straight, fall
    back to the exit number: in left-hand-traffic Australia drivers circulate
    clockwise, so exit 1 always leaves to the left and exit 3+ wraps right.
    """
    if geometry_turn:
        return geometry_turn
    if exit_no == 1:
        return "L"
    if exit_no and exit_no >= 3:
        return "R"
    return None


def _maneuver_detail(
    m_type: str, modifier: str | None, exit_no: int | None, road: str
) -> str:
    side = modifier.rsplit(" ", 1)[-1] if modifier and modifier.endswith(("left", "right")) else None
    side_code = {"left": "L", "right": "R"}.get(side)
    if m_type in _ROUNDABOUT:
        return f"Take exit {exit_no} onto {road}" if exit_no else f"Continue onto {road}"
    if m_type == "end of road":
        return f"At the end of the road, turn {side_code} onto {road}" if side_code else f"At the end of the road, continue onto {road}"
    if m_type == "fork":
        return f"At the fork, keep {side_code} onto {road}" if side_code else f"At the fork, continue onto {road}"
    if m_type in ("on ramp", "off ramp"):
        return f"Take the {side_code} {m_type} onto {road}" if side_code else f"Take the {m_type} onto {road}"
    if m_type == "merge":
        return f"Merge {side_code} onto {road}" if side_code else f"Merge onto {road}"
    if modifier == "uturn":
        return f"Make a U-turn onto {road}"
    if side_code:
        return f"Turn {side_code} onto {road}"
    return f"Continue onto {road}"


def build_steps(maneuvers: list[Maneuver]) -> list[DriverStep]:
    streets: list[dict] = []
    pending_turn: Maneuver | None = None
    i = 0
    while i < len(maneuvers):
        maneuver = maneuvers[i]
        road, distance, exit_no = maneuver.road, maneuver.distance_m, maneuver.roundabout_exit
        is_roundabout = maneuver.type in _ROUNDABOUT
        if is_roundabout and i + 1 < len(maneuvers) and maneuvers[i + 1].type in _EXIT:
            following = maneuvers[i + 1]
            road = following.road or road
            distance += following.distance_m
            exit_no = following.roundabout_exit or exit_no
            i += 1
        i += 1

        if road is None:
            if _turn_code(maneuver.modifier):
                pending_turn = maneuver
            continue

        if not streets or streets[-1]["road"] != road:
            # Roundabout pairs always describe the entry onto their exit road;
            # plain maneuvers only qualify via a L/R modifier, else fall back
            # to a turn carried over an unnamed segment.
            if is_roundabout:
                turn = maneuver
            else:
                turn = maneuver if _turn_code(maneuver.modifier) else pending_turn or maneuver
            streets.append(
                {
                    "road": road,
                    "distance": 0,
                    "turn": turn,
                    "exit": exit_no or turn.roundabout_exit,
                    "passed_roundabouts": 0,
                }
            )
            pending_turn = None
        else:
            current = streets[-1]["turn"]
            if is_roundabout:
                # Same road in and out: the bus passes straight through this
                # roundabout, so it must not reclassify the street's turn.
                streets[-1]["passed_roundabouts"] += 1
            elif (
                _turn_code(maneuver.modifier)
                and not _turn_code(current.modifier)
                and current.type not in _ROUNDABOUT
            ):
                # Match API fragments a turn into several steps on the same
                # street; the fragment carrying the L/R modifier is the turn.
                streets[-1]["turn"] = maneuver

        streets[-1]["distance"] += distance
        if _turn_code(maneuver.modifier):
            pending_turn = maneuver

    rows = []
    cumulative = 0
    for street in streets:
        turn = street["turn"]
        if turn.type in _ROUNDABOUT:
            turn_code = _roundabout_turn_code(turn.roundabout_turn, street["exit"])
        else:
            turn_code = _turn_code(turn.modifier)
        instruction = _maneuver_detail(
            turn.type, turn.modifier, street["exit"], street["road"]
        )
        rows.append(
            DriverStep(
                step=len(rows) + 1,
                type="maneuver",
                turn=turn_code,
                instruction=instruction,
                maneuver=turn.type,
                modifier=turn.modifier,
                road=street["road"],
                roundabout_exit=street["exit"],
                distance_m=street["distance"],
                cumulative_m=cumulative,
            )
        )
        cumulative += street["distance"]
    return rows


def _is_station(stop_name: str) -> bool:
    return bool(
        re.search(r"\b(?:Stn|Station)\b", stop_name, flags=re.IGNORECASE)
        and re.search(r"\b(?:Stand|Bay)\b", stop_name, flags=re.IGNORECASE)
    )


def _format_table_distance(meters: int) -> str:
    if meters < 100:
        rounded = max(0, round(meters / 10) * 10)
        return f"{rounded} m"
    if meters < 1000:
        rounded = round(meters / 100) * 100
        if rounded == 1000:
            return "1 km"
        return f"{rounded} m"
    km = meters / 1000
    rounded = round(km, 1)
    if rounded.is_integer():
        return f"{int(rounded)} km"
    return f"{rounded:.1f} km"


def _short_road_name(name: str) -> str:
    # A road type may be followed by a direction, as in "Smith Road East".
    end = r"(?=(?: (?:East|West|North|South))?$)"
    replacements = (
        (rf"\bRoad{end}", "Rd"),
        (rf"\bStreet{end}", "St"),
        (rf"\bAvenue{end}", "Av"),
        (rf"\bLane{end}", "Ln"),
        (rf"\bBoulevard{end}", "Bvd"),
        (rf"\bHighway{end}", "Hwy"),
        (r"\bEast$", "E"),
        (r"\bWest$", "W"),
        (r"\bNorth$", "N"),
        (r"\bSouth$", "S"),
        (r"\bStation$", "Stn"),
    )
    result = name
    for pattern, replacement in replacements:
        result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)
    if re.search(r"\bStand\b", result, flags=re.IGNORECASE):
        result = re.sub(r"\s+", " ", result).strip()
    return result


def build_directions_table(
    pattern: RoutePattern,
    steps: list[DriverStep],
    warnings: list[str] | None = None,
) -> DirectionsTable:
    first_stop = pattern.stops[0].stop_name if pattern.stops else ""
    last_stop = pattern.stops[-1].stop_name if pattern.stops else ""
    first_is_station = _is_station(first_stop)
    last_is_station = _is_station(last_stop)

    rows: list[DirectionRow] = []
    previous_distance = 0
    for index, step in enumerate(steps):
        turn = "U" if step.maneuver == "uturn" or step.modifier == "uturn" else step.turn
        if turn not in ("L", "R", "U"):
            continue

        street = _short_road_name(step.road) if step.road else "Unnamed road"
        distance = _format_table_distance(step.distance_m)
        maneuver = (step.maneuver or "").lower()

        if not rows and first_is_station:
            details = f"{turn} from Bus Stn"
        elif turn == "U":
            details = f"{distance}, U-turn"
        elif maneuver in {"roundabout", "rotary", "roundabout turn"}:
            if step.roundabout_exit:
                exit_text = "1st" if step.roundabout_exit == 1 else (
                    "2nd" if step.roundabout_exit == 2 else (
                        "3rd" if step.roundabout_exit == 3 else f"{step.roundabout_exit}th"
                    )
                )
                details = f"{distance}, RB {turn} ({exit_text} exit)"
            else:
                details = f"{distance}, RB {turn}"
        elif maneuver == "end of road":
            details = f"{distance}, {turn} at end of road"
        else:
            details = f"{distance}, {turn}"

        if index == len(steps) - 1 and last_is_station:
            details = f"{distance} {turn}, then {turn} to Stn"

        rows.append(DirectionRow(turn=turn, street=street, details=details))

    table_warnings = list(warnings or [])
    if any(step.road is None for step in steps):
        table_warnings.append("A road name was unavailable; an unnamed road is shown.")

    return DirectionsTable(
        title=pattern.variant.route_number,
        **{"from": f"from {first_stop}"},
        rows=rows,
        to=last_stop,
        warnings=table_warnings,
    )


