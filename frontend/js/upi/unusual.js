/* Unusual payments: run the detector, then look through what it flagged. */
import { debounce, fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { figure } from "../core/charts.js";
import { ago, dateTime, money, moneyShort, number, parse, percent, plural } from "../core/format.js";
import { jobPanel, runJob } from "../core/jobs.js";
import { bar, button, field, notice, pagedTable, region, report, segmented, stats, toast, working } from "../core/ui.js";
import { showPayment } from "./payments.js";
import { paymentSky } from "./sky.js";

export default async function render(host, page) {
  const { id } = page.current;
  const path = `upi/datasets/${id}/anomalies`;
  const state = (page.state.unusual ??= { category: "", search: "" });
  const body = h("div.stack");
  const refresh = region(body, () => get(path, { size: 5 }), draw);

  const amount = h("input", { type: "range", min: 0.2, max: 5, step: 0.1, value: 1, "aria-label": "Share of payments to flag", oninput: () => showAmount() });
  const label = h("strong");
  const showAmount = () => { label.textContent = `${Number(amount.value).toFixed(1)}%, about ${plural(Math.round((page.current.row_count * amount.value) / 100), "payment")}`; };
  showAmount();
  const runner = h("section.panel", h("div.panel-head", h("div", h("h3", "Run the check"),
    h("p", "An isolation forest compares every payment with the payer's own habits and with everyone else: amount, speed, time, place, failures and combinations. You decide how many of the most unusual ones to see."))),
  h("div.runner", field("Share to flag", amount), h("div", label), button("Run the check", { kind: "primary", onclick: (event) => working(event.currentTarget, async () => {
    const waiting = jobPanel("Checking payments");
    runner.append(waiting.node);
    try {
      const result = await runJob(`${path}/run`, { share: Number(amount.value) / 100 }, waiting.update);
      toast(`The check finished. ${plural(result.flagged ?? 0, "payment")} flagged.`);
      state.category = "";
      await refresh();
    } finally {
      waiting.node.remove();
    }
  }) })));
  fill(host, body);
  await refresh();

  function draw(data) {
    if (!data.run) return [notice("This dataset has not been checked yet. Choose how many payments to flag and run the check."), runner];
    const { summary } = data.run;
    const names = data.categories;
    const counts = Object.entries(names).map(([key, name]) => ({ key, name, count: summary.categories[name] ?? 0 })).filter((item) => item.count).sort((a, b) => b.count - a.count);
    const sky = paymentSky({ points: data.points, days: data.by_day, names, cutoff: summary.cutoff, period: [parse(page.current.period_start), parse(page.current.period_end)], onpick: (star) => explain(star).catch(report) });
    sky.choose(state.category);
    const list = pagedTable({
      noun: ["flagged payment"], load: ({ page: at, size }) => get(path, { page: at, size, category: state.category, search: state.search }).then((reply) => reply.table),
      columns: [
        { label: "Unusualness", cell: (row) => bar(row.score / 100, row.score.toFixed(0)) }, { label: "Kind", cell: (row) => names[row.category] },
        { label: "Why", main: true, class: "wide", cell: (row) => row.reasons.map((text) => h("div", text)) }, { label: "Amount", align: "right", cell: (row) => money(row.amount, true) },
        { label: "Time", class: "nowrap", cell: (row) => dateTime(row.timestamp, false) }, { label: "Payer", cell: (row) => [row.payer_id, h("div.small.quiet", row.payer_bank)] }],
      onrow: showPayment, rowLabel: (row) => `Details of ${row.txn_id}`, caption: "Flagged payments" });

    const pick = (key) => {
      state.category = key;
      sky.choose(key);
      list.restart();
    };
    /** The star knows only its place; the reasons come with the full record. */
    async function explain(star) {
      const { table: found } = await get(path, { search: star.txn_id, size: 5 });
      const row = found.rows.find((item) => item.id === star.id);
      if (row) showPayment(row);
    }
    const { planted } = summary;
    const box = h("input.input", { type: "search", value: state.search, placeholder: "Search by transaction, payer or payee", "aria-label": "Search flagged payments", oninput: debounce(() => {
      state.search = box.value;
      list.restart();
    }) });
    return [
      stats([{ label: "Flagged", value: number(summary.flagged), sub: `of ${plural(summary.checked, "payment")} (${percent(summary.share)})` }, { label: "Value flagged", value: moneyShort(summary.value_flagged) },
        { label: "Cut-off", value: summary.cutoff.toFixed(0), sub: "out of 100. Payments above it are flagged." },
        { label: "Last check", value: ago(data.run.created_at), sub: h("button.link-btn", { type: "button", onclick: () => {
          runner.scrollIntoView({ block: "center", behavior: "smooth" });
          amount.focus({ preventScroll: true });
        } }, "Run it again with another share") }]),
      figure({ className: "bleed", title: "When and how much", note: `One payment can have several reasons. It is counted under its strongest one.${summary.flagged > data.points.length ? ` The ${data.points.length} most unusual are shown.` : ""}`,
        chart: { node: () => h("div", h("div.scroll-x.kinds", segmented("Kind of unusual payment", [["", `All (${number(summary.flagged)})`], ...counts.map((item) => [item.key, `${item.name} (${number(item.count)})`])], state.category, pick)), sky.node),
          table: () => ({ rows: data.points.filter((item) => !state.category || item.category === state.category), columns: [{ label: "Time", cell: (row) => dateTime(row.timestamp) }, { label: "Kind", cell: (row) => names[row.category] }, { label: "Amount", align: "right", cell: (row) => money(row.amount, true) }, { label: "Unusualness", align: "right", cell: (row) => row.score.toFixed(0) }] }) } }),
      planted && notice([h("strong", `${planted.found} of the ${planted.planted} planted problems were found.`), ` This synthetic dataset has known problems hidden in it, so the detector can be checked. The other flagged payments are unusual but were not planted.`], "good"),
      h("section.panel.flush", h("div.toolbar", box, h("span.quiet.small", "Unusual does not mean wrong. Check before you act.")), list.node), runner,
    ];
  }
}
