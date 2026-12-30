/**
 * A saved forecast version shows Reactivation on the movement line, including winback.
 * Run: node frontend/scripts/verify-forecast-version-reactivation.mjs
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

const names = ["fcNum", "fcPeriodKey", "fcSavedLever", "fcIsEstimateLine", "fcSavedOpportunityMoves", "fcSavedArrMovements"];
const code = names.map(name => extract(html, name));
if (code.some(fn => !fn)) {
  console.error("missing", names.filter((_, i) => !code[i]));
  process.exit(1);
}

const sandbox = {};
vm.createContext(sandbox);
vm.runInContext("var FC_ESTIMATE_PREFIX = 'EST-';\n" + code.join("\n"), sandbox);

const tables = {
  forecast_opportunities: [
    { forecast_period: "2026-10", opportunity_type: "New Business", weighted_arr: 1029168.63 },
    { forecast_period: "2026-10", opportunity_type: "Expansion", weighted_arr: 546999.03 },
    { forecast_period: "2026-10", opportunity_type: "Reactivation", weighted_arr: 239049.20 },
    { forecast_period: "2026-10", opportunity_type: "Contraction", weighted_arr: 24618.55 },
  ],
};
const moves = sandbox.fcSavedOpportunityMoves(tables);
const mapped = sandbox.fcSavedArrMovements({
  period: "2026-10",
  beginning_arr: 87934517.97,
  new_business_arr: 1326141.73,
  expansion_arr: 489075.13,
  reactivation_arr: 0,
  contraction_arr: 24618.55,
  churn_arr: 480000,
  ending_arr: 89245116.28,
}, moves, { nb: 1, exp: 1 });

const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);
check("canonical copy = public copy", canonical === html);
check("October reactivation is the winback amount", mapped.reactivation_arr === 239049.20);
check("October new business is new logo only", mapped.new_business_arr === 1029168.63);
check("October expansion includes first-year expansion", mapped.expansion_arr === 546999.03);
check("October ending ARR stays the saved ending", mapped.ending_arr === 89245116.28);
const walked = mapped.beginning_arr + mapped.new_business_arr + mapped.expansion_arr + mapped.reactivation_arr - mapped.contraction_arr - mapped.churn_arr;
check("October waterfall still foots", Math.abs(walked - mapped.ending_arr) < 0.02);

let failed = 0;
for (const [label, ok] of checks) {
  console.log(`  ${ok ? "ok" : "FAIL"}  ${label}`);
  if (!ok) failed++;
}
if (failed) {
  console.error(`\n${failed} saved-version reactivation check(s) failed`);
  process.exit(1);
}
console.log("\nall saved-version reactivation checks passed");
