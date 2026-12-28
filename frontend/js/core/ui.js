/* Controls and messages used on every page. */
import { fill, h, uid } from "./dom.js";
import { icon } from "./icons.js";
import { plural } from "./format.js";
import { calm } from "./palette.js";

/* ------------------------------------------------------------ buttons and fields */
export function button(label, { icon: name, kind = "", small = false, iconOnly = false, ...attributes } = {}) {
  const classes = ["btn", kind, small && "small", iconOnly && "icon-only"].filter(Boolean).join(" ");
  if (iconOnly) Object.assign(attributes, { "aria-label": label, title: label });
  return h("button", { type: "button", class: classes, ...attributes }, name && icon(name), !iconOnly && label);
}

/** Runs an action from a button: blocks a second click and shows any error as a message. */
export async function working(control, action) {
  if (control?.getAttribute("aria-busy") === "true") return undefined;
  control?.setAttribute("aria-busy", "true");
  if (control) control.disabled = true;
  try {
    return await action();
  } catch (error) {
    report(error);
    return undefined;
  } finally {
    control?.removeAttribute("aria-busy");
    if (control) control.disabled = false;
  }
}

export function field(label, control, hint) {
  const id = control.id || (control.id = uid("field"));
  return h("div.field", h("label", { for: id }, label), control, hint && h("span.hint", hint));
}

/** options: ["a"] or [[value, label]] */
export function select(options, value, attributes = {}) {
  const node = h("select", attributes, options.map((item) => {
    const [key, label] = Array.isArray(item) ? item : [item, item];
    return h("option", { value: String(key ?? "") }, label);
  }));
  node.value = String(value ?? "");
  return node;
}

export function check(label, attributes = {}) {
  return h("label.check", h("input", { type: "checkbox", ...attributes }), h("span", label));
}

export function segmented(label, options, value, onpick, small = false) {
  const node = h("div.segmented", { role: "group", "aria-label": label, class: small ? "small" : "" });
  const mark = (chosen) => node.childNodes.forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.value === String(chosen))));
  fill(node, options.map(([key, text]) => h("button", { type: "button", data: { value: String(key) }, onclick: () => {
    mark(key);
    onpick(key);
  } }, text)));
  mark(value);
  return node;
}

/** A drop-down with check boxes. Reports the chosen values when it closes. */
export function picker(label, options, chosen, onpick) {
  const selected = new Set(chosen);
  const caption = h("span");
  const node = h("details.picker", h("summary", { "aria-label": label }, caption), h("div.picker-list"));
  const show = () => {
    const labels = options.map((item) => (Array.isArray(item) ? item : [item, item]));
    caption.textContent = selected.size === 0 ? "All" : selected.size === 1 ? labels.find(([key]) => selected.has(key))?.[1] : `${selected.size} chosen`;
    node.classList.toggle("set", selected.size > 0);
  };
  let before = "";
  fill(node.lastChild, options.map((item) => {
    const [key, text] = Array.isArray(item) ? item : [item, item];
    return h("label", h("input", { type: "checkbox", checked: selected.has(key), onchange: (event) => {
      if (event.target.checked) selected.add(key);
      else selected.delete(key);
      show();
    } }), text);
  }));
  node.addEventListener("toggle", () => {
    const now = [...selected].sort().join("|");
    if (!node.open) {
      if (now !== before) onpick([...selected]);
      return;
    }
    before = now;
    const list = node.lastChild; // moved left when it would run past the edge of a narrow screen
    list.style.left = "0px";
    list.style.left = `${Math.min(0, document.documentElement.clientWidth - 12 - list.getBoundingClientRect().right)}px`;
  });
  show();
  return h("div.field", h("span", label), node);
}
document.addEventListener("pointerdown", (event) => {
  document.querySelectorAll("details.picker[open]").forEach((node) => !node.contains(event.target) && (node.open = false));
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  document.querySelectorAll("details.picker[open]").forEach((node) => {
    node.open = false;
    node.firstChild.focus();
  });
});

/* ------------------------------------------------------------ tags and notices */
const TONE_ICONS = { good: "check", warning: "alert", serious: "alert", critical: "alert", info: "info" };

export function tag(label, tone = "", name = TONE_ICONS[tone]) {
  return h("span.tag", { class: tone }, name && icon(name), label);
}
export function notice(content, tone = "info") {
  return h("div.notice", { class: tone, role: tone === "critical" ? "alert" : undefined }, icon(TONE_ICONS[tone] ?? "info"), h("div", content));
}
export function empty(title, text, ...actions) {
  return h("div.empty", h("h2", title), text && h("p", text), actions.length > 0 && h("div.row", actions));
}
export const loading = (text = "Loading") => h("div.loading", { role: "status" }, h("span.spinner"), text);
/** The same for a whole scene: a disc crosses the empty sky until the picture is there. */
export const waiting = (text = "Loading") => h("div.waiting", { role: "status" }, h("div.waiting-sky", h("i")), h("p", text));
export function failure(error, retry) {
  return notice([h("p", error.message), retry && h("button.link-btn", { type: "button", onclick: retry }, "Try again")], "critical");
}
export function stamp(origin) {
  return origin === "synthetic" ? h("span.stamp", { title: "Made up by this application. Not real financial data." }, "Synthetic data")
    : h("span.stamp.plain", { title: "Added from a file by a user of this application." }, "Uploaded file");
}
export const bullets = (items) => h("ul.bullets", items.map((item) => h("li", item)));
export const facts = (pairs) => h("dl.facts", pairs.filter(Boolean).map(([name, value]) => [h("dt", name), h("dd", value)]));
export const progress = (share) => h("div.progress", { role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(share * 100) },
  h("i", { vars: { "--share": share } }));

