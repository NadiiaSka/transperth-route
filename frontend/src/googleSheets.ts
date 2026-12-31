import type { DirectionRow } from "./routeApi";

const DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file";

type TokenResponse = {
  access_token?: string;
  error?: string;
  error_description?: string;
  scope?: string;
};

declare global {
  interface Window {
    google?: {
      accounts: {
        oauth2: {
          initTokenClient: (config: {
            client_id: string;
            scope: string;
            callback: (response: TokenResponse) => void;
            error_callback: (error: { type: string }) => void;
          }) => { requestAccessToken: () => void };
        };
      };
    };
  }
}

export function authorizeGoogleSheets(): Promise<string> {
  const clientId = import.meta.env.VITE_GOOGLE_CLIENT_ID;
  if (!clientId) {
    throw new Error("Google Sheets is not configured. Set VITE_GOOGLE_CLIENT_ID.");
  }
  const oauth2 = window.google?.accounts.oauth2;
  if (!oauth2) {
    throw new Error("Google sign-in could not load. Check your connection and refresh the page.");
  }

  return new Promise((resolve, reject) => {
    const client = oauth2.initTokenClient({
      client_id: clientId,
      scope: DRIVE_FILE_SCOPE,
      callback: (response) => {
        if (response.error || !response.access_token) {
          reject(new Error(response.error_description || response.error || "Google authorization failed."));
        } else if (!response.scope?.split(" ").includes(DRIVE_FILE_SCOPE)) {
          reject(new Error("Google Sheets access was not granted."));
        } else {
          resolve(response.access_token);
        }
      },
      error_callback: (error) => {
        reject(new Error(`Google sign-in failed (${error.type}). Please try again.`));
      },
    });
    client.requestAccessToken();
  });
}

export async function createDirectionsSheet(
  token: string,
  title: string,
  from: string,
  rows: DirectionRow[],
  to: string,
): Promise<string> {
  const cell = (value: string, format: object) => ({
    userEnteredValue: { stringValue: value },
    userEnteredFormat: format,
  });
  const turnColors = {
    L: { red: 0, green: 0, blue: 1 },
    R: { red: 1, green: 0, blue: 0 },
    U: { red: 122 / 255, green: 62 / 255, blue: 157 / 255 },
    "-": { red: 0.2, green: 0.2, blue: 0.2 },
    "": { red: 0.2, green: 0.2, blue: 0.2 },
  };
  const data = [
    { values: [cell(from, {
      backgroundColor: { red: 83 / 255, green: 95 / 255, blue: 193 / 255 },
      textFormat: { fontFamily: "Roboto", fontSize: 11, foregroundColor: { red: 1, green: 1, blue: 1 } },
    })] },
    ...rows.map((row) => {
      const format = {
        textFormat: { fontFamily: "Roboto", fontSize: 27, bold: true, foregroundColor: turnColors[row.turn] },
        wrapStrategy: "WRAP",
      };
      return { values: [cell(row.turn, { ...format, horizontalAlignment: "CENTER" }), cell(row.street, format), cell(row.details, format)] };
    }),
    { values: [cell("", {}), cell(to, {
      textFormat: { fontFamily: "Roboto", fontSize: 24, bold: true, foregroundColor: { red: 68 / 255, green: 68 / 255, blue: 68 / 255 } },
      wrapStrategy: "WRAP",
    })] },
  ];

  const response = await fetch("https://sheets.googleapis.com/v4/spreadsheets?fields=spreadsheetId", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      properties: { title: title || "Directions" },
      sheets: [{
        properties: { sheetId: 0, title: "Directions", gridProperties: { rowCount: Math.max(1000, data.length), columnCount: 3 } },
        merges: [{ sheetId: 0, startRowIndex: 0, endRowIndex: 1, startColumnIndex: 0, endColumnIndex: 3 }],
        data: [{
          rowData: data,
          columnMetadata: [{ pixelSize: 110 }, { pixelSize: 450 }, { pixelSize: 440 }],
        }],
      }],
    }),
  });
  if (!response.ok) {
    throw new Error(`Google Sheets could not create the spreadsheet (HTTP ${response.status}).`);
  }
  const result: { spreadsheetId?: unknown } = await response.json();
  if (typeof result.spreadsheetId !== "string" || !/^[a-zA-Z0-9_-]+$/.test(result.spreadsheetId)) {
    throw new Error("Google Sheets returned an invalid spreadsheet ID.");
  }
  return `https://docs.google.com/spreadsheets/d/${result.spreadsheetId}/edit`;
}
