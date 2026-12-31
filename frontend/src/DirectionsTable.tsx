import { useEffect, useState } from "react";
import type { DirectionsTableData, DirectionRow, Turn } from "./routeApi";
import { authorizeGoogleSheets, createDirectionsSheet } from "./googleSheets";
import "./directions-table.css";

type DirectionsTableProps = {
  table: DirectionsTableData;
};

export function DirectionsTable({ table }: DirectionsTableProps) {
  const [from, setFrom] = useState(table.from);
  const [to, setTo] = useState(table.to);
  const [rows, setRows] = useState<DirectionRow[]>(table.rows);
  const [copyStatus, setCopyStatus] = useState("");
  const [creatingSheet, setCreatingSheet] = useState(false);
  const [sheetUrl, setSheetUrl] = useState("");

  useEffect(() => {
    setFrom(table.from);
    setTo(table.to);
    setRows(table.rows);
  }, [table]);

  function updateRow(index: number, changes: Partial<DirectionRow>) {
    setRows((current) =>
      current.map((row, rowIndex) =>
        rowIndex === index ? { ...row, ...changes } : row,
      ),
    );
  }
  function addRow(afterIndex: number) {
    setRows((current) => {
      const newRow: DirectionRow = { turn: "", street: "", details: "" };
      return [...current.slice(0, afterIndex + 1), newRow, ...current.slice(afterIndex + 1)];
    });
  }

  function removeRow(index: number) {
    setRows((current) => current.filter((_, i) => i !== index));
  }

  async function copyForGoogleSheets() {
    if (!import.meta.env.DEV) {
      setCopyStatus("Coming soon.");
      return;
    }

    let sheetWindow: Window | null = null;
    try {
      setCopyStatus("");
      setSheetUrl("");
      sheetWindow = window.open("", "_blank");
      if (!sheetWindow) {
        throw new Error("Allow pop-ups to open the directions in Google Sheets.");
      }
      setCreatingSheet(true);
      const token = await authorizeGoogleSheets();
      const url = await createDirectionsSheet(token, table.title, from, rows, to);
      setSheetUrl(url);
      if (sheetWindow.closed) {
        setCopyStatus("Directions created in Google Sheets.");
      } else {
        sheetWindow.opener = null;
        sheetWindow.location.replace(url);
        setCopyStatus("Directions opened in Google Sheets.");
      }
    } catch (error) {
      sheetWindow?.close();
      setCopyStatus(error instanceof Error ? error.message : "Could not create the Google sheet.");
    } finally {
      setCreatingSheet(false);
    }
  }

  return (
    <div className="directions-table-shell">
      {table.warnings.length > 0 && (
        <div className="directions-warning" role="alert">
          <strong>Check this route before driving</strong>
          <ul>
            {table.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="directions-table-actions">
        {copyStatus && (
          <span role="status" className={copyStatus === "Coming soon." ? "coming-soon" : undefined}>
            {copyStatus}
          </span>
        )}
        <button type="button" onClick={() => void copyForGoogleSheets()} disabled={creatingSheet}>
          {creatingSheet ? "Creating Google Sheet..." : "Copy to Google Sheets"}
        </button>
        {sheetUrl && <a href={sheetUrl} target="_blank" rel="noopener noreferrer">Open sheet</a>}
      </div>

      <table className="spec-directions-table">
        <thead>
          <tr>
            <th className="turn-column" scope="col">Turn</th>
            <th className="street-column" scope="col">Street / Landmark</th>
            <th className="details-column" scope="col">Turn / Route Details</th>
          </tr>
        </thead>
        <tbody>
          <tr className="from-row">
            <td colSpan={3}>
              <input
                aria-label="Edit from stop"
                value={from}
                onChange={(event) => setFrom(event.target.value)}
              />
            </td>
          </tr>
          {rows.map((row, index) => (
            <tr className={`turn-row turn-row-${row.turn.toLowerCase()}`} key={index}>
              <td className="turn-column">
                <div className="turn-cell-wrapper">
                  <select
                    aria-label={`Edit turn ${index + 1}`}
                    value={row.turn}
                    onChange={(event) =>
                      updateRow(index, { turn: event.target.value as Turn })
                    }
                  >
                    <option value=""> </option>
                    <option value="-">-</option>
                    <option value="L">L</option>
                    <option value="R">R</option>
                    <option value="U">U</option>
                  </select>
                  <div className="row-actions">
                    <button
                      type="button"
                      onClick={() => addRow(index)}
                      className="action-btn add-btn"
                      title="Add row after this"
                      aria-label={`Add row after turn ${index + 1}`}
                    >
                      +
                    </button>
                    <button
                      type="button"
                      onClick={() => removeRow(index)}
                      className="action-btn remove-btn"
                      title="Remove this row"
                      aria-label={`Remove turn ${index + 1}`}
                    >
                      −
                    </button>
                  </div>
                </div>
              </td>
              <td className="street-column">
                <WrappingField
                  label={`Edit street ${index + 1}`}
                  value={row.street}
                  onChange={(street) => updateRow(index, { street })}
                />
              </td>
              <td className="details-column">
                <WrappingField
                  label={`Edit details ${index + 1}`}
                  value={row.details}
                  onChange={(details) => updateRow(index, { details })}
                />
              </td>
            </tr>
          ))}
          <tr className="destination-row">
            <td className="turn-column" aria-label="No turn" />
            <td className="street-column" colSpan={2}>
              <input
                aria-label="Edit destination"
                value={to}
                onChange={(event) => setTo(event.target.value)}
              />
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

type WrappingFieldProps = {
  label: string;
  value: string;
  onChange: (value: string) => void;
};

// A one-line value that wraps instead of being cut off; CSS sizes it from data-value.
function WrappingField({ label, value, onChange }: WrappingFieldProps) {
  return (
    <div className="wrapping-field" data-value={value}>
      <textarea
        aria-label={label}
        rows={1}
        value={value}
        onChange={(event) => onChange(event.target.value.replace(/[\r\n]+/g, " "))}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.preventDefault();
        }}
      />
    </div>
  );
}
