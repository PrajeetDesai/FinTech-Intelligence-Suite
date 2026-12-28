/* Training, comparing and choosing machine-learning models. Used by all three projects. */
import { fill, h } from "../core/dom.js";
import { get, post, remove } from "../core/api.js";
import { curves, figure } from "../core/charts.js";
import { ago, dateRange, number, percent, plural, sentence } from "../core/format.js";
import { jobPanel } from "../core/jobs.js";
import { ask, barList, button, check, empty, notice, region, table, tag, toast, working } from "../core/ui.js";

// A colour belongs to an algorithm, so it stays the same however many are trained.
const COLORS = { xgboost: "series-1", random_forest: "series-2", logistic_regression: "series-3" };
const score = (value) => (value === null || value === undefined ? "–" : value.toFixed(3));

/**
 * words = {one: "payment", thing: "payments", positive: "failures", are: "failed", always: "Never warning", caught, missed, falseAlarms, rest, warning: "warning", tested, threshold(model)}
 */
export function modelsView(host, { module, algorithms, train, trainNote, words, usedFor, caveat, datasetName, changed }) {
  const warning = words.warning ?? "warning";
  const compare = h("div.panel.flush");
  const detail = h("div.stack");
  let chosen = null;

  const boxes = algorithms ? Object.entries(algorithms).map(([key, label]) => check(label, { checked: true, value: key })) : [];
  const trainer = h("section.panel", h("div.panel-head", h("div", h("h3", "Train new models"), h("p", trainNote))),
    boxes.length > 0 && h("div.row.wide-gap", boxes),
    h("div.row.top-gap", button("Train", { kind: "primary", onclick: (event) => working(event.currentTarget, async () => {
      const picked = boxes.map((box) => box.firstChild).filter((box) => box.checked).map((box) => box.value);
      if (boxes.length && !picked.length) {
        toast("Tick at least one kind of model to train.", "warning");
        return;
      }
      const waiting = jobPanel("Training models");
      trainer.append(waiting.node);
      try {
        const result = await train(picked, waiting.update);
        toast(`Training finished. ${result.best} did best and is now in use.`);
        chosen = result.best_model_id;
        await refresh();
        changed?.();
      } finally {
        waiting.node.remove();
      }
    }) })));

  const refresh = region(compare, () => get(`${module}/models`), (models) => {
    if (!models.length) {
      fill(detail);
      return h("div.empty", h("h3", "No model has been trained yet"), h("p", trainNote));
    }
    chosen = models.some((item) => item.id === chosen) ? chosen : (models.find((item) => item.is_active) ?? models[0]).id;
    const select = (row) => {
      chosen = row.id;
      drawTable();
      showDetail(models);
    };
    const holder = h("div");
    function drawTable() {
      fill(holder, table([
        { label: "Model", cell: (row) => h("div.row", h("strong", row.name), row.is_active && tag("In use", "good")) },
        datasetName && { label: "Trained on", cell: (row) => datasetName(row.dataset_id) ?? "A deleted dataset" },
        { label: "Trained", class: "nowrap", cell: (row) => ago(row.created_at) },
        { label: "ROC AUC", align: "right", cell: (row) => score(row.metrics.roc_auc) },
        { label: "Average precision", align: "right", cell: (row) => score(row.metrics.average_precision) },
        { label: "Precision", align: "right", cell: (row) => percent(row.metrics.precision, 0) },
        { label: "Recall", align: "right", cell: (row) => percent(row.metrics.recall, 0) },
        { label: "F1 score", align: "right", cell: (row) => score(row.metrics.f1) },
      ], models, { onrow: select, selected: (row) => row.id === chosen, rowLabel: (row) => `Show ${row.name}`, caption: "Trained models" }));
    }
    drawTable();
    showDetail(models);
    return [h("div.panel-head", h("div", h("h3", "Trained models"), h("p", `${usedFor} Select a row to see how a model behaves.`))), holder];
  });

  let turn = 0;
  async function showDetail(models) {
    const mine = ++turn;
    const model = models.find((item) => item.id === chosen);
    const group = models.filter((item) => item.batch === model.batch);
    detail.classList.add("refreshing");
    try {
      const full = await Promise.all(group.map((item) => get(`${module}/models/${item.id}`)));
      if (mine === turn) fill(detail, drawDetail(full.find((item) => item.id === chosen), full));
    } catch (error) {
      if (mine === turn) fill(detail, notice(error.message, "critical"));
    } finally {
      if (mine === turn) detail.classList.remove("refreshing");
    }
  }

  function drawDetail(model, group) {
    const { metrics, details } = model;
    const ordered = Object.keys(COLORS).map((key) => group.find((item) => item.algorithm === key)).filter(Boolean);
    const lines = (kind) => ordered.map((item) => ({ name: item.name, color: COLORS[item.algorithm], points: item.details[kind].x.map((x, index) => ({ x, y: item.details[kind].y[index] })) }));
    const grid = [0.02, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8];
    const curveTable = (kind, name) => () => ({ rows: grid, columns: [{ label: name, cell: (x) => percent(x, 0) }, ...ordered.map((item) => ({ label: item.name, align: "right", cell: (x) => percent(at(item.details[kind], x)) }))] });
    const note = caveat?.(model);
    return [
      h("div.section-title", h("h2", model.name), h("div.row", model.is_active ? tag("In use", "good") : button("Use this model", { onclick: (event) => working(event.currentTarget, async () => {
        await post(`${module}/models/${model.id}/activate`);
        toast(`${model.name} is now in use.`);
        await refresh();
        changed?.();
      }) }), button("Delete", { icon: "trash", kind: "ghost", onclick: async (event) => {
        const control = event.currentTarget;
        if (!await ask({ title: `Delete ${model.name}?`, text: "The saved model file is removed. Results that were already made with it stay.", confirm: "Delete", danger: true })) return;
        await working(control, () => remove(`${module}/models/${model.id}`));
        chosen = null;
        await refresh();
        changed?.();
      } }))),
      note && notice(note, "warning"),
      results(model, ordered),
      h("div.grid",
        thresholdPanel(model),
        figure({ className: "s6", title: `Finding them without false ${warning}s`, note: `ROC curve: share of ${words.positive} found against share of other ${words.thing} wrongly marked`, height: 270,
          chart: curves({ series: [...lines("roc"), { name: "Guessing", color: "neutral-mark", dash: true, points: [{ x: 0, y: 0 }, { x: 1, y: 1 }] }], xTitle: "Others wrongly marked", yTitle: "Found",
            label: (point) => `finds ${percent(point.y)} while wrongly marking ${percent(point.x)}`, table: curveTable("roc", "Wrongly marked") }) }),
        figure({ className: "s6", title: `How often a ${warning} is right`, note: `Precision and recall. A blind guess would be right ${percent(metrics.positive_rate)} of the time.`, height: 270,
          chart: curves({ series: [...lines("pr"), { name: "Guessing", color: "neutral-mark", dash: true, points: [{ x: 0, y: metrics.positive_rate }, { x: 1, y: metrics.positive_rate }] }], xTitle: `Share of ${words.positive} found`, yTitle: `${sentence(warning)}s that are right`,
            label: (point) => `right ${percent(point.y)} of the time when finding ${percent(point.x)}`, table: curveTable("pr", "Found") }) }),
        calibration(model),
        figure({ className: "s6", title: "What it looks at most", note: "How much each input adds to the test result", height: 300,
          chart: { node: () => importance(details.importance), table: () => ({ rows: details.importance, columns: [{ label: "Input", cell: (row) => row.label }, { label: "Weight", align: "right", cell: (row) => row.importance.toFixed(4) }] }) } })),
    ];
  }

  /** Every measure for the models trained together, next to what a fixed answer would score without any learning. */
  function results({ metrics, details }, group) {
    const share = metrics.positive_rate;
    const usual = share >= 0.5;
    const fixed = { name: words.always, accuracy: Math.max(share, 1 - share), precision: usual ? share : null, recall: usual ? 1 : 0, f1: usual ? (2 * share) / (1 + share) : 0, roc_auc: 0.5, average_precision: share, brier: share * (1 - share) };
    const part = (value) => (value === null ? "–" : percent(value));
    return h("section.panel.flush", h("div.panel-head", h("div", h("h3", "Test results"), h("p", tested(details)))),
      table([
        { label: "Model", main: true, cell: (row) => (row === fixed ? h("span.quiet", row.name) : row.name) },
        { label: "Accuracy", align: "right", cell: (row) => part(row.accuracy) }, { label: "Precision", align: "right", cell: (row) => part(row.precision) }, { label: "Recall", align: "right", cell: (row) => part(row.recall) },
        { label: "F1 score", align: "right", cell: (row) => score(row.f1) },
        { label: "ROC AUC", align: "right", class: "nowrap", cell: (row) => [score(row.roc_auc), row.roc_auc_low !== undefined && h("div.small.quiet", `${score(row.roc_auc_low)} to ${score(row.roc_auc_high)}`)] },
        { label: "Average precision", align: "right", cell: (row) => score(row.average_precision) }, { label: "Brier score", align: "right", cell: (row) => score(row.brier) },
      ], [...group.map((item) => ({ name: item.name, ...item.metrics })), fixed], { caption: "Test results" }),
      h("p.panel-note", `Of the ${number(metrics.rows)} test ${words.thing}, ${percent(share)} ${words.are}. `, Math.abs(share - 0.5) >= 0.2 && `A fixed answer is therefore right ${percent(fixed.accuracy)} of the time, and accuracy alone says little. ROC AUC, precision and recall show what a model adds. `,
        metrics.roc_auc_low !== undefined && "The small figures under ROC AUC are its 95% range."));
  }

  function tested({ periods, folds }) {
    if (periods) return `Learned from ${number(periods.train.rows)} payments (${dateRange(periods.train.start, periods.train.end)}) and tested on ${number(periods.test.rows)} later ones (${dateRange(periods.test.start, periods.test.end)}) that it had never seen. The warning level and the model in use were chosen on the payments in between.`;
    if (folds) return `Tested ${folds.count} times on a different part of the accounts. Each account was scored by a model that had not seen it${folds.groups_kept_together ? ", nor any account joined to it by labelled transfers" : ""}. The warning level for each part was chosen on the other parts.`;
    return words.tested;
  }

  function calibration(model) {
    const steps = model.details.calibration;
    const top = Math.min(1, Math.ceil(Math.max(...steps.map((item) => Math.max(item.predicted, item.observed))) * 10.5) / 10);
    return figure({ className: "s6", title: "Can the percentage be trusted?", note: "Predicted share against what really happened. On the dashed line, both agree.", height: 270,
      chart: curves({ xMax: top, yMax: top, series: [{ name: model.name, color: COLORS[model.algorithm] ?? "series-1", dots: true, points: steps.map((item) => ({ x: item.predicted, y: item.observed, count: item.count })) },
        { name: "Perfect agreement", color: "neutral-mark", dash: true, points: [{ x: 0, y: 0 }, { x: top, y: top }] }], xTitle: "Predicted", yTitle: "Happened",
      label: (point) => `predicted ${percent(point.x)}, happened ${percent(point.y)} (${number(point.count)} cases)`,
      table: () => ({ rows: steps, columns: [{ label: "Predicted", align: "right", cell: (row) => percent(row.predicted) }, { label: "Happened", align: "right", cell: (row) => percent(row.observed) }, { label: "Cases", align: "right", cell: (row) => number(row.count) }] }) }) });
  }

  function thresholdPanel(model) {
    const { thresholds } = model.details;
    const total = model.metrics.rows;
    const out = h("div");
    const show = (index) => {
      const [tp, fp, fn, tn] = ["tp", "fp", "fn", "tn"].map((key) => thresholds[key][index]);
      const marked = tp + fp;
      fill(out, h("p.lead", marked === 0 ? `At ${percent(thresholds.threshold[index], 0)} nothing would be marked.`
        : [`Marking everything above ${percent(thresholds.threshold[index], 0)} picks out ${plural(marked, words.one, words.thing)} of ${number(total)}. `, h("strong", `${percent(tp / marked, 0)} of them are right`), `, and ${percent(tp / Math.max(1, tp + fn), 0)} of all ${words.positive} are found.`]),
      h("dl.outcomes", [[words.caught, tp, "good"], [words.falseAlarms, fp, "warning"], [words.missed, fn, "serious"], [words.rest, tn, ""]].map(([label, count, tone]) =>
        h("div", { class: tone }, h("dt", label), h("dd", number(count))))));
    };
    const start = thresholds.threshold.reduce((best, value, index) => (Math.abs(value - model.metrics.threshold) < Math.abs(thresholds.threshold[best] - model.metrics.threshold) ? index : best), 0);
    const slider = h("input", { type: "range", min: 0, max: thresholds.threshold.length - 1, value: start, "aria-label": "Warning level", oninput: () => show(Number(slider.value)) });
    show(start);
    return h("section.panel", h("div.panel-head", h("div", h("h3", "Where to draw the line"), h("p", words.threshold?.(model) ?? `Test results at different ${warning} levels. The model uses ${percent(model.metrics.threshold)}.`))), h("div.threshold", slider, out));
  }

  fill(host, trainer, compare, detail);
  refresh();
  return { refresh };
}

function importance(items) {
  const top = Math.max(...items.map((item) => item.importance)) || 1;
  const shown = items.filter((item) => item.importance > 0).slice(0, 10);
  if (!shown.length) return empty("No single input stands out");
  return barList(shown.map((item) => [item.label, item.importance / top, item.importance >= 0.001 ? item.importance.toFixed(3) : "<0.001"]));
}

/** Height of a curve at a point between its samples. */
function at(curve, x) {
  const next = curve.x.findIndex((value) => value >= x);
  if (next <= 0) return curve.y[Math.max(next, 0)];
  const span = curve.x[next] - curve.x[next - 1];
  return span ? curve.y[next - 1] + ((curve.y[next] - curve.y[next - 1]) * (x - curve.x[next - 1])) / span : curve.y[next];
}
