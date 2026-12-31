export type RouteVariant = {
  route_id: string;
  route_number: string;
  agency_id: string | null;
  direction_id: number | null;
  headsign: string | null;
  shape_id: string | null;
  trip_count: number;
  sample_trip_id: string;
  origin_stop: string | null;
  destination_stop: string | null;
};

export type DirectionLetter = "F" | "T";

export function directionLetter(directionId?: number | null): DirectionLetter | null {
  if (directionId === 0) return "F";
  if (directionId === 1) return "T";
  return null;
}

export type Turn = "L" | "R" | "U" | "-" | "";

export type DirectionRow = {
  turn: Turn;
  street: string;
  details: string;
};

export type DirectionsTableData = {
  title: string;
  from: string;
  rows: DirectionRow[];
  to: string;
  warnings: string[];
};

export async function fetchDirectionsTable(
  apiBaseUrl: string,
  tripId: string,
): Promise<DirectionsTableData> {
  const response = await fetch(
    `${apiBaseUrl}/api/trips/${encodeURIComponent(tripId)}/directions-table`,
  );
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.detail ?? "Could not build the directions table.");
  }
  return payload as DirectionsTableData;
}

export async function fetchRouteVariants(
  apiBaseUrl: string,
  number: string,
): Promise<RouteVariant[]> {
  const response = await fetch(
    `${apiBaseUrl}/api/routes?number=${encodeURIComponent(number)}`,
  );
  const payload = await response.json();

  if (!response.ok) {
    throw new Error(payload.detail ?? "Could not find this route.");
  }

  return [...(payload as RouteVariant[])].sort(
    (a, b) => b.trip_count - a.trip_count,
  );
}
