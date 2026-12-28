/* Colours for everything that is drawn on a canvas. They come from the page's own style, so day and night just work. */

export const FONT = '"Anek Latin", "Segoe UI", system-ui, sans-serif';
export const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
export const isDark = () => document.documentElement.getAttribute("data-theme") === "dark";

export function theme(host = document.documentElement) {
  const style = getComputedStyle(host);
  const read = (name) => style.getPropertyValue(`--${name}`).trim();
  return { color: read, ink: read("ink"), ink2: read("ink-2"), hairline: read("hairline"), rule: read("rule"), surface: read("surface"), beam: read("beam") };
}

/** A hex colour with some transparency. */
export function fade(color, alpha) {
  const value = parseInt(color.slice(1), 16);
  return `rgb(${value >> 16} ${(value >> 8) & 255} ${value & 255} / ${alpha})`;
}

/** A hex colour moved towards another one. */
export function mix(from, to, share) {
  const [a, b] = [parseInt(from.slice(1), 16), parseInt(to.slice(1), 16)];
  const part = (shift) => Math.round(((a >> shift) & 255) + (((b >> shift) & 255) - ((a >> shift) & 255)) * share);
  return `#${((1 << 24) | (part(16) << 16) | (part(8) << 8) | part(0)).toString(16).slice(1)}`;
}
