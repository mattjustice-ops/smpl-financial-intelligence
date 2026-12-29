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
  isForecastPeriod: (p) => p > "2026-09",
  fcForecastCommissionRoll: () => ({ ready: false, tied: false, months: {} }),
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
  september && Math.abs(september.ending - (1594525.75 + 3508799.33)) < 0.02);
check("September paid equals expense plus the increase in deferred commissions",
  september && Math.abs(september.tie) < 0.02);
check("October stays blank until the engine roll opens on the close",
  october
  && october.paid == null
  && october.expensed == null
  && october.ending != null);
check("a month with no statement commissions stays blank", july == null);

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