/** Figures that stand on one line. items: {label, value, sub} */
export function stats(items) {
  return h("dl.stats", items.filter(Boolean).map((item) => h("div.stat", h("dt", item.label), h("dd", item.value), item.sub && h("dd.sub", item.sub))));
}

/** A large figure that runs up to its value once. Screen readers get the value straight away. */
export function tally(value, format) {
  const shown = h("span", { "aria-hidden": "true" }, format(calm ? value : 0));
  if (!calm) {
    const from = performance.now();
    const run = (now) => {
      const part = Math.min(1, (now - from) / 1100);
      shown.textContent = format(value * (1 - (1 - part) ** 4));
      if (part < 1) requestAnimationFrame(run);
    };
    requestAnimationFrame(run);
  }
  return [shown, h("span.sr-only", format(value))];
}

export function panel(title, note, ...content) {
  return h("section.panel", h("div.panel-head", h("div", h("h3", title), note && h("p", note))), content);
}

/* ------------------------------------------------------------ messages, questions and side sheets */
let tray;
export function toast(message, tone = "good", action) {
  if (!tray) {
    tray = h("div.toasts", { role: "status", "aria-live": "polite" });
    document.body.append(tray);
  }
  // A modal dialog covers the page, so messages move into it while it is open.
  (document.querySelector("dialog[open]") ?? document.body).append(tray);
  const close = () => node.remove();
  const node = h("div.toast", { class: tone }, icon(TONE_ICONS[tone] ?? "info"), h("div", message, action && h("div", h("button.link-btn", {
    type: "button", onclick: () => { close(); action.run(); } }, action.label))),
  button("Close message", { icon: "close", kind: "ghost", small: true, iconOnly: true, onclick: close }));
  tray.append(node);
  setTimeout(close, tone === "critical" ? 12_000 : 6000);
}
export function report(error) {
  if (error?.name === "AbortError") return;
  if (!error?.status) console.error(error);
  toast(error?.message ?? "Something went wrong.", "critical");
}

export function ask({ title, text, confirm = "Continue", danger = false, content }) {
  return new Promise((resolve) => {
    const dialog = h("dialog", h("form.dialog-body", { method: "dialog" }, h("h2", title), text && h("p", text), content,
      h("div.row.end", h("button.btn", { value: "" }, "Cancel"), h("button.btn", { value: "yes", class: danger ? "danger" : "primary" }, confirm))));
    dialog.addEventListener("close", () => {
      resolve(dialog.returnValue === "yes");
      dialog.remove();
    });
    document.body.append(dialog);
    dialog.showModal();
  });
}

/** Opens a panel from the right edge. Returns a function that closes it. */
export function sheet(title, subtitle, content, onclose) {
  const heading = uid("sheet");
  const dialog = h("dialog.sheet", { "aria-labelledby": heading });
  const close = () => dialog.close();
  fill(dialog, h("div.sheet-head", h("div", h("h2", { id: heading }, title), subtitle && h("p.quiet", subtitle)),
    button("Close", { icon: "close", kind: "ghost", iconOnly: true, onclick: close })), h("div.sheet-body", content));
  dialog.addEventListener("click", (event) => event.target === dialog && close());
  dialog.addEventListener("close", () => {
    if (tray && dialog.contains(tray)) document.body.append(tray);
    dialog.remove();
    onclose?.();
  });
  document.body.append(dialog);
  dialog.showModal();
  return close;
}

/* ------------------------------------------------------------ loading data into a region */
/** Spinner on the first load, dimmed content on later ones. A late answer never replaces a newer one. */
export function region(host, load, draw) {
  let turn = 0;
  let drawn = false;
  return async function refresh() {
    const mine = ++turn;
    if (drawn) host.classList.add("refreshing");
    else fill(host, loading());
    try {
      const data = await load();
      if (mine !== turn) return;
      const focused = host.contains(document.activeElement) ? document.activeElement : null;
      fill(host, draw(data));
      if (focused?.isConnected) focused.focus({ preventScroll: true }); // a control that is used again keeps the focus
      drawn = true;
    } catch (error) {
      if (mine !== turn || error.name === "AbortError") return;
      if (!error.status) console.error(error);
      fill(host, failure(error, refresh));
      drawn = false;
    } finally {
      if (mine === turn) host.classList.remove("refreshing");
    }
  };
}

