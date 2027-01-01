/**
 * The forecast engine dropdown decides what is on screen, and a locked forecast cannot be edited.
 * Run: node frontend/scripts/verify-forecast-live-and-lock.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const html = readFileSync(path.join(root, "public/forecast-engine/index.html"), "utf8");
let failed = 0;
function check(label, ok) {
  console.log((ok ? "ok    " : "FAIL  ") + label);
  if (!ok) failed++;
}
function cut(name) {
  const at = html.indexOf("function " + name + "(");
  return html.slice(at, html.indexOf("\n}", at) + 2);
}
const window = {};
const { locked, state } = new Function("window", cut("fcScreenLocked") + cut("fcVersionState") +
  "return { locked: fcScreenLocked, state: fcVersionState };")(window);

check("Live can be changed", locked() === false);
window._fcOriginalOnScreen = true;
check("the original is locked", locked() === true);
window._fcOriginalOnScreen = false;
window._fcScreenVersion = { status: "draft" };
check("a draft can be changed", locked() === false);
window._fcScreenVersion = { status: "locked" };
check("a locked version is locked", locked() === true);
window._fcScreenVersion = { status: "final" };
check("a loaded version is locked", locked() === true);
check("states", state({ status: "draft" }) === "Draft" && state({ status: "locked" }) === "Locked" &&
  state({ status: "locked", approved_at: "x" }) === "Approved" && state({ status: "final", approved_at: "x", promoted_at: "x" }) === "Loaded");
check("Live is first in the dropdown", html.includes("[{ id: 'live', text: 'Live' }].concat("));
check("the original shows its own book", cut("fcScreenStmt").includes("_fcOriginalOnScreen"));
check("the old load and show buttons are gone", !html.includes("data-fc-show") && !html.includes("Load current plan into warehouse"));
check("the canonical copy matches", html === readFileSync(path.join(root, "canonical/forecast-engine/index.html"), "utf8"));
if (failed) { console.error(failed + " check(s) failed"); process.exit(1); }