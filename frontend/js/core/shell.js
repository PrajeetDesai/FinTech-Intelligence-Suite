/* The parts every page shares: masthead, day and night, the command line and the footer. */
import { fill, h } from "./dom.js";
import { get } from "./api.js";
import { openCommand, setModules } from "./command.js";
import { glyph, icon } from "./icons.js";
import { jobsButton } from "./jobs.js";
import { calm, isDark } from "./palette.js";

let details = null;
/** Name, version, projects that are switched on and upload limits. */
export const suiteInfo = () => (details ??= get("info"));

const root = document.documentElement;

function daySwitch() {
  const node = h("button.day-switch", { type: "button" }, h("i.sun"), h("i.moon"));
  const show = () => {
    const label = isDark() ? "Use the light theme" : "Use the dark theme";
    node.setAttribute("aria-label", label);
    node.title = label;
  };
  const apply = (dark, remember) => {
    if (dark) root.setAttribute("data-theme", "dark");
    else root.removeAttribute("data-theme");
    try {
      if (remember) localStorage.setItem("fis-theme", dark ? "dark" : "light");
    } catch {
      /* the choice then lasts until the page is closed */
    }
    show();
    document.dispatchEvent(new Event("themechange"));
  };
  node.addEventListener("click", () => {
    const change = () => apply(!isDark(), true);
    if (document.startViewTransition && !calm) document.startViewTransition(change).ready.catch(() => {}); // a skipped fade still changes the theme
    else change();
  });
  addEventListener("storage", (event) => event.key === "fis-theme" && apply(event.newValue === "dark", false));
  show();
  return node;
}

export async function mountShell(current) {
  const nav = h("nav.site-nav", { "aria-label": "Projects" });
  const link = (id, href, label) => h("a", { href, "aria-current": id === current ? "page" : undefined }, glyph(id), h("span", label));
  fill(document.getElementById("masthead"), h("div.masthead-inner",
    h("a.brand", { href: "/", "aria-label": "FinTech Intelligence Suite, home" }, glyph("home"), h("span", "FinTech Intelligence Suite")), nav,
    h("div.masthead-tools", jobsButton(), h("button.command-button", { type: "button", onclick: openCommand, "aria-label": "Go to, open or find" }, icon("search"), h("span", "Go to or find"), h("kbd", "Ctrl K")), daySwitch())));
  document.querySelector(".skip-link")?.addEventListener("click", (event) => {
    event.preventDefault(); // the address after # belongs to the page sections
    document.getElementById("content").focus();
  });
  const footer = document.getElementById("footer");
  fill(footer, h("div", h("span", "Sample data is synthetic. This application does not connect to any bank or payment system.")));
  try {
    const info = await suiteInfo();
    setModules(info.modules);
    fill(nav, info.modules.map((item) => link(item.id, `/${item.page}`, item.short)), link("history", "/history.html", "History"));
    footer.firstChild.append(h("span", `Version ${info.version}, running on this computer. `, h("a", { href: "/api/docs" }, "API documentation")));
  } catch {
    fill(nav, link("history", "/history.html", "History"));
  }
}
