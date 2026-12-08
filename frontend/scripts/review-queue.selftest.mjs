import fs from "node:fs";
import vm from "node:vm";

const code = fs.readFileSync(new URL("../public/shared/board-commentary.js", import.meta.url), "utf8");
const context = { console };
context.window = context;
context.globalThis = context;
vm.createContext(context);
vm.runInContext(code, context);
const api = context.SMPLReportFormat;

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

const items = api.reportingQueueItems({
  review_queue: [
    {
      kind: "missing_feed",
      line_change_id: "lc_sm_compensation",
      feed_id: "labor_cost_bridge",
      message: "Compensation has no labor bridge. Do not invent headcount.",
    },
    {
      kind: "owner_question",
      line_change_id: "lc_sm_compensation",
      question: "Confirm whether the bonus accrual repeats?",
    },
    { kind: "unmapped_vendor", message: "Uncoded counterparty stays off this list." },
  ],
  lines: [{ label: "Compensation", line_change_id: "lc_sm_compensation" }],
});
assert(items.length === 1, "owner questions stay off the screen");
assert(items[0].kind === "missing_feed" && items[0].line_label === "Compensation", JSON.stringify(items[0]));

const html = api.reviewQueueHtml(items);
assert(html.indexOf('data-testid="review-queue"') >= 0, html);
assert(html.indexOf("Do not invent headcount.") >= 0, html);
assert(html.indexOf('data-testid="commentary-text"') < 0, "the queue is not the board paragraph");
assert(html.indexOf("Confirm whether") < 0, "an owner question is not a queue item");

const rows = [
  { key: "sec", label: "Sales & Marketing", depth: 0, expandable: true },
  { key: "comp", label: "Compensation", depth: 1 },
  { key: "accrual", label: "Compensation accrual", depth: 1 },
];
assert(api.queueLineTarget(rows, "Compensation") === "comp", api.queueLineTarget(rows, "Compensation"));
assert(api.queueAncestorKeys(rows, "comp").indexOf("sec") >= 0, "open the section that holds the line");

console.log("ok");
