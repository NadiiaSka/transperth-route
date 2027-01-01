"""Road segments built from Valhalla edges, and the spec's Appendix A tables."""

import json
import re
from pathlib import Path

import httpx
import pytest

from app import valhalla
from app.schemas import RoutePattern
from app.shape_directions import ShapeLine, build_shape_table, matched_segments
from app.steps import _short_road_name

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@pytest.mark.parametrize("secret", ["", "test-bypass-secret"])
def test_trace_shape_sends_optional_vercel_bypass_header(monkeypatch, secret):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"edges": []})

    monkeypatch.setattr(valhalla.settings, "valhalla_bypass_secret", secret)
    monkeypatch.setattr(valhalla.settings, "valhalla_url", "https://valhalla.test")
    valhalla._trace_cached.cache_clear()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        monkeypatch.setattr(valhalla, "_client", client)
        assert valhalla.trace_shape([(0, 0), (0, 0.001)]) == {"edges": []}
    valhalla._trace_cached.cache_clear()

    assert len(requests) == 1
    assert requests[0].headers.get("x-vercel-protection-bypass") == (secret or None)

# route-table-spec.md, Appendix A: turn and street must match exactly. The first
# turn of 7315571 is blank because its shape starts on Bank St.
EXPECTED = {
    "7315571": [
        ("", "Bank St"), ("L", "Welshpool Rd"), ("L", "McDowell St"), ("R", "Orrong Rd"),
        ("-", "Welshpool Rd E"), ("R", "Crystal Brook Rd"), ("R", "Welshpool Rd E"),
        ("L", "Lesmurdie Rd"), ("L", "Canning Rd"), ("R", "Mead St"),
    ],
    "7315614": [
        ("L", "Mead St"), ("L", "Canning Rd"), ("R", "Lesmurdie Rd"), ("R", "Welshpool Rd E"),
        ("L", "Crystal Brook Rd"), ("L", "Welshpool Rd E"), ("-", "Orrong Rd"),
        ("L", "McDowell St"), ("R", "Welshpool Rd"), ("R", "Swansea St E"),
        ("R", "Forward St"), ("L", "Bank St"),
    ],
}


def matched_roads(pattern, trace):
    """Named roads of 25 m or more, read from the raw edges independently of the app."""

    def join(runs):
        joined = []
        for name, length, service in runs:
            if joined and joined[-1][0] == name:
                joined[-1] = (name, joined[-1][1] + length, joined[-1][2] and service)
            else:
                joined.append((name, length, service))
        return joined

    runs = []
    for edge in trace["edges"]:
        if edge.get("roundabout") or edge.get("use") == "turn_channel" or not edge.get("names"):
            continue
        names = [n for n in edge["names"] if not re.fullmatch(r"[A-Z]{0,2}\d+", n)] or edge["names"]
        name = runs[-1][0] if runs and runs[-1][0] in names else names[0]
        if edge.get("use") == "ramp" and re.fullmatch(r"[A-Z]{0,2}\d+", name):
            continue
        runs.append((name, edge["length"] * 1000, edge.get("use") != "road" and edge.get("use") != "ramp"))
    runs = join(runs)
    # Only service roads under 100 m beside a station stand may be left out.
    for stop, end in ((pattern.stops[0], 0), (pattern.stops[-1], -1)):
        if re.search(r"\b(Stn|Station)\b", stop.stop_name) and re.search(r"\b(Stand|Bay)\b", stop.stop_name):
            while runs and runs[end][2] and runs[end][1] < 100:
                runs.pop(end)
    return join([run for run in runs if run[1] >= 25])


def assert_rows_cover_matched_roads(pattern, trace, table):
    expected = [_short_road_name(name) for name, _, _ in matched_roads(pattern, trace)]
    # A U-turn is the one case where neighbouring rows share a street.
    streets = [
        row.street for i, row in enumerate(table.rows)
        if not (row.turn == "U" and i and table.rows[i - 1].street == row.street)
    ]
    assert streets == expected


@pytest.mark.parametrize("trip_id", EXPECTED)
def test_appendix_a_table(trip_id):
    data = json.loads((FIXTURES / f"trip_{trip_id}.json").read_text(encoding="utf-8"))
    pattern = RoutePattern(**data["pattern"])
    segments, warnings = matched_segments(ShapeLine(pattern.shape), data["trace"])
    table = build_shape_table(pattern, segments, warnings)
    assert_rows_cover_matched_roads(pattern, data["trace"], table)
    assert [(row.turn, row.street) for row in table.rows] == EXPECTED[trip_id]


