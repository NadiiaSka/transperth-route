# Transperth Route Desk

Transperth Route Desk is a route-planning aid for bus drivers in Perth, Western Australia. It turns Transperth route data into a map and a road-level run sheet, making it easier to prepare for a route and review its turns before a journey.

**[Open the live app](https://transperth-route.vercel.app/)**

![Transperth Route Desk showing route 950 on a map of Perth and the start of its driver directions](docs/route-desk-screenshot.png)

## What it does

- Find a bus route by number and choose its direction and pattern.
- See the route on an interactive map, with its start, end and distance.
- Generate a run sheet with turns, street names and maneuver details.
- Review and edit the instructions, add or remove rows, and print the result.
- Create a Google spreadsheet containing the edited directions in local development;
  the deployed version displays "Coming soon."

**Preview only:** Generated directions require human review before use. Always check them against current route information and road conditions.

The directions table matches the GTFS shape to roads with Valhalla's bus costing and omits road
segments that cannot be reliably aligned. Warnings can therefore mean the table is incomplete.
To inspect the road candidates and the reason each was kept or dropped, request
`GET /api/trips/{trip_id}/directions-table?debug=true`.

When consecutive direction rows are Road C followed by Road A, the table replaces them with
`L, EQBS, to stand A3` and warns the driver to verify the instruction.

It needs a Valhalla service (`VALHALLA_URL`, default `http://localhost:8002`), including on any
deployed backend. With `data/osm/perth.osm.pbf` in place, start it with
`docker compose up -d valhalla`. Routes outside that map extract cannot be matched. After
replacing the extract, rebuild the tiles in `valhalla`.

For a Valhalla deployment protected with Vercel Authentication, set the backend's
`VALHALLA_URL` to its HTTPS URL and `VALHALLA_BYPASS_SECRET` to the Valhalla project's
Protection Bypass for Automation secret. Keep the secret out of source control. Leave it
unset for local Valhalla.

To package the existing Valhalla tiles into a standalone image, first start the local Valhalla
service and wait for its tile build to finish, then run from the repository root:

```powershell
docker build -t transperth-valhalla:local valhalla
```

The image includes a snapshot of the tiles and configuration; rebuild it after updating them.
It omits the timezone database because the directions table does not use time-dependent routing.
For Vercel's container runtime, configure `PORT=8002` and protect the service from public
access. Packaging the image alone does not deploy it or connect the production backend.

## How it works

The app combines Transperth route data with OpenStreetMap road data, using Valhalla for the
directions table and OSRM for other routing. The frontend is built with React, TypeScript and
MapLibre GL; the backend uses FastAPI and PostGIS.

Map data &copy; [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

## Google Sheets setup

Creating spreadsheets is available in local development only and requires a
Google Cloud project and user consent:

1. Enable the Google Sheets API, configure the OAuth consent screen, and add the
   `https://www.googleapis.com/auth/drive.file` scope. If the app is in testing
   mode, add each intended Google account as a test user.
2. Create an OAuth client ID for a web application and add the local frontend origin
   (for example `http://localhost:5173`) to its authorized JavaScript origins.
3. Set `VITE_GOOGLE_CLIENT_ID` to that client ID in `frontend/.env.local` for
   local development. Restart the development server after changing it.

The button asks the user to sign in and grant access to files created by the app,
then creates and opens the spreadsheet. Allow pop-ups for the site.

## Testing

See the [backend test guide](backend/tests/README.md), [end-to-end test guide](e2e/README.md), and [performance test guide](perf/README.md).
