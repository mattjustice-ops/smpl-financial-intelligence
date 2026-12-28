/**
 * Overview pace checks follow the loaded close:
 * closed months through the close vs the remaining forecast months,
 * on a monthly average. Calendar January–June vs July–December is not the forecast window.
 * Run: node frontend/scripts/verify-forecast-overview-halves.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";
import vm from "vm";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const files = ["public/forecast-engine/index.html", "canonical/forecast-engine/index.html"];
const html = readFileSync(path.join(root, files[0]), "utf8");
const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);

check("canonical copy = public copy", readFileSync(path.join(root, files[1]), "utf8") === html);
check("pace windows are not calendar halves", !html.includes("fcCalendarHalfSums") && !html.includes("H2 · Jul–Dec"));
check("risk copy does not freeze Jul–Dec as the forecast window", !html.includes("H2 marketing outruns") && !html.includes("H2 runs ahead of H1"));
check("horizon chrome is not frozen at Jul–Dec", !html.includes("Jan–Jun Actual · Jul–Dec Forecast"));

function extract(name) {
  const start = html.indexOf(`function ${name}(`);
  if (start < 0) return null;
  let depth = 0;
  for (let i = html.indexOf("{", start); i < html.length; i++) {
    if (html[i] === "{") depth++;
    else if (html[i] === "}" && --depth === 0) return html.slice(start, i + 1);
  }
  return null;
}

const names = [
  "fcSumSeries",
  "fcYoyPct",
  "fcMeanSeries",
  "fcMonthRangeLabel",
  "fcCloseWindowSums",
  "runFcHistoryOutlierReview",
  "fcHorizonForClose",
];
const code = names.map(extract);
check("close-window functions present", code.every(Boolean));

if (code.every(Boolean)) {
  const months = Array.from({ length: 12 }, (_, i) => `2026-${String(i + 1).padStart(2, "0")}`);
  const sandbox = {
    ALL_P: months,
    ACT_P: months.slice(0, 9),
    FC_P: months.slice(9),
    MO12: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    CLOSE_MO_IDX: 8,
    getCloseMonth: () => "2026-09",
    getCloseMoLabel: () => "Sep",
    CLOSE_MO_LABEL: "Sep",
    fM: (v) => String(v),
  };
  vm.createContext(sandbox);
  vm.runInContext(
    code.join("\n") +
      "\n;this.fcCloseWindowSums = fcCloseWindowSums; this.fcMonthRangeLabel = fcMonthRangeLabel; this.runFcHistoryOutlierReview = runFcHistoryOutlierReview; this.fcHorizonForClose = fcHorizonForClose;",
    sandbox,
  );

  const series = [10, 10, 10, 10, 10, 10, 10, 10, 10, 20, 20, 20];
  const win = sandbox.fcCloseWindowSums(series);
  check("September close keeps July through September in the closed window", win.closed === 90 && win.closedN === 9);
  check("September close forecasts October through December only", win.forecast === 60 && win.forecastN === 3);
  check("pace uses the monthly average, so nine closed months and three forecast months can compare", win.closedAvg === 10 && win.forecastAvg === 20);
  check("September close labels the forecast window Oct–Dec", sandbox.fcMonthRangeLabel(sandbox.FC_P) === "Oct–Dec");
  check("September close selects the 9 + 3 horizon", sandbox.fcHorizonForClose() === "9p3");

  sandbox.getCloseMonth = () => "2026-08";
  sandbox.CLOSE_MO_IDX = 7;
  const aug = sandbox.fcCloseWindowSums([8, 8, 8, 8, 8, 8, 8, 8, 1, 1, 1, 1]);
  check("August close keeps July and August with the closed months", aug.closed === 64 && aug.forecast === 4);

  const quiet = sandbox.runFcHistoryOutlierReview(
    { range: "Jan–Sep", label: "Jan–Sep · actuals", source: "Jan–Sep · actuals through Sep", n: 9, nn: 10, nb: 10, rev: 10, ebitda: 10, mkt: 10, endArr: 100, endCash: 10 },
    { range: "Oct–Dec", label: "Oct–Dec · forecast", source: "Oct–Dec · forecast", n: 3, nn: 10, nb: 10, rev: 10, ebitda: 10, mkt: 10 },
    { decArr: 100, targetArr: 100 },
    { nnForecastVsClosed: 0, nbForecastVsClosed: 0, revForecastVsClosed: 0, ebitdaForecastVsClosed: 0, mktForecastVsClosed: 0, arrVsPlan: 0, arrFromClose: 0 },
    { minCash: 10, cashFloor: 5, pipelineCoverage: 3, pipelineMin: 2 },
  );
  check("a flat monthly pace is not a high or medium pace risk",
    !quiet.some(f => f.id && f.id.startsWith("pace_") && (f.severity === "high" || f.severity === "medium")));

  const steep = sandbox.runFcHistoryOutlierReview(
    { range: "Jan–Sep", label: "Jan–Sep · actuals", source: "Jan–Sep · actuals through Sep", n: 9, nn: 10, nb: 10, rev: 10, ebitda: 10, mkt: 10, endArr: 100, endCash: 10 },
    { range: "Oct–Dec", label: "Oct–Dec · forecast", source: "Oct–Dec · forecast", n: 3, nn: 16, nb: 16, rev: 16, ebitda: 16, mkt: 16 },
    { decArr: 100, targetArr: 100 },
    { nnForecastVsClosed: 0.6, nbForecastVsClosed: 0.6, revForecastVsClosed: 0.6, ebitdaForecastVsClosed: 0.6, mktForecastVsClosed: 0.6, arrVsPlan: 0, arrFromClose: 0 },
    { minCash: 10, cashFloor: 5, pipelineCoverage: 3, pipelineMin: 2 },
  );
  const revFlag = steep.find(f => f.id === "pace_rev");
  check("a real forecast-versus-close jump still flags",
    revFlag && revFlag.severity === "high" && revFlag.title.indexOf("Oct–Dec forecast runs ahead of Jan–Sep actuals") >= 0);
  check("the flag does not call the forecast window H2",
    revFlag && revFlag.title.indexOf("H2") < 0 && revFlag.detail.indexOf("Jul–Dec") < 0);
}

let failed = 0;
for (const [label, ok] of checks) {
  console.log(ok ? "  ok   " : "  FAIL ", label);
  if (!ok) failed++;
}
if (failed) {
  console.error(`\n${failed} overview close-window check(s) failed`);
  process.exit(1);
}
console.log("\nall overview close-window checks passed");
