/**
 * Labor rows start with base pay. Benefits and 401(k) sit together. Stock compensation is last.
 * Run: node frontend/scripts/verify-forecast-pnl-labor-order.mjs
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

const rankFn = extract(html, "fcPlLaborRank");
const checks = [
  ["public matches canonical", html === canonical],
  ["labor rank exists", !!rankFn],
  ["corner header is blank", !html.includes('class="line-h">Line</th>')],
  ["labor rows use labor order", html.includes("byLabor(laborRows.filter")],
];

if (rankFn) {
  const sandbox = {};
  vm.createContext(sandbox);
  vm.runInContext(rankFn, sandbox);
  const rows = [
    "401(k) Employer Match",
    "Stock-Based Compensation",
    "Employee Benefits",
    "Base Salaries",
    "Payroll Taxes",
    "Bonuses",
    "Hourly Wages",
  ].sort((a, b) => sandbox.fcPlLaborRank(a) - sandbox.fcPlLaborRank(b) || a.localeCompare(b));
  checks.push(["base pay before 401(k)", rows.indexOf("Base Salaries") < rows.indexOf("401(k) Employer Match")]);
  checks.push(["hourly wages before 401(k)", rows.indexOf("Hourly Wages") < rows.indexOf("401(k) Employer Match")]);
  checks.push(["benefits immediately before 401(k)", rows.indexOf("401(k) Employer Match") === rows.indexOf("Employee Benefits") + 1]);
  checks.push(["stock compensation last", rows[rows.length - 1] === "Stock-Based Compensation"]);
}

let failed = 0;
for (const [label, ok] of checks) {
  console.log(`${ok ? "ok" : "FAIL"} ${label}`);
  if (!ok) failed++;
}
process.exit(failed ? 1 : 0);
