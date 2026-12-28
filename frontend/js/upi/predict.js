/* Payment-failure prediction: one payment, a whole file, or the models behind it. */
import { fill, h } from "../core/dom.js";
import { download, get, post } from "../core/api.js";
import { columns, figure } from "../core/charts.js";
import { dateTime, isoDay, money, moneyShort, number, percent, plural } from "../core/format.js";
import { runJob } from "../core/jobs.js";
import { bar, button, drivers, facts, failure, field, loading, notice, segmented, select, stats, table, tag, tally, working } from "../core/ui.js";
import { importWizard } from "../shared/import-wizard.js";
import { modelsView } from "../shared/models-view.js";
import { chanceGauge } from "./gauge.js";

const VIEWS = [["single", "One payment"], ["file", "A file of payments"], ["models", "Models"]];

export default async function render(host, page, view) {
  const chosen = VIEWS.some(([id]) => id === view) ? view : "single";
  const body = h("div.stack");
  fill(host, segmented("View", VIEWS, chosen, (id) => page.go("predict", id)), body);
  await { single, file, models }[chosen](body, page);
}

async function readyModel(body, page) {
  const list = await get("upi/models");
  if (list.length) return list;
  fill(body, notice([h("p", "Train a model first. It learns from the payments in this dataset."), h("a", { href: "#predict/models" }, "Go to models")]));
  return null;
}
const modelField = (list) => field("Model", select(list.map((item) => [item.id, `${item.name}${item.is_active ? " (in use)" : ""}`]), (list.find((item) => item.is_active) ?? list[0]).id));

// The optional details, each with the words that lead to it and what stands there while it is unknown.
const DETAILS = [
  ["psp_app", "Made with", "an unknown app", "UPI app"], ["txn_type", "as", "an unknown type", "Payment type"], ["merchant_category", "for", "an unknown category", "Merchant category"],
  ["device_type", "from", "an unknown device", "Device"], ["network_type", "on", "an unknown network", "Network"], ["state", "in", "an unknown state", "State"],
];
const VALUES = { psp_app: "apps", txn_type: "types", merchant_category: "categories", device_type: "devices", network_type: "networks", state: "states" };
const KNOWN = ["psp_app", "txn_type", "device_type", "network_type"]; // these start with a common value

/** One payment, written as a sentence with gaps. The instrument beside it answers. */
async function single(body, page) {
  const [list, options] = await Promise.all([readyModel(body, page), (page.state.options ??= get(`upi/datasets/${page.current.id}/filters`))]);
  if (!list) return;
  const day = isoDay(options.end);
  const pick = (name, values, value) => select(values, value, { "aria-label": name });
  const inputs = {
    amount: h("input", { type: "number", min: 1, max: 1e7, step: "0.01", value: 1500, required: true, "aria-label": "Amount in rupees" }), timestamp: h("input", { type: "datetime-local", value: `${day}T19:30`, required: true, "aria-label": "Date and time" }),
    payer_bank: pick("Payer bank", options.payer_banks, options.payer_banks[0]), payee_bank: pick("Payee bank", options.payee_banks, options.payee_banks[1] ?? options.payee_banks[0]),
  };
  const details = DETAILS.filter(([key]) => options[VALUES[key]].length).map(([key, lead, blank, name]) => {
    const values = options[VALUES[key]];
    inputs[key] = pick(name, [["", blank], ...values.map((value) => [value, value])], KNOWN.includes(key) ? values[0] : "");
    return [` ${lead} `, inputs[key]];
  });
  inputs.payer_id = h("input", { maxlength: 80, placeholder: "no known ID", "aria-label": "Payer ID. Adds the payer’s own history", size: 12 });
  inputs.payee_id = h("input", { maxlength: 80, placeholder: "no known ID", "aria-label": "Payee ID", size: 12 });
  const model = select(list.map((item) => [item.id, `${item.name}${item.is_active ? " (in use)" : ""}`]), (list.find((item) => item.is_active) ?? list[0]).id, { "aria-label": "Model", onchange: () => settle() });

  const gauge = chanceGauge();
  const verdictLine = h("div.gauge-words", { role: "status" });
  const reasons = h("div.grid");
  function settle() { // before an answer: only what is known about the model
    const { metrics } = list.find((item) => item.id === Number(model.value));
    gauge.mark({ usual: metrics.positive_rate, threshold: metrics.threshold });
    gauge.show(null);
    fill(verdictLine, h("p.quiet", "Fill in the payment and select Predict. The needle shows the chance of failure, and the reasons follow below."));
    fill(reasons);
  }
  const form = h("form.sentence", { onsubmit: (event) => {
    event.preventDefault();
    working(event.submitter, async () => {
      const payment = Object.fromEntries(Object.entries(inputs).map(([key, control]) => [key, control.value === "" ? null : control.value]));
      const answer = await post(`upi/datasets/${page.current.id}/predict`, { ...payment, amount: Number(payment.amount), model_id: Number(model.value) });
      gauge.mark({ usual: answer.base_rate, threshold: answer.threshold });
      gauge.show(answer.probability);
      fill(verdictLine, h("p.gauge-number", h("strong", tally(answer.probability, percent)), h("span", "chance of failure")), verdict(answer.flagged),
        h("p.quiet", `${answer.times_average.toFixed(1)} times the usual ${percent(answer.base_rate)}. ${answer.model_name} marks payments from ${percent(answer.threshold)}.`));
      fill(reasons, explain(answer));
      drawPast();
    });
  } }, h("p", "A payment of ₹", inputs.amount, " from ", inputs.payer_bank, " to ", inputs.payee_bank, " on ", inputs.timestamp, "."),
  h("p.more", details, details.length > 0 && ". ", "The payer has ", inputs.payer_id, " and the payee ", inputs.payee_id, "."),
  h("div.row", h("button.btn.primary.large", { type: "submit" }, "Predict"), h("span.ask-model", "with ", model)));
  const past = h("div");
  settle();
  fill(body, h("div.ask-court", form, h("div.answer", gauge.node, verdictLine)), reasons, past);

  async function drawPast() {
    const entries = (await get("upi/predictions", { limit: 20 })).filter((item) => item.kind === "single").slice(0, 8);
    fill(past, entries.length > 0 && h("section.panel.flush", h("div.panel-head", h("h3", "Earlier predictions")), table([
      { label: "Payment time", class: "nowrap", cell: (row) => dateTime(row.request.timestamp) }, { label: "Amount", align: "right", cell: (row) => money(row.request.amount) },
      { label: "Banks", main: true, cell: (row) => `${row.request.payer_bank} to ${row.request.payee_bank}` }, { label: "Chance", align: "right", cell: (row) => percent(row.result.probability) },
      { label: "Verdict", cell: (row) => verdict(row.result.flagged) }], entries)));
  }
  await drawPast();
}

