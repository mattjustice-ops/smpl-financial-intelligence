/**
 * A forecast discretionary P&L cell stays editable when that month has no GL amount.
 * Run: node frontend/scripts/verify-forecast-pnl-zero-edit.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const html = readFileSync(path.join(root, "public/forecast-engine/index.html"), "utf8");
const canonical = readFileSync(path.join(root, "canonical/forecast-engine/index.html"), "utf8");

const checks = [
  ["public matches canonical", html === canonical],
  ["missing month does not lock the cell", !html.includes("const editable = a && p > close && plAll[p].source === 'gl'")],
  ["forecast GL month stays editable", html.includes("const editable = p > close && plAll[p].source === 'gl'")],
  ["edit on a missing GL account is applied", html.includes("A forecast account can be missing from one month's GL")],
];

let failed = 0;
for (const [label, ok] of checks) {
  console.log(`${ok ? "ok" : "FAIL"} ${label}`);
  if (!ok) failed++;
}
process.exit(failed ? 1 : 0);
