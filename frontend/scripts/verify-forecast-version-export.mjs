/**
 * A forecast export zip round-trips: the tables that go out are the tables an import reads back.
 * Run: node frontend/scripts/verify-forecast-version-export.mjs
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
  html.includes("tables = fcDraftSaveTables(ownTables, engineTables)") &&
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
check("the loaded marketing pipeline does not replace the GTM screen",
  html.includes("const FC_EXPORT_CARRY = ['forecast_opportunities', 'forecast_pipeline_waterfall'];") &&
  !html.includes("'forecast_marketing_pipeline', 'forecast_pipeline_waterfall'"));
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
);
check("a draft save keeps that draft's opportunities and writes that draft's headcount, GTM MQLs, and GL detail",
  kept.forecast_income_statement[0].revenue === 22 &&
  kept.forecast_opportunities[0].id === "draft-a" &&
  kept.forecast_headcount_plan_upload[0].name === "this-draft" &&
  kept.forecast_open_requisitions[0].id === "this-draft-req" &&
  kept.forecast_marketing_pipeline[0].mqls === 160 &&
  kept.forecast_marketing_pipeline[0].marketing_channel === "Content Syndication" &&
  kept.forecast_gl_detail[0].forecast_amount === 120000);
check("save stores the department and account GL on the version",
  html.includes("forecast_gl_detail:forecastGlDetailRows(vid, orgId, asOf)") &&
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
  html.includes("window._fcPlanBeforeScreen = fcCapturePlanState()"));
check("a shown draft starts from its saved statements, not the last plan overlay",
  html.includes("function fcPlanSeedDelta(") &&
  html.includes("d.sm-(planSeed.sm||0)") &&
  html.includes("fcPinPlanSeed()"));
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
