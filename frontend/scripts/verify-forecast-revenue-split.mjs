/**
 * A saved forecast income statement keeps the revenue split.
 * A row with only total revenue does not become subscription revenue.
 * Run: node frontend/scripts/verify-forecast-revenue-split.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";
import vm from "vm";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const html = readFileSync(path.join(root, "public/forecast-engine/index.html"), "utf8");
const canonical = readFileSync(path.join(root, "canonical/forecast-engine/index.html"), "utf8");

function extract(source, name) {
  const start = source.indexOf(`function ${name}(`);
  if (start < 0) return null;
  let depth = 0;
  for (let i = source.indexOf("{", start); i < source.length; i++) {
    if (source[i] === "{") depth++;
    else if (source[i] === "}" && --depth === 0) return source.slice(start, i + 1);
  }
  return null;
}

const names = [
  "fcNum",
  "fcPeriodKey",
  "fcRowHasNumber",
  "fcSavedOpportunityMoves",
  "fcSavedArrMovements",
  "fcIndexSavedForecast",
  "fcRowHasRevenueSplit",
  "fcRowImpl",
  "fcRowRecSvc",
  "fcRowSub",
];
const code = names.map((name) => extract(html, name));
if (code.some((fn) => !fn)) {
  console.error("missing", names.filter((_, i) => !code[i]));
  process.exit(1);
}
if (html !== canonical) {
  console.error("canonical forecast engine differs from public");
  process.exit(1);
}
if (!html.includes("subscription_revenue:n(fcRowSub(i))")) {
  console.error("save does not store subscription revenue");
  process.exit(1);
}

const sandbox = {
  fcSavedOpportunityMoves: () => null,
  fcSavedArrMovements: (row) => row,
};
vm.createContext(sandbox);
vm.runInContext(code.filter(Boolean).join("\n"), sandbox);

const saved = sandbox.fcIndexSavedForecast({
  forecast_income_statement: [{
    period: "2026-10",
    revenue: 8139897.73,
    subscription_revenue: 7137225.25,
    recurring_services_revenue: 713722.53,
    implementation_revenue: 20300,
  }],
}, {});
const row = saved["2026-10"].is;
const checks = [
  ["saved subscription", sandbox.fcRowSub(row) === 7137225.25],
  ["saved recurring services", sandbox.fcRowRecSvc(row) === 713722.53],
  ["saved implementation", sandbox.fcRowImpl(row) === 20300],
  ["total only is not a split", sandbox.fcRowHasRevenueSplit({ revenue: 8139897.73 }) === false],
  ["missing split stays off subscription", sandbox.fcRowSub({ revenue: 8139897.73, _revenueSplitMissing: true }) == null],
  ["missing split stays off recurring services", sandbox.fcRowRecSvc({ revenue: 8139897.73, _revenueSplitMissing: true }) == null],
  ["missing split stays off implementation", sandbox.fcRowImpl({ revenue: 8139897.73, _revenueSplitMissing: true }) == null],
];
let failed = 0;
for (const [label, ok] of checks) {
  console.log(`${ok ? "ok" : "FAIL"} ${label}`);
  if (!ok) failed++;
}
process.exit(failed ? 1 : 0);
