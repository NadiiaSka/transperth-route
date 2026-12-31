import { useEffect, useRef, useState } from "react";
import { LngLat } from "maplibre-gl";
import {
  fetchDirectionsTable,
  directionLetter,
  fetchRouteVariants,
  type DirectionsTableData,
  type RouteVariant,
} from "./routeApi";
import { DirectionBadge } from "./DirectionBadge";
import {
  ArrowDown,
  ArrowRight,
  BusFront,
  ChevronDown,
  CircleAlert,
  Printer,
  Ruler,
  Search,
  Sparkles,
} from "lucide-react";
import "./route-desk.css";
import { RouteMap } from "./RouteMap";
import { DirectionsTable } from "./DirectionsTable";

type DriverStep = {
  step: number;
  type: string;
  turn: string | null;
  instruction: string;
  maneuver: string | null;
  modifier: string | null;
  road: string | null;
  roundabout_exit: number | null;
  distance_m: number;
  cumulative_m: number;
  traffic_signal?: boolean;
  rowId?: number;
};

const API = (
  import.meta.env.VITE_API_BASE_URL ??
  (import.meta.env.DEV ? "http://localhost:8000" : "")
).replace(/\/+$/, "");

function formatDistance(meters: number) {
  return meters >= 1000
    ? `${(meters / 1000).toFixed(1)} km`
    : `${Math.round(meters)} m`;
}

function displayStopName(name: string | null, fallback: string) {
  const displayName = name
    ?.replace(/\s+(?:stand|zone)\s+[a-z0-9]+$/i, "")
    .trim();
  return displayName || fallback;
}

