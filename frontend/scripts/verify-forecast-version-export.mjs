/**
 * A forecast export zip round-trips: the tables that go out are the tables an import reads back.
 * Run: node frontend/scripts/verify-forecast-version-export.mjs
 */
import { readFileSync } from "fs";
import { createRequire } from "module";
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

const names = ["forecastRowsToCSV", "crc32Bytes", "downloadForecastZip", "readStoredZip", "parseForecastCsv", "forecastTableFromFilename"];
const code = names.map(name => extract(html, name));
if (code.some(fn => !fn)) {
  console.error("missing", names.filter((_, i) => !code[i]));
  process.exit(1);
}

const downloads = [];
const sandbox = {
  HORIZON: { "6p6": { label: "6 + 6" } },
  hz: "6p6",
  getCloseMonth: () => "2026-08",
  TextEncoder: TextEncoder,
  TextDecoder: TextDecoder,
  Blob: class Blob {
    constructor(parts) { this.parts = parts; }
  },
  URL: { createObjectURL: () => "blob:test", revokeObjectURL: () => {} },
  document: {
    createElement: () => ({ click() {} }),
    body: { appendChild() {}, removeChild() {} },
  },
};
vm.createContext(sandbox);
vm.runInContext(code.join("\n") + `
  this.downloadForecastZip = function(tables, vid, name, meta) {
    const encoder = new TextEncoder();
    const files = [];
    Object.entries(tables || {}).forEach(([table, rows]) => {
      if (!rows || !rows.length) return;
      const stem = String(table).replace(/^forecast_/, '');
      files.push({ name: 'Forecast_' + stem + '_' + vid + '.csv', text: forecastRowsToCSV(rows) });
    });
    files.push({
      name: 'forecast_versions_registry.csv',
      text: forecastRowsToCSV([{
        version_id: meta.id, version_name: name, status: meta.status,
        as_of_period: meta.as_of_period, horizon: meta.horizon,
      }]),
    });
    const parts = [];
    files.forEach(file => {
      const nameBytes = encoder.encode(file.name);
      const bytes = encoder.encode(file.text);
      const crc = crc32Bytes(bytes);
      const local = new Uint8Array(30 + nameBytes.length);
      const view = new DataView(local.buffer);
      view.setUint32(0, 0x04034b50, true);
      view.setUint16(4, 20, true);
      view.setUint16(8, 0, true);
      view.setUint32(14, crc, true);
      view.setUint32(18, bytes.length, true);
      view.setUint32(22, bytes.length, true);
      view.setUint16(26, nameBytes.length, true);
      local.set(nameBytes, 30);
      const merged = new Uint8Array(local.length + bytes.length);
      merged.set(local, 0);
      merged.set(bytes, local.length);
      parts.push(merged);
    });
    const all = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let at = 0;
    parts.forEach(p => { all.set(p, at); at += p.length; });
    return all;
  };
  this.readStoredZip = readStoredZip;
  this.parseForecastCsv = parseForecastCsv;
  this.forecastTableFromFilename = forecastTableFromFilename;
`, sandbox);

const tables = {
  forecast_income_statement: [{ period: "2026-09", revenue: "7748405" }],
  forecast_mrr_waterfall: [{ period: "2026-09", new_arr: "1200", note: 'say "hi", then' }],
};
const zip = sandbox.downloadForecastZip(tables, "V1700000000000", "August close", {
  id: "ver-1", status: "draft", as_of_period: "2026-08", horizon: "6 + 6",
});
const unpacked = sandbox.readStoredZip(zip);
const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);
check("canonical forecast page matches public", canonical === html);
check("the footer save updates the draft that is open",
  html.includes("id=\"fcFooterSaveDraftBtn\"") &&
  html.includes("function fcFooterSaveDraft(") &&
  html.includes("saveVersion('draft', { updateOpen: true })"));
check("updating the open draft tells the user it was updated",
  html.includes("Saving updates to \"' + name + '\"") &&
  html.includes("Updated \"' + (draft.version_name || name) + '\". This is the same draft. The board still reads the forecast already in use.") &&
  html.includes("alert(updatedLine)"));
