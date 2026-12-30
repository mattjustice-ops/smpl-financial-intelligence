/**
 * Open forecasts work from the newest opportunity import. A locked forecast keeps its own. The change since the
 * last forecast is matched by opportunity ID and adds to the difference in weighted ARR.
 * Run: node frontend/scripts/verify-forecast-newest-opportunities.mjs
 */
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import vm from "vm";

const pub = path.join(path.dirname(fileURLToPath(import.meta.url)), "../public");
const html = fs.readFileSync(path.join(pub, "forecast-engine/index.html"), "utf8").replace(/\r\n/g, "\n");
const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);
const extract = (name) => {
  const start = html.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(name);
  let depth = 0;
  for (let i = html.indexOf("{", html.indexOf(")", start)); i < html.length; i++) {
    if (html[i] === "{") depth++;
    else if (html[i] === "}" && --depth === 0) return html.slice(start, i + 1);
  }
  throw new Error(name);
};
const book = (rows) => {
  const out = {};
  rows.forEach(([p, type, id, weighted, outcome]) => {
    const b = ((out[p] = out[p] || {})[type] = out[p][type] || { weighted: 0, deals: [] });
    if (outcome !== "lost") b.weighted += weighted;
    b.deals.push({ id, customer: "C-" + id, weighted, outcome: outcome || "open" });
  });
  return out;
};
const NB = "New Business", CH = "Churn";
const saved = book([["2026-10", NB, "keep", 100], ["2026-10", NB, "moves", 50], ["2026-10", CH, "bigger", 20], ["2026-11", NB, "gone", 30], ["2026-11", NB, "early", 40]]);
const newest = book([["2026-10", NB, "keep", 100], ["2026-10", NB, "fresh", 70], ["2026-10", CH, "bigger", 60], ["2026-11", NB, "moves", 50]]);
const box = {
  FC_P: ["2026-10", "2026-11"], MO12: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
  FC_ARR_EVENTS: [{ key: "nb", type: NB }, { key: "churn", type: CH, neg: true }],
  SRC: { opp_pipeline: { ...book([["2026-09", NB, "early", 40, "won"]]), ...saved }, pipeline_book: { "2026-09": { end: 1 }, "2026-10": { created: 5 } } },
  getCloseMonth: () => "2026-09", invalidateCfsChain: () => {},
  fM: (v) => "$" + v, _resultsCache: {}, _fcPlCache: {}, _fcRevBridge: {}, _fcFinFx: {}, _fcCommissionRoll: {},
};
box.window = box;
vm.createContext(box);
vm.runInContext(["fcPipelineSource", "fcUsePipeline", "fcKeepLoadedPipeline", "fcArrOppWeighted", "fcDraftOppsUnchanged", "fcPipelineChange", "fcDayLabel", "fcPipelineSourceText", "fcPipelineChangeCard"].map(extract).join("\n"), box);

const nb = (p) => box.fcArrOppWeighted(NB, p);
box.fcKeepLoadedPipeline();
box._fcInUseVersion = { pipeline: { opp_pipeline: saved, pipeline_book: {} } };
check("with no import nothing is compared and the loaded opportunities stay", box.fcPipelineChange() === null && nb("2026-10") === 150);
box._fcNewestImport = { opp_pipeline: newest, pipeline_book: { "2026-10": { created: 9 } }, snapshot_date: "2026-12-28" };
box.fcUsePipeline();
check("an open forecast works from the newest import", nb("2026-10") === 170 && box.SRC.pipeline_book["2026-10"].created === 9);
check("closed months keep their closed deals", nb("2026-09") === 40 && box.SRC.pipeline_book["2026-09"].end === 1);
check("the screen names the import and its date", box.fcPipelineSourceText() === "Opportunities from the newest import, Dec 28, 2026");

const change = box.fcPipelineChange();
const find = (p, id) => change[p].find((d) => d.id === id);
check("an opportunity both forecasts have is not listed", !find("2026-10", "keep"));
check("a new opportunity is new, and first", change["2026-10"][0].id === "fresh" && change["2026-10"][0].change === "New");
check("a moved opportunity is not counted as new", find("2026-10", "moves").change === "Moved to Nov" && find("2026-11", "moves").change === "Moved in from Oct");
check("a changed amount shows before and now", find("2026-10", "bigger").before === 20 && find("2026-10", "bigger").now === 60);
check("one that left says where it went", find("2026-11", "gone").change === "No longer in the pipeline" && find("2026-11", "early").change === "Closed in Sep");
const total = (b, p, t) => (b[p] && b[p][t] ? b[p][t].weighted : 0);
check("the change adds to the difference in weighted ARR", box.FC_P.every((p) => [NB, CH].every((t) =>
  Math.abs(change[p].filter((d) => d.type === t).reduce((s, d) => s + d.now - d.before, 0) - (total(newest, p, t) - total(saved, p, t))) < 0.01)));
check("the month card counts new apart from moved and changed", box.fcPipelineChangeCard("2026-10").includes("1 new, $70. 2 moved or changed."));
check("a closed month has no card", box.fcPipelineChangeCard("2026-09") === "");

box._fcScreenVersion = { status: "final", pipeline: { opp_pipeline: saved, pipeline_book: {} } };
box.fcUsePipeline();
check("a locked forecast keeps its own opportunities and is not compared", nb("2026-10") === 150 && box.fcPipelineChange() === null);
box.fcUsePipeline(true);
check("a new save from a locked forecast is built on the newest import", nb("2026-10") === 170);
box._fcScreenVersion = { status: "draft", pipeline: { opp_pipeline: saved, pipeline_book: {} } };
box.fcUsePipeline();
check("a draft moves to the newest import and its saved ARR is worked out again", nb("2026-10") === 170 && box.fcDraftOppsUnchanged() === false);
box._fcScreenVersion.pipeline.opp_pipeline = newest;
check("a draft already on the newest import keeps its saved ARR", box.fcDraftOppsUnchanged() === true);

const failed = checks.filter(([, ok]) => !ok);
checks.forEach(([label, ok]) => console.log((ok ? "PASS " : "FAIL ") + label));
if (failed.length) process.exit(1);
console.log(`${checks.length} checks passed`);
