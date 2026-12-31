/**
 * Regression: DOM provenance helpers + client A–F runTieOut / HTML report / advisory gate.
 * Run from frontend/: node scripts/verify-provenance-tieout.mjs
 */
import fs from "fs";
import path from "path";
import vm from "vm";
import { fileURLToPath } from "url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const provPath = path.join(__dirname, "../public/shared/smpl-provenance.js");
const code = fs.readFileSync(provPath, "utf8");

const fakeEls = [];
function makeEl(attrs) {
  const a = Object.assign({}, attrs || {});
  const el = {
    attributes: a,
    getAttribute(k) {
      return a[k] != null ? a[k] : null;
    },
    setAttribute(k, v) {
      a[k] = String(v);
    },
    classList: { contains: () => false },
    parentNode: null,
    nextSibling: null,
    querySelector() {
      return null;
    },
    querySelectorAll() {
      return [];
    },
  };
  fakeEls.push(el);
  return el;
}

const kpiVal = makeEl({});
const kpiLbl = {
  textContent: "Ending ARR",
  getAttribute: () => null,
  setAttribute: () => {},
};
const kpi = {
  querySelector(sel) {
    if (sel === ".kpi-lbl") return kpiLbl;
    if (sel === ".kpi-val") return kpiVal;
    return null;
  },
};

const sandbox = {
  console,
  document: {
    body: {
      classList: {
        _on: false,
        toggle(name) {
          this._on = !this._on;
          return this._on;
        },
        remove() {
          this._on = false;
        },
        add() {
          this._on = true;
        },
      },
      appendChild() {},
      removeChild() {},
    },
    readyState: "complete",
    addEventListener() {},
    createElement() {
      return {
        href: "",
        download: "",
        click() {},
        style: {},
      };
    },
    querySelectorAll(sel) {
      if (sel === ".kpi") return [kpi];
      if (sel === "[data-metric]") return kpiVal.getAttribute("data-metric") ? [kpiVal] : [];
      if (sel === "[data-source]") return kpiVal.getAttribute("data-source") ? [kpiVal] : [];
      if (sel === ".smpl-audit-tag") return [];
      return [];
    },
  },
  Blob: class Blob {
    constructor(parts) {
      this.size = parts.reduce((n, p) => n + String(p).length, 0);
    }
  },
  URL: {
    createObjectURL() {
      return "blob:test";
    },
    revokeObjectURL() {},
  },
  addEventListener() {},
  window: null,
};
sandbox.window = sandbox;
sandbox.globalThis = sandbox;
sandbox.global = sandbox;
vm.runInNewContext(code, sandbox);

const P = sandbox.SMPLProvenance;
if (!P) {
  console.error("FAIL  SMPLProvenance not exported");
  process.exit(1);
}

let failed = 0;
function check(label, ok, detail) {
  console.log((ok ? "OK  " : "FAIL") + "  " + label + (detail ? ": " + detail : ""));
  if (!ok) failed++;
}

check("runTieOut alias", typeof sandbox.runTieOut === "function");

const attr = P.attrString("ending_arr", "2026-06");
check(
  "attrString ending_arr",
  attr.includes('data-source="arr_waterfall.ending_arr"') && attr.includes('data-period="2026-06"'),
  attr.slice(0, 120),
);

const gm = P.attrString("gross_margin_pct");
check("attrString COMPUTED gm", gm.includes("COMPUTED:gross_profit_div_revenue"), gm.slice(0, 100));

P.ingestOutlook({
  _sources: {
    "ts.Actual.is.2026-06.revenue": {
      source_type: "WAREHOUSE",
      table: "income_statement",
      column: "revenue",
      period: "2026-06",
      path: "ts.Actual.is.2026-06.revenue",
    },
  },
});
const fromPayload = P.attrString("revenue", "2026-06");
check(
  "prefers payload _sources",
  fromPayload.includes("income_statement.revenue"),
  fromPayload.slice(0, 120),
);

const n = P.annotateDom(sandbox.document);
check("annotateDom tags kpi-val", n >= 1 && kpiVal.getAttribute("data-source") === "arr_waterfall.ending_arr");

