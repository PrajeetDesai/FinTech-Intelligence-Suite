/* Set up a comparison: files, rules and scoring. Earlier comparisons are listed below the form. */
import { fill, h } from "../core/dom.js";
import { get, remove } from "../core/api.js";
import { ago, dateRange, number, percent, plural } from "../core/format.js";
import { jobPanel, runJob } from "../core/jobs.js";
import { ask, button, check, empty, field, report, segmented, select, stamp, table, toast, working } from "../core/ui.js";
import { reconSettings } from "./shared.js";

const PRESETS = {
  strict: { amount_tolerance: 0, amount_tolerance_pct: 0, date_tolerance_days: 1, search_days: 5, accept_score: 0.92, review_score: 0.75 },
  standard: {}, // the server's starting values
  lenient: { amount_tolerance: 10, amount_tolerance_pct: 0.5, date_tolerance_days: 7, search_days: 21, accept_score: 0.75, review_score: 0.45 },
};
const RULES = [
  ["Amounts that count as equal", [["amount_tolerance", "Up to (₹)", 0.01], ["amount_tolerance_pct", "Or up to (% of the amount)", 0.01]]],
  ["Dates", [["date_tolerance_days", "Days that count as equal", 1], ["search_days", "Search window (days)", 1, "How far apart two records may be when their references do not match"]]],
  ["Scores for uncertain pairs", [["accept_score", "Match without asking from", 0.01], ["review_score", "Ask a person from", 0.01, "Lower scores are treated as unmatched"]]],
];
const WEIGHTS = [["weight_reference", "Reference"], ["weight_text", "Description and name"], ["weight_amount", "Amount"], ["weight_date", "Date"]];

export default async function render(host, page) {
  const [settings, files, models] = await Promise.all([reconSettings(), get("recon/datasets"), get("recon/models")]);
  if (files.length < 2) {
    fill(host, empty("Two files are needed", "A comparison needs a base file, such as a bank statement, and at least one other file, such as a ledger.", button("Add files", { icon: "upload", kind: "primary", onclick: () => page.go("data") })));
    return;
  }
  const active = models.find((item) => item.is_active);
  fill(host, setup(page, settings, files, active), page.items.length > 0 && earlier(page));
}

const step = (count, title, note, tool, ...content) => h("section.panel.step", h("div.step-no", { "aria-hidden": "true" }, count), h("div", h("div.panel-head", h("div", h("h3", title), h("p", note)), tool), content));