/* ------------------------------------------------------------ tables */
/** columns: {label, cell(row), align, sort, class, main}. A main column makes each row a card on phones, with that column as its heading. */
export function table(columns, rows, { sort, onsort, onrow, selected, caption, rowLabel } = {}) {
  const shown = columns.filter(Boolean);
  const cards = shown.some((column) => column.main);
  const role = (name) => (cards ? name : undefined); // some browsers forget that a table is one when its rows are drawn as cards
  const heading = (column) => {
    const active = sort && column.sort === sort.key;
    const text = column.sort && onsort
      ? h("button", { type: "button", onclick: () => onsort(column.sort) }, column.label, active && icon(sort.descending ? "down" : "up"))
      : column.label;
    return h("th", { scope: "col", role: role("columnheader"), class: column.align, "aria-sort": active ? (sort.descending ? "descending" : "ascending") : undefined }, text);
  };
  const line = (row) => {
    const open = onrow && ((event) => {
      if (event.type === "keydown" && !["Enter", " "].includes(event.key)) return;
      if (event.target.closest("a, button, input, select, label") && event.target !== event.currentTarget) return;
      event.preventDefault();
      onrow(row);
    });
    return h("tr", { role: role("row"), class: [onrow && "clickable", selected?.(row) && "selected"].filter(Boolean).join(" "), tabindex: onrow ? 0 : undefined,
      "aria-label": onrow && rowLabel?.(row), onclick: open || undefined, onkeydown: open || undefined },
    shown.map((column) => h("td", { role: role("cell"), class: [column.align, column.class, column.main && "main"].filter(Boolean).join(" "),
      data: cards && !column.main && column.label && { label: column.label } }, column.cell(row))));
  };
  const lines = rows.map(line);
  shown.forEach((_column, at) => alignBars(lines.map((node) => node.cells[at])));
  return h("div.table-wrap", h("table", { class: cards ? "card-table" : "", role: role("table") }, caption && h("caption.sr-only", caption),
    h("thead", { role: role("rowgroup") }, h("tr", { role: role("row") }, shown.map(heading))), h("tbody", { role: role("rowgroup") }, lines)));
}

/** A table that asks the server for one page at a time. load({page, size, sort, descending}) */
export function pagedTable({ load, columns, noun, size = 25, sort, descending = true, blank = "Nothing matches these filters.", ...options }) {
  const host = h("div");
  const state = { page: 1, size, sort, descending };
  const refresh = region(host, () => load(state), (data) => {
    if (data.total === 0) return h("div.empty", h("p", blank));
    const move = (step) => () => {
      state.page += step;
      refresh();
    };
    const first = (data.page - 1) * data.size + 1;
    return [
      table(typeof columns === "function" ? columns(data) : columns, data.rows, { ...options,
        sort: state.sort && { key: state.sort, descending: state.descending },
        onsort: (key) => {
          state.descending = key === state.sort ? !state.descending : true;
          Object.assign(state, { sort: key, page: 1 });
          refresh();
        } }),
      h("div.table-foot", h("span", data.total <= data.size ? plural(data.total, noun[0], noun[1])
        : `${first.toLocaleString("en-IN")} to ${(first + data.rows.length - 1).toLocaleString("en-IN")} of ${plural(data.total, noun[0], noun[1])}`),
      data.pages > 1 && h("div.pager",
        button("Previous page", { icon: "left", small: true, iconOnly: true, disabled: data.page <= 1, onclick: move(-1) }),
        h("span", `Page ${data.page} of ${data.pages}`),
        button("Next page", { icon: "right", small: true, iconOnly: true, disabled: data.page >= data.pages, onclick: move(1) }))),
    ];
  });
  refresh();
  return { node: host, refresh, restart: () => { state.page = 1; refresh(); } };
}

/** A number with a bar, for rankings inside a table. */
export function bar(share, text, color) {
  return h("div.cell-bar", h("i", { vars: { "--share": Math.max(0, Math.min(1, share)), ...(color && { "--bar": `var(--${color})` }) } }), h("span.num", text));
}
/** Gives the numbers of bars that belong together one width, so that all the bars share one scale. */
function alignBars(nodes) {
  const numbers = nodes.flatMap((node) => [...node.querySelectorAll(".cell-bar > .num")]);
  const longest = Math.max(0, ...numbers.map((node) => node.textContent.length));
  numbers.forEach((node) => (node.style.minWidth = `${longest}ch`));
  return nodes;
}
/** A short list of labelled bars. rows: [label, share, text] */
/** What pushed an estimate up or down. items = [{label, effect, value, typical}] with effects as shares of 1. */
export function drivers(items) {
  const strongest = Math.max(...items.map((item) => Math.abs(item.effect)), 0.001);
  return h("ul.drivers", items.map((item) => h("li", h("div", h("span", item.label), h("div.small.quiet", `${item.value}; typical is ${item.typical}`)),
    h("div.driver-bar", { class: item.effect > 0 ? "up" : "down", vars: { "--share": Math.abs(item.effect) / strongest } }, h("i")), h("span.num", `${item.effect > 0 ? "+" : "−"}${Math.abs(item.effect * 100).toFixed(1)} points`))));
}
export const barList = (rows) => h("div.bar-list", alignBars(rows.map(([label, share, text]) => h("div", h("span", label), bar(share, text)))));