def encode(points):
    encoded, previous = "", (0, 0)
    for lat, lon in points:
        current = (round(lat * 1e6), round(lon * 1e6))
        for value, last in zip(current, previous):
            delta = (value - last) << 1
            if delta < 0:
                delta = ~delta
            while delta >= 0x20:
                encoded += chr((0x20 | (delta & 0x1F)) + 63)
                delta >>= 5
            encoded += chr(delta + 63)
        previous = current
    return encoded


def trace(points, *names, **extra):
    """One edge per pair of shape points."""
    line = ShapeLine(points)
    edges = [
        {"names": [name] if name else [], "length": (line.distances[i + 1] - line.distances[i]) / 1000,
         "begin_shape_index": i, "end_shape_index": i + 1, "end_heading": 90,
         **extra.get(f"edge{i}", {})}
        for i, name in enumerate(names)
    ]
    return {"shape": encode(points), "edges": edges}


def test_roundabout_edges_are_not_a_road_and_count_exits():
    points = [(0, 0), (0, 0.001), (-0.0001, 0.0011), (-0.0002, 0.001), (-0.001, 0.001)]
    side_road = {"intersecting_edges": [{"driveability": "forward"}]}
    segments, warnings = matched_segments(ShapeLine(points), trace(
        points, "A", "Circle", "Circle", "B",
        edge1={"roundabout": True, "end_node": side_road},
        edge2={"roundabout": True},
    ))
    assert warnings == []
    assert [segment.road for segment in segments] == ["A", "B"]
    assert (segments[1].maneuver, segments[1].exit_number) == ("roundabout", 2)


def test_route_number_is_not_preferred_over_street_name():
    points = [(0, 0), (0, 0.001), (0, 0.002)]
    data = trace(points, "A", "B")
    data["edges"][0]["names"] = ["8", "A"]
    data["edges"][1]["names"] = ["B", "A"]
    segments, _ = matched_segments(ShapeLine(points), data)
    assert [segment.road for segment in segments] == ["A", "A"]


def test_route_number_is_used_only_when_a_road_has_no_name():
    points = [(0, 0), (0, 0.001), (0, 0.002), (0, 0.003)]
    data = trace(points, "A", "B", "C")
    data["edges"][0]["names"] = ["5"]
    data["edges"][1]["names"] = ["5", "B"]
    data["edges"][2]["names"] = ["5"]
    segments, _ = matched_segments(ShapeLine(points), data)
    assert [segment.road for segment in segments] == ["5", "B", "5"]


def test_slip_road_with_only_a_route_number_is_not_a_road():
    points = [(0, 0), (0, 0.001), (0, 0.003), (0, 0.004)]
    data = trace(points, "A", "5", "B", edge1={"use": "ramp"})
    segments, warnings = matched_segments(ShapeLine(points), data)
    assert [segment.road for segment in segments] == ["A", "B"]
    assert warnings == []


def test_loop_route_does_not_jump_to_its_return_leg():
    points = [(0, 0), (0, 0.003), (-0.001, 0.003), (-0.001, 0), (0, 0), (0, -0.001)]
    line = ShapeLine(points)
    segments, warnings = matched_segments(line, trace(points, "A", "B", "C", "D", "E"))
    assert warnings == []
    assert [segment.start_m for segment in segments] == pytest.approx(line.distances[:-1], abs=1)


def test_edge_away_from_the_shape_is_not_a_direction():
    points = [(0, 0), (0, 0.002)]
    data = trace(points, "Detour")
    data["shape"] = encode([(0.001, 0), (0.001, 0.002)])
    segments, warnings = matched_segments(ShapeLine(points), data)
    assert not segments[0].valid
    assert "Some matched roads do not follow the shape and were omitted: Detour." in warnings


def test_omitted_road_warning_lists_names_once_and_marks_unnamed_sections():
    points = [(0, 0), (0, 0.001), (0, 0.002), (0, 0.003), (0, 0.004)]
    data = trace(points, "Detour", "detour", "", "Other Road")
    data["edges"][0]["names"] = ["5", "Detour"]
    data["shape"] = encode([(0.001, lon) for _, lon in points])
    _, warnings = matched_segments(ShapeLine(points), data)
    assert (
        "Some matched roads do not follow the shape and were omitted: "
        "Detour, unnamed road section, Other Road."
    ) in warnings


def test_disconnected_warning_lists_each_road_after_a_gap():
    points = [(0, i * 0.001) for i in range(10)]
    data = trace(points, "Start", "", "Second Road", "", "second road", "", "", "", "Last Road")
    data["edges"][2]["names"] = ["5", "Second Road"]
    data["edges"] = [data["edges"][i] for i in (0, 2, 4, 6, 8)]
    segments, warnings = matched_segments(ShapeLine(points), data)
    assert [segment.connected for segment in segments] == [True, False, False, False]
    assert (
        "Some matched road sections are disconnected along the shape: "
        "Second Road, unnamed road section, Last Road."
    ) in warnings
