import { useEffect, useState } from "react";
import type { DirectionsTableData, DirectionRow, Turn } from "./routeApi";
import "./directions-table.css";

type DirectionsTableProps = {
  table: DirectionsTableData;
};

export function DirectionsTable({ table }: DirectionsTableProps) {
  const [title, setTitle] = useState(table.title);
  const [from, setFrom] = useState(table.from);
  const [to, setTo] = useState(table.to);
  const [rows, setRows] = useState<DirectionRow[]>(table.rows);

  useEffect(() => {
    setTitle(table.title);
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

  async function copyForGoogleSheets() {
    const htmlRows = [
      `<tr><td colspan="3" style="font:24pt Arial;color:#333333">${escapeHtml(title)}</td></tr>`,
      `<tr><td colspan="3" style="background:#535FC1;color:white;font:11pt Roboto">${escapeHtml(from)}</td></tr>`,
      ...rows.map(
        (row) =>
          `<tr><td style="width:11%;text-align:center;color:${turnColor(row.turn)};font:bold 27pt Roboto">${escapeHtml(row.turn)}</td><td style="width:45%;color:${turnColor(row.turn)};font:bold 27pt Roboto">${escapeHtml(row.street)}</td><td style="width:44%;color:${turnColor(row.turn)};font:bold 27pt Roboto">${escapeHtml(row.details)}</td></tr>`,
      ),
      `<tr><td></td><td style="font:bold 24pt Roboto;color:#444444">${escapeHtml(to)}</td><td></td></tr>`,
    ];
    const html = `<table style="border-collapse:collapse;border:1px solid #535FC1">${htmlRows.join("")}</table>`;
    const text = [
      title,
      from,
      ...rows.map((row) => `${row.turn}\t${row.street}\t${row.details}`),
      `\t${to}\t`,
    ].join("\n");

    if (navigator.clipboard?.write) {
      await navigator.clipboard.write([
        new ClipboardItem({
          "text/html": new Blob([html], { type: "text/html" }),
          "text/plain": new Blob([text], { type: "text/plain" }),
        }),
      ]);
    } else {
      await navigator.clipboard.writeText(`${text}\n\n${html}`);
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
        <button type="button" onClick={() => void copyForGoogleSheets()}>
          Copy for Google Sheets
        </button>
      </div>

      <h2 className="directions-title">
        <input
          aria-label="Edit table title"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
        />
      </h2>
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
              </td>
              <td className="street-column">
                <input
                  aria-label={`Edit street ${index + 1}`}
                  value={row.street}
                  onChange={(event) =>
                    updateRow(index, { street: event.target.value })
                  }
                />
              </td>
              <td className="details-column">
                <input
                  aria-label={`Edit details ${index + 1}`}
                  value={row.details}
                  onChange={(event) =>
                    updateRow(index, { details: event.target.value })
                  }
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

function turnColor(turn: Turn) {
  if (turn === "L") return "#0000FF";
  if (turn === "R") return "#FF0000";
  if (turn === "U") return "#7A3E9D";
  return "#333333";
}

function escapeHtml(value: string) {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
