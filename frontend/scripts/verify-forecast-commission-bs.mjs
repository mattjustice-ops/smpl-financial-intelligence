/**
 * Forecast balance sheet shows statement deferred commissions and the commission walk.
 * Run: node frontend/scripts/verify-forecast-commission-bs.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";
import vm from "vm";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const files = ["public/forecast-engine/index.html", "canonical/forecast-engine/index.html"];
const html = readFileSync(path.join(root, files[0]), "utf8");
const outlook = readFileSync(path.join(root, "public/shared/smpl-outlook.js"), "utf8");

const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);

check("canonical copy = public copy", readFileSync(path.join(root, files[1]), "utf8") === html);
check("forecast balance sheet shows deferred commissions",
  html.includes("Deferred Commissions — Current")
  && html.includes("Deferred Commissions — Noncurrent")
  && html.includes("key:'deferred_commissions_current'")
  && html.includes("deferred_commissions_current:n(b.deferred_commissions_current)"));
check("forecast balance sheet commissions come from the statements",
  html.includes("function fcCommissionStmtRow(")
  && html.includes("function fcForecastCommissionRoll(")
  && html.includes("Closed months are the GL")
  && html.includes("Forecast deferred commissions stay blank")
  && !html.includes("Loaded commission schedule")
  && !html.includes("do not equal the commission schedule"));
check("forecast months do not fall back to budget",
  outlook.includes('scenario === "Forecast" ? ["Budget"]') === false
  && outlook.includes("A forecast month does not read Budget"));
check("warehouse balance sheet keeps deferred commissions",
  outlook.includes("deferred_commissions_current: row.deferred_commissions_current")
  && outlook.includes("deferred_commissions_noncurrent: row.deferred_commissions_noncurrent"));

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
  "fcCommissionPriorMonth",
  "fcDeferredCommissions",
  "fcCommissionPaid",
  "fcCommissionExpense",
  "fcCommissionStmtRow",
];
const code = names.map(name => extract(html, name));
check("commission helpers are present", code.every(Boolean));

const sandbox = {
  fcCommissionTax: () => null, fcHcRates: () => ({ taxRate: 0.08, loaded: { taxRate: 0.08 } }),
  isForecastPeriod: (p) => p > "2026-09",
  fcForecastCommissionRoll: () => ({ ready: false, months: {} }),
  fcStatementCommissions: () => null,
  getCloseMonth: () => "2026-09",
  getDisplayBS: (p) => {
    if (p === "2026-08") return { deferred_commissions_current: 1576955.94, deferred_commissions_noncurrent: 3495377.11 };
    if (p === "2026-09") return { deferred_commissions_current: 1594525.75, deferred_commissions_noncurrent: 3508799.33 };
    if (p === "2026-10") return { deferred_commissions_current: 1614193.08, deferred_commissions_noncurrent: 3552427.74 };
    return null;
  },
  getDisplayCFS: (p) => (p === "2026-09" ? { chg_dc: -30992.03 } : p === "2026-10" ? { chg_dc: -63295.74 } : null),
  window: {
    SMPL_CASH_BRIDGE: {
      Actual: { "2026-09": { commission: 350897.69 } },
      Forecast: { "2026-10": { commission: 188999.94 } },
    },
    SMPL_OUTLOOK_PAYLOAD: {
      COMMISSION_EXPENSE: {
        Actual: { "2026-09": 319905.66 },
        Forecast: { "2026-10": 125704.20 },
      },
    },
  },
};
vm.createContext(sandbox);
vm.runInContext(code.join("\n"), sandbox);

const september = sandbox.fcCommissionStmtRow("2026-09");
const october = sandbox.fcCommissionStmtRow("2026-10");
const july = sandbox.fcCommissionStmtRow("2026-07");
check("September ending deferred commissions equal the balance sheet",
  september && Math.abs(september.dcEnd - (1594525.75 + 3508799.33)) < 0.02);
check("September paid equals expense plus the increase in deferred commissions",
  september && september.cashGap === 0);
check("October stays blank until the engine roll opens on the close",
  october
  && october.payouts == null
  && october.expense == null
  && october.dcEnd != null);
sandbox.fcStatementCommissions = () => ({ sales: 190559.25, cs: 129346.41 });
const split = sandbox.fcCommissionStmtRow("2026-09");
check("a closed month splits Sales and Customer Success from the GL and foots",
  Math.abs(split.paidSales + split.paidCs - split.payouts) < 0.02 && split.dcGap === 0 && split.glGap === 0
  && Math.abs(split.capitalized - 221551.28) < 0.02 && split.earnedNb === undefined);
check("a month with no statement commissions stays blank", july == null);

// Forecast commissions follow the loaded comp plan, by team, into the accounts the statements use.
const near = (a, b) => Math.abs(a - b) < 0.01;
const plan = (type, rate, over = {}) => ({ plan_id: type, opportunity_type: type, base_commission_rate: rate, amortization_months: 60, capitalize: true, effective_from: null, ...over });
const inputs = {
  opening: { complete: true, runoff: [{ period: "2026-10", amortization: 1000 }, { period: "2026-11", amortization: 900 }] },
  plan_schedule: [plan("new_business", 0.1), plan("expansion", 0.06), plan("renewal", 0.0026, { capitalize: false, amortization_months: 0 })],
  // Payout history is not the rate.
  rates: { new_business: { rate: 0.15 }, expansion: { rate: 0.078 } },
  renewals: { "2026-10": { weighted: 1000000 }, "2026-11": { weighted: 2000000 } },
  missing: [],
};
const book = { "2026-10": { "sm|Sales|Sales Commissions": 500, "sm|Customer Success|Sales Commissions": 2600, "sm|Sales|Travel": 70 }, "2026-11": { "sm|Sales|Sales Commissions": 600 } };
const engine = {
  _fcCommissionRoll: null, inputs, levers: { ren_adj: 0 }, FC_P: ["2026-10", "2026-11"],
  fcCommissionInputs: () => engine.inputs, fcCloseDeferredCommissions: () => 50000, getLevers: () => engine.levers,
  fcCommissionArr: () => engine.arr, fM: v => "$" + v, arr: { arr_nb: 600000, arr_exp: 100000, arr_react: 200000, arr_bop: 90000000 },
  fcHcMapDept: (d) => (d === "Customer Success" ? "cs" : "sales"), fcForecastGlBookReady: () => true, fcForecastGlBook: (p) => book[p], isForecastPeriod: (p) => p > "2026-09",
  fcHcRates: () => engine.rates, rates: { taxRate: null, loaded: { taxRate: null } },
};
vm.createContext(engine);
vm.runInContext("var window = globalThis;" + readFileSync(path.join(root, "public/shared/smpl-commission-policy.js"), "utf8"), engine);
vm.runInContext(["fcPlSplitKey", "fcCommissionPlan", "fcCommissionReturns", "fcForecastCommissionRoll", "fcCommissionPlanHtml", "fcCommissionAccounts", "fcWithPlanCommissions", "fcCommissionExpenseDelta", "fcApplyCommissionCFS", "fcGlNorm", "fcClassifyBsLine", "fcCommissionTax", "fcLedgerCommissionPaid", "fcCommissionTaxDelta"].map(n => extract(html, n)).join("\n"), engine);
const rerun = (change) => { engine.inputs = { ...inputs, ...change }; engine._fcCommissionRoll = null; return engine.fcForecastCommissionRoll(); };
let roll = rerun({});
check("Sales is past deals plus this forecast's deals at the plan rate",
  near(roll.months["2026-10"].sales, 1000 + 66000 / 60) && near(roll.months["2026-11"].sales, 900 + 2 * 66000 / 60));
check("Customer Success is the renewal rate on the ARR renewing that month", near(roll.months["2026-10"].cs, 2600) && near(roll.months["2026-11"].cs, 5200));
check("paid equals expense plus the increase in deferred commissions",
  Object.values(roll.months).every(m => near(m.paid - m.expense - (m.ending - m.beginning), 0)));
const first = roll.months["2026-10"];
check("earned is split by deal type and team, and past and new deals make the amortization",
  near(first.earnedNb, 60000) && near(first.earnedExp, 6000) && near(first.earnedReact, 0) && near(first.earnedCs, 2600)
  && near(first.past + first.fresh, first.amort) && near(first.earnedNb + first.earnedExp + first.earnedCs, first.paid));
const detail = engine.fcWithPlanCommissions("2026-10", book["2026-10"]);
check("the commission accounts carry the plan and no other account moves",
  near(detail["sm|Sales|Sales Commissions"], 2100) && near(detail["sm|Customer Success|Sales Commissions"], 2600) && detail["sm|Sales|Travel"] === 70);
check("a team with no commission account in the ledger still gets its amount",
  near(engine.fcWithPlanCommissions("2026-11", book["2026-11"])["sm|Customer Success|Sales Commissions"], 5200));
check("the statements move by the same amount as the accounts", near(engine.fcCommissionExpenseDelta("2026-10"), 2100 + 2600 - 3100));
// Run the cash flow itself: a field missing from the commission months reads as no cash, not as an error.
const flow = engine.fcApplyCommissionCFS("2026-10", { beg_cash: 1000000, ni: 500, chg_dc: -300, cfo: 200, net_change: 200, end_cash: 1000200 });
const dNi = -(2100 + 2600 - 3100), dDc = (first.beginning - first.ending) + 300;
check("the cash flow carries the change in deferred commissions and cash still foots",
  Object.values(flow).every(v => typeof v !== "number" || Number.isFinite(v)) && near(flow.chg_dc, first.beginning - first.ending)
  && near(flow.ni, 500 + dNi) && near(flow.cfo, 200 + dNi + dDc) && near(flow.end_cash, 1000200 + dNi + dDc) && near(flow.end_cash - flow.beg_cash, flow.net_change));
// Payroll tax on commissions: the policy rate on what this forecast pays, in the Sales payroll tax account.
engine.SMPL_FORECAST_GL_BOOK = { gl_rows: [
  { period: "2026-10", statement: "Balance Sheet", expense_type: "Deferred Commissions", amount: 900 },
  { period: "2026-10", statement: "Balance Sheet", expense_type: "Deferred Commissions Noncurrent", amount: 1000 },
  { period: "2026-10", statement: "Balance Sheet", expense_type: "Cash", amount: -5000 },
  { period: "2026-11", statement: "Balance Sheet", expense_type: "Deferred Commissions", amount: 7 },
] };
engine.rates = { taxRate: 0.08, loaded: { taxRate: 0.08 } };
const ledgerTax = 0.08 * (3100 + 1900);
const taxed = engine.fcWithPlanCommissions("2026-10", { ...book["2026-10"], "sm|Sales|Payroll Taxes": 1000 + ledgerTax, "sm|Customer Success|Payroll Taxes": 300 });
check("Sales payroll taxes carry the rate on the commissions this forecast pays, not the ledger's",
  near(taxed["sm|Sales|Payroll Taxes"], 1000 + 0.08 * first.paid) && taxed["sm|Customer Success|Payroll Taxes"] === 300 && near(engine.fcCommissionTax("2026-10", 0.08), 0.08 * first.paid));
check("the statements move by the commission and its payroll tax",
  near(engine.fcCommissionExpenseDelta("2026-10"), 2100 + 2600 - 3100 + 0.08 * first.paid - ledgerTax));
engine.rates = { taxRate: 0.09, loaded: { taxRate: 0.08 } };
check("a rate typed on Headcount is not counted twice", near(engine.fcCommissionTaxDelta("2026-10"), 0.08 * first.paid - ledgerTax));
engine.rates = { taxRate: null, loaded: { taxRate: null } };
check("no payroll tax rate moves nothing", engine.fcCommissionTaxDelta("2026-10") === 0 && engine.fcCommissionTax("2026-10", null) === null);
const readers = ["fcApplyCommissionCFS", "fcApplyCommissionBS", "fcApplyCommissionIS", "fcCommissionExpenseDelta", "fcWithPlanCommissions", "fcCommissionStmtRow"];
const read = readers.flatMap(n => [...extract(html, n).matchAll(/\bmonth\.([A-Za-z]+)/g)].map(m => m[1]));
check("every commission month field the statements read exists", read.length > 10 && read.every(k => Number.isFinite(first[k])));
roll = rerun({ plan_schedule: [...inputs.plan_schedule, plan("new_business", 0.12, { effective_from: "2026-11" })] });
check("new terms apply from their start month",
  near(roll.months["2026-10"].capitalized, 66000) && near(roll.months["2026-11"].capitalized, 78000));
roll = rerun({ plan_schedule: inputs.plan_schedule.map(r => ({ ...r, effective_from: "2026-11" })) });
check("a month no plan covers is named and the ledger amount stands",
  !roll.ready && /no new business commission plan covers 2026-10/.test(roll.missing[0])
  && engine.fcWithPlanCommissions("2026-10", book["2026-10"]) === book["2026-10"] && engine.fcCommissionExpenseDelta("2026-10") === 0);
roll = rerun({ renewals: { "2026-10": { weighted: 1000000 } } });
check("missing renewing ARR is named, not estimated", !roll.ready && /renewing ARR is not loaded for 2026-11/.test(roll.missing[0]));
check("the income statement and the P&L commission row open the commissions table",
  html.split("originTag('Commissions'").length === 3 && html.includes("scrollTo: 'comm-rf'") && html.includes("scrollTo:'comm-rf'"));
// The definitions are the budget's: the same onboarding answers, the same shares, one table.
const answered = {
  policy: { answers: { "7.14": "capitalized", "7.15": "60", "7.16": "60", "7.17": "expensed", "7.18": "month_of_booking", "7.19": "expensed", "7.20": "comp_tool" } },
  returns: {
    answers: { "7.21": "above_prior_arr", "7.22": "above_prior_arr", "7.23": "new_business_rate", "7.24": "above_prior_level" },
    history: { source: "customer_arr_history", from: "2023-12", to: "2026-09", reactivation: { count: 45, with_departure: 45, above_baseline_share: 0.12 }, expansion: { above_prior_level_share: 0.95 } },
  },
  plan_schedule: inputs.plan_schedule.map(r => ({ ...r, loaded_at: "2026-10-16" })),
};
roll = rerun(answered);
check("reactivation and expansion earn commission on the share onboarding says",
  near(roll.months["2026-10"].capitalized, (600000 + 200000 * 0.12) * 0.1 + 100000 * 0.95 * 0.06)
  && near(roll.months["2026-10"].earnedReact, 2400) && near(roll.months["2026-10"].reactArr, 24000) && near(roll.months["2026-10"].expArr, 95000) && near(roll.months["2026-10"].nbArr, 600000));
const table = engine.fcCommissionPlanHtml();
check("the balance sheet shows the budget's policy table",
  ["7.14", "7.15 / 7.16", "7.17", "7.18", "7.19", "7.20", "7.21 / 7.22", "7.23", "7.24", "History behind the shares"].every(q => table.includes(q))
  && table.includes("12.00% of reactivation ARR at the new business rate") && table.includes("95.00% of expansion ARR"));
check("the comp plan rates and import day are on the table", table.includes("imported 2026-10-16") && table.includes("<td>10.00%</td>") && table.includes("<td>0.26%</td>"));
engine.arr = { ...engine.arr, arr_react: null };
roll = rerun(answered);
check("missing reactivation ARR is named", !roll.ready && /reactivation ARR is not loaded for 2026-10/.test(roll.missing[0]));
const keys = engine.SMPLCommissionPolicy.rollRows(null).filter(r => r.key).map(r => r.key);
const fills = (source, name) => keys.filter(k => !new RegExp(`\\b${k}\\b`).test(extract(source, name)));
const budget = readFileSync(path.join(root, "public/budget-engine/index.html"), "utf8");
check("the budget fills every row of the table", fills(budget, "commissionRowValues").length === 0);
check("the forecast fills every row of the table", fills(html, "fcCommissionStmtRow").length === 0);
check("both engines put payroll tax on commissions in Sales payroll taxes",
  /const payrollTax = [^;]*d\.key === 'sales' \? commissionMonths\[p\]\.taxExpensed/.test(budget) && !budget.includes("comm_tax")
  && /const payrollTax = [^;]*d\.key === 'sales' \? fcCommissionTax\(p, rates\.taxRate\)/.test(html));
check("both engines read the one definition file",
  [html, budget].every(s => s.includes("/shared/smpl-commission-policy.js") && s.includes("SMPLCommissionPolicy.returnsPolicy(") && s.includes("SMPLCommissionPolicy.tableHtml(") && s.includes("SMPLCommissionPolicy.rollRows(") && s.includes("SMPLCommissionPolicy.checksHtml(") && !/function returnsPolicy\(/.test(s)));
check("the comp plan loads before the forecast is drawn and before a save",
  html.includes("Promise.all([loadForecastGlBook(), loadForecastCommissionInputs()])") && html.includes("The comp plan did not load, so nothing was saved."));

let failed = 0;
for (const [label, ok] of checks) {
  console.log(ok ? "  ok   " : "  FAIL ", label);
  if (!ok) failed++;
}
if (failed) {
  console.error(`\n${failed} forecast commission balance sheet check(s) failed`);
  process.exit(1);
}
console.log("\nall forecast commission balance sheet checks passed");
