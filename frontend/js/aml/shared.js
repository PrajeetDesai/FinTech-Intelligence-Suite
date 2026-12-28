/* Pieces used by several AML sections. */
import { h } from "../core/dom.js";
import { get } from "../core/api.js";
import { button, empty, notice, tag } from "../core/ui.js";
import { BANDS } from "./graph.js";

export const STATUS_TONES = { new: ["accent", "flag"], in_review: ["warning", "eye"], escalated: ["serious", "up"], closed: ["good", "check"] };

let settings = null;
/** Thresholds, pattern names and wording. They do not change while the server runs. */
export const amlSettings = () => (settings ??= get("aml/settings"));

/** The newest analysis of the open dataset, or null. */
export async function analysisOf(page) {
  page.state.analysis ??= get(`aml/datasets/${page.current.id}/analysis`);
  const reply = await page.state.analysis;
  if (reply.review) page.badge("alerts", reply.review.new + reply.review.in_review);
  return reply.analysis ? reply : null;
}

export const forget = (page) => { page.state.analysis = null; };

export const bandTag = (band) => tag(BANDS[band].label, BANDS[band].tone, band === "low" ? "" : undefined);
export async function statusTag(status) {
  const { statuses } = await amlSettings();
  return tag(statuses[status], ...STATUS_TONES[status]);
}

export function notAnalysed(page) {
  return empty("This dataset has not been analysed yet", "The analysis builds the transfer network, looks for patterns and gives every account a score.", button("Set the rules and run it", { kind: "primary", onclick: () => page.go("rules") }));
}
export const disclaimer = async () => notice((await amlSettings()).disclaimer);

/** A score out of 100 with a bar in the colour of its band. */
export function scoreBar(score, band) {
  return h("div.cell-bar.score", h("i", { vars: { "--share": score / 100, "--bar": `var(--${BANDS[band].color})` } }), h("span.num", score.toFixed(0)));
}
export const accountLink = (account) => h("a", { href: `#accounts/${encodeURIComponent(account)}` }, account);

const PARTS = { pattern: ["Patterns", "How strongly the account is tied to the patterns in its alerts"], anomaly: ["Unusual behaviour", "How different the account is from others of similar activity"], model: ["Trained model", "How closely it resembles accounts with a known label"] };
/** The parts of a score with their weights, for a summary or an account. */
export const scoreParts = ({ weights }) => Object.entries(weights).filter(([, weight]) => weight > 0).map(([key, weight]) => ({ key, weight, name: PARTS[key][0], help: PARTS[key][1] }));
