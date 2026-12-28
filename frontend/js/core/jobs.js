/* Follows background work such as training. The masthead shows it, and pages are told when it ends. */
import { fill, h } from "./dom.js";
import { ApiError, get, post } from "./api.js";
import { progress, toast } from "./ui.js";

const known = new Map(); // id -> job
const waiting = new Map(); // id -> functions to call at the end
let timer = null;
let tray = null;

export const activeJobs = (module) => [...known.values()].filter((job) => !module || job.module === module);

function announce(name, job) {
  document.dispatchEvent(new CustomEvent(name, { detail: job }));
}

async function look() {
  timer = null;
  try {
    const active = await get("jobs", { active: true });
    const ended = [...known.keys()].filter((id) => !active.some((job) => job.id === id));
    active.forEach((job) => known.set(job.id, job));
    for (const id of ended) finish(await get(`jobs/${id}`));
  } catch {
    /* the server may be restarting; the next look tries again */
  }
  show();
  if (known.size) schedule();
}

function schedule(delay = 900) {
  if (!timer) timer = setTimeout(look, delay);
}

function finish(job) {
  known.delete(job.id);
  const callers = waiting.get(job.id) ?? [];
  waiting.delete(job.id);
  callers.forEach((done) => done(job));
  // The caller that started the job reports on it. Work found already running gets a message here.
  if (!callers.length) toast(job.status === "done" ? `Finished: ${job.title}` : `${job.title}: ${job.error}`, job.status === "done" ? "good" : "critical");
  announce("jobdone", job);
}

/** Starts a job and waits for it. onprogress receives {progress, message}. Returns the job's result. */
export async function runJob(path, body, onprogress) {
  const { job_id: id } = await post(path, body);
  const listener = (event) => event.detail.id === id && onprogress?.(event.detail);
  document.addEventListener("jobprogress", listener);
  known.set(id, { id, title: "Starting", status: "queued", progress: 0, message: "Waiting to start" });
  const ended = new Promise((resolve) => waiting.set(id, [resolve]));
  show();
  clearTimeout(timer);
  timer = null;
  look();
  const job = await ended;
  document.removeEventListener("jobprogress", listener);
  if (job.status !== "done") throw new ApiError(job.error ?? "The job did not finish.", 500);
  return job.result;
}

/** A panel that shows how far a job has come. Pass its update function to runJob. */
export function jobPanel(title) {
  const bar = h("div");
  const text = h("p.quiet", "Waiting to start");
  const node = h("div.panel.job-panel", { role: "status" }, h("h3", title), bar, text);
  const update = (job) => {
    fill(bar, progress(job.progress ?? 0));
    text.textContent = job.message || "Working";
  };
  update({ progress: 0, message: "Waiting to start" });
  return { node, update };
}

function show() {
  known.forEach((job) => announce("jobprogress", job));
  if (!tray) return;
  const jobs = [...known.values()];
  tray.button.hidden = jobs.length === 0;
  if (!jobs.length) tray.list.hidden = true;
  const words = jobs.length === 1 ? "job running" : "jobs running";
  fill(tray.count, h("b", jobs.length), h("span.jobs-word", ` ${words}`));
  tray.button.setAttribute("aria-label", `${jobs.length} ${words}`);
  fill(tray.list, h("ul", jobs.map((job) => h("li", h("div", job.title), progress(job.progress ?? 0), h("div.small.quiet", job.message || "Waiting to start")))));
}

export function jobsButton() {
  const count = h("span");
  const list = h("div.jobs-tray", { hidden: true });
  const node = h("button.btn.ghost.jobs-button", { type: "button", hidden: true, onclick: () => { list.hidden = !list.hidden; } }, h("span.spinner"), count);
  tray = { button: node, list, count };
  document.addEventListener("pointerdown", (event) => {
    if (!list.contains(event.target) && !node.contains(event.target)) list.hidden = true;
  });
  look();
  return h("div.jobs-anchor", node, list);
}
