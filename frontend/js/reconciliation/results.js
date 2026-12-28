/* Results: every pair and every single record, with filters, decisions and downloads. */
import { debounce, fill, h } from "../core/dom.js";
import { get, post } from "../core/api.js";
import { date, money, number, plural } from "../core/format.js";
import { ask, button, field, pagedTable, picker, segmented, select, sheet, table, tag, toast, working } from "../core/ui.js";
import { createReport } from "../shared/reports-section.js";
import { GROUPS, groupTag, joint, legColor, legOf, legSwitch, OPEN_GROUPS, reconSettings, record, runOf, showWaiting } from "./shared.js";

const REPORTS = { open: "exceptions", review: "exceptions", mismatch: "mismatches", missing: "unmatched", duplicate: "duplicates", matched: "full", all: "full" };
const groupsIn = (view) => (view === "open" ? OPEN_GROUPS : view === "all" ? Object.keys(GROUPS) : [view]);

export default async function render(host, page) {
  const [run, settings] = await Promise.all([runOf(page), reconSettings()]);
  const state = (page.state.results = { view: "open", status: [], decision: "", flag: "", search: "", sort: "row", descending: false, ...page.state.results });
  const body = h("div.stack");
  const draw = () => fill(body, section(page, run, legOf(page, run), settings, state));
  fill(host, legSwitch(page, run, () => {
    state.status = [];
    draw();
  }), body);
  draw();
}

function section(page, run, leg, settings, state) {
  const { summary } = leg;
  const [left, right] = [summary.left_name, summary.right_name];
  const labelOf = (row) => ({ missing_right: `Only in ${left}`, missing_left: `Only in ${right}`, duplicate_left: `Duplicate in ${left}`, duplicate_right: `Duplicate in ${right}` })[row.status] ?? row.label;
  const words = (row) => settings.decisions[row.group];
  const count = (view) => groupsIn(view).reduce((sum, group) => sum + (summary.groups[group] ?? 0), 0);
  const tone = { "--two": `var(--${legColor(run, leg)})` };
  let latest = [];

  const rows = pagedTable({
    noun: ["result"], sort: state.sort, descending: state.descending,
    load: async ({ page: at, size, sort, descending }) => {
      Object.assign(state, { sort, descending });
      const data = await get(`recon/legs/${leg.id}/results`, { page: at, size, sort, descending, decision: state.decision, flag: state.flag, search: state.search, ...(state.status.length ? { status: state.status } : { group: groupsIn(state.view) }) });
      latest = data.rows;
      return data;
    },
    columns: [
      { label: left, sort: "row", align: "right", cell: (row) => record(row, "left", row.group === "duplicate" ? "" : undefined) },
      { label: "Result", main: true, align: "center", cell: (row) => [joint(row.status), groupTag(row.group, row.status_label), row.cause_label && h("div.small.quiet", row.cause_label), row.original_row !== null && h("div.small.quiet", `Repeats row ${row.original_row}`)] },
      { label: right, class: "other", cell: (row) => record(row, "right", row.group === "duplicate" ? "" : undefined) },
      { label: "Difference", sort: "difference", align: "right", cell: gap }, { label: "Score", sort: "score", align: "right", cell: (row) => (row.score === null ? "–" : row.score.toFixed(2)) },
      { label: "Decision", class: "nowrap", cell: (row) => (row.decision ? decisionTag(row, words(row)) : h("div.row.tools",
        button(words(row).accepted, { icon: "check", small: true, iconOnly: true, onclick: (event) => decide(row, "accepted", undefined, event.currentTarget) }), button(words(row).rejected, { icon: "close", small: true, iconOnly: true, onclick: (event) => decide(row, "rejected", undefined, event.currentTarget) }))) }],
    onrow: open, rowLabel: (row) => `Open ${row.status_label}`, caption: "Results",
  });

  /** Saves a decision, then updates the counts that depend on it. */
  function decide(row, decision, note, control) {
    return working(control, async () => {
      const saved = await post(`recon/results/${row.id}/decision`, { decision, note });
      leg.review = saved.review;
      showWaiting(page, run);
      await rows.refresh();
      return saved;
    });
  }

  function open(first) {
    const holder = h("div.stack.tight", { vars: tone });
    const close = sheet("Compare the records", `${left} and ${right}`, holder);
    const show = (row) => {
      const note = h("textarea", { maxlength: 2000, value: row.note ?? "", placeholder: "Optional: what you found" });
      const save = (decision) => async (event) => {
        const at = latest.findIndex((item) => item.id === row.id);
        const next = [...latest.slice(at + 1), ...latest.slice(0, at)].find((item) => !item.decision);
        const saved = await decide(row, decision, note.value, event.currentTarget);
        if (!saved) return;
        if (decision === row.decision) toast("The note was saved.");
        else if (decision === null) show({ ...row, decision: null, note: saved.note });
        else if (next) show(next);
        else {
          close();
          toast("Saved. Nothing else on this page is waiting.");
        }
      };
      fill(holder, h("div.row.meeting", joint(row.status), groupTag(row.group, row.status_label), row.score !== null && h("span.quiet", `Score ${row.score.toFixed(2)}`), row.decision && decisionTag(row, words(row))), h("p.lead", row.explanation), sideBySide(row, left, right),
        h("div", field("Note", note)), h("div.row", button(words(row).accepted, { kind: "primary", icon: "check", onclick: save("accepted") }), button(words(row).rejected, { icon: "close", onclick: save("rejected") }),
          row.decision && button("Save the note", { kind: "ghost", onclick: save(row.decision) }), row.decision && button("Remove the decision", { kind: "ghost", onclick: save(null) })),
        !row.decision && h("p.quiet.small", "After a decision, the next waiting result on this page opens."));
      holder.closest("dialog")?.scrollTo(0, 0);
    };
    show(first);
  }

  /* ------------------------------------------------------------ choices above the table */
  const filters = h("div.filters");
  const bulk = h("div");
  const pick = (key) => (value) => {
    state[key] = value;
    rows.restart();
  };
  function drawFilters() {
    const kinds = summary.statuses.filter((row) => groupsIn(state.view).includes(row.group) && row.count > 0);
    const search = h("input.input", { type: "search", value: state.search, placeholder: "Reference, name or text", oninput: debounce(() => pick("search")(search.value)) });
    const report = (format) => (event) => createReport("recon", { run_id: run.id, leg_id: leg.id, kind: REPORTS[state.view], format }, event.currentTarget);
    fill(filters, field("Search", search), kinds.length > 1 && picker("Result", kinds.map((row) => [row.status, labelOf(row)]), state.status, pick("status")),
      field("Decision", select([["", "All"], ["pending", "Waiting"], ["accepted", words({ group: state.view })?.accepted ?? "Accepted"], ["rejected", words({ group: state.view })?.rejected ?? "Rejected"]], state.decision, { onchange: (event) => pick("decision")(event.target.value) })),
      field("Difference", select([["", "All"], ["amount", "Amount differs"], ["date", "Date differs"]], state.flag, { onchange: (event) => pick("flag")(event.target.value) })),
      h("div.row.push", button("Excel", { icon: "download", "aria-label": "Download these results as Excel", onclick: report("xlsx") }), button("CSV", { icon: "download", "aria-label": "Download these results as CSV", onclick: report("csv") }), !["all", "matched"].includes(state.view) && button("PDF", { icon: "download", "aria-label": "Download these results as PDF", onclick: report("pdf") })));
    const least = h("input.input", { type: "number", min: 0.5, max: 1, step: 0.01, value: 0.8, required: true });
    fill(bulk, state.view === "review" && h("form.panel.bulk", { onsubmit: async (event) => {
      event.preventDefault();
      const control = event.submitter;
      if (!await ask({ title: "Accept all of these at once?", text: `Every waiting possible match with a score of ${Number(least.value).toFixed(2)} or more is marked “${settings.decisions.review.accepted}”. You can still change each one.`, confirm: "Accept them" })) return;
      await working(control, async () => {
        const { accepted, review } = await post(`recon/legs/${leg.id}/accept-above`, { minimum_score: Number(least.value) });
        leg.review = review;
        showWaiting(page, run);
        toast(accepted ? `${plural(accepted, "possible match", "possible matches")} accepted.` : "No waiting match reaches this score.", accepted ? "good" : "info");
        await rows.refresh();
      });
    } }, h("p", "Accept every waiting match with a score of at least"), least, h("button.btn", { type: "submit" }, "Accept them")));
  }
  drawFilters();
  const tabs = [["open", "Open items"], ...OPEN_GROUPS.map((key) => [key, GROUPS[key].label]), ["matched", GROUPS.matched.label], ["all", "Everything"]];
  return [
    h("div.scroll-x", segmented("Show", tabs.map(([key, label]) => [key, `${label} (${number(count(key))})`]), state.view, (value) => {
      Object.assign(state, { view: value, status: [] });
      drawFilters();
      rows.restart();
    })),
    filters, bulk, h("section.panel.flush.ledger", { vars: tone }, rows.node),
  ];
}

