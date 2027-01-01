/**
 * Headless check: forecast engine levers must change Dec cash / ARR / R&D.
 * Drives fcArr/fcCost/fcHc state (not unmounted DOM inputs) and markScenarioDirty,
 * matching Sensitivity / sidebar SoT after the lever-sidebar move.
 * Run: node frontend/scripts/verify-forecast-levers.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";
import vm from "vm";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const publicDir = path.join(root, "public");
const html = readFileSync(path.join(publicDir, "forecast-engine/index.html"), "utf8");

function extractEngineScript(source) {
  const marker = 'src="/shared/smpl-bootstrap-demo.js';
  const after = source.indexOf(marker);
  if (after < 0) return null;
  const start = source.indexOf("<script>", after);
  if (start < 0) return null;
  const end = source.indexOf("</script>", start);
  if (end < 0) return null;
  let code = source.slice(start + "<script>".length, end);
  // Drop UI boot (DOM + skin) — keep compute / levers / CFS only.
  const cutMarkers = ["buildLeverReqs();", "// ─── SKIN ENGINE", "SMPLSkin.init("];
  for (const m of cutMarkers) {
    const idx = code.indexOf(m);
    if (idx > 0) {
      code = code.slice(0, idx);
      break;
    }
  }
  return code;
}

const engineCode = extractEngineScript(html);
if (!engineCode) {
  console.error("Could not extract forecast engine script");
  process.exit(1);
}

const elStore = new Map();
function fakeEl(id) {
  if (elStore.has(id)) return elStore.get(id);
  const defaults = {
    "l-nb": "100",
    "l-exp": "100",
    "l-churn": "100",
    "l-ren": "0",
    "l-cogs": "29",
    "l-sm": "34",
    "l-rd": "16",
    "l-ga": "11",
    "l-dso": "42",
    "l-dpo": "30",
    "l-capex": "220",
  };
  const el = {
    id,
    value: defaults[id] ?? "100",
    textContent: "",
    innerHTML: "",
    style: {},
    children: [],
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    getAttribute() { return null; },
    setAttribute() {},
    addEventListener() {},
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  Object.defineProperty(el, "value", {
    get() {
      return el._value ?? defaults[id] ?? "100";
    },
    set(v) {
      el._value = String(v);
    },
  });
  elStore.set(id, el);
  return el;
}

const sandbox = {
  window: {},
  document: {
    getElementById: (id) => fakeEl(id),
    querySelectorAll: () => [],
    querySelector: () => null,
    createElement: () => fakeEl("anon"),
    addEventListener: () => {},
  },
  console,
  Chart: function () {},
  SMPLSkin: { init: () => {} },
  SMPLOutlook: null,
  SMPL_BASELINE_ENGINE: null,
  SMPL_LIVE_OUTLOOK: false,
  SMPLPipeline: undefined,
  CLOSE_MONTH: undefined,
  setTimeout: (fn) => (typeof fn === "function" ? fn() : 0),
  clearTimeout: () => {},
  destroyAll: () => {},
  curTab: "overview",
  reqActive: {},
  requestAnimationFrame: (fn) => (typeof fn === "function" ? fn() : 0),
  refresh: () => {},
  addEventListener: () => {},
  removeEventListener: () => {},
  location: { origin: "http://localhost", pathname: "/forecast-engine/", search: "" },
};

sandbox.window = sandbox;
sandbox.globalThis = sandbox;

// Load shared pipeline if present (optional for ARR path).
try {
  const pipe = readFileSync(path.join(publicDir, "shared/smpl-pipeline.js"), "utf8");
  vm.createContext(sandbox);
  vm.runInContext(pipe, sandbox);
} catch {
  vm.createContext(sandbox);
}
// The page shows a statement only from a live payload. This test installs the
// embedded snapshot as that payload so the lever math has a fixture.
vm.runInContext(readFileSync(path.join(publicDir, "shared/smpl-outlook.js"), "utf8"), sandbox);
vm.runInContext(readFileSync(path.join(publicDir, "shared/smpl-demo-seed.js"), "utf8"), sandbox);
sandbox.SMPL_LIVE_OUTLOOK = true;
sandbox.SMPL_TS_DATA = sandbox.SMPL_DEMO_TS_DATA;
sandbox.SMPL_ARR_WATERFALL = sandbox.SMPL_DEMO_WF_TABLE;
sandbox.SMPL_OUTLOOK_PAYLOAD = {
  TS_DATA: sandbox.SMPL_DEMO_TS_DATA,
  ARR_WATERFALL: sandbox.SMPL_DEMO_WF_TABLE,
  WORKFORCE: sandbox.SMPL_DEMO_WORKFORCE,
};

vm.runInContext(
  engineCode +
    `\n;Object.assign(this, {
  compute, getLevers, getResults, getDisplayCFS, getDisplayIS, getDisplayBS, invalidateCfsChain, markScenarioDirty, buildCFSChain,
  fcComputeLeverSeed, fcCapexHint, HORIZON, FC_P, ALL_P, SRC, hz, reqActive, getEl, getCloseMonth,
  fcArrState, fcCostState, fcWcState, fcHcState, ensureFcHcState, seedFcHcFromData, computeFcHcPlan, fcPlHcDelta, fcHcReqPlanGaps,
  fcSeedLevers, getOutlookCFS, fcRevenueBridge, fcRowSub, fcRowImpl,
  fcImplRevenue, fcImplLogos, fcImplFeeEdits, fcImplSegments
});\n`,
  sandbox,
);

const {
  compute,
  getResults,
  getDisplayCFS,
  markScenarioDirty,
  FC_P,
  ALL_P,
  fcArrState,
  fcCostState,
  fcHcState,
  ensureFcHcState,
  seedFcHcFromData,
  computeFcHcPlan,
  fcPlHcDelta,
  fcHcReqPlanGaps,
  fcSeedLevers,
  getOutlookCFS,
  getDisplayIS,
  getDisplayBS,
  getCloseMonth,
  fcRevenueBridge,
  fcRowSub,
  fcRowImpl,
  fcImplRevenue,
  fcImplLogos,
  fcImplFeeEdits,
  fcImplSegments,
} = sandbox;

if (typeof compute !== "function" || typeof getResults !== "function" || !ALL_P) {
  console.error("FAIL: forecast compute/getResults/ALL_P not available after extract");
  process.exit(1);
}
if (!fcArrState || !fcCostState || typeof markScenarioDirty !== "function") {
  console.error("FAIL: forecast lever state / markScenarioDirty not available after extract");
  process.exit(1);
}
if (!fcHcState || typeof ensureFcHcState !== "function" || typeof seedFcHcFromData !== "function") {
  console.error("FAIL: forecast HC state helpers not available after extract");
  process.exit(1);
}

/** Levers live in fcArr/fcCost/fcHc state (sidebar DOM may be unmounted); bust results cache. */
function applyScenario(mut) {
  mut();
  markScenarioDirty();
}

