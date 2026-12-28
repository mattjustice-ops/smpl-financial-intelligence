/**
 * Forecast and budget engines reopen on the version last shown or saved there.
 * Run: node frontend/scripts/verify-engine-screen-version.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const forecastFiles = ["public/forecast-engine/index.html", "canonical/forecast-engine/index.html"];
const budget = readFileSync(path.join(root, "public/budget-engine/index.html"), "utf8");

function must(source, needle, label) {
  if (!source.includes(needle)) {
    console.error("missing", label, needle);
    process.exit(1);
  }
}

for (const rel of forecastFiles) {
  const html = readFileSync(path.join(root, rel), "utf8");
  must(html, "smpl.forecastEngine.screen.", rel + " memory key");
  must(html, "fcRememberScreen(orgId, String(id))", rel + " show remembers");
  must(html, "fcRememberScreen(orgId, String(draft.id))", rel + " save remembers");
  must(html, "fcRestoreRememberedScreen()", rel + " reopen restores");
  must(html, "fcRememberScreen(orgId, 'loaded')", rel + " show in use clears");
}

must(budget, "smpl.budgetEngine.screen.", "budget memory key");
must(budget, "rememberBudgetScreen(orgId, String(v.id))", "budget show remembers");
must(budget, "String(openDraft.id)", "budget update remembers");
must(budget, "String(wh.id)", "budget save remembers");
must(budget, "restoreRememberedBudgetScreen()", "budget reopen restores");
must(budget, "rememberBudgetScreen(orgId, 'loaded')", "budget show in use clears");

console.log("engine screen version memory ok");
