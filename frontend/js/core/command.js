/* The command line: go anywhere, open a dataset, find an account or a payment, or switch day and night. Ctrl K or / opens it. */
import { debounce, fill, h, uid } from "./dom.js";
import { glyph, icon } from "./icons.js";
import { PLACES } from "./places.js";

let modules = [];
let finder = null; // set by a project page: async (text) => [{label, hint, run}]
let extras = () => []; // set by a project page: more commands, for example its datasets

export function setModules(list) {
  modules = list;
}
export function setFinder(find, more) {
  finder = find;
  extras = more ?? extras;
}

const go = (address) => () => {
  if (address.startsWith(location.pathname + "#")) location.hash = address.split("#")[1];
  else location.href = address;
};

function commands() {
  const here = document.documentElement.dataset.module;
  const ordered = [...modules].sort((a, b) => Number(b.id === here) - Number(a.id === here));
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  return [
    ...ordered.map((item) => ({ group: PLACES[item.id].title, sign: item.id, items: PLACES[item.id].sections.map((section) => ({ label: section.label, hint: section.lede, run: go(`${PLACES[item.id].page}#${section.id}`), words: `${item.short} ${section.id}` })) })),
    { group: "Open", sign: here ?? "home", items: extras() },
    { group: "Suite", sign: "home", items: [{ label: "Home", hint: "The observatory", run: go("/") }, { label: "History", hint: "What happened in every project", run: go("/history.html"), words: "log jobs" },
      { label: dark ? "Day" : "Night", hint: `Use the ${dark ? "light" : "dark"} theme`, run: () => document.querySelector(".day-switch")?.click(), words: "theme light dark mode" },
      { label: "API documentation", hint: "All addresses of the server", run: go("/api/docs"), words: "docs swagger" }] },
  ];
}

/** Every word that was typed must start a word of the entry. */
function fits(item, group, text) {
  const words = `${item.label} ${item.words ?? ""} ${group} ${item.hint ?? ""}`.toLowerCase().split(/[^\p{L}\p{N}]+/u);
  return text.toLowerCase().split(/\s+/).filter(Boolean).every((part) => words.some((word) => word.startsWith(part)));
}

export function openCommand() {
  if (document.querySelector("dialog[open]")) return;
  const listId = uid("commands");
  const list = h("div.command-list", { id: listId, role: "listbox", "aria-label": "Results" });
  const box = h("input", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": listId, "aria-label": "Go to, open or find", placeholder: "Go to, open or find", autocomplete: "off", spellcheck: "false" });
  const dialog = h("dialog.command", { "aria-label": "Command line" }, box, h("div.command-scale"), list);
  let rows = [];
  let at = 0;
  let found = [];
  let turn = 0;

  function choose(next, scroll = true) {
    at = Math.max(0, Math.min(rows.length - 1, next));
    rows.forEach((row, index) => row.node.setAttribute("aria-selected", String(index === at)));
    box.setAttribute("aria-activedescendant", rows[at]?.node.id ?? "");
    if (scroll) rows[at]?.node.scrollIntoView({ block: "nearest" });
  }
  function run(row) {
    dialog.close();
    row?.item.run();
  }
  function draw() {
    const text = box.value.trim();
    const groups = commands().map((group) => ({ ...group, items: group.items.filter((item) => !text || fits(item, group.group, text)) }));
    if (found.length) groups.unshift({ group: "Found in the open dataset", sign: "search", items: found });
    rows = [];
    fill(list, groups.filter((group) => group.items.length).map((group) => h("div", { role: "group", "aria-label": group.group }, h("h3", group.group), h("ul", group.items.map((item) => {
      const row = { item };
      row.node = h("li", { id: uid("command"), role: "option", onclick: () => run(row), onpointermove: () => rows[at] !== row && choose(rows.indexOf(row), false) }, group.sign === "search" ? icon("search") : glyph(group.sign), h("div", h("strong", item.label), item.hint && [" ", h("span", item.hint)]));
      rows.push(row);
      return row.node;
    })))));
    if (!rows.length) fill(list, h("p.command-none", `Nothing here is called “${text}”.`));
    choose(0);
  }
  const search = debounce(async () => {
    const mine = ++turn;
    const text = box.value.trim();
    const answer = finder && text.length > 2 ? await finder(text).catch(() => []) : [];
    if (mine !== turn || !dialog.open) return;
    found = answer;
    draw();
  }, 220);
  box.addEventListener("input", () => {
    found = [];
    draw();
    search();
  });
  dialog.addEventListener("keydown", (event) => {
    const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 6, PageUp: -6 }[event.key];
    if (step) choose(at + step);
    else if (event.key === "Enter") run(rows[at]);
    else return;
    event.preventDefault();
  });
  dialog.addEventListener("click", (event) => event.target === dialog && dialog.close());
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  draw();
  dialog.showModal();
  box.focus();
}

document.addEventListener("keydown", (event) => {
  const typing = event.target.closest?.("input, textarea, select, [contenteditable]");
  if (((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") || (event.key === "/" && !typing && !event.ctrlKey && !event.metaKey)) {
    event.preventDefault();
    openCommand();
  }
});