function resetLeversAndHires() {
  fcArrState.nb = 100;
  fcArrState.exp = 100;
  fcArrState.churn = 100;
  fcArrState.ren = 0;
  fcSeedLevers();
  // Reseed hires from the loaded data (reqs) so prior hire edits do not leak.
  fcHcState.hires = null;
  seedFcHcFromData(true);
}

function decCash() {
  const dec = ALL_P[11];
  const cfs = getDisplayCFS(dec);
  return cfs?.end_cash ?? null;
}

function decArr() {
  const res = getResults();
  const dec = FC_P[FC_P.length - 1];
  return res[dec]?.arr?.arr_eop ?? null;
}

function julRd() {
  const res = getResults();
  return res["2026-07"]?.is?.rd ?? null;
}

resetLeversAndHires();
markScenarioDirty();
const base = {
  cash: decCash(),
  arr: decArr(),
  rd: julRd(),
};

applyScenario(() => {
  fcArrState.nb = 150;
});
const nb = { cash: decCash(), arr: decArr(), rd: julRd() };

// OpEx IS is dept/HC SoT (resolveFcPlOpex) — cost-% rd no longer drives Jul R&D.
applyScenario(() => {
  resetLeversAndHires();
  ensureFcHcState();
  if (!fcHcState.hires["2026-07"]) fcHcState.hires["2026-07"] = {};
  fcHcState.hires["2026-07"].rd = (fcHcState.hires["2026-07"].rd || 0) + 8;
});
const rd = { cash: decCash(), arr: decArr(), rd: julRd() };

