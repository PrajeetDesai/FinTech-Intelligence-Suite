/* Rules of the analysis, running it, and the supervised models. */
import { fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { dateTime } from "../core/format.js";
import { jobPanel, runJob } from "../core/jobs.js";
import { button, check, field, toast, working } from "../core/ui.js";
import { modelsView } from "../shared/models-view.js";
import { sign } from "./signs.js";
import { amlSettings, analysisOf, forget } from "./shared.js";

const RULES = [
  ["General", [], [["min_amount", "Smallest amount to trace (₹)", "Smaller transfers are ignored when following loops and chains"], ["min_kept_share", "Share that must move on", "0.8 means that at least 80% continues at every step", 0.01]]],
  ["Circular flow", ["circular"], [["cycle_days", "Longest loop (days)"], ["cycle_max_accounts", "Most accounts in a loop"]]],
  ["Rapid chain", ["chain"], [["chain_hours", "Longest pause at an account (hours)"], ["chain_min_accounts", "Fewest accounts in a chain"]]],
  ["Many to one, one to many", ["fan_in", "fan_out"], [["fan_days", "Length of the burst (days)", "", 0.5], ["fan_min_accounts", "Fewest different accounts"]]],
  ["Just below threshold", ["structuring"], [["reporting_threshold", "Threshold (₹)"], ["structuring_days", "Within (days)"], ["structuring_min_count", "Fewest transfers"]]],
  ["Quiet account wakes up", ["dormant"], [["dormant_days", "Quiet for at least (days)"]]],
];

export default async function render(host, page) {
  const [settings, found, models] = await Promise.all([amlSettings(), analysisOf(page), get("aml/models")]);
  const now = found?.analysis.config ?? settings.defaults;
  const inputs = {};
  const groups = RULES.map(([title, patterns, rows]) => h("fieldset", h("legend", patterns.map(sign), title), h("div.form-grid", rows.map(([key, label, hint, step]) => {
    const [low, high] = settings.limits[key];
    inputs[key] = h("input.input", { type: "number", min: low, max: high, step: step ?? 1, value: now[key], required: true });
    return field(label, inputs[key], hint);
  }))));
  const active = models.find((item) => item.is_active);
  const useModel = check(active ? `Include ${active.name} in the score` : "Include the trained model in the score (none has been trained yet)", { checked: Boolean(active), disabled: !active });
  const form = h("form.panel", { onsubmit: (event) => {
    event.preventDefault();
    working(event.submitter, async () => {
      const waiting = jobPanel("Analysing the network");
      form.append(waiting.node);
      try {
        const config = Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, Number(input.value)]));
        await runJob(`aml/datasets/${page.current.id}/analysis`, { config, use_model: useModel.firstChild.checked }, waiting.update);
        forget(page);
        toast("The analysis is ready.");
        await page.open(page.current.id, "overview");
      } finally {
        waiting.node.remove();
      }
    });
  } }, h("div.panel-head", h("div", h("h3", "Rules of the analysis"), h("p", found ? `Last run ${dateTime(found.analysis.created_at)}. A new run creates new alerts; reviews of earlier alerts stay in the history.` : "The starting values suit most datasets."))),
  h("div.rules", groups), h("div.top-gap", useModel), h("div.row.top-gap", h("button.btn.primary", { type: "submit" }, "Run the analysis"),
    button("Back to starting values", { onclick: () => Object.entries(settings.defaults).forEach(([key, value]) => { if (inputs[key]) inputs[key].value = value; }) })));
  const learned = h("div.stack");
  fill(host, form, learned);
  modelsView(learned, {
    module: "aml", algorithms: settings.algorithms, usedFor: "The one in use adds to the scores of the next analysis.",
    trainNote: `Learns from the known labels in ${page.current.name}. A dataset without labels cannot train a model; patterns and unusualness still work.`,
    words: { one: "account", thing: "accounts", positive: "labelled accounts", are: "carry a label", always: "Never marking", caught: "Labelled accounts found", missed: "Labelled accounts missed", falseAlarms: "Wrongly marked", rest: "Rightly left alone" },
    datasetName: (id) => page.items.find((item) => item.id === id)?.name,
    train: (picked, onprogress) => runJob(`aml/datasets/${page.current.id}/train`, { algorithms: picked }, onprogress),
    changed: () => toast("Run the analysis again to use the model in the scores.", "info"),
  });
}
