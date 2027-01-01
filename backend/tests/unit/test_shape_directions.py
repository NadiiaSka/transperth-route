import pytest

from app.schemas import PatternStop, RoutePattern, RouteVariant
from app.shape_directions import RoadSegment, ShapeLine, build_shape_table

pytestmark = pytest.mark.unit


def pattern(points, stop_name="Start", last_stop_name="Finish"):
    variant = RouteVariant(
        route_id="r", route_number="test", agency_id=None, direction_id=0,
        headsign=None, shape_id="s", trip_count=1, sample_trip_id="t",
        origin_stop=None, destination_stop=None,
    )
    stops = [
        PatternStop(sequence=1, stop_id="a", stop_code=None, stop_name=stop_name,
                    lat=points[0][0], lon=points[0][1], arrival_time=None),
        PatternStop(sequence=2, stop_id="b", stop_code=None, stop_name=last_stop_name,
                    lat=points[-1][0], lon=points[-1][1], arrival_time=None),
    ]
    return RoutePattern(variant=variant, stops=stops, shape=points)


def road(name, start, end, **kwargs):
    return RoadSegment(name, end - start, start, end, kwargs.pop("maneuver", "turn"), **kwargs)


def rows(table):
    return [(row.turn, row.street, row.details) for row in table.rows]


STRAIGHT = [(0, 0), (0, 0.001), (0, 0.002), (0, 0.003)]


def test_consecutive_road_c_and_road_a_are_replaced_with_warned_eqbs_row():
    line = ShapeLine(STRAIGHT)
    segments = [
        road(name, line.distances[i], line.distances[i + 1])
        for i, name in enumerate(["Previous", "Road C", "Road A"])
    ]
    table = build_shape_table(pattern(STRAIGHT), segments, ["Existing warning."], debug=True)
    assert rows(table) == [
        ("-", "Previous", "Start"),
        ("L", "EQBS", "to stand A3"),
    ]
    assert table.warnings == [
        "Existing warning.",
        "Road C and Road A were replaced with EQBS to stand A3; verify this instruction.",
    ]
    assert all(not candidate.kept for candidate in table.debug[-2:])
    assert all("Replaced" in candidate.reason for candidate in table.debug[-2:])


@pytest.mark.parametrize("names", [
    ["Previous", "Road C", "Other"],
    ["Previous", "Road A", "Road C"],
])
def test_eqbs_replacement_does_not_change_other_road_sequences(names):
    line = ShapeLine(STRAIGHT)
    segments = [
        road(name, line.distances[i], line.distances[i + 1])
        for i, name in enumerate(names)
    ]
    table = build_shape_table(pattern(STRAIGHT), segments, [])
    assert [row.street for row in table.rows] == names
    assert not table.warnings


def test_each_rename_going_straight_on_adds_a_row():
    line = ShapeLine(STRAIGHT)
    table = build_shape_table(pattern(STRAIGHT), [
        road("A", 0, line.distances[1]),
        road("B", line.distances[1], line.distances[2]),
        road("C", line.distances[2], line.length, maneuver="roundabout"),
    ], [])
    assert rows(table) == [
        ("-", "A", "Start"),
        ("-", "B", "100 m, Straight"),
        ("-", "C", "100 m, Straight"),
    ]


def test_stop_named_after_a_cross_street_does_not_add_a_row():
    table = build_shape_table(
        pattern(STRAIGHT, "A at Cross Road"), [road("A", 0, ShapeLine(STRAIGHT).length)], []
    )
    assert [row.street for row in table.rows] == ["A"]


def test_bend_on_same_road_adds_no_row():
    points = [(0, 0), (0, 0.001), (-0.001, 0.001)]
    line = ShapeLine(points)
    table = build_shape_table(pattern(points), [
        road("A", 0, line.distances[1]),
        road("A", line.distances[1], line.length),
    ], [], debug=True)
    assert [row.street for row in table.rows] == ["A"]
    assert table.debug[0].distance_m == pytest.approx(line.length, abs=0.1)


def test_piece_under_25_m_gets_no_row_and_the_road_is_joined():
    line = ShapeLine(STRAIGHT)
    cross = line.distances[1]
    table = build_shape_table(pattern(STRAIGHT), [
        road("A", 0, cross),
        road("Crossed", cross, cross + 20),
        road("A", cross + 20, line.length),
    ], [], debug=True)
    assert [row.street for row in table.rows] == ["A"]
    assert not table.debug[0].kept