// Aligned TS ↔ SRC + WF + identities → pass
sandbox.SMPL_CLOSE_MONTH = "2026-06";
sandbox.SMPL_ARR_WATERFALL = {
  Beginning: [1000, 1135],
  "New Business": [100, 0],
  Expansion: [50, 0],
  Reactivation: [0, 0],
  Contraction: [-10, 0],
  Churn: [-5, 0],
  Ending: [1135, 1135],
};
sandbox.SMPL_OUTLOOK_PAYLOAD = {
  meta: { close_month: "2026-06" },
  TS_DATA: {
    Actual: {
      is: {
        "2026-06": {
          revenue: 1000,
          cogs: 200,
          gross_profit: 800,
          sm: 300,
          rd: 200,
          ga: 100,
          ebitda: 200,
          net_income: 150,
        },
      },
      bs: { "2026-06": { cash: 5000, ar: 100, deferred_rev: 50 } },
      cfs: {
        "2026-05": { ending_cash: 4000, beginning_cash: 3500, cfo: 500 },
        "2026-06": {
          beginning_cash: 4000,
          ending_cash: 5000,
          cfo: 1000,
          net_income: 150,
          da: 50,
          sbc: 20,
          chg_ar: 400,
          chg_dr: 300,
          chg_ap: 100,
          chg_prepaids: -20,
        },
      },
    },
    Forecast: {
      is: { "2026-07": { revenue: 1200, gross_profit: 900, ebitda: 250, net_income: 200 } },
      cfs: { "2026-07": { beginning_cash: 5000, ending_cash: 5200 } },
    },
  },
  SRC: {
    actuals: {
      "2026-06": {
        revenue: 1000,
        cogs: 200,
        gross_profit: 800,
        sm: 300,
        rd: 200,
        ga: 100,
        ebitda: 200,
        net_income: 150,
        cash: 5000,
        ar: 100,
        deferred_rev: 50,
        ending_cash: 5000,
        beginning_cash: 4000,
        cfo: 1000,
        arr_nb: 100,
        arr_exp: 50,
        arr_react: 0,
        arr_cont: -10,
        arr_churn: -5,
        arr_nn: 135,
        arr_bop: 1000,
        arr_eop: 1135,
      },
    },
  },
  baseline_engine: {
    "2026-07": {
      arr: { arr_bop: 1135, arr_eop: 14400 },
      is: { revenue: 1200, gross_profit: 900, ebitda: 250, net_income: 200 },
      cfs: { beg_cash: 5000, end_cash: 5200 },
    },
  },
};
sandbox.SMPL_LIVE_OUTLOOK = true;

// Forecast F4 cash miss → soft after close, not hard FAIL.
// Retired C5 (revenue ≈ arr_eop/12): ARR/12 is MRR proxy, not recognized revenue.
sandbox.SMPL_OUTLOOK_PAYLOAD.baseline_engine["2026-07"].arr.arr_eop = 999999;
sandbox.SMPL_OUTLOOK_PAYLOAD.TS_DATA.Forecast.cfs["2026-07"].beginning_cash = null;
const softFc = P.runTieOut();
check(
  "forecast F4 soft after close (no ARR/12 C5)",
  softFc.passed === true &&
    !(softFc.soft || []).some((s) => s.includes("arr_eop/12")) &&
    !(softFc.checksRun || []).includes("C5") &&
    (softFc.soft || []).some((s) => s.includes("F4") || s.includes("beg_cash")),
  JSON.stringify({ failures: softFc.failures, soft: softFc.soft, checksRun: softFc.checksRun }),
);

// Restore aligned forecast cash for pass fixture
sandbox.SMPL_OUTLOOK_PAYLOAD.baseline_engine["2026-07"].arr.arr_eop = 14400;
sandbox.SMPL_OUTLOOK_PAYLOAD.TS_DATA.Forecast.cfs["2026-07"].beginning_cash = 5000;

const pass = P.runTieOut();
check("runTieOut aligned pass", pass.passed === true, JSON.stringify(pass.failures));
check(
  "runTieOut scope client-A-F",
  pass.scope === "client-A-F" && (pass.checksRun || []).includes("C1"),
  JSON.stringify(pass.checksRun),
);
const html = P.renderTieOutReportHtml(pass);
check(
  "HTML tie-out report",
  typeof html === "string" && html.includes("Client Data Tie-Out Report") && html.includes("PASS"),
);

