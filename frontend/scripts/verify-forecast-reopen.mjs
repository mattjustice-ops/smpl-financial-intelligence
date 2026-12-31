/**
 * A reopened forecast starts from the base ledger and base requisitions, so its saved edits count once.
 * Run: node frontend/scripts/verify-forecast-reopen.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";
import vm from "vm";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const html = readFileSync(path.join(root, "public/forecast-engine/index.html"), "utf8");
const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);
check("canonical copy = public copy", readFileSync(path.join(root, "canonical/forecast-engine/index.html"), "utf8") === html);

function extract(name) {
  const start = html.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`missing ${name}`);
  let depth = 0;
  for (let i = html.indexOf("{", start); i < html.length; i++) {
    if (html[i] === "{") depth++;
    else if (html[i] === "}" && --depth === 0) return html.slice(start, i + 1);
  }
  throw new Error(`unclosed ${name}`);
}

const req = (id, dept, start) => ({ id, dept, start, role: "Role", level: "L4", region: "West", salary: null });
const baseReqs = [req("R-1", "Engineering", "2026-10"), req("R-2", "Product", "2026-11"), req("R-3", "Sales", "2026-11")];
const sandbox = {
  FC_P: ["2026-10", "2026-11"],
  FC_HC_EDITABLE: [{ key: "mkt" }, { key: "rd" }, { key: "ga" }],
  FC_PL_LINES: [],
  fcHcOtherReqState: null,
  fcHcState: null,
  atDefault: true,
  isForecastPeriod: (p) => p > "2026-09",
  getCloseMonth: () => "2026-09",
  getOutlookIS: () => null,
  fcHcMapDept: (d) => ({ Engineering: "rd", Product: "rd", Marketing: "mkt", Sales: "sales" }[d] || null),
  fcWorkforce: () => ({ reqs: [] }),
  fcSalesEnsureReqs: () => [{ id: "R-3" }],
  fcArrAtDefault: () => sandbox.atDefault,
  fcForecastCommissionRoll: () => ({ months: { "2026-10": { expense: 8000, expNewExp: 7000, expRen: 1000, taxedPaid: 10000 }, "2026-11": null } }),
  fcHcRates: () => ({ taxRate: 0.08, loaded: { taxRate: 0.08 } }),
  window: {
    SMPLOutlook: {
      getWarehouseGlOpex: () => ({ "rd|Engineering|Cloud": 131000 }),
      getCombinedTsRow: () => ({ "cogs|Engineering|Hosting": 1497504 }),
    },
    SMPL_FORECAST_GL_BOOK: {
      gl_rows: [{}], close_balances: [{}], open_reqs: baseReqs,
      gl_opex: { "2026-10": { "rd|Engineering|Cloud": 283965 } },
      gl_cogs: { "2026-10": { "cogs|Engineering|Hosting": 1452603 } },
    },
  },
};
vm.createContext(sandbox);
vm.runInContext(["fcGlNorm", "fcForecastGlBookReady", "fcForecastGlBook", "fcPlSplitKey", "fcGlHasDepartment", "fcGlOpexBase", "fcGlCogsDetail", "fcBaseReqs",
  "fcHcOtherLoadedReqs", "fcHcOtherEnsureReqs", "fcHcOtherNet", "fcSavedReqListIsMissing", "fcReqActiveFrom", "fcCommissionAccounts", "fcWithPlanCommissions", "fcCommissionExpenseDelta", "fcCommissionTax", "fcLedgerCapitalizedTax", "fcLedgerCommissionAccrued", "fcLedgerCommissionPaid", "fcCommissionTaxDelta"]
  .map(extract).join("\n"), sandbox);

check("an open month's operating expense starts from the base ledger, not the loaded version",
  sandbox.fcGlOpexBase("2026-10").detail["rd|Engineering|Cloud"] === 283965);
check("an open month's cost of revenue starts from the base ledger",
  sandbox.fcGlCogsDetail("2026-10")["cogs|Engineering|Hosting"] === 1452603);
check("a closed month still reads the loaded actuals",
  sandbox.fcGlOpexBase("2026-09").detail["rd|Engineering|Cloud"] === 131000);
check("requisitions come from the base forecast", sandbox.fcBaseReqs().length === 3);
check("no other reader takes requisitions from the loaded version",
  html.split("fcWorkforce().reqs").length === 2);

sandbox.fcHcState = { hires: { "2026-10": { rd: 1 }, "2026-11": { rd: 1 } } };
sandbox.fcHcOtherReqState = [];
check("an empty saved list beside every base hire was never read", sandbox.fcSavedReqListIsMissing() === true);
sandbox.fcHcState = { hires: { "2026-10": { rd: 0 }, "2026-11": { rd: 0 } } };
check("an empty saved list with its hires removed stays empty", sandbox.fcSavedReqListIsMissing() === false);
sandbox.fcHcState = { hires: { "2026-10": { rd: 1 }, "2026-11": { rd: 0 } } };
sandbox.fcHcOtherReqState = [{ id: "R-1", dept: "Engineering", period: "2026-10", heads: 1 }];
check("a saved list with rows is kept", sandbox.fcSavedReqListIsMissing() === false);
sandbox.fcHcOtherReqState = null;
const active = sandbox.fcReqActiveFrom({ "R-3": false });
check("a requisition the version did not record is on, and its saved switch is kept",
  active["R-1"] === true && active["R-2"] === true && active["R-3"] === false);

check("a ledger with no commissions takes the whole comp plan amount and its payroll tax", sandbox.fcCommissionExpenseDelta("2026-10") === 8800);
check("a month the comp plan does not cover adds nothing", sandbox.fcCommissionExpenseDelta("2026-11") === 0);

// The commission change reaches net income once and does not move tax.
vm.runInContext(["tieIsNiToCfs", "fcApplyCommissionIS", "getDisplayIS"].map(extract).join("\n"), Object.assign(sandbox, {
  fcScreenStmt: () => null,
  enrichForecastIS: (x) => x,
  fcApplyPlanOverlayIS: (x) => x,
  fcApplyFinancingIS: (x) => x,
  getOutlookIS: () => ({ sm: 100000, total_opex: 100000, ebitda: 900000, pretax: 900000, tax: 200000, net_income: 700000 }),
  getDisplayCFS: () => ({ ni: 691200 }),
}));
const is = sandbox.getDisplayIS("2026-10");
check("net income carries the commission change and its payroll tax once", is.net_income === 691200 && is.sm === 108800);
check("the commission change does not move tax", is.tax === 200000);

// SQLs and opportunities created are saved with the version, from the base forecast file.
vm.runInContext(["fcBaseFunnel", "forecastMarketingPipelineRows"].map(extract).join("\n"), Object.assign(sandbox, {
  fcGtmMqlChannels: () => [{ key: "Direct", label: "Direct" }, { key: "Webinar", label: "Webinar" }],
  fcGtmAllocate: () => ({ mqlChannels: { Direct: { mqls: 15, pipe: 262829, won: null, loadedSpend: 22258 }, Webinar: { mqls: 42 } } }),
}));
sandbox.window.SMPL_FORECAST_GL_BOOK.funnel = { "2026-10": { Direct: { sqls: 10, sals: 5, opportunities_created: 3 } } };
const funnel = sandbox.forecastMarketingPipelineRows("V1", "org", "2026-09");
const direct = funnel.find(r => r.period === "2026-10" && r.marketing_channel === "Direct");
const webinar = funnel.find(r => r.period === "2026-10" && r.marketing_channel === "Webinar");
check("a saved version keeps SQLs, SALs and opportunities created", direct.sqls === 10 && direct.sals === 5 && direct.opportunities_created === 3 && direct.mqls === 15);
check("a channel the file has no SQLs for stays blank", webinar.sqls === null && webinar.opportunities_created === null);

let failed = 0;
for (const [label, ok] of checks) {
  console.log(ok ? "  ok   " : "  FAIL ", label);
  if (!ok) failed++;
}
if (failed) {
  console.error(`\n${failed} forecast reopen check(s) failed`);
  process.exit(1);
}
console.log("\nall forecast reopen checks passed");
