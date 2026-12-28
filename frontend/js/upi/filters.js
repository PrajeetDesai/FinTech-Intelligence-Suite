/* The filter row above the UPI sections. The choice is kept while you move between sections. */
import { debounce, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { date, isoDay, money } from "../core/format.js";
import { icon } from "../core/icons.js";
import { button, field, picker, select, toast } from "../core/ui.js";

const BLANK = { start: "", end: "", payer_bank: [], app: [], type: [], state: [], status: "", min_amount: "", max_amount: "" };
const chosen = (page) => (page.state.filters ??= structuredClone(BLANK));

/** Query parameters for the current choice. */
export const filterParams = (page) => ({ ...chosen(page) });

/** The same choice in the shape the report route expects. */
export function reportFilters(page) {
  const now = chosen(page);
  return { start: now.start || null, end: now.end || null, payer_banks: now.payer_bank, apps: now.app, types: now.type, states: now.state,
    status: now.status || null, min_amount: now.min_amount === "" ? null : Number(now.min_amount), max_amount: now.max_amount === "" ? null : Number(now.max_amount) };
}

export function describeFilters(page) {
  const now = chosen(page);
  return [
    now.start && `dates from ${date(now.start)}`, now.end && `dates up to ${date(now.end)}`,
    ...[now.payer_bank, now.app, now.type, now.state].filter((list) => list.length).map((list) => list.join(", ")),
    now.status && (now.status === "FAILED" ? "failed payments" : "successful payments"),
    now.min_amount !== "" && `amounts from ${money(Number(now.min_amount))}`, now.max_amount !== "" && `amounts up to ${money(Number(now.max_amount))}`,
  ].filter(Boolean).join("; ");
}

/** status: whether success or failure can be chosen here. */
export async function filterRow(page, onchange, { status = false } = {}) {
  const now = chosen(page);
  if (!status) now.status = "";
  const options = await (page.state.options ??= get(`upi/datasets/${page.current.id}/filters`));
  const [first, last] = [isoDay(options.start), isoDay(options.end)];
  const holder = h("div.filters", { role: "search", "aria-label": "Filters" });
  const count = h("span");
  const later = debounce(onchange);
  // Only the count and the clear button change with a choice. The fields stay, so typing and tabbing are not interrupted.
  const show = () => {
    const active = Object.values(now).filter((value) => value.length > 0).length;
    count.textContent = active ? `Filters (${active} in use)` : "Filters";
    clear.hidden = active === 0;
  };
  const set = (key, value, typed = false) => {
    if (now[key] === value) return;
    now[key] = value;
    show();
    (typed ? later : onchange)();
  };
  const input = (key, hint, attributes) => h("input.input", { ...attributes, value: now[key],
    onchange: (event) => event.target.checkValidity() && set(key, event.target.value, true),
    onblur: (event) => { // a date passes through impossible years while it is typed, so it is judged at the end
      if (event.target.checkValidity()) return;
      event.target.value = now[key];
      toast(hint, "warning");
    } });
  const day = (key) => input(key, `Choose a day from ${date(options.start)} to ${date(options.end)}.`, { type: "date", min: first, max: last });
  const amount = (key) => input(key, "Enter an amount of 0 or more.", { type: "number", min: 0, step: "any" });
  const many = (label, key, values) => values.length > 1 && picker(label, values, now[key], (list) => set(key, list));
  const clear = button("Clear filters", { kind: "ghost", icon: "close", onclick: () => {
    Object.assign(now, structuredClone(BLANK));
    draw();
    holder.querySelector("input").focus();
    onchange();
  } });
  function draw() {
    holder.replaceChildren(...[
      h("button.btn.filters-toggle", { type: "button", "aria-expanded": String(page.state.unfolded ?? false), onclick: (event) => {
        page.state.unfolded = !page.state.unfolded;
        event.currentTarget.setAttribute("aria-expanded", page.state.unfolded);
      } }, count, icon("chevron")), // only shown on phones
      field("From", day("start")), field("To", day("end")),
      many("Payer bank", "payer_bank", options.payer_banks), many("UPI app", "app", options.apps), many("Payment type", "type", options.types), many("State", "state", options.states),
      status && field("Result", select([["", "All"], ["SUCCESS", "Successful"], ["FAILED", "Failed"]], now.status, { onchange: (event) => set("status", event.target.value) })),
      h("div.pair", field("Amount from (₹)", amount("min_amount")), field("to (₹)", amount("max_amount"))), clear,
    ].filter(Boolean));
    show();
  }
  draw();
  return holder;
}