function setup(page, settings, files, model) {
  /* ------------------------------------------------------------ files */
  const known = new Set(files.map((file) => file.id));
  const last = page.current?.summary.files.map((file) => file.id) ?? [];
  const first = last.length > 1 && last.every((id) => known.has(id)) ? last : files.slice(0, 3).map((file) => file.id);
  const chosen = new Set(first);
  let base = first === last ? last[0] : (files.find((file) => chosen.has(file.id) && file.role === "bank")?.id ?? first[0]);
  const problem = h("p.need", { role: "status" });
  const start = h("button.btn.primary", { type: "submit" }, "Compare the files");
  const list = h("div");
  function drawFiles() {
    fill(list, table([
      { label: "Use", cell: (row) => h("input", { type: "checkbox", checked: chosen.has(row.id), "aria-label": `Use ${row.name}`, onchange: (event) => {
        if (event.target.checked) chosen.add(row.id);
        else chosen.delete(row.id);
        if (!chosen.has(base)) base = [...chosen][0];
        drawFiles();
      } }) },
      { label: "Base file", cell: (row) => h("input", { type: "radio", name: "base-file", checked: row.id === base, disabled: !chosen.has(row.id), "aria-label": `Compare the others with ${row.name}`, onchange: () => { base = row.id; } }) },
      { label: "Name", main: true, cell: (row) => [h("strong", row.name), h("div.small.quiet", row.source_file ?? "Generated here")] }, { label: "Source", cell: (row) => stamp(row.origin) }, { label: "Kind", cell: (row) => settings.roles[row.role] ?? "Other" },
      { label: "Rows", align: "right", cell: (row) => number(row.row_count) }, { label: "Period", class: "nowrap", cell: (row) => dateRange(row.period_start, row.period_end) }], files, { caption: "Files to compare" }));
    const picked = files.filter((file) => chosen.has(file.id));
    problem.textContent = picked.length < 2 ? "Choose at least two files." : picked.length > 6 ? "Choose at most six files." : "";
    start.disabled = Boolean(problem.textContent);
    const latest = picked.map((file) => file.period_start).sort().at(-1);
    const earliest = picked.map((file) => file.period_end).sort()[0];
    if (!problem.textContent && latest > earliest) problem.textContent = "The periods of these files do not overlap, so little will match.";
  }
  drawFiles();

  /* ------------------------------------------------------------ rules */
  const used = { ...settings.defaults, ...(page.current?.config ?? {}) };
  const inputs = {};
  const presetOf = (name) => Object.fromEntries(Object.keys(PRESETS.strict).map((key) => [key, PRESETS[name][key] ?? settings.defaults[key]]));
  const presets = segmented("How strict", [["strict", "Strict"], ["standard", "Standard"], ["lenient", "Lenient"]], "", (name) => {
    Object.entries(presetOf(name)).forEach(([key, value]) => { inputs[key].value = value; });
  });
  const mark = () => {
    const now = Object.keys(PRESETS).find((name) => Object.entries(presetOf(name)).every(([key, value]) => Number(inputs[key].value) === value));
    presets.childNodes.forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.value === now)));
  };
  const box = (key, label, step, hint) => {
    const [low, high] = settings.limits[key];
    inputs[key] = h("input.input", { type: "number", min: low, max: high, step, value: used[key], required: true, oninput: mark });
    return field(label, inputs[key], hint);
  };
  const groups = RULES.map(([title, rows]) => h("fieldset", h("legend", title), h("div.form-grid", rows.map(([key, label, step, hint]) => box(key, label, step, hint)))));
  const weights = h("fieldset", h("legend", "What the score is made of"), h("div.form-grid", WEIGHTS.map(([key, label]) => box(key, label, 0.05))));
  mark();
  const scorer = select([["rules", "Weighted rules"], ["model", model ? `Trained model (${model.name})` : "Trained model (none yet)"]], model ? used.scorer : "rules", { onchange: () => { weights.disabled = scorer.value === "model"; } });
  scorer.lastChild.disabled = !model;
  weights.disabled = scorer.value === "model";
  const direction = select([["all", "All records"], ["in", "Money in only"], ["out", "Money out only"]], used.direction);
  const ignoreSign = check("Ignore plus and minus signs. Use this when one file writes payments out as positive amounts.", { checked: used.ignore_sign });
  const name = h("input.input", { maxlength: 160, placeholder: "Optional, for example: October close" });

  const form = h("form.stack", { onsubmit: (event) => {
    event.preventDefault();
    working(start, async () => {
      const waiting = jobPanel("Comparing the files");
      form.append(waiting.node);
      try {
        const config = { ...Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, Number(input.value)])), scorer: scorer.value, direction: direction.value, ignore_sign: ignoreSign.firstChild.checked };
        const ids = [base, ...files.map((file) => file.id).filter((id) => chosen.has(id) && id !== base)];
        const result = await runJob("recon/runs", { dataset_ids: ids, config, name: name.value }, waiting.update);
        toast(`Finished: ${percent(result.match_rate)} of the records match.`);
        await page.refresh({ open: result.run_id, section: "overview" });
      } finally {
        waiting.node.remove();
      }
    });
  } },
  step(1, "Choose the files", "The base file is compared with each of the others.", null, list),
  step(2, "Set the rules", "Records with the same reference are paired first. The rest are compared by text, amount and date.", presets, h("div.rules", groups, weights,
    h("fieldset", h("legend", "Options"), h("div.form-grid", field("Score uncertain pairs with", scorer), field("Records to compare", direction)), h("div.top-gap", ignoreSign)))),
  step(3, "Name it and start", "The result opens as soon as the files are compared.", null, h("div.form-grid.name-it", field("Name of this comparison", name)), h("div.row.top-gap", start, problem)));
  return form;
}

function earlier(page) {
  const erase = async (row, control) => {
    if (!await ask({ title: `Delete ${row.name}?`, text: "Its results and decisions are removed. The files stay.", confirm: "Delete", danger: true })) return;
    await working(control, async () => {
      await remove(`recon/runs/${row.id}`);
      toast(`${row.name} was deleted.`);
      await page.refresh({ section: "run" });
    });
  };
  return h("section.panel.flush", h("div.panel-head", h("h3", "Earlier comparisons")), table([
    { label: "Name", main: true, cell: (row) => [h("strong", row.name), h("div.small.quiet", row.summary.files.map((file) => file.name).join(", "))] }, { label: "Matched", align: "right", cell: (row) => percent(row.summary.match_rate) },
    { label: "Open items", align: "right", cell: (row) => number(row.summary.open_items) }, { label: "Records", align: "right", cell: (row) => number(row.summary.files.reduce((sum, file) => sum + file.rows, 0)) }, { label: "Compared", class: "nowrap", cell: (row) => ago(row.created_at) },
    { label: "", align: "right", cell: (row) => h("div.row.end.tools", row.id === page.current?.id ? h("span.quiet.small", "Open now") : button("Open", { small: true, onclick: () => page.open(row.id, "overview").catch(report) }),
      button("Delete", { small: true, icon: "trash", iconOnly: true, kind: "ghost", onclick: (event) => erase(row, event.currentTarget) })) }], page.items, { caption: `Earlier comparisons: ${plural(page.items.length, "run")}` }));
}
