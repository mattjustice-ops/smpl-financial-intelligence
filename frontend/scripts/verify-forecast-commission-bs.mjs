/**
 * Forecast balance sheet shows loaded deferred commissions and the loaded commissions earned.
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
check("forecast balance sheet shows the loaded commissions earned",
  html.includes("function fcCommissionMonth(")
  && html.includes("Commissions earned")
  && html.includes("This screen does not recalculate commissions from bookings")
  && html.includes("p>getCloseMonth()?'Forecast':'Actual'"));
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

const names = ["fcCommissionMonth", "fcCommissionPlanEarned", "fcCommissionStmtRow"];
const code = names.map(name => extract(html, name));
check("commission helpers are present", code.every(Boolean));

const sandbox = {
  getCloseMonth: () => "2026-09",
  window: {
    SMPL_OUTLOOK_PAYLOAD: {
      COMMISSION: {
        Actual: {
          schedule: {
            "2026-06": {
              earned: 100,
              plans: { "PLAN-AE-NEW": { label: "New business", earned: 100 } },
            },
          },
          rollforward: { "2026-06": { ending: 3560931.20, payouts: 144869.07 } },
        },
        Forecast: {
          schedule: {
            "2026-10": {
              earned: 188999.94,
              plans: {
                "PLAN-AE-NEW": { label: "New business", earned: 142474.28 },
                "PLAN-AM-EXP": { label: "Expansion", earned: 34705.69 },
                "PLAN-RENEWAL": { label: "Renewal", earned: 11819.97 },
              },
            },
          },
          rollforward: {
            "2026-10": {
              beginning: 3759176.89,
              capitalized: 177179.97,
              amortization: 113884.23,
              ending: 3822472.63,
              current: 1266980.34,
              noncurrent: 2555492.29,
              payouts: 188999.94,
              payroll_tax: 15120,
              expensed: 11819.97,
            },
          },
        },
      },
    },
  },
};
vm.createContext(sandbox);
vm.runInContext(code.join("\n"), sandbox);

const june = sandbox.fcCommissionStmtRow("2026-06");
const july = sandbox.fcCommissionStmtRow("2026-07");
const october = sandbox.fcCommissionStmtRow("2026-10");
check("June reads the actual schedule", june && june.earned === 100 && june.ending === 3560931.20);
check("July stays blank when the actual schedule has no row", july == null);
check("October reads the forecast schedule",
  october
  && october.nb === 142474.28
  && october.exp === 34705.69
  && october.ren === 11819.97
  && october.earned === 188999.94
  && october.payouts === 188999.94
  && october.ending === 3822472.63);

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