def test_piece_of_25_m_or_more_gets_a_row():
    line = ShapeLine(STRAIGHT)
    start = line.distances[1]
    table = build_shape_table(pattern(STRAIGHT), [
        road("A", 0, start),
        road("Short", start, start + 26),
        road("A", start + 26, line.length),
    ], [])
    assert [(row.turn, row.street) for row in table.rows] == [("-", "A"), ("-", "Short"), ("-", "A")]
    assert table.rows[2].details == "30 m, Straight"


def test_short_link_inside_one_turn_is_not_a_row():
    points = [(0, 0), (0, 0.001), (-0.001, 0.001)]
    line = ShapeLine(points)
    corner = line.distances[1]
    table = build_shape_table(pattern(points), [
        road("A", 0, corner),
        road("Link", corner, corner + 10),
        road("B", corner + 10, line.length),
    ], [])
    assert [(row.turn, row.street) for row in table.rows] == [("-", "A"), ("R", "B")]


def test_gentle_turn_is_kept_when_previous_road_continues():
    points = [(0, 0), (0, 0.001), (-0.00035, 0.002)]
    line = ShapeLine(points)
    table = build_shape_table(pattern(points), [
        road("A", 0, line.distances[1]),
        road("B", line.distances[1], line.length, previous_road_continues=True),
    ], [])
    assert [(row.turn, row.street) for row in table.rows] == [("-", "A"), ("R", "B")]


def test_real_uturn_and_a_road_used_twice_are_kept():
    points = [(0, 0), (0, 0.001), (0, 0)]
    line = ShapeLine(points)
    table = build_shape_table(pattern(points), [
        road("A", 0, line.distances[1]),
        road("A", line.distances[1], line.length),
    ], [])
    assert [(row.turn, row.street) for row in table.rows] == [("-", "A"), ("U", "A")]

    points = [(0, 0), (0, 0.001), (-0.001, 0.001), (-0.001, 0.002), (-0.002, 0.002)]
    line = ShapeLine(points)
    table = build_shape_table(pattern(points), [
        road(name, line.distances[i], line.distances[i + 1])
        for i, name in enumerate(["A", "B", "C", "B"])
    ], [])
    assert [row.street for row in table.rows] == ["A", "B", "C", "B"]


def test_roundabout_direction_comes_from_shape():
    points = [(0, 0), (0, 0.001), (-0.001, 0.001)]
    line = ShapeLine(points)
    table = build_shape_table(pattern(points), [
        road("A", 0, line.distances[1]),
        road("B", line.distances[1], line.length, maneuver="roundabout", exit_number=3),
    ], [])
    assert rows(table)[1] == ("R", "B", "100 m, RB 3rd R")


def test_station_lanes_are_dropped_but_a_short_street_is_not():
    points = [(0, 0), (0, 0.0005), (0, 0.003), (-0.003, 0.003), (-0.003, 0.0035)]
    line = ShapeLine(points)
    segments = [
        road("Bay Lane", 0, line.distances[1], service=True),
        road("A", line.distances[1], line.distances[2]),
        road("B", line.distances[2], line.distances[3]),
        road("C", line.distances[3], line.length),
    ]
    stations = pattern(points, "Start Stn Stand 1", "End Stn Stand 2")
    table = build_shape_table(stations, segments, [])
    assert [(row.turn, row.street) for row in table.rows] == [("", "A"), ("R", "B"), ("L", "C")]
    assert table.rows[0].details == "from Bus Stn"
    assert any("first row" in warning for warning in table.warnings)

    segments[-1].service = True
    table = build_shape_table(stations, segments, [])
    assert [row.street for row in table.rows] == ["A", "B"]
    assert table.rows[-1].details.endswith("R, then L to Stn")


def test_table_endpoint_debug_and_routing_error(monkeypatch):
    from fastapi.testclient import TestClient

    from app import routes
    from app.main import app

    points = [(0, 0), (0, 0.001), (-0.001, 0.001)]
    monkeypatch.setattr(routes, "trip_pattern", lambda trip_id: pattern(points))
    monkeypatch.setattr(routes.valhalla, "trace_shape", lambda shape: {})
    line = ShapeLine(points)
    monkeypatch.setattr(routes, "matched_segments", lambda shape, trace: ([
        road("A", 0, line.distances[1]), road("B", line.distances[1], line.length),
    ], []))
    client = TestClient(app)
    response = client.get("/api/trips/t/directions-table?debug=true")
    assert response.status_code == 200
    assert response.json()["rows"][1]["turn"] == "R"
    assert response.json()["debug"][1]["kept"] is True
    assert "debug" not in client.get("/api/trips/t/directions-table").json()

    def fail(shape):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(routes.valhalla, "trace_shape", fail)
    response = client.get("/api/trips/t/directions-table")
    assert response.status_code == 502
    assert "Routing service failed" in response.json()["detail"]
