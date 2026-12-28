/* A small set of line icons on a 24-unit grid. */
import { svg } from "./dom.js";

const PATHS = {
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8",
  moon: "M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z",
  upload: "M12 16V4M7 9l5-5 5 5M4 16v4h16v-4",
  download: "M12 4v12M7 11l5 5 5-5M4 20h16",
  close: "M6 6l12 12M18 6 6 18",
  check: "M4.5 12.5 10 18 19.5 7",
  alert: "M12 4 2.5 20h19L12 4ZM12 10v5M12 17.6v.1",
  info: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 11v5.5M12 7.6v.1",
  up: "M12 20V5M6 11l6-6 6 6",
  down: "M12 4v15M6 13l6 6 6-6",
  left: "M15 5l-7 7 7 7",
  right: "M9 5l7 7-7 7",
  chevron: "M5 9l7 7 7-7",
  play: "M7 4.5v15l12-7.5L7 4.5Z",
  pause: "M8 5v14M16 5v14",
  trash: "M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13M10 11v5M14 11v5",
  edit: "M4 20h4L19 9l-4-4L4 16v4ZM13 7l4 4",
  table: "M4 5h16v14H4V5ZM4 10h16M4 14.5h16M10 10v9",
  chart: "M4 4v16h16M8.5 16v-4M13 16V8M17.5 16v-6",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  fit: "M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5",
  file: "M6 3h8l4 4v14H6V3ZM14 3v4h4",
  clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 7v5.5l3.5 2",
  eye: "M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12ZM12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Z",
  flag: "M6 21V4M6 5h11l-2.5 4L17 13H6",
  link: "M9 15l6-6M10.5 6.5l1.5-1.5a4 4 0 0 1 6 6L16.5 12.5M13.5 17.5 12 19a4 4 0 0 1-6-6l1.5-1.5",
  search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13ZM15.5 15.5 21 21",
  code: "M8.5 7 3.5 12l5 5M15.5 7l5 5-5 5M13.5 4.5l-3 15",
  spark: "M3 15l5-6 4 4 4-8 5 9",
};

export function icon(name) {
  return svg("svg", { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round",
    "stroke-linejoin": "round", "aria-hidden": "true" }, svg("path", { d: PATHS[name] }));
}

const GLYPHS = {
  // a coin that stands on the horizon and casts a shadow
  home: () => [svg("circle.coin", { cx: 20, cy: 14.5, r: 9.5, fill: "currentColor" }), svg("path", { d: "M2 24h36", stroke: "currentColor", "stroke-width": 1.8 }), svg("ellipse.cast-shape", { cx: 20, cy: 30.4, rx: 9.5, ry: 6.4, fill: "currentColor", opacity: 0.38 })],
  // the ramp of a sundial, and the sun
  upi: () => [svg("path", { d: "M3 32h33V11z", fill: "currentColor" }), svg("circle", { cx: 11, cy: 11, r: 4.6, fill: "var(--beam)" })],
  // one body in front of another
  aml: () => [svg("circle", { cx: 20, cy: 20, r: 14.6, fill: "none", stroke: "currentColor", "stroke-width": 2 }), svg("circle", { cx: 20, cy: 20, r: 9.6, fill: "currentColor" })],
  // two coins that almost cover each other
  recon: () => [svg("circle", { cx: 14.6, cy: 20, r: 11.4, fill: "none", stroke: "currentColor", "stroke-width": 2 }), svg("circle", { cx: 25.4, cy: 20, r: 11.4, fill: "none", stroke: "currentColor", "stroke-width": 2 }),
    svg("path", { d: "M20 9.9a11.4 11.4 0 0 1 0 20.2 11.4 11.4 0 0 1 0-20.2Z", fill: "currentColor" })],
  // marks on a scale, one after another
  history: () => [svg("path", { d: "M8 7v26M8 10h20M8 20h12M8 30h26", fill: "none", stroke: "currentColor", "stroke-width": 2.4 })],
};

/** The sign of a project or page, on a 40-unit grid. */
export const glyph = (name) => svg("svg", { viewBox: "0 0 40 40", "aria-hidden": "true" }, GLYPHS[name]());
