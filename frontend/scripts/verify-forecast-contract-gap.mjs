/**
 * Contract events: opportunities plus the estimate still to come equal the goal, and the goal holds.
 * Run: node frontend/scripts/verify-forecast-contract-gap.mjs
 */
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import vm from "vm";

const pub = path.join(path.dirname(fileURLToPath(import.meta.url)), "../public");
const html = fs.readFileSync(path.join(pub, "forecast-engine/index.html"), "utf8").replace(/\r\n/g, "\n");
const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);
const near = (a, b) => Math.abs(a - b) < 0.01;
const extract = (name) => {
  const start = html.indexOf(`function ${name}(`);
  let depth = 0;
  for (let i = html.indexOf("{", html.indexOf(")", start)); i < html.length; i++) {
    if (html[i] === "{") depth++;
    else if (html[i] === "}" && --depth === 0) return html.slice(start, i + 1);
  }
  throw new Error(name);
};

const month = (churn) => ({ arr_bop: 1, arr_nb: 1000000, arr_exp: 500000, arr_react: 0, arr_cont: 20000, arr_churn: churn, arr_eop: 1 });
const box = {
  ALL_P: ["2026-09", "2026-10", "2026-11"],
  SRC: {
    actuals: { "2026-09": { arr_eop: 90000000 } },
    opp_pipeline: Object.fromEntries(["2026-10", "2026-11"].map((p) => [p, {
      "New Business": { weighted: 1000000 }, Expansion: { weighted: 500000 }, Contraction: { weighted: 20000 }, Churn: { weighted: 240000 },
    }])),
  },
  getCloseMonth: () => "2026-09",
  refresh: () => {},
  getForecastARR: (p) => box.fcArrSeriesNow()[p],
};
box.window = box;
// The loaded version already carries a different total. The goal is the base forecast's.
box.SMPL_BASELINE_ENGINE = { "2026-10": { arr: month(900000) }, "2026-11": { arr: month(900000) } };
box.SMPL_FORECAST_GL_BOOK = { arr_goal: { "2026-10": month(480000), "2026-11": month(480000) } };
vm.createContext(box);
vm.runInContext(fs.readFileSync(path.join(pub, "shared/smpl-pipeline.js"), "utf8"), box);
const events = html.slice(html.indexOf("const FC_ARR_EVENTS = ["), html.indexOf("];", html.indexOf("const FC_ARR_EVENTS = [")) + 2);
vm.runInContext("var fcArrState = { nb: 100, exp: 100, churn: 100, ren: 0 }; var fcArrGoals = {};\n" + events.replace("const ", "var ") + "\n"
  + ["fcArrSrc", "fcArrSeriesNow", "fcArrEventScale", "fcArrOppWeighted", "fcArrEvents", "fcNbAttainment", "updateFcArrRemaining", "fcArrGoalCount"].map(extract).join("\n"), box);

const churn = (p = "2026-10") => box.fcArrEvents(p).churn;
const is = (e, opps, remaining, total) => near(e.opps, opps) && near(e.remaining, remaining) && near(e.total, total);
const deal = (amount, p = "2026-10") => { box.SRC.opp_pipeline[p].Churn.weighted += amount; };

check("the goal is the base forecast, not the loaded version", is(churn(), 240000, 240000, 480000));
check("an event its opportunities already cover has nothing remaining", is(box.fcArrEvents("2026-10").nb, 1000000, 0, 1000000));
check("ending ARR carries the total", near(box.fcArrSeriesNow()["2026-10"].arr_eop, 90000000 + 1000000 + 500000 - 20000 - 480000));
deal(100000);
check("a new opportunity lowers the remaining and the total holds", is(churn(), 340000, 140000, 480000));
deal(200000);
check("the total rises only when opportunities pass it", is(churn(), 540000, 0, 540000));
deal(-300000);
box.updateFcArrRemaining("churn", "2026-10", "100");
check("a typed estimate sets the goal for that month only", is(churn(), 240000, 100000, 340000) && is(churn("2026-11"), 240000, 240000, 480000));
deal(60000);
check("a new opportunity lowers a typed estimate too", is(churn(), 300000, 40000, 340000));
deal(-60000);
box.updateFcArrRemaining("churn", "2026-10", "240");
check("typing the base amount clears the edit", box.fcArrGoalCount() === 0 && is(churn(), 240000, 240000, 480000));
box.updateFcArrRemaining("churn", "2026-10", "0");
check("zero is a real amount", is(churn(), 240000, 0, 240000) && box.fcArrGoalCount() === 1);
box.updateFcArrRemaining("churn", "2026-10", "");
check("a blank cell goes back to the base forecast", box.fcArrGoalCount() === 0);
box.updateFcArrRemaining("churn", "2026-09", "50");
check("a closed month cannot be typed", box.fcArrGoalCount() === 0);
box.fcArrState.churn = 150;
check("a slider moves both parts and they still add up", is(churn(), 360000, 360000, 720000));
box.updateFcArrRemaining("churn", "2026-10", "300");
check("the amount typed is the amount shown under a slider", near(churn().remaining, 300000));
box.fcArrState.churn = 100; box.fcArrGoals = {};
box.updateFcArrRemaining("nb", "2026-10", "250");
check("logos and implementation follow the new business total", near(box.fcNbAttainment("2026-10"), 1.25) && near(box.fcNbAttainment("2026-11"), 1));
box.fcArrGoals = {};
check("the loaded forecast itself is not changed by the rule",
  near(box.SMPLPipeline.computeArrSeries(box.ALL_P, "2026-09", box.SMPLPipeline.DEFAULT_LEVERS, box.fcArrSrc()).byPeriod["2026-10"].arr_churn, 480000));
check("typed amounts are saved with the forecast, restored, and compared on an open draft",
  extract("fcCapturePlanState").includes("arrGoals: fcClonePlan(fcArrGoals)")
  && extract("fcApplyPlanState").includes("fcArrGoals = fcClonePlan(plan.arrGoals || {})")
  && extract("fcResetPlanToLoaded").includes("fcArrGoals = {}")
  && extract("fcArrLeversMatchOpenDraft").includes("arrGoals"));
check("an open draft shows its changed ARR", extract("fcScreenStmt").includes("kind !== 'arr' || !fcArrLeversMatchOpenDraft()"));
check("every reader of the ARR model uses the same inputs", html.split("SMPLPipeline.computeArrSeries(").length === 3);

let failed = 0;
for (const [label, ok] of checks) { console.log(ok ? "  ok   " : "  FAIL ", label); if (!ok) failed++; }
if (failed) { console.error(`\n${failed} contract event check(s) failed`); process.exit(1); }
console.log("\nall contract event checks passed");