applyScenario(() => {
  resetLeversAndHires();
});
const loadedHeads = (sandbox.SMPL_DEMO_WORKFORCE || {}).heads_total || [];
const loadedMonths = (sandbox.SMPL_DEMO_WORKFORCE || {}).months || [];
const plan = computeFcHcPlan();
const headsMatch =
  loadedHeads.length > 0 &&
  ALL_P.every((p) => {
    const i = loadedMonths.indexOf(p);
    return i >= 0 && plan[p] && plan[p].headsTotal === loadedHeads[i];
  });
const defaultAdj = FC_P.reduce(
  (s, p) => s + Object.values(fcPlHcDelta(p)).reduce((a, v) => a + Math.abs(Number(v) || 0), 0),
  0,
);

function fmt(n) {
  if (n == null) return "null";
  return "$" + (n / 1e6).toFixed(3) + "M";
}

const loadedDecCash = getOutlookCFS(ALL_P[11])?.end_cash ?? null;
const close = getCloseMonth();
const bridge = fcRevenueBridge();
const bridgeIdentity = FC_P.every((p) => {
  const b = bridge[p];
  if (!b || b.sub == null || b.begDR == null || b.billings == null || b.endDR == null) return false;
  return Math.abs(b.begDR + b.billings - b.endDR - b.sub) < 0.05;
});
const openSubTies = FC_P.every((p) => {
  const b = bridge[p];
  const is = getDisplayIS(p);
  return b && b.sub != null && is && Math.abs(fcRowSub(is) - b.sub) < 1;
});
const closedBridgeBlank = ALL_P.filter((p) => p <= close).every((p) => {
  const b = bridge[p];
  return b && b.billings == null && b.begDR == null && b.endDR == null && b.sub != null;
});
const closedCashHeld = ALL_P.filter((p) => p <= close).every((p) => {
  const shown = getDisplayCFS(p)?.end_cash;
  const loaded = getOutlookCFS(p)?.end_cash;
  return shown != null && loaded != null && Math.abs(shown - loaded) < 1;
});
function bsFoots(p) {
  const bs = getDisplayBS(p);
  if (!bs || bs.total_assets == null) return false;
  const liabilities = bs.total_liab != null ? Number(bs.total_liab) : Number(bs.total_liabilities);
  if (!Number.isFinite(liabilities) || bs.equity == null) return false;
  return Math.abs(Number(bs.total_assets) - (liabilities + Number(bs.equity))) < 1;
}

// The loaded forecast keeps its bridge. An ARR change moves subscription by the change in ending ARR ÷ 12.
const defaultBridge = FC_P.every((p) => {
  const b = bridge[p];
  return b.billingsChange === 0 && Math.abs(b.billings - (b.bopArr + b.nb) / 12) < 0.05;
});
function arrChange(key, value) {
  applyScenario(() => { resetLeversAndHires(); fcArrState[key] = value; });
  const moved = fcRevenueBridge();
  const out = FC_P.map((p) => ({
    sub: moved[p].sub - bridge[p].sub,
    arr: moved[p].eopArr - bridge[p].eopArr,
    foots: Math.abs(moved[p].begDR + moved[p].billings - moved[p].endDR - moved[p].sub) < 0.05
      && Math.abs(moved[p].billingsRecurring + moved[p].billingsNb + moved[p].billingsChange - moved[p].billings) < 0.05,
    sheet: bsFoots(p),
  }));
  applyScenario(resetLeversAndHires);
  return out;
}
const follows = (rows, up) => rows.every((r) => Math.abs(r.sub - r.arr / 12) < 1 && r.foots && r.sheet && (up ? r.sub > 0 : r.sub < 0));

const sep = "2026-09";
const sepRevBefore = getDisplayIS(sep).revenue;
const sepImplBefore = fcImplRevenue(sep);
fcImplFeeEdits["Mid-Market"] = { "2026-09": 100000 };
markScenarioDirty();
const sepImplDelta = fcImplRevenue(sep) - sepImplBefore;
const sepRevDelta = getDisplayIS(sep).revenue - sepRevBefore;