// A4/A5 are close-year-only. The waterfall is a single 12-month table indexed 0-11,
// so a prior-year month has no counterpart in it. Before the year guard, every 2024/2025
// month tied out against the same-numbered month of the close year and failed by the
// entire growth gap — 96 false failures on a real June-2026 close.
{
  const savedPayload = sandbox.SMPL_OUTLOOK_PAYLOAD;
  const savedWf = sandbox.SMPL_ARR_WATERFALL;

  // Clean 12-month close-year chain: +135 net new every month from a 1000 open.
  const beg = [];
  const end = [];
  for (let i = 0; i < 12; i++) {
    beg.push(1000 + i * 135);
    end.push(1000 + (i + 1) * 135);
  }
  const fill = (v) => Array(12).fill(v);
  sandbox.SMPL_ARR_WATERFALL = {
    Beginning: beg,
    "New Business": fill(100),
    Expansion: fill(50),
    Reactivation: fill(0),
    Contraction: fill(-10),
    Churn: fill(-5),
    Ending: end,
  };
  const arrRow = (bop, nn, eop) => ({
    arr_nb: nn - 35,
    arr_exp: 50,
    arr_react: 0,
    arr_cont: -10,
    arr_churn: -5,
    arr_nn: nn,
    arr_bop: bop,
    arr_eop: eop,
  });
  sandbox.SMPL_OUTLOOK_PAYLOAD = {
    meta: { close_month: "2026-06" },
    TS_DATA: { Actual: {}, Forecast: {} },
    SRC: {
      actuals: {
        // Prior year, on a totally different ARR scale — as real 2024/2025 history is.
        "2025-06": arrRow(500, 135, 635),
        // Close year, June = waterfall index 5.
        "2026-06": arrRow(beg[5], 135, end[5]),
      },
    },
  };

  const yearScoped = P.runTieOut();
  const priorYearFails = (yearScoped.failures || []).filter((f) => f.includes("2025-"));
  check(
    "A4/A5 skip prior-year months (no cross-year waterfall compare)",
    priorYearFails.length === 0,
    priorYearFails.slice(0, 3).join(" | ") || "none",
  );
  check(
    "A4/A5 still run on the close year",
    (yearScoped.checksRun || []).includes("A4") && (yearScoped.checksRun || []).includes("A5"),
    JSON.stringify(yearScoped.checksRun),
  );

  // And they still catch a genuine close-year break.
  sandbox.SMPL_OUTLOOK_PAYLOAD.SRC.actuals["2026-06"] = arrRow(beg[5], 135, end[5] + 500);
  const realBreak = P.runTieOut();
  check(
    "A4 catches a real close-year waterfall mismatch",
    (realBreak.failures || []).some((f) => f.includes("[A4]") && f.includes("2026-06")),
    (realBreak.failures || []).find((f) => f.includes("[A4]")) || "no A4 failure",
  );

  sandbox.SMPL_OUTLOOK_PAYLOAD = savedPayload;
  sandbox.SMPL_ARR_WATERFALL = savedWf;
}

// June 2026 operating cash includes other non-cash, deferred commissions, and
// other liabilities. The calculated CFO foots once those lines are in the sum.
// A revenue chart rounded to one decimal is the same revenue, not a second number.
{
  const savedPayload = sandbox.SMPL_OUTLOOK_PAYLOAD;
  const savedRev = sandbox.REV_ACT;
  sandbox.REV_ACT = [6.9, 7, 7.1, 7.21, 7.3, 7.4];
  sandbox.SMPL_OUTLOOK_PAYLOAD = {
    meta: { close_month: "2026-06" },
    TS_DATA: {
      Actual: {
        is: {
          "2026-06": {
            revenue: 7396112.93,
            cogs: 0,
            gross_profit: 7396112.93,
            sm: 0,
            rd: 0,
            ga: 0,
            ebitda: 7396112.93,
            net_income: -196474.93,
          },
        },
        cfs: {
          "2026-06": {
            beginning_cash: 29450099.79,
            ending_cash: 30000000,
            cfo: 683218.74,
            net_income: -196474.93,
            da: 96568.53,
            sbc: 427583.34,
            other_non_cash: 69876.64,
            chg_ar: 506827.28,
            chg_dr: -693752.51,
            chg_ap: 491313.19,
            chg_prepaids: 347095.2,
            chg_deferred_commissions: -89061.65,
            chg_other_liab: -276756.35,
          },
        },
      },
      Forecast: {},
    },
    SRC: { actuals: {} },
  };
  const cfoTie = P.runTieOut();
  const b5 = (cfoTie.failures || []).filter((f) => f.includes("[B5]"));
  check("B5 uses the calculated operating lines", b5.length === 0, b5.join(" | "));
  const softRev = (cfoTie.soft || []).filter((s) => s.includes("C3-disp"));
  check("rounded revenue chart is not a tie error", softRev.length === 0, softRev.join(" | "));

  sandbox.SMPL_OUTLOOK_PAYLOAD.TS_DATA.Actual.cfs["2026-06"].cfo = 683218.74 - 69876.64;
  const miss = P.runTieOut();
  check(
    "B5 still fails when operating cash omits a line",
    (miss.failures || []).some((f) => f.includes("[B5]") && f.includes("2026-06")),
    (miss.failures || []).find((f) => f.includes("[B5]")) || "no B5 failure",
  );

  sandbox.SMPL_OUTLOOK_PAYLOAD = savedPayload;
  if (savedRev === undefined) delete sandbox.REV_ACT;
  else sandbox.REV_ACT = savedRev;
}

