/**
 * Open forecast months roll the close by Forecast GL activity.
 * Run: node frontend/scripts/verify-forecast-engine-gl-statements.mjs
 */
import { readFileSync, existsSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";
import vm from "vm";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const files = ["public/forecast-engine/index.html", "canonical/forecast-engine/index.html"];
const html = readFileSync(path.join(root, files[0]), "utf8");
const canonical = readFileSync(path.join(root, files[1]), "utf8");

const checks = [];
const check = (label, ok) => checks.push([label, !!ok]);

check("canonical copy = public copy", canonical === html);
check("open months read the Forecast GL roll",
  html.includes("function fcForecastGlStatements(")
  && html.includes("The reporting copy is not the source")
  && html.includes("fcForecastGlBookReady()")
  && html.includes("_src:'forecast_gl'"));
check("open months do not build the balance sheet from the reporting copy",
  html.includes("exportBs&&exportBs[p]?Object.assign({},exportBs[p])")
  && html.includes("rolled&&rolled.bs[p]?Object.assign({},rolled.bs[p]):null")
  && html.includes("function fcCashFlowFromExportGl("));
check("cash flow months keep the prior ending cash",
  html.includes("row=fcApplyCommissionCFS(p, row)")
  && html.includes("prev_end=row.end_cash!=null?row.end_cash:end"));
check("save writes the cash flow rebuilt from the export GL",
  html.includes("function fcCashFlowFromExportGl(")
  && html.includes("forecast_gl_export")
  && html.includes("const gl=typeof fcCashFlowFromExportGl==='function'?fcCashFlowFromExportGl():null"));
check("cash flow shows other non-cash, other liabilities, and other assets",
  html.includes("key:'other_non_cash'")
  && html.includes("key:'chg_ol'")
  && html.includes("key:'chg_oa'"));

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
  "fcGlNorm",
  "fcForecastGlBookReady",
  "fcClassifyBsLine",
  "fcClassifyPlLine",
  "fcGlIncomeMonth",
  "fcFootDisplayBs",
  "fcForecastGlStatements",
];
const code = names.map((name) => extract(html, name));
check("roll helpers are present", code.every(Boolean));

const fixturePath = path.join(root, "scripts/_tmp_gl_book.json");
const fixture = existsSync(fixturePath)
  ? JSON.parse(readFileSync(fixturePath, "utf8"))
  : {
      close_equity: 1100,
      close_balances: [
        { account_number: "1000", account_name: "Cash", statement: "Balance Sheet", account_group: "Cash", expense_type: "Cash", amount: 1000 },
        { account_number: "1600", account_name: "Other Assets", statement: "Balance Sheet", account_group: "Other Assets", expense_type: "Other Assets", amount: 200 },
        { account_number: "2000", account_name: "Accounts Payable", statement: "Balance Sheet", account_group: "AP", expense_type: "AP", amount: -100 },
        { account_number: "3000", account_name: "Paid in Capital", statement: "Balance Sheet", account_group: "Equity", expense_type: "Equity", amount: -1100 },
      ],
      gl_rows: [
        { period: "2026-10", statement: "Income Statement", statement_category: "Revenue", account_group: "Revenue", department: "Revenue", amount: -50 },
        { period: "2026-10", statement: "Income Statement", statement_category: "Operating Expense", account_group: "G&A", department: "G&A", amount: 20 },
        { period: "2026-10", statement: "Balance Sheet", account_number: "1000", account_name: "Cash", account_group: "Cash", expense_type: "Cash", department: "", amount: 35 },
        { period: "2026-10", statement: "Balance Sheet", account_number: "1600", account_name: "Other Assets", account_group: "Other Assets", expense_type: "Other Assets", department: "Balance Sheet Activity", amount: -5 },
        { period: "2026-10", statement: "Balance Sheet", account_number: "2000", account_name: "Accounts Payable", account_group: "AP", expense_type: "AP", department: "", amount: 0 },
        { period: "2026-11", statement: "Income Statement", statement_category: "Revenue", account_group: "Revenue", department: "Revenue", amount: -40 },
        { period: "2026-11", statement: "Income Statement", statement_category: "Operating Expense", account_group: "G&A", department: "G&A", amount: 10 },
        { period: "2026-11", statement: "Balance Sheet", account_number: "1000", account_name: "Cash", account_group: "Cash", expense_type: "Cash", department: "", amount: 35 },
        { period: "2026-11", statement: "Balance Sheet", account_number: "1600", account_name: "Other Assets", account_group: "Other Assets", expense_type: "Other Assets", department: "Balance Sheet Activity", amount: -5 },
      ],
    };

const sandbox = {
  window: {},
  FC_P: existsSync(fixturePath) ? ["2026-10", "2026-11", "2026-12"] : ["2026-10", "2026-11"],
  getCloseMonth: () => "2026-09",
  getOutlookBS: () => ({ equity: fixture.close_equity, cash: fixture.close_cash }),
  invalidateCfsChain: () => {},
};
sandbox.window = sandbox;
sandbox.window.SMPL_FORECAST_GL_BOOK = {
  gl_rows: fixture.gl_rows,
  close_balances: fixture.close_balances,
};
vm.createContext(sandbox);
vm.runInContext(`var _fcGlStmtCache=null;\n${code.join("\n")}\nthis.fcForecastGlStatements=fcForecastGlStatements; this.fcFootDisplayBs=fcFootDisplayBs;`, sandbox);

const rolled = sandbox.fcForecastGlStatements();
check("roll builds October through December", !!(rolled && rolled.bs["2026-10"] && rolled.cfs["2026-10"]));

if (rolled) {
  const oct = rolled.bs["2026-10"];
  const nov = rolled.bs["2026-11"];
  const octCf = rolled.cfs["2026-10"];
  const novCf = rolled.cfs["2026-11"];
  const foot = (bs) => Math.abs(bs.total_assets - (bs.total_liab + bs.equity)) < 1;
  check("October other assets stay on the roll", oct.other_assets > 1);
  const shown = (bs) => sandbox.fcFootDisplayBs(bs);
  check("October balance sheet foots", foot(shown(oct)));
  check("November balance sheet foots", !nov || foot(shown(nov)));
  check("October cash flow ends at balance sheet cash", Math.abs(octCf.end_cash - oct.cash) < 1);
  check("November begins at October ending cash", !novCf || Math.abs(novCf.beg_cash - octCf.end_cash) < 1);
  check("October investing is not an other-assets write-off", Math.abs(octCf.chg_oa) < 1 && octCf.cfi <= 0);
  if (existsSync(fixturePath)) {
    check("October other assets stay near the close balance", oct.other_assets > 2000000);
    check("October investing is the capital expenditure", Math.abs(octCf.cfi + 163846.9) < 1);
    check("December balance sheet foots", foot(rolled.bs["2026-12"]));
    check("December begins at November ending cash", Math.abs(rolled.cfs["2026-12"].beg_cash - novCf.end_cash) < 1);
  }
}

let failed = 0;
for (const [label, ok] of checks) {
  console.log(ok ? "  ok   " : "  FAIL ", label);
  if (!ok) failed++;
}
if (failed) {
  console.error(`\n${failed} forecast GL statement check(s) failed`);
  process.exit(1);
}
console.log("\nall forecast GL statement checks passed");