fcImplFeeEdits["Mid-Market"] = {};
// CapEx: the 12 closed months of GL CapEx over revenue, applied to each open month's own revenue.
applyScenario(resetLeversAndHires);
const trailing = sandbox.SMPLOutlook.trailingCapex(close);
const capexIs = (pct) => FC_P.every((p) => Math.abs(getDisplayCFS(p).capex + getDisplayIS(p).revenue * pct / 100) < 1);
const capexAtStart = trailing.pct > 0 && trailing.missing.length === 0 && sandbox.fcWcState.capexPct === trailing.pct && capexIs(trailing.pct);
applyScenario(() => { fcArrState.nb = 150; });
const capexFollowsRevenue = capexIs(trailing.pct);
applyScenario(() => { resetLeversAndHires(); sandbox.fcWcState.capexPct = 3; });
const capexFollowsLever = capexIs(3) && FC_P.every(bsFoots);
applyScenario(resetLeversAndHires);
const months12 = Array.from({ length: 12 }, (_, i) => (i < 3 ? "2025-1" + i : "2026-0" + (i - 2)));
const own = { SMPL_HISTORY: sandbox.SMPL_HISTORY, SMPL_TS_DATA: sandbox.SMPL_TS_DATA, SMPL_OUTLOOK_PAYLOAD: sandbox.SMPL_OUTLOOK_PAYLOAD };
const block = (over) => ({
  cfs: Object.fromEntries(months12.map((p) => [p, { capex: -20 }]).concat(over || [])),
  is: Object.fromEntries(months12.map((p) => [p, { revenue: 1000 }])),
});
const read = (actual, forecast) => {
  const ts = { Actual: actual, Forecast: forecast || {}, Budget: {} };
  Object.assign(sandbox, { SMPL_HISTORY: null, SMPL_TS_DATA: ts, SMPL_OUTLOOK_PAYLOAD: { TS_DATA: ts } });
  return sandbox.SMPLOutlook.trailingCapex("2026-09");
};
const twelve = read(block());
const gap = read(block([["2026-02", { capex: null }]]), block());
const gapHint = sandbox.fcCapexHint && gap.missing.join() === "2026-02" && gap.pct === null;
Object.assign(sandbox, own);
const checks = [
  ["The loaded forecast's revenue bridge is not changed", defaultBridge],
  ["Less churn raises subscription revenue every month", follows(arrChange("churn", 80), true)],
  ["More churn lowers subscription revenue every month", follows(arrChange("churn", 120), false)],
  ["More expansion raises subscription revenue every month", follows(arrChange("exp", 120), true)],
  ["More new business raises subscription revenue every month", follows(arrChange("nb", 120), true)],
  ["Forecast subscription follows the ARR bridge", bridgeIdentity && openSubTies && closedBridgeBlank],
  ["Closed months keep the loaded cash", closedCashHeld],
  ["Forecast balance sheet still foots", FC_P.every(bsFoots)],
  ["CapEx starts at the last 12 closed months of GL CapEx ÷ revenue", capexAtStart],
  ["CapEx follows forecast revenue", capexFollowsRevenue],
  ["CapEx follows its lever and the balance sheet foots", capexFollowsLever],
  ["12 months ending September run October to September", twelve.from === "2025-10" && twelve.capex === 240 && twelve.revenue === 12000 && twelve.pct === 2],
  ["A missing actual month is named, and a forecast row does not fill it", gapHint],
  ["NB 150% changes Dec ARR", nb.arr !== base.arr],
  ["NB 150% changes Dec cash", nb.cash !== base.cash],
  ["HC +8 Jul R&D hires changes Jul R&D line", rd.rd !== base.rd],
  ["HC +8 Jul R&D hires changes Dec cash", rd.cash !== base.cash],
  ["Headcount plan at defaults equals loaded heads every month", headsMatch],
  ["Headcount plan at defaults adds no payroll adjustment", defaultAdj === 0],
  ["Open reqs tie to the loaded headcount plan", fcHcReqPlanGaps().length === 0],
  ["A September implementation fee flows into September revenue", sepImplDelta > 100000 && Math.abs(sepRevDelta - sepImplDelta) < 1],
];

console.log("Baseline Dec cash:", fmt(base.cash), "loaded:", fmt(loadedDecCash), "Dec ARR:", fmt(base.arr), "Jul R&D:", fmt(base.rd));
console.log("NB 150%     Dec cash:", fmt(nb.cash), "Dec ARR:", fmt(nb.arr));
console.log("HC R&D+8    Dec cash:", fmt(rd.cash), "Jul R&D:", fmt(rd.rd));
console.log("Plan heads by month:", ALL_P.map((p) => plan[p] && plan[p].headsTotal).join(","));

let failed = 0;
for (const [label, ok] of checks) {
  console.log(ok ? "PASS" : "FAIL", "-", label);
  if (!ok) failed++;
}

process.exit(failed ? 1 : 0);
