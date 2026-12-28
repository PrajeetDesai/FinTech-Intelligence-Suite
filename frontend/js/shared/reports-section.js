/* The Reports section of each project: create, download and delete. */
import { fill, h } from "../core/dom.js";
import { download, get, post, remove } from "../core/api.js";
import { ago, bytes } from "../core/format.js";
import { ask, button, notice, region, table, tag, toast, working } from "../core/ui.js";

const FORMAT_NAMES = { pdf: "PDF", xlsx: "Excel", csv: "CSV" };

/** Creates a report, starts its download and says where to find it again. */
export function createReport(module, body, control) {
  return working(control, async () => {
    const made = await post(`${module}/reports`, body);
    download(`${module}/reports/${made.id}/download`);
    toast(`${made.title} (${FORMAT_NAMES[made.format]}) is downloading. A copy stays in Reports.`);
    return made;
  });
}

/** request(page): fields to send with every report. scope(page): says what the reports will cover. skip: kinds made elsewhere. */
export function reportsSection({ request, scope, skip = {} }) {
  return async (host, page) => {
    const { module } = page;
    const past = h("div");
    const kinds = h("div.report-kinds");
    const refresh = region(past, () => get(`${module}/reports`), (data) => {
      drawKinds(data.kinds);
      if (!data.reports.length) return h("div.empty", h("p", "Reports you create appear here."));
      return table([
        { label: "Report", main: true, cell: (row) => [h("strong", row.title), h("div.small.quiet", row.filename)] },
        { label: "Format", cell: (row) => tag(FORMAT_NAMES[row.format]) }, { label: "Size", align: "right", cell: (row) => bytes(row.size_bytes) },
        { label: "Created", class: "nowrap", cell: (row) => ago(row.created_at) },
        { label: "", align: "right", cell: (row) => h("div.row.end.tools", row.available ? button("Download", { small: true, icon: "download", onclick: () => download(`${module}/reports/${row.id}/download`) }) : h("span.small.quiet", "File removed"),
          button("Delete", { small: true, icon: "trash", iconOnly: true, kind: "ghost", onclick: async (event) => {
            const control = event.currentTarget;
            if (!await ask({ title: `Delete ${row.title}?`, text: "The file is removed from this computer.", confirm: "Delete", danger: true })) return;
            await working(control, () => remove(`${module}/reports/${row.id}`));
            refresh();
          } })) },
      ], data.reports, { caption: "Reports created so far" });
    });
    function drawKinds(list) {
      if (!page.current) {
        fill(kinds, notice(page.module === "recon" ? "Reports are made from a finished comparison. Run one first." : "Open a dataset first. New reports are made from the one that is open."));
        return;
      }
      fill(kinds, list.map((item) => h("section.report-kind", h("div", h("h3", item.label), h("p", item.description)),
        skip[item.kind] ? h("p.quiet.small", skip[item.kind](page)) : h("div.row", item.formats.map((format) => button(FORMAT_NAMES[format], { icon: "file", small: true, "aria-label": `Create ${item.label} as ${FORMAT_NAMES[format]}`,
          onclick: async (event) => {
            await createReport(module, { ...request(page), kind: item.kind, format }, event.currentTarget);
            refresh();
          } }))))));
    }
    fill(host, h("div.stack.tight", scope(page) && h("p.lead", scope(page)), kinds), h("section.panel", h("div.panel-head", h("h3", "Created so far")), past));
    refresh();
  };
}
