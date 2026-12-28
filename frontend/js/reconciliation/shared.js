/* Pieces used by several reconciliation sections. */
import { h, svg } from "../core/dom.js";
import { get } from "../core/api.js";
import { date, money } from "../core/format.js";
import { segmented, tag } from "../core/ui.js";

export const GROUPS = {
  matched: { label: "Matched", tone: "good", icon: "check" }, review: { label: "Possible matches", tone: "warning", icon: "eye" }, mismatch: { label: "Differences", tone: "serious", icon: "alert" },
  missing: { label: "Unmatched", tone: "critical", icon: "minus" }, duplicate: { label: "Duplicates", tone: "warning", icon: "file" },
};
export const OPEN_GROUPS = ["review", "mismatch", "missing", "duplicate"];
export const groupTag = (group, label = GROUPS[group].label) => tag(label, GROUPS[group].tone, GROUPS[group].icon);

let settings = null;
export const reconSettings = () => (settings ??= get("recon/settings"));

/** The open run with its comparisons. Read once, and again after a decision. */
export async function runOf(page) {
  page.state.run ??= get(`recon/runs/${page.current.id}`);
  const run = await page.state.run;
  showWaiting(page, run);
  return run;
}
export function showWaiting(page, run) {
  page.badge("results", run.legs.reduce((sum, leg) => sum + leg.review.open - leg.review.decided, 0));
}

/** The comparison being looked at. It stays the same when moving between sections. */
export function legOf(page, run) {
  return run.legs.find((leg) => leg.id === page.state.leg) ?? run.legs[0];
}
export function legSwitch(page, run, onpick) {
  if (run.legs.length < 2) return null;
  const base = run.legs[0].summary.left_name;
  return h("div.field", h("span", `Compare ${base} with`), segmented(`Compare ${base} with`, run.legs.map((leg) => [leg.id, leg.summary.right_name]), legOf(page, run).id, (id) => {
    page.state.leg = Number(id);
    onpick();
  }));
}
/** A colour belongs to a file: the base file has the first, the others follow in their order. */
export const legColor = (run, leg) => `series-${run.legs.indexOf(leg) + 2}`;

/** One record of a pair, in two or three short lines. */
export function record(row, side, absent = "No record") {
  if (row[`${side}_row`] === null) return h("span.quiet", absent);
  return h("div.entry", h("strong.num", money(row[`${side}_amount`], true)), h("div", date(row[`${side}_date`], false)), h("div.small.clip", row[`${side}_counterparty`] ?? row[`${side}_description`] ?? ""), h("div.small.quiet", row[`${side}_reference`] ?? "No reference"));
}

/* How two records meet: a circle for each, in the colour of its file. x, y and size; "open" is a record that is not there or not certain. */
const JOINTS = {
  matched_exact: [["one", 34, 18, 14], ["two", 38, 18, 14]], matched_tolerance: [["one", 31, 18, 14], ["two", 41, 18, 14]], matched_fuzzy: [["one", 28, 18, 14], ["two", 44, 18, 14]],
  review: [["one", 25, 18, 14], ["two open", 47, 18, 14]], amount_mismatch: [["one", 27, 18, 14], ["two", 47, 23, 9]], date_mismatch: [["one", 27, 13, 12], ["two", 46, 24, 12]],
  missing_right: [["one", 20, 18, 14], ["two open", 53, 18, 14]], missing_left: [["one open", 19, 18, 14], ["two", 52, 18, 14]], duplicate_left: [["one open", 17, 18, 14], ["one", 26, 18, 14]], duplicate_right: [["two open", 55, 18, 14], ["two", 46, 18, 14]],
};
function lens([, x1, y1, r1], [, x2, y2, r2]) {
  const apart = Math.hypot(x2 - x1, y2 - y1);
  if (apart >= r1 + r2) return null;
  const along = (apart ** 2 + r1 ** 2 - r2 ** 2) / (2 * apart);
  const half = Math.sqrt(r1 ** 2 - along ** 2);
  const [ux, uy] = [(x2 - x1) / apart, (y2 - y1) / apart];
  const [x, y] = [x1 + ux * along, y1 + uy * along];
  return svg("path.lens", { d: `M${x - uy * half} ${y + ux * half}A${r1} ${r1} 0 0 0 ${x + uy * half} ${y - ux * half}A${r2} ${r2} 0 0 0 ${x - uy * half} ${y + ux * half}Z` });
}
export function joint(status) {
  const pair = JOINTS[status];
  return svg("svg.joint", { viewBox: "0 0 72 36", "aria-hidden": "true" }, pair.map(([look, cx, cy, r]) => svg("circle", { class: look, cx, cy, r })), !status.startsWith("duplicate") && lens(...pair));
}
