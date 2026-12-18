/**
 * Overview half comparisons are January–June vs July–December.
 * Closed months are not the first half, and open months are not the second half.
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
check("half sums are not sliced at the close", !html.includes("nn.slice(0, actN)") && !html.includes("nn.slice(actN)"));
check("risk copy does not call actuals H1", !html.includes("H1 actuals") && !html.includes("H2 forecast pace"));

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

const names = ["fcSumSeries", "fcYoyPct", "fcCalendarHalfSums", "fcHalfMixLabel", "runFcHistoryOutlierReview"];
const code = names.map(extract);
check("half functions present", code.every(Boolean));

if (code.every(Boolean)) {
  const sandbox = {
    ALL_P: Array.from({ length: 12 }, (_, i) => `2026-${String(i + 1).padStart(2, "0")}`),
    getCloseMonth: () => "2026-08",
    getCloseMoLabel: () => "Aug",
    CLOSE_MO_LABEL: "Aug",
    fM: (v) => String(v),
  };
  vm.createContext(sandbox);
  vm.runInContext(code.join("\n") +
    "\n;this.fcCalendarHalfSums = fcCalendarHalfSums; this.fcHalfMixLabel = fcHalfMixLabel; this.runFcHistoryOutlierReview = runFcHistoryOutlierReview;", sandbox);

  const flat = sandbox.fcCalendarHalfSums(Array(12).fill(10));
  check("twelve equal months split six and six", flat.h1 === 60 && flat.h2 === 60);
  const frontLoaded = sandbox.fcCalendarHalfSums([8, 8, 8, 8, 8, 8, 8, 8, 1, 1, 1, 1]);
  check("August close does not dump July and August into H1", frontLoaded.h1 === 48 && frontLoaded.h2 === 20);
  check("H1 through June is all actuals when the close is August", sandbox.fcHalfMixLabel(0, 6) === "Jan–Jun · actuals");
  check("H2 names the actual months inside it", sandbox.fcHalfMixLabel(6, 12) === "Jul–Dec · actuals through Aug, then forecast");

  const quiet = sandbox.runFcHistoryOutlierReview(
    { label: "H1 · Jan–Jun", source: "Jan–Jun · actuals", nn: 60, nb: 60, rev: 60, ebitda: 60, mkt: 60, endArr: 100, endCash: 10 },
    { label: "H2 · Jul–Dec", source: "Jul–Dec · forecast", nn: 60, nb: 60, rev: 60, ebitda: 60, mkt: 60 },
    { decArr: 100, targetArr: 100 },
    { nnH2vsH1: 0, nbH2vsH1: 0, revH2vsH1: 0, ebitdaH2vsH1: 0, mktH2vsH1: 0, arrVsPlan: 0, arrFromClose: 0 },
    { minCash: 10, cashFloor: 5, pipelineCoverage: 3, pipelineMin: 2 },
  );
  check("a flat year is not a high or medium pace risk",
    !quiet.some(f => f.id && f.id.startsWith("pace_") && (f.severity === "high" || f.severity === "medium")));

  const steep = sandbox.runFcHistoryOutlierReview(
    { label: "H1 · Jan–Jun", source: "Jan–Jun · actuals", nn: 100, nb: 100, rev: 100, ebitda: 100, mkt: 100, endArr: 100, endCash: 10 },
    { label: "H2 · Jul–Dec", source: "Jul–Dec · forecast", nn: 160, nb: 160, rev: 160, ebitda: 160, mkt: 160 },
    { decArr: 100, targetArr: 100 },
    { nnH2vsH1: 0.6, nbH2vsH1: 0.6, revH2vsH1: 0.6, ebitdaH2vsH1: 0.6, mktH2vsH1: 0.6, arrVsPlan: 0, arrFromClose: 0 },
    { minCash: 10, cashFloor: 5, pipelineCoverage: 3, pipelineMin: 2 },
  );
  const revFlag = steep.find(f => f.id === "pace_rev");
  check("a real half-versus-half jump still flags",
    revFlag && revFlag.severity === "high" && revFlag.title.indexOf("runs ahead of H1") >= 0 && revFlag.title.indexOf("actuals") < 0);
}

let failed = 0;
for (const [label, ok] of checks) {
  console.log(ok ? "  ok   " : "  FAIL ", label);
  if (!ok) failed++;
}
if (failed) {
  console.error(`\n${failed} overview half check(s) failed`);
  process.exit(1);
}
console.log("\nall overview half checks passed");
