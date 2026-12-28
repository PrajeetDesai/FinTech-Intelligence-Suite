/* Uploading a file: choose it, connect its columns, check the rows, then hand it over. */
import { fill, h } from "../core/dom.js";
import { get, post, remove } from "../core/api.js";
import { dateRange, number, percent, plural, sentence } from "../core/format.js";
import { icon } from "../core/icons.js";
import { suiteInfo } from "../core/shell.js";
import { button, check, field, notice, report, select, table, tag, working } from "../core/ui.js";

const DATE_ORDERS = [["auto", "Work it out"], ["DMY", "Day first (31/12/2026)"], ["MDY", "Month first (12/31/2026)"], ["ISO", "Year first (2026-12-31)"]];
const MEANINGS = [["SUCCESS", "Success"], ["FAILED", "Failed"], ["IGNORE", "Leave out"]];
const SEVERITY = { error: "critical", warning: "warning", info: "info" };

/**
 * options = {
 *   base: API path, for example "upi" or "upi/scoring",
 *   named: ask for a dataset name, roles: {value: label} to ask for a role,
 *   action(report): button label, submit(uploadId, body): what the button does
 * }
 */
export async function importWizard(host, options) {
  const [schema, info] = await Promise.all([get(`${options.base}/schema`), suiteInfo()]);
  let upload = null;

  function chooseFile() {
    upload = null;
    const agreed = check("This file holds synthetic or anonymised data. It has no real customer records.", { onchange: () => { zone.classList.toggle("ready", box.checked); } });
    const box = agreed.querySelector("input");
    const input = h("input.sr-only", { type: "file", accept: ".csv,.tsv,.txt,.xlsx,.xlsm", "aria-label": "Choose a file", onchange: () => send(input.files[0]) });
    const send = async (file) => {
      input.value = "";
      if (!file) return;
      if (!box.checked) {
        report(Object.assign(new Error("Tick the box above first: only synthetic or anonymised data may be used here."), { status: 400 }));
        box.focus();
        return;
      }
      zone.classList.add("busy");
      fill(prompt, h("span.spinner"), `Reading ${file.name}`);
      const form = new FormData();
      form.append("file", file);
      form.append("confirmed", "true");
      await working(null, async () => {
        upload = await post(`${options.base}/uploads`, form);
        mapColumns();
      });
      zone.classList.remove("busy");
      prompt.textContent = invitation;
    };
    const invitation = "Choose a file or drop it here";
    const prompt = h("strong", { role: "status" }, invitation);
    const zone = h("label.drop", icon("upload"), prompt, h("span.quiet", `CSV or Excel, up to ${info.max_upload_mb} MB and ${number(info.max_rows)} rows`), input);
    zone.addEventListener("dragover", (event) => {
      event.preventDefault();
      zone.classList.add("over");
    });
    zone.addEventListener("dragleave", () => zone.classList.remove("over"));
    zone.addEventListener("drop", (event) => {
      event.preventDefault();
      zone.classList.remove("over");
      send(event.dataTransfer.files[0]);
    });
    fill(host, h("div.stack.tight", agreed, zone));
  }

  function mapColumns() {
    const controls = new Map();
    const samples = new Map();
    const choices = [["", "Not in this file"], ...upload.columns.map((name) => [name, name])];
    const example = (name) => (upload.samples[name] ?? []).join(", ");
    const rows = schema.fields.map((item) => {
      const sample = h("div.sample", example(upload.mapping[item.name]));
      const control = select(choices, upload.mapping[item.name], { "aria-label": `Column for ${item.label}`, onchange: () => {
        sample.textContent = example(control.value);
        fill(result);
      } });
      controls.set(item.name, control);
      samples.set(item.name, sample);
      return { item, control, sample };
    });
    const dateOrder = select(DATE_ORDERS, "auto");
    const name = h("input.input", { value: upload.filename.replace(/\.[^.]+$/, ""), maxlength: 160 });
    const role = options.roles && select(Object.entries(options.roles), guessRole(upload.filename));
    const flip = options.roles && check("Money in is shown as a negative number in this file");
    const masks = upload.privacy.map((found) => ({ ...found, control: check(`Replace the values in “${found.column}” with codes (looks like ${/^[aeiou]/i.test(found.type) ? "an" : "a"} ${found.type})`, { checked: true }) }));
    const sheet = upload.sheets.length > 1 && select(upload.sheets, upload.sheet, { onchange: () => working(null, async () => {
      Object.assign(upload, await get(`${options.base}/uploads/${upload.upload_id}`, { sheet: sheet.value }));
      mapColumns();
    }) });
    const result = h("div");
    const statuses = {};

    const body = () => ({
      mapping: Object.fromEntries([...controls].map(([key, control]) => [key, control.value || null])),
      sheet: upload.sheet, name: name.value, role: role ? role.value : null, date_order: dateOrder.value, status_values: statuses,
      // null lets the server mask every column it finds personal; a list is the user's own choice.
      mask_columns: masks.length ? masks.filter((item) => item.control.firstChild.checked).map((item) => item.column) : null,
      flip_sign: flip ? flip.firstChild.checked : false,
    });
    const inspect = async () => {
      const found = await post(`${options.base}/uploads/${upload.upload_id}/validate`, body());
      fill(result, checked(found, { statuses, again: () => working(checkButton, inspect), submit: (event) => working(event.currentTarget, () => options.submit(upload.upload_id, body())) }));
      result.scrollIntoView({ block: "nearest", behavior: "smooth" });
    };
    const checkButton = button("Check the file", { kind: "primary", onclick: (event) => working(event.currentTarget, inspect) });

    fill(host, h("div.stack.tight",
      h("div.row.between", h("div", h("h3", upload.filename), h("p.quiet", `${upload.header_row > 1 ? `The column names were found in row ${upload.header_row}. ` : ""}${upload.remembered ? "This layout was used before, so its columns are already connected." : "Check that each field uses the right column."}`)),
        button("Choose another file", { small: true, onclick: () => {
          remove(`${options.base}/uploads/${upload.upload_id}`).catch(() => {});
          chooseFile();
        } })),
      sheet && h("div.form-grid", field("Sheet", sheet)),
      table([
        { label: "Field", main: true, cell: (row) => [h("strong", row.item.label), row.item.required && h("span.need", " needed"), row.item.help && h("div.small.quiet", row.item.help)] },
        { label: "Column in the file", class: "pick", cell: (row) => row.control },
        { label: "First values", class: "full", cell: (row) => row.sample },
      ], rows, { caption: "Column mapping" }),
      masks.length > 0 && notice([h("p", "Some columns look like personal information. Keep these ticked unless the values are made up."), ...masks.map((item) => h("div", item.control))], "warning"),
      h("div.form-grid", options.named && field("Name", name), role && field("Kind of file", role), field("Order of day and month", dateOrder)),
      flip, h("div.row", checkButton), result));
    host.querySelector(".table-wrap").classList.add("map-table");
  }

  function checked(found, { statuses, again, submit }) {
    const unread = found.fields.filter((item) => item.filled > 0 && item.readable < 0.98);
    return h("div.stack.tight.checked",
      found.can_import
        ? notice([h("strong", `${number(found.rows_accepted)} of ${plural(found.rows_total, "row")} can be used.`),
          found.period_start && ` ${found.period_start.slice(0, 10) === found.period_end.slice(0, 10) ? "They are all dated" : "They run from"} ${dateRange(found.period_start, found.period_end)}.`, found.rows_rejected > 0 && ` ${plural(found.rows_rejected, "row")} will be left out.`], found.rows_rejected ? "warning" : "good")
        : notice("No row can be used with this mapping. The findings below say why.", "critical"),
      found.issues.length > 0 && h("ul.issues", found.issues.map((item) => h("li", { class: SEVERITY[item.severity] }, icon(item.severity === "info" ? "info" : "alert"),
        h("div", `${item.message}: ${plural(item.count, "row")}`, item.lines.length > 0 && h("div.small.quiet", `First at line ${item.lines.join(", ")}`))))),
      found.status_values.length > 0 && h("details", { open: found.status_values.some((item) => item.meaning === "IGNORE") }, h("summary", "What each status means"),
        table([{ label: "In the file", cell: (row) => row.value }, { label: "Rows", align: "right", cell: (row) => number(row.count) },
          { label: "Counted as", cell: (row) => select(MEANINGS, row.meaning, { "aria-label": `Meaning of ${row.value}`, onchange: (event) => {
            statuses[row.value] = event.target.value;
            again();
          } }) }], found.status_values)),
      h("details", { open: unread.length > 0 }, h("summary", "How well each column was read"),
        table([{ label: "Field", cell: (row) => row.label }, { label: "Column", cell: (row) => row.column }, { label: "Filled", align: "right", cell: (row) => percent(row.filled, 0) },
          { label: "Readable", align: "right", cell: (row) => (row.readable < 0.98 ? tag(percent(row.readable, 0), "warning") : percent(row.readable, 0)) },
          { label: "Different values", align: "right", cell: (row) => number(row.distinct) }, { label: "Example", cell: (row) => row.example ?? "" }], found.fields)),
      found.preview.length > 0 && h("details", h("summary", "First rows after cleaning"),
        table(Object.keys(found.preview[0]).map((key) => ({ label: sentence(key), class: "nowrap", cell: (row) => (row[key] === null ? "" : String(row[key]).replace("T", " ")) })), found.preview)),
      found.can_import && h("div.row", button(options.action(found), { kind: "primary", onclick: submit })));
  }

  chooseFile();
  return { restart: chooseFile };
}

function guessRole(filename) {
  const text = filename.toLowerCase();
  if (/bank|statement|passbook/.test(text)) return "bank";
  if (/ledger|book|erp|tally|account/.test(text)) return "ledger";
  return /gateway|payment|settlement/.test(text) ? "gateway" : "other";
}
