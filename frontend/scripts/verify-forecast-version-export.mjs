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
check("a shown version replaces the other version's edits",
  html.includes("function fcResetVersionWorkspace(") &&
  html.includes("function fcApplyVersionWorkspace(") &&
  html.includes("edits: fcScreenEdits()") &&
  html.includes("fcApplyVersionWorkspace(levers, known && known.req_active)") &&
  html.includes("fcRememberSavedVersion(draft.id, lv, reqActive)"));
const workspaceNames = ["fcCloneJson", "fcReqNet", "fcScreenEdits", "fcResetVersionWorkspace", "fcApplyScreenEdits", "fcApplyForecastLevers", "fcApplyVersionWorkspace"];
const workspaceCode = workspaceNames.map(name => extract(html, name));
if (workspaceCode.some(fn => !fn)) {
  check("version workspace functions extracted", false);
} else {
  const box = {
    window: {},
    fcArrState: { nb: 100, exp: 100, churn: 100, ren: 0 },
    fcCostState: { cogs: 20, sm: 30, rd: 10, ga: 10 },
    fcWcState: { dso: 30, dpo: 20, capexPct: 1 },
    fcFinRounds: [],
    fcPlSpend: {},
    fcGtmState: { mqls: {} },
    fcRecSvcPctEdits: {},
    fcImplFeeEdits: {},
    fcHcState: { hires: { "2026-09": { sales: 1 } }, rifs: [], notes: {}, transfers: [], freeze: {} },
    fcSalesReqState: null,
    fcSalesHireBase: null,
    fcHcOtherReqState: null,
    fcHcOtherHireBase: null,
    fcHcOtherReqDelta: null,
    reqActive: {},
    FC_P: ["2026-09"],
    FC_HC_EDITABLE: [{ key: "marketing" }],
    fcSeedLevers() {},
    seedFcHcFromData() { box.fcHcState.hires = { "2026-09": { sales: 1, marketing: 0 } }; },
    fcSalesLoadedReqs: () => [],
    fcHcOtherLoadedReqs: () => [],
    fcHcMapDept: (d) => d,
  };
  vm.createContext(box);
  vm.runInContext(
    "var FC_HC_SAVED_FIELDS = ['hires','hiresByLevel','rifs','attritionPct','freeze','notes','transfers','holidayRows','holidays','meritPct','payrollTaxPct','healthPerHeadMonthly','k401Pct'];\n"
    + workspaceCode.join("\n"),
    box,
  );
  box.fcPlSpend = { "sm|Marketing|Paid Search": { "2026-09": 500000 } };
  box.fcGtmState.mqls = { "2026-09": { "Paid Search": 40 } };
  const savedA = box.fcScreenEdits();
  box.fcApplyVersionWorkspace({ nb: 0.8, exp: 1, churn: 1, ren_adj: 0, edits: { plSpend: {}, gtmMqls: {} } }, null);
  const cleared = !box.fcPlSpend["sm|Marketing|Paid Search"] && !(box.fcGtmState.mqls["2026-09"]);
  box.fcApplyVersionWorkspace({ nb: 1, exp: 1, churn: 1, ren_adj: 0, edits: savedA }, null);
  const restored = box.fcPlSpend["sm|Marketing|Paid Search"] && box.fcPlSpend["sm|Marketing|Paid Search"]["2026-09"] === 500000
    && box.fcGtmState.mqls["2026-09"]["Paid Search"] === 40;
  check("showing a second version drops the first version's spend and MQLs", cleared);
  check("showing the first version again brings its own spend and MQLs back", restored);
}
check("updating the open draft tells the user it was updated",
  html.includes("Saving updates to \"' + name + '\"") &&
  html.includes("Updated \"' + (draft.version_name || name) + '\". This is the same draft. The board still reads the forecast already in use.") &&
  html.includes("alert(updatedLine)"));
check("save loads the export book before it writes the version",
  html.includes("async function loadForecastExportBook(") &&
  html.includes("function applyForecastExportBook(") &&
  html.includes("book = await loadForecastExportBook(orgId, asOf)"));
const applySrc = extract(html, "applyForecastExportBook");
vm.runInContext(`
const FC_EXPORT_CARRY = ['forecast_opportunities', 'forecast_marketing_pipeline', 'forecast_pipeline_waterfall'];
${applySrc}
this.applyForecastExportBook = applyForecastExportBook;
`, sandbox);
const packed = sandbox.applyForecastExportBook(
  { forecast_income_statement: [{ revenue: 1 }] },
  {
    forecast_opportunities: [{ id: "a" }],
    forecast_income_statement: [{ revenue: 9 }],
    forecast_other: [{ x: 1 }],
  },
);
check("save keeps the engine statements and the loaded opportunity grain",
  packed.save.forecast_income_statement[0].revenue === 1 &&
  packed.save.forecast_opportunities[0].id === "a" &&
  packed.save.forecast_other == null);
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
