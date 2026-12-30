# Transperth Route Desk

Transperth Route Desk is a route-planning aid for bus drivers in Perth, Western Australia. It turns Transperth route data into a map and a road-level run sheet, making it easier to prepare for a route and review its turns before a journey.

**[Open the live app](https://transperth-route.vercel.app/)**

![Transperth Route Desk showing route 950 on a map of Perth and the start of its driver directions](docs/route-desk-screenshot.png)

## What it does

- Find a bus route by number and choose its direction and pattern.
- See the route on an interactive map, with its start, end and distance.
- Generate a run sheet with turns, street names and maneuver details.
- Review and edit the instructions, add or remove rows, and print the result.

**Preview only:** Generated directions require human review before use. Always check them against current route information and road conditions.

The directions table matches the GTFS shape to roads with Valhalla's bus costing and omits road
segments that cannot be reliably aligned. Warnings can therefore mean the table is incomplete.
To inspect the road candidates and the reason each was kept or dropped, request
`GET /api/trips/{trip_id}/directions-table?debug=true`.

It needs a Valhalla service (`VALHALLA_URL`, default `http://localhost:8002`), including on any
deployed backend. With `data/osm/perth.osm.pbf` in place, start it with
`docker compose up -d valhalla`. Routes outside that map extract cannot be matched. After
replacing the extract, delete `data/valhalla` so the tiles are rebuilt.

## How it works

The app combines Transperth route data with OpenStreetMap road data, using Valhalla for the
directions table and OSRM for other routing. The frontend is built with React, TypeScript and
MapLibre GL; the backend uses FastAPI and PostGIS.

Map data &copy; [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

## Testing

See the [backend test guide](backend/tests/README.md), [end-to-end test guide](e2e/README.md), and [performance test guide](perf/README.md).
