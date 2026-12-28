/**
 * Approve tells the operator the version is approved and still not the book in use.
 * Run: node frontend/scripts/verify-approve-feedback.mjs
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
  must(html, "btn.textContent = 'Approving…'", rel + " approving label");
  must(html, "The board still reads the forecast already in use.", rel + " approve success");
  must(html, "Load into warehouse is the step that makes this version the forecast in use.", rel + " load stays separate");
}

must(budget, "btn.textContent = 'Approving…'", "budget approving label");
must(budget, "The board still reads the budget already in use.", "budget approve success");
must(budget, "Promote is the step that makes this version the budget in use.", "budget promote stays separate");

console.log("approve feedback ok");