check("save loads the export book before it writes the version",
  html.includes("async function loadForecastExportBook(") &&
  html.includes("function applyForecastExportBook(") &&
  html.includes("book = await loadForecastExportBook(orgId, asOf)"));
check("an open draft saves its own file and does not drop its statements",
  html.includes("function fcDraftSaveTables(") &&
  html.includes("tables = fcDraftSaveTables(ownTables, engineTables, book)") &&
  !html.includes("_fcScreenVersion.statements = false"));
const applySrc = extract(html, "applyForecastExportBook");
const carryMatch = html.match(/const FC_EXPORT_CARRY = (\[[^\]]+\]);/);
vm.runInContext(`
const FC_EXPORT_CARRY = ${carryMatch ? carryMatch[1] : "[]"};
${applySrc}
this.applyForecastExportBook = applyForecastExportBook;
`, sandbox);
const packed = sandbox.applyForecastExportBook(
  {
    forecast_income_statement: [{ revenue: 1 }],
    forecast_marketing_pipeline: [{ marketing_channel: "Content Syndication", mqls: 160 }],
  },
  {
    forecast_opportunities: [{ id: "a" }],
    forecast_income_statement: [{ revenue: 9 }],
    forecast_marketing_pipeline: [{ marketing_channel: "Content Syndication", mqls: 67 }],
    forecast_other: [{ x: 1 }],
  },
);
check("save keeps the engine statements, the GTM marketing pipeline, and the loaded opportunity grain",
  packed.save.forecast_income_statement[0].revenue === 1 &&
  packed.save.forecast_marketing_pipeline[0].mqls === 160 &&
  packed.save.forecast_marketing_pipeline[0].marketing_channel === "Content Syndication" &&
  packed.save.forecast_opportunities[0].id === "a" &&
  packed.save.forecast_other == null);
