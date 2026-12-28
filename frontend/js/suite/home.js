/* The home page: a court with three instruments, one for each project. In front of each stands its latest reading. */
import { fill, h, svg } from "../core/dom.js";
import { get } from "../core/api.js";
import { ago, milliseconds, moneyShort, number, percent, plural } from "../core/format.js";
import { glyph } from "../core/icons.js";
import { activeJobs, runJob } from "../core/jobs.js";
import { mountShell, suiteInfo } from "../core/shell.js";
import { button, facts, failure, loading, progress, stamp, tally, working } from "../core/ui.js";
import { distance } from "../reconciliation/coins.js";

/** face(card) says what the instrument shows, or nothing while the project has no result. */
const PLACES = {
  upi: {
    purpose: "Payment trends, bank performance, unusual payments and failure prediction.",
    links: [["failures", "Why payments fail"], ["unusual", "Unusual payments"], ["predict", "Predict a payment"]],
    face: ({ dataset, headline, profile }) => dataset && {
      name: dataset.name, origins: [dataset.origin], figure: tally(headline.success_rate, percent), meaning: `of ${number(headline.transactions)} payments succeeded`,
      facts: [["Value", moneyShort(headline.value)], ["Failed payments", number(headline.failed)], headline.median_response === null ? ["Average payment", moneyShort(headline.average_amount)] : ["Usual response time", milliseconds(headline.median_response)]],
      drawing: hours(profile), caption: "Payments of each hour, from midnight to midnight. The part below the line failed.",
    },
  },
  aml: {
    purpose: "Transfer networks, circular flows, account scores and alerts for human review.",
    links: [["network", "Explore the network"], ["alerts", "Review alerts"], ["accounts", "Ranked accounts"]],
    face: ({ dataset, summary, waiting }) => dataset && {
      name: dataset.name, origins: [dataset.origin], figure: summary ? tally(waiting, (value) => number(Math.round(value))) : "–", meaning: summary ? `${waiting === 1 ? "alert waits" : "alerts wait"} for a person to review` : "not analysed yet",
      facts: summary ? [["Accounts", number(summary.accounts)], ["Transfers", number(summary.transfers)], ["Value moved", moneyShort(summary.value)]] : [],
      note: "Alerts are possible indicators, not proof of a crime.",
      drawing: summary && rays(summary.alerts_by_pattern), caption: "One ray for each kind of alert. A longer ray means more alerts of that kind.",
    },
  },
  recon: {
    purpose: "Exact and fuzzy matching, duplicates, missing records and explained differences.",
    links: [["results", "Open items"], ["run", "New comparison"], ["reports", "Reports"]],
    face: ({ run }) => run && {
      name: run.name, origins: run.summary.files.map((file) => file.origin), figure: tally(run.summary.match_rate, percent), meaning: `of records match across ${plural(run.summary.files.length, "file")}`,
      facts: [["Value matched", moneyShort(run.summary.matched_value)], ["Value still open", moneyShort(run.summary.open_value)], ["Open items", number(run.summary.open_items)]],
      drawing: conjunction(run.summary.match_rate), caption: "The part that both circles share is the part that matches.",
    },
  },
};

/* ------------------------------------------------------------ three small drawings from the latest results */
const drawing = (width, ...parts) => svg("svg", { viewBox: `0 0 ${width} 76`, "aria-hidden": "true" }, ...parts);

function hours({ volume_share: shares, failure_rate: rates }) {
  const top = Math.max(...shares, 1e-9);
  return drawing(264, shares.map((share, hour) => {
    const whole = (56 * share) / top;
    const failed = whole * (rates[hour] ?? 0);
    return [svg("rect", { x: hour * 11, y: 60 - (whole - failed), width: 8, height: whole - failed, fill: "var(--series-1)" }), svg("rect", { x: hour * 11, y: 61.5, width: 8, height: failed * 1.6, fill: "var(--critical)" })];
  }), svg("path", { d: "M0 60.7H264", stroke: "currentColor", "stroke-width": 1 }));
}

function rays(patterns) {
  const shown = patterns.filter((item) => item.count > 0);
  const top = Math.max(...shown.map((item) => item.count), 1);
  return drawing(152, svg("g", { transform: "translate(76 66)" }, shown.map((item, index) => {
    const angle = -Math.PI + (Math.PI * (index + 0.5)) / shown.length;
    const [x, y] = [Math.cos(angle), Math.sin(angle)];
    const far = 26 + (34 * item.count) / top;
    return svg("path", { d: `M${26 * x - 2.4 * y} ${26 * y + 2.4 * x}L${far * x} ${far * y}L${26 * x + 2.4 * y} ${26 * y - 2.4 * x}Z`, fill: "var(--accent)" });
  }), svg("path", { d: "M-22 0A22 22 0 0 1 22 0Z", fill: "currentColor" }), svg("path", { d: "M-76 0H76", stroke: "currentColor", "stroke-width": 1 })));
}

