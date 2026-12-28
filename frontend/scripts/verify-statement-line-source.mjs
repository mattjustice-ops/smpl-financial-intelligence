/**
 * A statement line label links to the assumption. The amount opens that month.
 * Run: node frontend/scripts/verify-statement-line-source.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const forecast = readFileSync(path.join(root, "public/forecast-engine/index.html"), "utf8");
const canonical = readFileSync(path.join(root, "canonical/forecast-engine/index.html"), "utf8");
const budget = readFileSync(path.join(root, "public/budget-engine/index.html"), "utf8");

const checks = [
  ["forecast public matches canonical", forecast === canonical],
  ["forecast has no Source tag helper", !forecast.includes("function fcSourceTag(")],
  ["forecast income statement has no Source tag", !forecast.includes("fcSourceTag(")],
  ["forecast GTM has no Source button", !forecast.includes("Source for ")],
  ["subscription keeps the Services link", forecast.includes("Open subscription on the Services tab")],
  ["recurring services keeps the Services link", forecast.includes("Open recurring services on the Services tab")],
  ["implementation keeps the Services link", forecast.includes("Open implementation on the Services tab")],
  ["subscription amount opens that month", forecast.includes("trace:'sub_rev'")],
  ["cost of revenue amount opens that month", forecast.includes("trace:'cogs'")],
  ["sales and marketing links to the P&L", forecast.includes("Open S&M on the P&L")],
  ["clicking an amount uses the month on the row", forecast.includes("function fcStmtSrcNum(")],
  ["budget recurring services links to the rate", budget.includes("is-lever-recsvc")],
  ["budget implementation links to the rate", budget.includes("is-lever-impl")],
  ["budget cost of revenue links to the rate", budget.includes("is-lever-cogs")],
];

let failed = 0;
for (const [label, ok] of checks) {
  console.log(`${ok ? "ok" : "FAIL"} ${label}`);
  if (!ok) failed++;
}
process.exit(failed ? 1 : 0);
