/**
 * A finalized month opens on its own forecast and budget. The reader's pick comes back in any other month,
 * and the engines never take a closed month's versions.
 * Run from frontend/: node scripts/verify-close-plans.mjs
 */
import fs from "fs";
import path from "path";
import vm from "vm";
import { fileURLToPath } from "url";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const code = fs.readFileSync(path.join(root, "public/shared/smpl-outlook.js"), "utf8");
let failed = 0;
function check(label, ok, detail) {
  console.log((ok ? "OK  " : "FAIL") + "  " + label + (ok || !detail ? "" : ": " + detail));
  if (!ok) failed++;
}

function page(store, planning) {
  const box = {
    console: { info() {}, warn() {}, log() {}, error() {} },
    URLSearchParams,
    addEventListener() {},
    removeEventListener() {},
    location: { origin: "http://localhost", href: "http://localhost/" },
    sessionStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => { store[k] = String(v); },
      removeItem: (k) => { delete store[k]; },
    },
    SMPL_PLANNING_ENGINE: planning || undefined,
  };
  box.window = box.globalThis = box.global = box.parent = box;
  vm.runInNewContext(code, box);
  return box.SMPLOutlook;
}

const outlook = (month, plans) => ({
  meta: { close_month: month, reporting_forecast_version_id: "q4", active_budget_version_id: "b26", close_plans: plans },
  ARR_WATERFALL: { Ending: Array(12).fill(1), Beginning: Array(12).fill(1) },
  TS_DATA: { Actual: { periods: [month], is: { [month]: { revenue: 1 } }, bs: {}, cfs: {} } },
});
const july = { shown_forecast: "loaded", shown_budget: null, missing: [] };

const store = {};
const board = page(store);
check("the board asks for a month's own versions", board.planParams().close_plans === "true");
check("july applies", board.applyOutlook(outlook("2026-07", july), {}) === true);
check("july reads the original forecast", store["smpl.forecastCompare"] === "loaded", JSON.stringify(store));
let sent = board.planParams();
check("the next request says which month they belong to", sent.plans_month === "2026-07" && !sent.own_forecast_version_id, JSON.stringify(sent));
board.applyOutlook(outlook("2026-09"), {});
check("september returns to the version in use", !store["smpl.forecastCompare"] && !store["smpl.plansMonth"], JSON.stringify(store));

store["smpl.forecastCompare"] = "new";
board.applyOutlook(outlook("2026-07", july), {});
sent = board.planParams();
check("the reader's pick is set aside in july", sent.forecast_version_id === "loaded" && sent.own_forecast_version_id === "new", JSON.stringify(sent));
board.applyOutlook(outlook("2026-06", { shown_forecast: "q4", shown_budget: "b27", missing: [] }), {});
sent = board.planParams();
check("one finalized month to another keeps that pick", sent.plans_month === "2026-06" && sent.own_forecast_version_id === "new" && sent.budget_version_id === "b27", JSON.stringify(sent));
board.applyOutlook(outlook("2026-09"), {});
check("the pick comes back", store["smpl.forecastCompare"] === "new" && !store["smpl.budgetCompare"], JSON.stringify(store));

board.applyOutlook(outlook("2026-07", july), {});
const engine = page(store, true);
check("an engine opens on the reader's pick", store["smpl.forecastCompare"] === "new", JSON.stringify(store));
sent = engine.planParams();
check("an engine does not ask for a month's versions", !sent.close_plans && sent.forecast_version_id === "new", JSON.stringify(sent));

for (const rel of ["public/forecast-engine", "public/budget-engine", "canonical/forecast-engine"]) {
  const html = fs.readFileSync(path.join(root, rel, "index.html"), "utf8");
  const flag = html.indexOf("SMPL_PLANNING_ENGINE = true");
  check(rel + " is marked before the outlook script", flag > 0 && flag < html.indexOf("/shared/smpl-outlook.js"));
}
process.exit(failed ? 1 : 0);