const verdict = (flagged) => (flagged ? tag("At risk of failing", "warning") : tag("Expected to succeed", "good"));

function explain({ context, drivers: moved }) {
  const known = (value) => (value === null ? "no history" : percent(value));
  return [
    h("section.panel", { class: "s7" }, h("div.panel-head", h("div", h("h3", "What moved the estimate"), h("p", "Each line shows how much the estimate would change if only that detail were typical."))), drivers(moved.filter((item) => Math.abs(item.effect) >= 0.0005))),
    h("section.panel", { class: "s5" }, h("div.panel-head", h("h3", "Just before this payment")),
      facts([["Payer bank failures, last hour", known(context.payer_bank_fail_1h)], ["Payer bank failures, last 24 hours", known(context.payer_bank_fail_24h)], ["Payee bank failures, last 24 hours", known(context.payee_bank_fail_24h)], ["Payments in the last hour", number(context.load_1h)]])),
  ];
}

async function file(body, page) {
  const list = await readyModel(body, page);
  if (!list) return;
  const model = modelField(list);
  const holder = h("div");
  const result = h("div.stack");
  fill(body, h("section.panel", h("div.panel-head", h("div", h("h3", "Score a file of payments"), h("p", "Every row gets a chance of failure. A status column is not needed. The file is scored and then discarded; it does not become a dataset."))), h("div.form-grid", model), h("div.top-gap", holder)), result);
  await importWizard(holder, { base: "upi/scoring", action: (found) => `Score ${plural(found.rows_accepted, "payment")}`, submit: async (uploadId, mapping) => {
    fill(result, loading("Scoring the payments"));
    try {
      const scored = await post(`upi/datasets/${page.current.id}/score/${uploadId}`, { ...mapping, model_id: Number(model.querySelector("select").value) });
      fill(result, drawScores(scored));
      result.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (error) {
      fill(result, failure(error));
    }
  } });
}

function drawScores({ summary, rows, report_id: reportId, model_name: name, threshold }) {
  const bands = summary.histogram.map((_count, index) => `${index * 10}–${(index + 1) * 10}%`);
  return [
    h("div.section-title", h("h2", "Scores"), button("Download all scores (CSV)", { icon: "download", kind: "primary", onclick: () => download(`upi/reports/${reportId}/download`) })),
    stats([{ label: "At risk of failing", value: number(summary.at_risk), sub: `of ${plural(summary.rows, "payment")}, using ${name} with a limit of ${percent(threshold)}` }, { label: "Average chance of failure", value: percent(summary.average_probability) },
      { label: "Value at risk", value: moneyShort(summary.value_at_risk) }, summary.rejected > 0 && { label: "Rows left out", value: number(summary.rejected) }]),
    figure({ title: "Payments by chance of failure", height: 220, chart: columns({ labels: bands, xName: "Chance of failure", series: [{ name: "Payments", values: summary.histogram, color: "series-1" }] }) }),
    h("section.panel.flush", h("div.panel-head", h("h3", rows.length < summary.rows ? `The ${rows.length} with the highest chance of failing` : "All payments")), table([
      { label: "Transaction", main: true, cell: (row) => row.txn_id }, { label: "Time", class: "nowrap", cell: (row) => dateTime(row.timestamp, false) }, { label: "Amount", align: "right", cell: (row) => money(row.amount, true) },
      { label: "From", cell: (row) => row.payer_bank }, { label: "To", cell: (row) => row.payee_bank }, { label: "Chance of failure", cell: (row) => bar(row.failure_probability, percent(row.failure_probability)) }, { label: "Verdict", cell: (row) => verdict(row.predicted_status === "AT RISK OF FAILING") }], rows)),
  ];
}

async function models(body, page) {
  const { algorithms } = await get("upi/algorithms");
  modelsView(body, {
    module: "upi", algorithms, usedFor: "The one in use answers the predictions on this page.", trainNote: `Learns from ${page.current.name}. The newest payments are kept back for the test, so the scores show how a model does on payments it has never seen.`,
    words: { one: "payment", thing: "payments", positive: "failures", are: "failed", always: "Never warning", caught: "Failures found", missed: "Failures missed", falseAlarms: "Wrong warnings", rest: "Rightly left alone" },
    datasetName: (id) => page.items.find((item) => item.id === id)?.name,
    train: (picked, onprogress) => runJob(`upi/datasets/${page.current.id}/train`, { algorithms: picked }, onprogress),
  });
}