const decisionTag = (row, words) => tag(words[row.decision], row.decision === "accepted" ? "good" : "serious", row.decision === "accepted" ? "check" : "close");

function gap(row) {
  if (row.left_row === null || row.right_row === null) return "–";
  const days = row.date_diff_days;
  const shown = [row.amount_diff !== 0 && h("div", { class: row.amount_flag ? "off" : "" }, money(row.amount_diff, true)), days !== 0 && h("div.small", { class: row.date_flag ? "off" : "quiet" }, plural(Math.abs(days), "day"))].filter(Boolean);
  return shown.length ? shown : h("span.quiet", "None");
}

function sideBySide(row, left, right) {
  const pair = row.left_row !== null && row.right_row !== null;
  const value = (side, name) => row[`${side}_${name}`];
  const lines = [["Row in the file", "row", number], ["Date", "date", date], ["Amount", "amount", (amount) => money(amount, true)], ["Reference", "reference"], ["Description", "description"], ["Counterparty", "counterparty"]];
  const same = (name) => {
    if (!pair || name === "row") return "";
    const [a, b] = [value("left", name), value("right", name)];
    if (a === null || b === null) return a === b ? "" : h("span.quiet.small", "Missing on one side");
    if (name === "amount" && a !== b) return tag(money(row.amount_diff, true), row.amount_flag ? "serious" : "", row.amount_flag ? "alert" : "");
    if (name === "date" && a !== b) return tag(plural(Math.abs(row.date_diff_days), "day"), row.date_flag ? "serious" : "", row.date_flag ? "alert" : "");
    return String(a).toLowerCase() === String(b).toLowerCase() ? tag("Same", "good") : h("span.quiet.small", "Differs");
  };
  const cell = (side) => ([, name, format]) => (value(side, `${name}`) === null ? h("span.quiet", value(side, "row") === null ? "No record" : "–") : (format ?? String)(value(side, name)));
  return table([{ label: "", main: true, class: "quiet", cell: ([label]) => label }, { label: left, class: "breaks", cell: cell("left") }, { label: right, class: "breaks", cell: cell("right") }, pair && { label: "Compared", class: "nowrap full", cell: ([, name]) => same(name) }], lines, { caption: "The two records side by side" });
}