const peopleBox = { MO12: ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"], getCloseMonth: () => "2026-09" };
vm.createContext(peopleBox);
vm.runInContext(extract(html, "fcPeopleProblems") + "\nthis.run = fcPeopleProblems;", peopleBox);
const person = (id, extra) => ({ employee_id: id, department: "Sales", hire_date: "2025-01-01", termination_date: "", base_salary: 100000, ...extra });
const seats = [["2026-10", 2], ["2026-11", 1]].map(([period, headcount_ending]) => ({ period, department: "Sales", headcount_ending }));
const listed = [person("A"), person("B", { termination_date: "2026-11-30" })];
check("a forecast saves its people, equal to headcount by department",
  html.includes("forecast_employees:forecastEmployeeRows(vid, orgId, asOf)") && peopleBox.run(listed, seats).length === 0 &&
  peopleBox.run(listed.slice(0, 1), seats).some(m => m.startsWith("Oct 2026 Sales: headcount is 2")));
check("a save stops when someone has no annual salary",
  peopleBox.run([listed[0], { ...listed[1], base_salary: "" }], seats).some(m => m.startsWith("1 person has no annual salary: B")));
check("the loaded marketing pipeline does not replace the GTM screen",
  html.includes("const FC_EXPORT_CARRY = ['forecast_opportunities', 'forecast_pipeline_waterfall'];") &&
  !html.includes("'forecast_marketing_pipeline', 'forecast_pipeline_waterfall'"));
{
  const run = { fcCommissionInputs: () => ({ renewals: { "2026-10": { arr: 100, weighted: 95 } } }), getLevers: () => ({ ren_adj: 0.1 }) };
  vm.createContext(run);
  vm.runInContext(["fcIsEstimateLine", "fcOpportunityProblems", "fcRenewingArr"].map(n => extract(html, n)).join("\n")
    + "\nconst FC_ESTIMATE_PREFIX = 'EST-'; Object.assign(this, { fcOpportunityProblems, fcRenewingArr });", run);
  const gap = { opportunity_id: "EST-2026-10-NB", customer_id: null };
  check("only the gap line may have no customer ID",
    run.fcOpportunityProblems([{ opportunity_id: "A", customer_id: "C1" }, gap]).length === 0 &&
    run.fcOpportunityProblems([{ opportunity_id: "B", customer_id: " ", customer_name: "Acme" }, gap])[0].startsWith("1 opportunity has no customer ID: Acme (B)"));
  check("a save checks the opportunities it is about to write",
    html.includes("fcOpportunityProblems(loadedOpps&&loadedOpps.length?loadedOpps:engineTables.forecast_opportunities)"));
  const r = run.fcRenewingArr("2026-10");
  check("renewing ARR is the renewal schedule, and expected uses the renewal lever",
    r.gross === 100 && Math.abs(r.expected - 104.5) < 1e-9 && run.fcRenewingArr("2026-11") === null);
  check("the ARR waterfall's renewal ARR is beginning less contraction and churn",
    html.includes("a.arr_bop-a.arr_cont-a.arr_churn") && html.includes("{renewal_arr:retained(r.arr),"));
}
const draftSave = extract(html, "fcDraftSaveTables");
vm.runInContext(`${draftSave}\nthis.fcDraftSaveTables = fcDraftSaveTables;`, sandbox);
const kept = sandbox.fcDraftSaveTables(
  {
    forecast_income_statement: [{ revenue: 10 }],
    forecast_opportunities: [{ id: "draft-a" }],
    forecast_headcount_plan_upload: [{ name: "kept" }],
    forecast_open_requisitions: [{ id: "kept-req" }],
    forecast_marketing_pipeline: [{ marketing_channel: "Content Syndication", mqls: 67 }],
    forecast_gl_detail: [{ department: "Marketing", gl_account: "Paid Search", forecast_amount: 1 }],
  },
  {
    forecast_income_statement: [{ revenue: 22 }],
    forecast_opportunities: [{ id: "live" }],
    forecast_headcount_plan_upload: [{ name: "this-draft" }],
    forecast_open_requisitions: [{ id: "this-draft-req" }],
    forecast_marketing_pipeline: [{ marketing_channel: "Content Syndication", mqls: 160 }],
    forecast_gl_detail: [{ department: "Marketing", gl_account: "Paid Search", forecast_amount: 120000 }],
  },
  { forecast_opportunities: [{ id: "newest" }], forecast_other: [{ x: 1 }] },
);
check("a draft save carries the newest opportunity import and writes that draft's headcount, GTM MQLs, and GL detail",
  kept.forecast_income_statement[0].revenue === 22 &&
  kept.forecast_opportunities[0].id === "newest" && kept.forecast_other == null &&
  kept.forecast_headcount_plan_upload[0].name === "this-draft" &&
  kept.forecast_open_requisitions[0].id === "this-draft-req" &&
  kept.forecast_marketing_pipeline[0].mqls === 160 &&
  kept.forecast_marketing_pipeline[0].marketing_channel === "Content Syndication" &&
  kept.forecast_gl_detail[0].forecast_amount === 120000);
check("save stores the department and account GL on the version",
  html.includes("const detail=forecastGlDetailRows(vid, orgId, asOf);") && html.includes("forecast_gl_detail:detail,") &&
  html.includes("function forecastGlDetailRows(") &&
  html.includes("function fcGlHasDepartment(") &&
  html.includes("/forecast/versions/gl-book") &&
  html.includes("await loadForecastGlBook()"));
check("save stores revenue, depreciation, interest, tax, and every balance sheet and cash account",
  html.includes("Subscription Revenue") &&
  html.includes("Implementation & Onboarding Revenue") &&
  html.includes("Recurring Services Revenue") &&
  html.includes("account_number: '4000'") &&
  html.includes("account_number: '4100'") &&
  html.includes("account_number: '4200'") &&
  html.includes("account_number: '7000'") &&
  html.includes("account_number: '7100'") &&
  html.includes("account_number: '7200'") &&
  html.includes("function fcExportBalanceSheetGl(") &&
  html.includes("setEnding('1000', cash)") &&
  html.includes("setEnding('1600', oa)") &&
  html.includes("setEnding('1250', dcC)") &&
  html.includes("statement: 'Balance Sheet'"));
check("open months roll the close balance sheet and cash flow by the Forecast GL",
  html.includes("function fcForecastGlStatements(") &&
  html.includes("The reporting copy is not the source") &&
  html.includes("fcForecastGlBookReady()"));
check("save keeps other assets and deferred commissions on the forecast balance sheet",
  html.includes("function fcExportBalanceSheets(") &&
  html.includes("other_assets") &&
  html.includes("deferred_commissions_current") &&
  html.includes("deferred_commissions_noncurrent") &&
  html.includes("exportBs[r.p]||r.bs"));
check("save stores the whole version that is on screen",
  html.includes("plan: fcCapturePlanState()") &&
  html.includes("recSvcPctEdits:") &&
  html.includes("implFeeEdits:") &&
  html.includes("salesReqs:") &&
  html.includes("function fcRestoreDraftPlan(") &&
  html.includes("fcRestoreDraftPlan(levers)"));
check("opening a draft does not keep the previous draft's edits",
  html.includes("function fcResetPlanToLoaded(") &&
  html.includes("fcResetPlanToLoaded()") &&
  html.includes("fcRecSvcPctEdits = {}") &&
  html.includes("fcImplFeeEdits = {}") &&
  html.includes("fcSalesReqState = null") &&
  html.includes("window._fcPlanBeforeScreen = window._fcLivePlan || fcCapturePlanState()"));
check("every version is generated from the ledger and its own saved inputs, counted once",
  html.includes("function fcLedgerIncome(") &&
  html.includes("function fcApplyInUseInputs(") &&
  html.includes("function fcPinSavedHireBase(") &&
  !html.includes("fcPlanSeedDelta") &&
  !html.includes("fcPinPlanSeed"));
check("the headcount comparison uses the same calendar on both sides",
  html.includes("holidays: saved.holidays, holidayRows: saved.holidayRows"));
check("account rows carry the expense type",
  html.includes("expense_type: more.expense_type || ''") &&
  html.includes("account_number: row.account_number, expense_type: row.expense_type,"));
check("a save that does not add up stops",
  html.includes("const problems=fcForecastSaveProblems(engineTables).concat(") &&
  html.indexOf("fcForecastSaveProblems(engineTables)") < html.lastIndexOf("/api/v1/forecast/versions/draft?"));

const monthDetail = [
  ["revenue", "Revenue", "4000", "Subscription Revenue", "Revenue", 300],
  ["cogs", "Support", "5010", "Customer Support Labor COGS", "Labor", 60],
  ["sm", "Marketing", "6300", "Paid Search", "Marketing Programs", 40],
  ["bs", "", "1000", "Cash", "Cash", 200],
].map(([line_type, department, account_number, account_name, expense_type, forecast_amount]) => ({
  period: "2026-10", line_type, department, account_number, account_name, expense_type, forecast_amount,
  account_group: "x", statement: line_type === "bs" ? "Balance Sheet" : "Income Statement",
}));
const monthTables = detail => ({
  forecast_income_statement: [{ period: "2026-10", revenue: 300, cost_of_revenue: 60, sales_and_marketing: 40, net_income: 200 }],
  forecast_cash_flow_statement: [{ period: "2026-10", ending_cash: 200 }],
  forecast_balance_sheet: [{ period: "2026-10", cash: 200, total_assets: 200, total_liabilities_and_equity: 200 }],
  forecast_gl_detail: detail,
});
vm.runInContext(`
var FC_P = ["2026-10"];
var MO12 = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
${extract(html, "fcGlNorm")}
${extract(html, "fcForecastSaveProblems")}
${extract(html, "fcSpreadOver")}
this.fcForecastSaveProblems = fcForecastSaveProblems;
this.fcSpreadOver = fcSpreadOver;
`, sandbox);
check("a month that adds up has nothing to report", sandbox.fcForecastSaveProblems(monthTables(monthDetail)).length === 0);
const short = sandbox.fcForecastSaveProblems(monthTables(monthDetail.map(r => r.line_type === "sm" ? { ...r, forecast_amount: 30 } : r)));
check("a short account names its line", short.some(t => t.includes("Oct 2026 Sales & Marketing: accounts are $10 below")));
const blank = sandbox.fcForecastSaveProblems(monthTables(monthDetail.map(r => r.line_type === "sm" ? { ...r, expense_type: "" } : r)));
check("a blank expense type names its account", blank.length === 1 && blank[0].includes("Marketing Paid Search: no expense type"));
const spread = [{ amount: 75 }, { amount: 25 }];
check("a change to a whole line lands on its accounts by size",
  sandbox.fcSpreadOver(spread, 20) && spread[0]._add === 15 && spread[1]._add === 5 && !sandbox.fcSpreadOver([], 20));
// CapEx and depreciation share the property account. The saved rows keep them apart.
const bookRow = (account_number, amount, department, statement) => ({
  period: "2026-10", account_number, account_name: account_number, amount, department: department || "",
  statement: statement || "Balance Sheet", account_group: "g", expense_type: "e", notes: department ? "depreciation" : "purchase",
});
const capexBox = {
  window: { SMPL_FORECAST_GL_BOOK: {
    gl_rows: [
      bookRow("1500", 160), bookRow("1500", -100, "Balance Sheet Activity"), bookRow("1600", -70, "Balance Sheet Activity"),
      bookRow("1000", -60), bookRow("7000", 100, "G&A", "Income Statement"),
    ],
    close_balances: [{ account_number: "1500", amount: 1000 }, { account_number: "1600", amount: 500 }, { account_number: "1000", amount: 900 }],
  } },
  da: 100,
};
vm.createContext(capexBox);
vm.runInContext(`
var FC_P = ["2026-10"];
function getDisplayIS() { return { da: da }; }
var commissions = { months: {} };
function fcForecastCommissionRoll() { return commissions; }
${html.match(/var FC_CAPITALIZED_TAX=[^;]+;/)[0]}
${["fcGlNorm", "fcIsAccruedCommission", "fcForecastGlBookRows", "fcCloseGlBalances", "fcBsLineAmount", "fcExportBalanceSheetGl"].map(n => extract(html, n)).join("\n")}
this.fcExportBalanceSheetGl = fcExportBalanceSheetGl;
`, capexBox);
const saved = ppe => capexBox.fcExportBalanceSheetGl({ "2026-10": { ppe, other_assets: 430, cash: 840 } });
const part = (rows, acct, tagged) => rows.filter(r => r.account_number === acct && (r.department === "Balance Sheet Activity") === tagged).reduce((t, r) => t + r.amount, 0);
const asLoaded = saved(1065);
check("CapEx is saved before depreciation, and depreciation keeps its own row",
  part(asLoaded, "1500", false) === 165 && part(asLoaded, "1500", true) === -100 &&
  asLoaded.filter(r => r.account_number === "1500").length === 2);
check("an account that is only non-cash has one tagged row",
  part(asLoaded, "1600", true) === -70 && asLoaded.filter(r => r.account_number === "1600").length === 1);
capexBox.da = 120;
const moreDa = saved(1045);
check("the depreciation row follows this version's depreciation expense",
  part(moreDa, "1500", false) === 165 && part(moreDa, "1500", true) === -120);
// A payout delay has its own account, and capitalized payroll tax its own row.
capexBox.commissions = { accruedAccount: "2070", months: { "2026-10": { accruedEnd: 900, capitalizedTax: 40 } } };
capexBox.window.SMPL_FORECAST_GL_BOOK.close_balances.push(
  { account_number: "2070", account_name: "Accrued Commissions", statement: "Balance Sheet", amount: -500 },
  { account_number: "2600", account_name: "Other Liabilities", statement: "Balance Sheet", amount: -1000 },
  { account_number: "1250", account_name: "Deferred Commissions - Current", statement: "Balance Sheet", amount: 300 });
const accrual = capexBox.fcExportBalanceSheetGl({ "2026-10": { ppe: 1045, other_assets: 430, cash: 840, other_liab: 1900, deferred_commissions_current: 450 } });
check("accrued commissions are saved on their account and not again in other liabilities",
  part(accrual, "2070", false) === -400 && part(accrual, "2600", false) === 0);
check("capitalized payroll tax is a marked row inside deferred commissions",
  accrual.filter(r => r.account_number === "1250").map(r => r.amount).sort((a, b) => a - b).join() === "40,110"
  && accrual.some(r => r.account_number === "1250" && r.amount === 40 && r.notes === "Payroll tax capitalized with commissions"));
const property = amount => monthTables(monthDetail.concat([
  { ...monthDetail[3], account_number: "1500", forecast_amount: amount },
  { ...monthDetail[3], account_number: "2000", forecast_amount: -amount },
]));
const withCapex = (amount, capex) => {
  const tables = property(amount);
  tables.forecast_cash_flow_statement[0].capital_expenditures = capex;
  return sandbox.fcForecastSaveProblems(tables);
};
check("a save stops when the property account and the cash flow statement disagree on CapEx",
  withCapex(165, -165).length === 0 && withCapex(65, -165).some(t => t.includes("Oct 2026 CapEx: the property account is $100 below")));
check("showing a draft reads that version's saved levers",
  html.includes("packet.levers"));
const exportRoute = readFileSync(path.join(root, "../backend/app/api/forecast_version_routes.py"), "utf8");
check("the version export returns the levers saved with that draft",
  exportRoute.includes('"levers": version.levers'));
check("zip has the income statement and the registry",
  Object.keys(unpacked).some(n => n.includes("income_statement")) &&
  Object.keys(unpacked).some(n => n.endsWith("forecast_versions_registry.csv")));
const restored = {};
Object.keys(unpacked).forEach(name => {
  const table = sandbox.forecastTableFromFilename(name);
  if (table) restored[table] = sandbox.parseForecastCsv(unpacked[name]);
});
check("import reads the same revenue back",
  restored.forecast_income_statement && restored.forecast_income_statement[0].revenue === "7748405");
check("quoted commas survive the round trip",
  restored.forecast_mrr_waterfall && restored.forecast_mrr_waterfall[0].note === 'say "hi", then');
const registryName = Object.keys(unpacked).find(n => n.endsWith("forecast_versions_registry.csv"));
const registry = sandbox.parseForecastCsv(unpacked[registryName])[0];
check("registry keeps the version name and the close",
  registry.version_name === "August close" && registry.as_of_period === "2026-08");

const vendorBox = { window: { SMPL_FORECAST_GL_BOOK: { cogs_vendors: [
  { department: "Engineering", account_number: "5000", vendor_id: "V1", vendor_name: "AWS", share: 0.75 },
  { department: "Engineering", account_number: "5000", vendor_id: "V2", vendor_name: "Datadog", share: 0.25 },
] } } };
vm.createContext(vendorBox);
vm.runInContext(`${extract(html, "fcVendorSplit")}\nthis.fcVendorSplit = fcVendorSplit;`, vendorBox);
const hosting = vendorBox.fcVendorSplit({ line: "cogs", department: "Engineering", account_number: "5000", amount: 400 });
check("cost of revenue is saved by vendor and still adds to the account",
  hosting.length === 2 && hosting[0].vendor_name === "AWS" && hosting[0].amount === 300 && hosting[1].amount === 100);
check("an account with no vendor stays one row",
  vendorBox.fcVendorSplit({ line: "cogs", department: "Support", account_number: "5010", amount: 50 }).length === 1 &&
  vendorBox.fcVendorSplit({ line: "rd", department: "Engineering", account_number: "5000", amount: 50 }).length === 1);

// Headcount by department. The plan is by group; the rows add back to it after every kind of edit.
const staffBox = {
  window: { SMPLWorkforceGroups: createRequire(import.meta.url)("../public/shared/smpl-workforce-groups.js") },
  FC_P: ["2026-10", "2026-11"],
  FC_HC_DEPTS: [{ key: "sales", srcDepts: ["Sales"] }, { key: "rd", srcDepts: ["Engineering", "Product"] }],
  close: { Sales: 10, Engineering: 6, Product: 2 },
  plan: {}, freeze: {},
  sales: [{ id: "FREQ-1", group: "sales", role: "Account Executive", period: "2026-11", heads: 1, quota: 0 }],
  other: [{ id: "FREQ-2", dept: "Product", period: "2026-10", heads: 1 }],
};
vm.createContext(staffBox);
vm.runInContext(`
function getCloseMonth() { return "2026-09"; }
function fcWfMonthValue(series) { return series == null ? null : series; }
function fcWorkforce() { return {
  heads: close, ramp: { "3": [25, 60, 100] },
  roster: [{ id: "E1", dept: "Sales", role: "Account Executive", quota: 800000, ramp: 3 }],
  year_end_roster: [{ id: "E1", hire: "2024-01-01" }],
}; }
function computeFcHcPlan() { return plan; }
function fcSalesEnsureReqs() { return sales; }
function fcHcOtherEnsureReqs() { return other; }
function fcHcReqOffer(group, level, row) { return { base: (row && row.salary) || 150000, bonus: 0 }; }
var fcHcState = { freeze: freeze };
${["fcHcMapDept", "fcHcAllocateByMix", "fcHcTakeExits", "fcSalesRoleQuota", "fcHeadcountByDepartment", "fcQuotaByDepartment",
  "forecastStamp", "forecastRequisitionRows", "forecastHeadcountRows"].map(n => extract(html, n)).join("\n")}
this.forecastHeadcountRows = forecastHeadcountRows;
`, staffBox);
const month = (hires, rifExits, attrition) => ({ hires, rifExits: rifExits || {}, attrition: attrition || {} });
const staff = (oct, nov) => {
  staffBox.plan = { "2026-10": oct, "2026-11": nov };
  return staffBox.forecastHeadcountRows("v", "o", "2026-09", [
    { period: "2026-10", department: "Engineering", line_type: "rd", expense_type: "Salaries and Wages", forecast_amount: 90 },
    { period: "2026-10", department: "Engineering", line_type: "cogs", expense_type: "Labor", forecast_amount: 10 },
  ]);
};
const on = (rows, p, dept) => rows.find(r => r.period === p && r.department === dept);
const planned = staff(month({ sales: 0, rd: 5 }), month({ sales: 1, rd: 0 }));
check("a requisition goes to its own department and typed hires keep the mix",
  on(planned, "2026-10", "Product").headcount_ending === 3 && on(planned, "2026-10", "Engineering").headcount_ending === 10 &&
  on(planned, "2026-10", "Product").open_requisitions === 1);
check("pay on the row is this version's accounts, cost of revenue included",
  on(planned, "2026-10", "Engineering").monthly_cash_payroll_cost === 100);
check("a new seller adds quota from the start month and ramps",
  on(planned, "2026-10", "Sales").quota_capacity_arr === 800000 && on(planned, "2026-11", "Sales").quota_capacity_arr === 1600000 &&
  on(planned, "2026-11", "Sales").ramped_quota_capacity_arr === 1000000);
const cut = staff(month({ sales: 0, rd: -1 }), month({ sales: 1, rd: 0 }, { rd: 3 }, { rd: 1 }));
check("net exits, layoffs and attrition come off and the next month opens at the last ending",
  ["Engineering", "Product"].reduce((t, d) => t + on(cut, "2026-11", d).headcount_ending, 0) === 3 &&
  cut.filter(r => r.period === "2026-11").every(r => r.headcount_beginning === on(cut, "2026-10", r.department).headcount_ending &&
    r.headcount_beginning + r.new_hires - r.attrition === r.headcount_ending));
sandbox.computeFcHcPlan = () => ({ "2026-10": { headsTotal: 6 } });
check("a save stops when departments do not add to the headcount plan",
  sandbox.fcForecastSaveProblems({ ...monthTables(monthDetail), forecast_headcount_plan_upload: [{ period: "2026-10", headcount_ending: 5 }] })
    .some(t => t.includes("Oct 2026: headcount by department is 5 and the plan is 6")));

let failed = 0;
for (const [label, ok] of checks) {
  console.log(ok ? "  ok   " : "  FAIL ", label);
  if (!ok) failed++;
}
if (failed) {
  console.error(`\n${failed} forecast export check(s) failed`);
  process.exit(1);
}
console.log("\nall forecast export checks passed");