function conjunction(share) {
  const apart = distance(33, 33, Math.PI * 33 * 33 * share);
  const [left, right] = [76 - apart / 2, 76 + apart / 2];
  return drawing(152, svg("circle", { cx: right, cy: 34, r: 33, fill: "var(--series-2)" }), svg("circle", { cx: left, cy: 34, r: 33, fill: "var(--series-1)" }), svg("circle", { cx: right, cy: 34, r: 33, fill: "none", stroke: "var(--ground)", "stroke-width": 1.6 }),
    svg("path", { d: "M0 68H152", stroke: "currentColor", "stroke-width": 1 }));
}

/* ------------------------------------------------------------ one project */
function place(module) {
  const { purpose, links, face } = PLACES[module.id];
  const page = `/${module.page}`;
  const node = h("article.place", { data: { module: module.id }, "aria-label": module.name });
  const heading = () => h("h2", glyph(module.id), h("a", { href: page }, module.name));

  async function draw() {
    try {
      const reading = face(await get(`${module.id}/card`));
      fill(node, reading ? front(reading) : blank());
    } catch (error) {
      fill(node, heading(), failure(error, draw));
    }
  }

  function front(item) {
    return [
      heading(),
      h("p.reading", h("strong", item.figure), h("span", item.meaning)),
      h("div.place-more",
        h("p.place-source", h("b", item.name), [...new Set(item.origins)].sort().map(stamp)),
        item.drawing && h("figure.small-drawing", item.drawing, h("figcaption", item.caption)),
        item.facts.length > 0 && facts(item.facts),
        item.note && h("p.quiet.small", item.note),
        h("div.place-links", h("a.btn.primary", { href: page, "aria-label": `Open ${module.name}` }, "Open"), links.map(([section, label]) => h("a", { href: `${page}#${section}` }, label)))),
    ];
  }

  function blank() {
    const busy = activeJobs(module.id)[0];
    const state = h("div");
    const show = (job) => fill(state, progress(job.progress ?? 0), h("p.quiet", job.message || "Waiting to start"));
    if (busy) {
      show(busy);
      const listen = (event) => event.detail.module === module.id && state.isConnected && show(event.detail);
      document.addEventListener("jobprogress", listen);
    } else {
      fill(state, h("div.row", button("Load the sample data", { kind: "primary", onclick: (event) => working(event.currentTarget, async () => {
        await runJob(`${module.id}/samples/import`, {}, show);
        await draw();
      }) }), h("a.btn", { href: `${page}#data` }, "Add my own file")));
    }
    return [heading(), h("p.lead", busy ? busy.title : module.id === "recon" ? "No comparison has been run yet." : "No data yet."), h("div.place-more", h("p.quiet", purpose), state)];
  }

  // the light behind an instrument comes on while its reading is being looked at
  const court = document.getElementById("court");
  const light = (on) => () => {
    if (on) court.dataset.lit = module.id;
    else delete court.dataset.lit;
  };
  node.addEventListener("pointerenter", light(true));
  node.addEventListener("pointerleave", light(false));
  node.addEventListener("focusin", light(true));
  node.addEventListener("focusout", light(false));
  // the instrument itself leads to the project too; the heading is the link for the keyboard
  court.append(h("a.instrument", { href: page, data: { module: module.id }, tabindex: -1, "aria-hidden": "true", onpointerenter: light(true), onpointerleave: light(false) }));
  fill(node, heading(), loading("Reading the figures"));
  draw();
  return { node, draw };
}

async function recent(host) {
  const { rows } = await get("history", { size: 8 }).catch(() => ({ rows: [] }));
  if (!rows.length) return fill(host, h("p.quiet", "Nothing has happened yet."));
  return fill(host, h("ul.activity", rows.map((row) => h("li", { data: { module: row.module } }, glyph(row.module), h("span", row.title), h("span.quiet.small", ago(row.created_at))))));
}

async function start() {
  const shell = mountShell("home");
  const host = document.getElementById("places");
  fill(host, loading());
  try {
    const { modules } = await suiteInfo();
    await shell;
    const places = new Map(modules.map((module) => [module.id, place(module)]));
    fill(host, [...places.values()].map((item) => item.node));
    const list = h("div");
    fill(document.getElementById("below"), h("div.below",
      h("section", h("div.section-title", h("h2", "What happened here"), h("a", { href: "/history.html" }, "Full history")), list),
      h("section", h("h2", "Good to know"), h("ul.bullets",
        h("li", "The samples are made up by this application. Each has problems planted in it, so you can check what the analysis finds."),
        h("li", "Do not upload real customer data. An uploaded file is deleted after import; its cleaned rows stay in the database on this computer."),
        h("li", "The projects share no data. Each can also run on its own.")))));
    recent(list);
    document.addEventListener("jobdone", (event) => {
      places.get(event.detail.module)?.draw();
      recent(list);
    });
    // A job found at start-up arrives a moment after the page is drawn.
    document.addEventListener("jobprogress", (event) => {
      const item = places.get(event.detail.module);
      if (item && !item.told) {
        item.told = true;
        item.draw();
      }
    });
  } catch (error) {
    fill(host, failure(error, () => location.reload()));
  }
}
start();
