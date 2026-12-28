/* The limb: the graduated edge of an instrument, here the scale at the foot of the window. A light marks the open section. */
import { fill, h } from "./dom.js";
import { calm, fade, theme } from "./palette.js";

/** links: [{id, label, href}]. Returns a function that marks one of them: mark(id, badges). */
export function limb(host, links) {
  const canvas = h("canvas", { "aria-hidden": "true" });
  const track = h("div.limb-track");
  const row = h("div");
  fill(track, row);
  fill(host, canvas, track);
  const context = canvas.getContext("2d");
  let colors = theme();
  let [width, height, ratio] = [0, 0, 1];
  let spot = null; // where the light is now
  let pointer = null;
  let swell = 0; // how far the marks near the pointer have risen
  let queued = false;

  const goal = () => {
    const link = row.querySelector("[aria-current]");
    if (!link) return null;
    const box = link.getBoundingClientRect();
    return { x: box.left + box.width / 2, half: box.width / 2 };
  };

  function draw() {
    queued = false;
    const wanted = goal();
    let moving = false;
    if (wanted) {
      spot ??= { ...wanted };
      for (const key of ["x", "half"]) {
        const gap = wanted[key] - spot[key];
        spot[key] = calm || Math.abs(gap) < 0.4 ? wanted[key] : spot[key] + gap * 0.2;
        moving ||= spot[key] !== wanted[key];
      }
    }
    const rise = pointer === null ? 0 : 1;
    swell = calm || Math.abs(rise - swell) < 0.02 ? rise : swell + (rise - swell) * 0.18;
    moving ||= swell !== rise;

    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    if (spot) { // a light that shines up at the open section
      const glow = context.createLinearGradient(0, height, 0, 0);
      glow.addColorStop(0, fade(colors.beam, 0.62));
      glow.addColorStop(1, fade(colors.beam, 0));
      context.fillStyle = glow;
      context.beginPath();
      context.moveTo(spot.x - 7, height);
      context.lineTo(spot.x + 7, height);
      context.lineTo(spot.x + spot.half, 0);
      context.lineTo(spot.x - spot.half, 0);
      context.fill();
    }
    const near = (x, at, reach) => Math.exp(-(((x - at) / reach) ** 2));
    for (let x = (width / 2) % 9; x < width; x += 9) {
      const long = Math.round((x - width / 2) / 9) % 5 === 0;
      let size = long ? 10 : 5;
      if (pointer !== null || swell) size += swell * 13 * near(x, pointer ?? last, 42);
      const lit = spot ? near(x, spot.x, 26) : 0;
      size += lit * 9;
      context.fillStyle = lit > 0.3 ? colors.beam : colors.rule;
      context.fillRect(Math.round(x), height - size, lit > 0.3 ? 2 : 1, size);
    }
    if (moving) plan();
  }
  function plan() {
    if (queued) return;
    queued = true;
    requestAnimationFrame(draw);
  }

  let last = 0;
  host.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") return;
    pointer = last = event.clientX;
    plan();
  });
  host.addEventListener("pointerleave", () => {
    pointer = null;
    plan();
  });
  track.addEventListener("scroll", plan, { passive: true });
  new ResizeObserver(() => {
    ratio = Math.min(2, devicePixelRatio || 1);
    [width, height] = [host.clientWidth, 34];
    canvas.width = width * ratio;
    canvas.height = height * ratio;
    spot = null;
    plan();
  }).observe(host);
  document.addEventListener("themechange", () => {
    colors = theme();
    plan();
  });
  document.fonts.ready.then(() => {
    spot = null;
    plan();
  });

  return function mark(id, badges = new Map()) {
    fill(row, links.map((item) => h("a", { href: item.href, "aria-current": item.id === id ? "page" : undefined }, item.label,
      badges.get(item.id) > 0 && h("span.badge", { title: "Waiting for review" }, badges.get(item.id)))));
    const active = row.querySelector("[aria-current]");
    if (active && track.scrollWidth > track.clientWidth) track.scrollTo({ left: active.offsetLeft - (track.clientWidth - active.offsetWidth) / 2, behavior: calm || !spot ? "auto" : "smooth" });
    plan();
  };
}
