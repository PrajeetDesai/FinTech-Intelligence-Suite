/* The Data section of each project: datasets, uploads, sample files and generated data. */
import { fill, h } from "../core/dom.js";
import { download, get, patch, post, remove } from "../core/api.js";
import { bytes, date, dateRange, number, plural, sentence } from "../core/format.js";
import { jobPanel, runJob } from "../core/jobs.js";
import { ask, button, field, pagedTable, region, report, segmented, select, sheet, stamp, table, toast, working } from "../core/ui.js";
import { importWizard } from "./import-wizard.js";

export default async function render(host, page) {
  const { module } = page;
  const compares = module === "recon"; // here a dataset is one side of a comparison, not the thing being looked at
  const roles = compares ? (await get("recon/settings")).roles : null;
  const list = h("div.panel.flush");
  const refresh = region(list, () => get(`${module}/datasets`), drawList);

  async function added(id, name) {
    toast(`${name} ${name.endsWith("files") ? "are" : "is"} ready.`, "good", compares && { label: "Set up a comparison", run: () => page.go("run") });
    if (compares) await refresh();
    else await page.refresh({ open: id, section: "overview" });
  }

  function drawList(datasets) {
    if (!datasets.length) return h("div.empty", h("h3", "No datasets yet"), h("p", "Upload a file, load the samples or generate synthetic data below."));
    return table([
      { label: "Name", main: true, cell: (row) => [h("strong", row.name), h("div.small.quiet", row.source_file ?? "Generated here")] },
      { label: "Source", cell: (row) => stamp(row.origin) },
      compares && { label: "Kind", cell: (row) => roles[row.role] ?? "Other" },
      { label: "Rows", align: "right", cell: (row) => [number(row.row_count), row.rows_rejected > 0 && h("div.small.quiet", `${number(row.rows_rejected)} left out`)] },
      { label: "Period", class: "nowrap", cell: (row) => dateRange(row.period_start, row.period_end) },
      { label: "Added", class: "nowrap", cell: (row) => date(row.created_at) },
      { label: "", align: "right", cell: (row) => h("div.row.end.tools",
        !compares && (row.id === page.current?.id ? h("span.quiet.small", "Open now") : button("Open", { small: true, onclick: () => page.open(row.id, "overview").catch(report) })),
        button("Look inside", { small: true, icon: "eye", iconOnly: true, kind: "ghost", onclick: () => look(row) }),
        button("Rename", { small: true, icon: "edit", iconOnly: true, kind: "ghost", onclick: () => rename(row) }),
        button("Delete", { small: true, icon: "trash", iconOnly: true, kind: "ghost", onclick: (event) => erase(row, event.currentTarget) })) },
    ], datasets, { caption: "Datasets" });
  }

  async function look(row) {
    const detail = await get(`${module}/datasets/${row.id}`).catch(report);
    if (!detail) return;
    let search = "";
    const records = pagedTable({
      noun: ["row"], load: ({ page: at, size }) => get(`${module}/datasets/${row.id}/records`, { page: at, size, search }), blank: "No row contains this text.",
      columns: (data) => Object.keys(data.rows[0]).filter((key) => !["id", "dataset_id", "anomaly_label", "row_number"].includes(key) && data.rows.some((item) => item[key] !== null))
        .map((key) => ({ label: sentence(key), class: "nowrap", align: typeof data.rows[0][key] === "number" ? "right" : "", cell: (item) => cell(item[key]) })),
    });
    const box = h("input.input", { type: "search", placeholder: "Search the rows", "aria-label": "Search the rows", onchange: () => {
      search = box.value;
      records.restart();
    } });
    const issues = detail.quality.issues ?? [];
    sheet(row.name, `${plural(row.row_count, "row")}, ${dateRange(row.period_start, row.period_end)}`, [
      issues.length > 0 && h("div", h("h3", "Found when the file was checked"), h("ul.bullets", issues.map((item) => h("li", `${item.message}: ${plural(item.count, "row")}`)))),
      h("div", h("h3", "Rows as stored"), box), records.node]);
  }

  async function rename(row) {
    const name = h("input.input", { value: row.name, maxlength: 160 });
    const role = compares && select(Object.entries(roles), row.role ?? "other");
    const agreed = await ask({ title: "Rename dataset", confirm: "Save", content: h("div.form-grid.ask-grid", field("Name", name), role && field("Kind of file", role)) });
    if (!agreed || !name.value.trim()) return;
    await working(null, async () => {
      await patch(`${module}/datasets/${row.id}`, { name: name.value, role: role ? role.value : null });
      toast("Saved.");
      await refresh();
      await page.refresh({ quiet: true });
    });
  }

  async function erase(row, control) {
    const agreed = await ask({ title: `Delete ${row.name}?`, danger: true, confirm: "Delete",
      text: `This removes its ${plural(row.row_count, "row")} and every result made from it${compares ? ", including reconciliation runs that use it" : ""}. Reports you created stay in Reports.` });
    if (!agreed) return;
    await working(control, async () => {
      await remove(`${module}/datasets/${row.id}`);
      toast(`${row.name} was deleted.`);
      if (!compares && row.id === page.current?.id) await page.refresh({ section: "data" });
      else {
        await refresh();
        await page.refresh({ quiet: true });
      }
    });
  }

  /* -------------------------------------------------------- adding data */
  const adding = h("div");
  const ways = {
    upload: () => importWizard(adding, {
      base: module, named: true, roles, action: (found) => `Import ${plural(found.rows_accepted, "row")}`,
      submit: async (uploadId, body) => {
        const dataset = await post(`${module}/uploads/${uploadId}/import`, body);
        await added(dataset.id, dataset.name);
        if (compares) await ways.upload();
      },
    }),
    generate: async () => {
      const { options } = await get(`${module}/samples`);
      const inputs = options.map((item) => ({ ...item, control: h("input.input", { type: "number", min: item.min, max: item.max, step: 1, value: item.default }) }));
      const name = h("input.input", { maxlength: 120, placeholder: "Optional" });
      fill(adding, h("form.stack.tight", { onsubmit: (event) => {
        event.preventDefault();
        work(event.submitter, "generate", { name: name.value, options: Object.fromEntries(inputs.map((item) => [item.name, Number(item.control.value)])) }, "Generating synthetic data");
      } }, h("p.quiet", compares ? "Creates a bank statement, a ledger and a payment gateway file that describe the same payments, with realistic errors planted in them."
        : "Creates made-up records with realistic patterns and planted problems, so you can see what the analysis finds. The same seed always gives the same data. The number of records is approximate."),
      h("div.form-grid", field("Name", name), inputs.map((item) => field(item.label, item.control, `${number(item.min)} to ${number(item.max)}`))),
      h("div.row", h("button.btn.primary", { type: "submit" }, "Generate"))));
    },
    samples: async () => {
      const { files } = await get(`${module}/samples`);
      fill(adding, h("div.stack.tight", h("p.quiet", "These files come with the application. Load them, or download one to see a layout that can be uploaded."),
        table([{ label: "File", main: true, cell: (row) => [h("strong", row.title), h("div.small.quiet", row.file)] }, { label: "Size", align: "right", cell: (row) => bytes(row.size_bytes) },
          { label: "", align: "right", cell: (row) => button("Download", { small: true, icon: "download", disabled: !row.available, onclick: () => download(`${module}/samples/${encodeURIComponent(row.file)}`) }) }], files, { caption: "Sample files" }),
        h("div.row", button(files.length > 1 ? `Load all ${files.length} files` : "Load the sample", { kind: "primary", onclick: (event) => work(event.currentTarget, "samples/import", {}, "Loading the sample data") }))));
    },
  };

  async function work(control, path, body, title) {
    await working(control, async () => {
      const waiting = jobPanel(title);
      adding.append(waiting.node);
      try {
        const result = await runJob(`${module}/${path}`, body, waiting.update);
        await added(result.dataset_ids[0], result.dataset_ids.length > 1 ? `${result.dataset_ids.length} files` : "The new dataset");
      } finally {
        waiting.node.remove();
      }
    });
  }

  fill(host, list,
    h("section.panel", h("div.panel-head", h("h3", "Add data"), segmented("How to add data", [["upload", "Upload a file"], ["generate", "Generate synthetic data"], ["samples", "Sample files"]], "upload",
      (way) => Promise.resolve(ways[way]()).catch(report))), adding));
  refresh();
  await ways.upload();
}

function cell(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "number") return number(value, Number.isInteger(value) ? 0 : 2);
  return String(value).replace("T", " ");
}
