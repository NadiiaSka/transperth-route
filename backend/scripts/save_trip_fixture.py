"""Save a trip's pattern and Valhalla match as an offline regression fixture.

Usage (from backend/, with the database and Valhalla running):
    python -m scripts.save_trip_fixture TRIP_ID [TRIP_ID ...]
"""

import json
import sys
from pathlib import Path

from app import valhalla
from app.db import pool
from app.routes import trip_pattern

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
# Only what app.shape_directions reads, to keep fixtures small.
EDGE_KEYS = ("names", "use", "roundabout", "length", "begin_shape_index", "end_shape_index", "end_heading")
BRANCH_KEYS = (
    "driveability", "from_edge_name_consistency", "to_edge_name_consistency", "begin_heading", "use",
)


def trim(trace: dict) -> dict:
    edges = []
    for edge in trace["edges"]:
        kept = {key: edge[key] for key in EDGE_KEYS if key in edge}
        branches = edge.get("end_node", {}).get("intersecting_edges", [])
        kept["end_node"] = {"intersecting_edges": [
            {key: branch[key] for key in BRANCH_KEYS if key in branch} for branch in branches
        ]}
        edges.append(kept)
    unmatched = [p for p in trace.get("matched_points", []) if p.get("type") == "unmatched"]
    return {
        "shape": trace["shape"],
        "edges": edges,
        "matched_points": [{"type": "unmatched"}] if unmatched else [],
    }


def main(trip_ids: list[str]) -> None:
    FIXTURES.mkdir(exist_ok=True)
    pool.open()
    for trip_id in trip_ids:
        pattern = trip_pattern(trip_id)
        data = {"pattern": pattern.model_dump(), "trace": trim(valhalla.trace_shape(pattern.shape))}
        path = FIXTURES / f"trip_{trip_id}.json"
        path.write_text(json.dumps(data, separators=(",", ":"), default=str), encoding="utf-8")
        print("wrote", path)
    pool.close()


if __name__ == "__main__":
    main(sys.argv[1:])