// Deferred revenue: opens on the prior ending, foots, and ends on the balance sheet.
{
  const savedPayload = sandbox.SMPL_OUTLOOK_PAYLOAD;
  const month = (beginning, billings, recognized, ending) => ({ beginning, billings, recognized, ending });
  const run = (book, books) => {
    sandbox.SMPL_OUTLOOK_PAYLOAD = {
      ...savedPayload,
      SRC: { actuals: { "2026-05": { deferred_rev: books[0] }, "2026-06": { deferred_rev: books[1] } } },
      TS_DATA: { Actual: {}, Forecast: {} },
      DEFERRED_REVENUE: book,
    };
    return (P.runTieOut().failures || []).filter((f) => /\[A[789]\]/.test(f));
  };
  const good = { "2026-05": month(100, 50, 30, 120), "2026-06": month(120, 60, 40, 140), "2026-07": month(0, 0, 0, 999) };
  check("deferred revenue that rolls passes", run(good, [120, 140]).length === 0, run(good, [120, 140]).join(" | "));
  const gap = run({ ...good, "2026-06": month(130, 60, 40, 150) }, [120, 150]);
  check("deferred revenue that does not carry forward fails", gap.length === 1 && gap[0].includes("[A7]"), gap.join(" | "));
  const twice = run({ ...good, "2026-06": month(120, 120, 40, 200) }, [120, 140]);
  check("billings counted twice fail against the balance sheet", twice.length === 1 && twice[0].includes("[A9]"), twice.join(" | "));
  const foot = run({ ...good, "2026-06": month(120, 70, 40, 140) }, [120, 140]);
  check("a schedule that does not add up fails", foot.length === 1 && foot[0].includes("[A8]"), foot.join(" | "));
  sandbox.SMPL_OUTLOOK_PAYLOAD = savedPayload;
}

// Divergence > $1 on actuals → fail scoring
sandbox.SMPL_OUTLOOK_PAYLOAD.SRC.actuals["2026-06"].revenue = 1050;
const fail = P.runTieOut();
check("runTieOut miss fails", fail.passed === false && fail.failures.some((f) => f.includes("revenue")));
check(
  "HTML report on fail is WARN advisory",
  (P.getLastTieOutHtml() || "").includes("WARN") && !(P.getLastTieOutHtml() || "").includes("BLOCKED —"),
);

const gateLive = P.gatePublish({ closeMonth: "2026-06", downloadReport: false });
check(
  "gatePublish live FAIL is advisory (not blocked)",
  gateLive.blocked === false && gateLive.ok === true && gateLive.status === "WARN" && gateLive.advisory === true,
  JSON.stringify({ blocked: gateLive.blocked, ok: gateLive.ok, status: gateLive.status }),
);
check("gatePublish attaches reportHtml", typeof gateLive.reportHtml === "string" && gateLive.reportHtml.length > 50);

sandbox.SMPL_LIVE_OUTLOOK = false;
const gateDemo = P.gatePublish({ closeMonth: "2026-06", downloadReport: false });
check("gatePublish demo FAIL warns only", gateDemo.blocked === false && gateDemo.ok === true);

const gateForce = P.gatePublish({ closeMonth: "2026-06", downloadReport: false, forceBlock: true });
check(
  "gatePublish forceBlock still hard-blocks",
  gateForce.blocked === true && gateForce.ok === false,
);

if (failed) {
  console.error("\n" + failed + " check(s) failed");
  process.exit(1);
}
console.log("\nAll provenance / tie-out checks passed");
