/* The frame of a project page: the horizon with its title, the open dataset, the section scale, and what to show before there is data. */
import { fill, h } from "./dom.js";
import { ApiError, get } from "./api.js";
import { setFinder } from "./command.js";
import { activeJobs, jobPanel, runJob } from "./jobs.js";
import { limb } from "./limb.js";
import { PLACES } from "./places.js";
import { mountShell, suiteInfo } from "./shell.js";
import { button, empty, failure, loading, report, select, toast, waiting, working } from "./ui.js";

/** The title stands on the horizon. A new one rises, and its shadow follows. */
function standingTitle(text) {
  const line = document.querySelector(".title-line");
  const heading = line.querySelector("h1");
  if (heading.textContent === text) return;
  fill(heading, h("span", text));
  line.querySelector(".cast").textContent = text;
  line.classList.toggle("long", text.length > 11);
}

/**
 * setup = {
 *   module, sections: {id: {load, always, scene}}, first: title shown while there is no data,
 *   list(): items to choose from, itemLabel, itemName(item), sourceLine(item): nodes, find(page, text): entries for the command line,
 *   blank: {title, text}, ready(page): what to show instead of blank when only the last step is missing, waiting: words while a scene is empty
 * }
 * A section with scene: true puts its picture into the sky above the content with page.raise(node).
 */
export async function startProject(setup) {
  const { module } = setup;
  const sections = PLACES[module].sections.map((item) => ({ ...item, ...setup.sections[item.id] }));
  const content = document.getElementById("content");
  const horizon = document.getElementById("horizon");
  const lede = document.getElementById("lede");
  const scene = document.getElementById("scene");
  const source = h("div.source-line");
  const badges = new Map();
  const mark = limb(document.getElementById("limb"), sections.map((item) => ({ id: item.id, label: item.label, href: `#${item.id}` })));
  let cleanup = null;
  let visit = 0;

  const page = {
    module,
    items: [],
    current: null,
    state: {}, // kept while the page is open, for example the filters
    go(section, ...rest) {
      const next = `#${[section, ...rest].map((part) => encodeURIComponent(part)).join("/")}`;
      if (location.hash === next) show();
      else location.hash = next;
    },
    /** Fills the sky with a picture. Without one, the title and the monument stand there again. */
    raise(node) {
      fill(scene, node);
      horizon.classList.toggle("open", Boolean(node));
    },
    badge(section, count) {
      if (badges.get(section) === count) return;
      badges.set(section, count);
      mark(place().section.id, badges);
    },
    /** Opens another dataset or run. */
    async open(id, section) {
      page.current = page.items.find((item) => item.id === Number(id)) ?? page.items[0] ?? null;
      page.state = {};
      badges.clear();
      const address = new URL(location.href);
      if (page.current) address.searchParams.set("open", page.current.id);
      else address.searchParams.delete("open");
      if (section) address.hash = section;
      history.replaceState(null, "", address);
      drawSource();
      setup.opened?.(page);
      await show();
    },
    /** Reads the list again after an import, a deletion or a finished job. */
    async refresh({ open, section, quiet } = {}) {
      page.items = await setup.list();
      const wanted = open ?? page.current?.id;
      if (quiet && page.items.some((item) => item.id === page.current?.id)) {
        page.current = page.items.find((item) => item.id === page.current.id);
        drawSource();
        return;
      }
      await page.open(wanted, section);
    },
    reload: () => show(),
  };

  function drawSource() {
    const { current } = page;
    fill(source, current && [
      h("label.source-pick", h("span.sr-only", setup.itemLabel),
        select(page.items.map((item) => [item.id, setup.itemName(item)]), current.id, { onchange: (event) => page.open(event.target.value).catch(report) })),
      setup.sourceLine(current),
    ]);
  }

  function place() {
    const [id, ...rest] = location.hash.slice(1).split("/").map(decodeURIComponent);
    const section = sections.find((item) => item.id === id) ?? sections[0];
    return { section, argument: rest.join("/") };
  }

  async function show() {
    const mine = ++visit;
    const { section, argument } = place();
    const usable = page.current || section.always;
    cleanup?.();
    cleanup = null;
    mark(section.id, badges);
    document.title = `${section.label} · ${PLACES[module].title}`;
    page.raise(section.scene && page.current && waiting(setup.waiting));
    standingTitle(usable ? section.label : setup.first);
    lede.textContent = section.lede;
    const host = h("div.stack");
    fill(content, host);
    if (scrollY > horizon.offsetHeight) scrollTo(0, 0);
    if (!usable) {
      const next = activeJobs(module).length ? null : await setup.ready?.(page).catch(() => null);
      if (mine === visit) fill(host, next || blank());
      return;
    }
    fill(host, loading());
    try {
      const { default: render } = await section.load();
      if (mine !== visit) return;
      const undo = await render(host, page, argument); // replaces the loading note once it has something to show
      if (mine === visit) cleanup = undo ?? null;
      else undo?.();
      if (mine === visit && scene.querySelector(".waiting")) page.raise(null); // the section has no picture this time
    } catch (error) {
      if (mine !== visit) return;
      if (!(error instanceof ApiError)) console.error(error);
      page.raise(null);
      fill(host, failure(error, show));
    }
  }

  function blank() {
    const busy = activeJobs(module)[0];
    if (busy) {
      const waiting = jobPanel(busy.title);
      waiting.update(busy);
      const listen = (event) => event.detail.id === busy.id && waiting.update(event.detail);
      document.addEventListener("jobprogress", listen);
      cleanup = () => document.removeEventListener("jobprogress", listen);
      return waiting.node;
    }
    return empty(setup.blank.title, setup.blank.text,
      button("Load the sample data", { kind: "primary", onclick: (event) => working(event.currentTarget, async () => {
        const waiting = jobPanel("Loading the sample data");
        content.querySelector(".stack").prepend(waiting.node);
        try {
          await runJob(`${module}/samples/import`, {}, waiting.update);
        } finally {
          waiting.node.remove();
        }
      }) }),
      button("Add my own file", { icon: "upload", onclick: () => page.go("data") }));
  }

  fill(document.getElementById("foreground"), source);
  setFinder(async (text) => (page.current && setup.find ? setup.find(page, text) : []), () => page.items.map((item) => ({ label: setup.itemName(item), hint: setup.itemLabel, run: () => page.open(item.id).catch(report) })));
  addEventListener("hashchange", show);
  document.addEventListener("jobdone", (event) => {
    if (event.detail.module !== module) return;
    if (event.detail.status !== "done") {
      if (!page.current) show();
      return;
    }
    // New data arrives while the page is empty: open it. Otherwise only the list changes.
    page.refresh({ quiet: Boolean(page.current) }).catch(report);
  });

  const shell = mountShell(module);
  mark(place().section.id, badges);
  fill(content, loading());
  try {
    const info = await suiteInfo();
    if (!info.modules.some((item) => item.id === module)) {
      fill(content, empty("This project is switched off", "The server was started without it. Start run.py again without the --modules option to use it."));
      return page;
    }
    await shell;
    page.items = await setup.list();
    await page.open(new URLSearchParams(location.search).get("open"));
  } catch (error) {
    fill(content, failure(error, () => location.reload()));
  }
  return page;
}

export { toast, get };
