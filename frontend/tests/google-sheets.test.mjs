import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/googleSheets.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { createDirectionsSheet } = await import(
  `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`
);

test("creates a sheet containing edited directions as literal cell values", async (t) => {
  let request;
  t.mock.method(globalThis, "fetch", async (url, options) => {
    request = { url, ...options, body: JSON.parse(options.body) };
    return new Response(JSON.stringify({ spreadsheetId: "sheet-123" }), { status: 200 });
  });
  const url = await createDirectionsSheet("token", "Route 950", "Origin", [
    { turn: "L", street: "=Edited street", details: "Turn left" },
    { turn: "R", street: "Second street", details: "Turn right" },
  ], "Destination");

  assert.equal(url, "https://docs.google.com/spreadsheets/d/sheet-123/edit");
  assert.equal(request.headers.Authorization, "Bearer token");
  assert.equal(request.body.properties.title, "Route 950");
  const sheet = request.body.sheets[0];
  assert.deepEqual(sheet.data[0].rowData.map((row) =>
    row.values.map((cell) => cell.userEnteredValue.stringValue)), [
    ["Origin"],
    ["L", "=Edited street", "Turn left"],
    ["R", "Second street", "Turn right"],
    ["", "Destination"],
  ]);
  assert.equal(sheet.merges[0].endColumnIndex, 3);
});

test("reports Google API errors and invalid sheet identifiers", async (t) => {
  const fetchMock = t.mock.method(globalThis, "fetch", async () =>
    new Response(null, { status: 403 }));
  await assert.rejects(createDirectionsSheet("token", "", "", [], ""), /HTTP 403/);
  fetchMock.mock.mockImplementation(async () =>
    new Response(JSON.stringify({ spreadsheetId: "../invalid" }), { status: 200 }));
  await assert.rejects(createDirectionsSheet("token", "", "", [], ""), /invalid spreadsheet ID/);
});