function App() {
  const [routeNumber, setRouteNumber] = useState("");
  const [variants, setVariants] = useState<RouteVariant[]>([]);
  const [selectedTrip, setSelectedTrip] = useState("");
  const [patternOpen, setPatternOpen] = useState(false);
  const [steps, setSteps] = useState<DriverStep[]>([]);
  const [directionsTable, setDirectionsTable] =
    useState<DirectionsTableData | null>(null);
  const [routeShape, setRouteShape] = useState<[number, number][]>([]);
  const routeDistanceM =
    routeShape.length < 2
      ? null
      : routeShape.slice(1).reduce((total, [lat, lon], index) => {
          const [previousLat, previousLon] = routeShape[index];
          return total + new LngLat(previousLon, previousLat).distanceTo(new LngLat(lon, lat));
        }, 0);
  const [routeMapLoading, setRouteMapLoading] = useState(false);
  const [routeMapError, setRouteMapError] = useState("");
  const [loading, setLoading] = useState(false);
  const [buildingDirections, setBuildingDirections] = useState(false);
  const [error, setError] = useState("");
  const [built, setBuilt] = useState(false);
  const patternPickerRef = useRef<HTMLDivElement | null>(null);
  const rowIdRef = useRef(1);
  const stepsCacheRef = useRef<Map<string, DriverStep[]>>(new Map());
  const tableCacheRef =
    useRef<Map<string, DirectionsTableData>>(new Map());
  const patternTriggerRef = useRef<HTMLButtonElement | null>(null);
  const patternOptionRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const selectedVariantIndex = variants.findIndex(
    (variant) => variant.sample_trip_id === selectedTrip,
  );

  useEffect(() => {
    if (patternOpen) patternOptionRefs.current[selectedVariantIndex]?.focus();
  }, [patternOpen, selectedVariantIndex]);

  useEffect(() => {
    if (!patternOpen) return;

    function handlePointerDown(event: PointerEvent) {
      if (!patternPickerRef.current?.contains(event.target as Node)) {
        setPatternOpen(false);
      }
    }

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setPatternOpen(false);
        patternTriggerRef.current?.focus();
      }
    }

    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [patternOpen]);

  useEffect(() => {
    const dateElement = document.getElementById("print-date-time");
    if (dateElement) {
      const now = new Date();
      const formatted = now.toLocaleString("en-US", {
        month: "2-digit",
        day: "2-digit",
        year: "2-digit",
        hour: "numeric",
        minute: "2-digit",
        hour12: true,
      });
      dateElement.textContent = `Generated: ${formatted}`;
    }
  }, []);

  useEffect(() => {
    if (!selectedTrip) return;

    const controller = new AbortController();

    async function loadRouteShape() {
      try {
        const response = await fetch(
          `${API}/api/trips/${encodeURIComponent(selectedTrip)}/pattern`,
          { signal: controller.signal },
        );
        const payload = await response.json();
        if (!response.ok) {
          throw new Error(payload.detail ?? "Could not load this route line.");
        }
        setRouteShape(payload.shape ?? []);
      } catch (err) {
        if (!controller.signal.aborted) {
          setRouteMapError(
            err instanceof Error
              ? err.message
              : "Could not load this route line.",
          );
        }
      } finally {
        if (!controller.signal.aborted) setRouteMapLoading(false);
      }
    }

    void loadRouteShape();
    return () => controller.abort();
  }, [selectedTrip]);

  async function searchRoutes(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const number = routeNumber.trim();
    if (!number) return;
    if (!API) {
      setError(
        "Backend URL is not configured. Set VITE_API_BASE_URL in Vercel and redeploy.",
      );
      return;
    }

    setLoading(true);
    setError("");
    setVariants([]);
    setSelectedTrip("");
    setSteps([]);
    setDirectionsTable(null);
    stepsCacheRef.current.clear();
    tableCacheRef.current.clear();
    setRouteShape([]);
    setRouteMapLoading(false);
    setRouteMapError("");
    setBuilt(false);
    try {
      const sortedVariants = await fetchRouteVariants(API, number);
      setVariants(sortedVariants);
      if (sortedVariants[0]) setRouteMapLoading(true);
      setSelectedTrip(sortedVariants[0]?.sample_trip_id ?? "");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not connect to the route service.",
      );
    } finally {
      setLoading(false);
    }
  }

  async function buildDirections() {
    if (!selectedTrip) return;
    setLoading(true);
    setBuildingDirections(true);
    setError("");
    setSteps([]);
    setDirectionsTable(null);
    setBuilt(false);
    try {
      const table = await fetchDirectionsTable(API, selectedTrip);
      setDirectionsTable(table);
      tableCacheRef.current.set(selectedTrip, table);
      setSteps(
        table.rows.map((row, index) => ({
          step: index + 1,
          type: "maneuver",
          turn: row.turn,
          instruction: row.details,
          maneuver: null,
          modifier: null,
          road: row.street,
          roundabout_exit: null,
          distance_m: 0,
          cumulative_m: 0,
          rowId: rowIdRef.current++,
        })),
      );
      setBuilt(true);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not connect to the routing service.",
      );
    } finally {
      setLoading(false);
      setBuildingDirections(false);
    }
  }

  function chooseVariant(variant: RouteVariant) {
    if (built && selectedTrip) {
      stepsCacheRef.current.set(selectedTrip, steps);
    }
    const cached = stepsCacheRef.current.get(variant.sample_trip_id);
    const cachedTable = tableCacheRef.current.get(variant.sample_trip_id);
    setSelectedTrip(variant.sample_trip_id);
    setSteps(cached ?? []);
    setDirectionsTable(cachedTable ?? null);
    setRouteShape([]);
    setRouteMapLoading(true);
    setRouteMapError("");
    setBuilt(Boolean(cached));
    setPatternOpen(false);
  }

  const activeVariant = variants.find(
    (variant) => variant.sample_trip_id === selectedTrip,
  );
  const activeDirection = directionLetter(activeVariant?.direction_id);
  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Transperth Route Desk home">
          <span className="brand-mark">
            <BusFront size={19} strokeWidth={2.4} />
          </span>
          <span>
            TRANSIT<span className="brand-light"> / ROUTE DESK</span>
          </span>
        </a>
        <div className="topbar-meta">
          <span className="status-dot" /> ROUTE OPERATIONS{" "}
          <span className="meta-divider">/</span> PERTH, WA
        </div>
      </header>

      <main id="top" className="workspace">
        <span id="print-date-time" style={{ display: "none" }}></span>
        <section className="intro-row">
          <div>
            <p className="eyebrow">
              <span className="eyebrow-line" /> DRIVER ROUTE BUILDER
            </p>
            <h1>
              Make every turn
              <br />
              <span>clear.</span>
            </h1>
          </div>
          <p className="intro-copy">
            Build a road-level run sheet from Transperth route data. Review each
            instruction before it reaches the cab.
          </p>
        </section>

        <section className="search-panel" aria-label="Find a bus route">
          <div className="panel-heading">
            <div>
              <h2>Find a route</h2>
              <p>Search by route number, then choose direction and pattern.</p>
            </div>
          </div>
          <form className="route-form" onSubmit={searchRoutes}>
            <label className="field-label" htmlFor="route-number">
              BUS ROUTE
            </label>
            <div className="form-controls">
              <div className="route-input-wrap">
                <BusFront size={18} />
                <input
                  id="route-number"
                  value={routeNumber}
                  onChange={(event) => setRouteNumber(event.target.value)}
                  placeholder="e.g. 950"
                  inputMode="numeric"
                />
              </div>
              <button
                className="primary-button"
                type="submit"
                disabled={loading || !routeNumber.trim()}
              >
                <Search size={16} /> Find route
              </button>
            </div>
          </form>
          {variants.length > 0 && (
            <div className="variant-row">
              <span className="field-label" id="route-variant-label">
                DIRECTION &amp; PATTERN
              </span>
              <div className="pattern-picker" ref={patternPickerRef}>
                <button
                  ref={patternTriggerRef}
                  className="pattern-trigger"
                  type="button"
                  aria-labelledby="route-variant-label"
                  aria-haspopup="listbox"
                  aria-expanded={patternOpen}
                  aria-controls="route-pattern-options"
                  onClick={() => setPatternOpen((open) => !open)}
                  onKeyDown={(event) => {
                    if (event.key === "ArrowDown" && !patternOpen) {
                      event.preventDefault();
                      setPatternOpen(true);
                    }
                  }}
                >
                  {activeDirection && (
                    <DirectionBadge letter={activeDirection} />
                  )}
                  <span className="pattern-trigger-copy">
                    <strong>
                      {activeVariant
                        ? `${displayStopName(activeVariant.origin_stop, "unknown start")} to ${displayStopName(activeVariant.destination_stop ?? activeVariant.headsign, "unknown destination")}`
                        : "Select a route pattern"}
                    </strong>
                    <span>
                      {activeVariant?.agency_id ?? "Operator"} ·{" "}
                      {activeVariant?.trip_count ?? 0} trips
                    </span>
                  </span>
                  <ChevronDown size={17} />
                </button>
                {patternOpen && (
                  <div
                    className="pattern-options"
                    id="route-pattern-options"
                    role="listbox"
                    aria-labelledby="route-variant-label"
                  >
                    {variants.map((variant, index) => {
                      const origin = displayStopName(
                        variant.origin_stop,
                        "unknown start",
                      );
                      const destination = displayStopName(
                        variant.destination_stop ?? variant.headsign,
                        "unknown destination",
                      );
                      const selected = variant.sample_trip_id === selectedTrip;
                      const direction = directionLetter(variant.direction_id);

                      return (
                        <button
                          key={variant.sample_trip_id}
                          ref={(element) => {
                            patternOptionRefs.current[index] = element;
                          }}
                          className="pattern-option"
                          type="button"
                          role="option"
                          aria-selected={selected}
                          tabIndex={selected ? 0 : -1}
                          onClick={() => chooseVariant(variant)}
                          onKeyDown={(event) => {
                            if (event.key === "ArrowDown") {
                              event.preventDefault();
                              patternOptionRefs.current[
                                Math.min(index + 1, variants.length - 1)
                              ]?.focus();
                            } else if (event.key === "ArrowUp") {
                              event.preventDefault();
                              patternOptionRefs.current[
                                Math.max(index - 1, 0)
                              ]?.focus();
                            }
                          }}
                        >
                          <span className="pattern-option-route">
                            {direction && <DirectionBadge letter={direction} />}
                            <strong>{origin}</strong>
                            <ArrowRight size={14} />
                            <strong>{destination}</strong>
                          </span>
                          <span className="pattern-option-meta">
                            {variant.agency_id ?? "Operator"} ·{" "}
                            {variant.trip_count} trips
                          </span>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
              <button
                className="build-button"
                type="button"
                onClick={buildDirections}
                disabled={loading || !selectedTrip}
              >
                <Sparkles
                  className={
                    buildingDirections ? "build-button-sparkles" : undefined
                  }
                  size={16}
                />{" "}
                {loading ? "Building…" : "Build directions"}
              </button>
            </div>
          )}
          {error && (
            <div className="error-message" role="alert">
              <CircleAlert size={17} /> {error}
            </div>
          )}
        </section>

        {activeVariant && (
          <section className="run-summary" aria-label="Selected route">
            <div className="route-badge">
              <span>ROUTE</span>
              <strong>{activeVariant.route_number}</strong>
            </div>
            <div className="summary-main">
              <span className="summary-kicker">
                {activeVariant.agency_id ?? "TRANSPERTH"} <span>·</span>{" "}
                Direction {activeDirection ?? "—"}
              </span>
              <strong className="summary-route">
                <span>
                  {displayStopName(
                    activeVariant.origin_stop,
                    "Origin unavailable",
                  )}
                </span>
                <ArrowRight size={15} />
                <span>
                  {displayStopName(
                    activeVariant.destination_stop ?? activeVariant.headsign,
                    "Destination unavailable",
                  )}
                </span>
              </strong>
            </div>
            <div className="summary-stats">
              <span>
                <Ruler size={15} /> Route distance{" "}
                {routeDistanceM === null ? "—" : formatDistance(routeDistanceM)}
              </span>
            </div>
          </section>
        )}

        {activeVariant && (
          <section className="route-map-panel" aria-label="Route line map">
            <div className="route-map-heading">
              <span>ROUTE LINE</span>
              <span>
                {activeVariant.route_number} · {routeShape.length || "—"} points
              </span>
            </div>
            <div className="route-map-frame">
              <RouteMap coordinates={routeShape} />
              {(routeMapLoading || routeMapError || routeShape.length < 2) && (
                <div
                  className="route-map-message"
                  role={routeMapError ? "alert" : undefined}
                >
                  {routeMapError ||
                    (routeMapLoading
                      ? "Loading route line…"
                      : "Route line unavailable")}
                </div>
              )}
            </div>
          </section>
        )}

        <section className="directions-section">
          <div className="section-title-row">
            <div className="panel-heading compact-heading">
              <div>
                <h2>Driver directions</h2>
                <p>
                  {built
                    ? "Review and edit the route instructions below."
                    : "Build a concise list of turns and street changes."}
                </p>
              </div>
            </div>
            {directionsTable && (
              <button
                className="print-button"
                type="button"
                onClick={() => window.print()}
              >
                <Printer size={16} /> Print{" "}
              </button>
            )}
          </div>

          {directionsTable ? (
            <DirectionsTable table={directionsTable} />
          ) : (
            <div
              className={`empty-state${buildingDirections ? " is-building" : ""}`}
              role={buildingDirections ? "status" : undefined}
              aria-live={buildingDirections ? "polite" : undefined}
            >
              {buildingDirections ? (
                <>
                  <div className="build-animation-track" aria-hidden="true">
                    <span className="build-route-segment segment-one" />
                    <span className="build-route-segment segment-two" />
                    <span className="build-route-segment segment-three" />
                    <span className="build-route-point route-start">START</span>
                    <span className="build-route-point route-end">END</span>
                    <span className="build-animation-bus">
                      <BusFront size={18} strokeWidth={2.2} />
                    </span>
                  </div>
                  <strong>Following the route</strong>
                  <span>Matching streets and preparing directions</span>
                </>
              ) : (
                <>
                  <div className="empty-route-icon">
                    <ArrowDown size={22} />
                  </div>
                  <strong>
                    {loading
                      ? "Searching routes…"
                      : "Your run sheet will appear here"}
                  </strong>
                  <span>
                    {loading
                      ? "Finding available patterns."
                      : "Search for a bus route to begin."}
                  </span>
                </>
              )}
            </div>
          )}
        </section>
        <footer className="page-footer">
          <span>TRANSIT / ROUTE DESK</span>
          <span>
            PREVIEW ONLY <i /> HUMAN REVIEW REQUIRED
          </span>
        </footer>
      </main>
    </div>
  );
}

export default App;
