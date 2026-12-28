/**
 * The forecast engine header names the version on screen.
 * The standing banner stays off while that version is showing.
 * Run: node frontend/scripts/verify-forecast-screen-banner.mjs
 */
import { readFileSync } from "fs";
import { fileURLToPath } from "url";
import path from "path";

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const files = ["public/forecast-engine/index.html", "canonical/forecast-engine/index.html"];

function must(source, needle, label) {
  if (!source.includes(needle)) {
    console.error("missing", label, needle);
    process.exit(1);
  }
}

function mustNot(source, needle, label) {
  if (source.includes(needle)) {
    console.error("still present", label, needle);
    process.exit(1);
  }
}

for (const rel of files) {
  const html = readFileSync(path.join(root, rel), "utf8");
  must(html, 'id="fcScreenVersionLabel"', rel + " header names the screen version");
  must(html, "function fcPaintScreenIdentity()", rel + " paints the header name");
  must(html, 'fcPaintScreenNote(\'\')', rel + " successful show clears the banner");
  must(html, "Save updates to this draft to keep them.", rel + " unsaved draft still notes");
  must(html, "has no saved statements", rel + " missing statements still notes");
  mustNot(html, "These are the saved statements. They are not loaded into the warehouse.", rel + " standing warehouse banner");
  mustNot(html, "Showing the forecast in use:", rel + " standing in-use banner");
}

console.log("forecast screen banner ok");
