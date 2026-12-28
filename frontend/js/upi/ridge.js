/* Time as a landscape. landscape(): payments rise from the horizon, and their value is the reflection below it, on a scale of its own.
   ranges(): one mountain range for each member of a group, on one scale; whatever rises above the usual rate stands in the light. */
import { fill, h } from "../core/dom.js";
import { calm, fade, FONT, isDark, mix } from "../core/palette.js";
import { glide, picture, stage } from "../core/stage.js";

const reduce = (list, start = 0) => list.reduce((most, value) => Math.max(most, value ?? 0), start);

/** Round steps for a scale that starts at zero. */
export function marks(top, wanted) {
  const rough = top / wanted;
  const size = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((part) => part * size).find((part) => part >= rough) ?? size * 10;
  return Array.from({ length: Math.floor(top / step + 1e-9) }, (_item, index) => (index + 1) * step);
}

/** A canvas over a row of moments. The pointer or the arrow keys choose one; say(index) puts it into words. */
function timeCanvas({ className, name, say, draw, usual }) {
  let shown = usual();
  const place = { from: 0, to: 1, count: 1 };
  const x = (index) => place.from + ((place.to - place.from) * index) / Math.max(1, place.count - 1);
  const scene = stage({ className, focusable: true, rate: 45, draw: (context, frame) => draw(context, frame, { x, place, at: shown }) });
  const { canvas } = scene;
  canvas.removeAttribute("aria-hidden");
  canvas.setAttribute("role", "slider");
  canvas.setAttribute("aria-label", name);
  canvas.setAttribute("aria-valuemin", 1);
  function choose(index) {
    shown = Math.max(0, Math.min(place.count - 1, index));
    canvas.setAttribute("aria-valuemax", place.count);
    canvas.setAttribute("aria-valuenow", shown + 1);
    canvas.setAttribute("aria-valuetext", say(shown));
    scene.wake();
  }
  canvas.addEventListener("pointermove", (event) => {
    const at = Math.round(((event.clientX - canvas.getBoundingClientRect().left - place.from) / Math.max(1, place.to - place.from)) * (place.count - 1));
    if (at !== shown) choose(at);
  });
  canvas.addEventListener("pointerleave", () => document.activeElement !== canvas && choose(usual()));
  canvas.addEventListener("blur", () => choose(usual()));
  canvas.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1, PageUp: -7, PageDown: 7, Home: -1e9, End: 1e9 }[event.key];
    if (!step) return;
    event.preventDefault();
    choose(shown + step);
  });
  return { canvas, wake: scene.wake, place, reset: () => choose(usual()) };
}

/** Dates under a landscape, as many as fit. */
export function dates(context, { labels, when, x, y, from, to, color }) {
  const kept = labels.map((_label, index) => index).filter((index) => !when.keep || when.keep(labels[index], labels.length));
  const wide = 78;
  const gap = kept.length > 1 ? Math.abs(x(kept[1]) - x(kept[0])) : wide;
  const every = Math.max(1, Math.ceil(wide / Math.max(gap, 0.01)));
  context.font = `480 13.5px ${FONT}`;
  context.textBaseline = "middle";
  context.textAlign = "center";
  context.fillStyle = color;
  kept.filter((_item, index) => index % every === 0).forEach((index) => {
    const half = context.measureText(when.x(labels[index])).width / 2;
    if (x(index) - half >= from - 2 && x(index) + half <= to + 2) context.fillText(when.x(labels[index]), x(index), y);
  });
}

export function words(context, text, x, y, { color, halo, align = "left", weight = 480, size = 13.5 }) {
  context.font = `${weight} ${size}px ${FONT}`;
  context.textAlign = align;
  context.textBaseline = "alphabetic";
  context.lineJoin = "round";
  context.lineWidth = 4;
  context.strokeStyle = halo;
  context.strokeText(text, x, y);
  context.fillStyle = color;
  context.fillText(text, x, y);
}

/* ------------------------------------------------------------ payments and their reflection */
const [SKY, BAND, WATER, HEAD] = [270, 34, 156, 60]; // heights: the range, the dates on the horizon, the reflection, room for the coin

/**
 * data = {labels, when, above: {name, noun, values, format, tick}, part: {values, format}, below: {name, values, format, tick}}
 * part is a share of above on the same scale, for example the failed payments.
 */
export function landscape(first) {
  let data = first;
  let tops = { above: 1, below: 1 };
  const view = { coin: 0, age: 0, above: [], part: [], below: [] };
  const peak = () => data.above.values.reduce((best, value, index, all) => (value > all[best] ? index : best), 0);
  const say = (index) => `${data.when.xLong(data.labels[index])}: ${data.above.format(data.above.values[index])} ${data.above.noun}, ${data.part.format(data.part.values[index])}, ${data.below.format(data.below.values[index])}`;
  const reading = h("p.land-reading");

  const time = timeCanvas({ className: "land-canvas", name: "Moment shown", say, usual: peak, draw(context, { width, height, step, colors }, { x, place, at }) {
    const edge = -parseFloat(getComputedStyle(node).marginLeft) || 0;
    Object.assign(place, { from: 0, to: width, count: data.labels.length });
    const [horizon, shore] = [HEAD + SKY, HEAD + SKY + BAND];
    view.age += step || 0.016;
    let moving = glide(view, "coin", at, step, 9);
    for (const key of ["above", "part", "below"]) data[key].values.forEach((value, index) => { moving = glide(view[key], index, value, step, 5.5) || moving; });
    const up = (value) => horizon - (value / tops.above) * SKY;
    const down = (value) => shore + (value / tops.below) * WATER;
    const color = colors.color("series-1");
    const dark = isDark();
    const sun = Number(getComputedStyle(document.documentElement).getPropertyValue("--sun-x")) || 0.3;

    const outline = (list, y, ground) => {
      context.beginPath();
      context.moveTo(0, ground);
      list.forEach((value, index) => context.lineTo(x(index), y(value)));
      context.lineTo(width, ground);
      context.closePath();
    };
    /** Slopes that look away from the sun lie in the shade, down to a broken edge like that of a rock face. */
    const shade = (list, y, ground, dark_) => {
      const away = sun > 0 ? 1 : -1;
      const order = away > 0 ? list.map((_value, index) => index) : list.map((_value, index) => list.length - 1 - index);
      const depth = context.createLinearGradient(0, y(reduce(list)), 0, ground);
      depth.addColorStop(0, fade("#04101f", dark_));
      depth.addColorStop(1, fade("#04101f", 0));
      context.fillStyle = depth;
      context.beginPath();
      for (let from = 0; from < order.length - 1; from++) {
        if (list[order[from + 1]] >= list[order[from]]) continue;
        let to = from + 1;
        while (to + 1 < order.length && list[order[to + 1]] < list[order[to]]) to++;
        const [left, right] = [x(order[from]), x(order[to])];
        const [crest, low] = [y(list[order[from]]), y(list[order[to]])];
        const wide = right - left;
        if (Math.abs(wide) > 7) {
          const point = (across, down_) => context.lineTo(left + wide * across, crest + (ground - crest) * down_);
          context.moveTo(left, crest);
          for (let index = from + 1; index <= to; index++) context.lineTo(x(order[index]), y(list[order[index]]));
          context.lineTo(right - wide * 0.06, low + (ground - low) * 0.86);
          point(0.5, 0.74);
          point(0.36, 0.5);
          point(0.13, 0.36);
          point(0.1, 0.17);
          context.closePath();
        }
        from = to - 1;
      }
      context.fill();
    };

    // the range, with mist at its foot
    outline(view.above, up, horizon);
    const body = context.createLinearGradient(0, HEAD, 0, horizon);
    body.addColorStop(0, mix(color, "#ffffff", dark ? 0.16 : 0.08));
    body.addColorStop(0.5, color);
    body.addColorStop(1, mix(color, colors.surface, 0.62));
    context.fillStyle = body;
    context.fill();
    shade(view.above, up, horizon, dark ? 0.62 : 0.4);
    outline(view.part, up, horizon);
    context.fillStyle = colors.color("critical");
    context.fill();

    // its reflection, broken by the water
    outline(view.below, down, shore);
    const deep = context.createLinearGradient(0, shore, 0, shore + WATER);
    deep.addColorStop(0, fade(color, dark ? 0.62 : 0.56));
    deep.addColorStop(1, fade(color, dark ? 0.24 : 0.2));
    context.fillStyle = deep;
    context.fill();
    shade(view.below, down, shore, dark ? 0.4 : 0.2);
    context.fillStyle = colors.surface;
    for (let y = shore + 9, gap = 6; y < height; y += gap, gap *= 1.13) context.fillRect(0, y, width, Math.min(2.4, gap / 6));

    // scales
    for (const [side, y, top] of [["above", up, tops.above], ["below", down, tops.below]]) {
      for (const value of marks(top, side === "above" ? 3 : 2)) {
        const line = Math.round(y(value)) + 0.5;
        context.strokeStyle = colors.hairline;
        context.lineWidth = 1;
        context.beginPath();
        context.moveTo(0, line);
        context.lineTo(width, line);
        context.stroke();
        words(context, data[side].tick(value), edge, line - 5, { color: colors.ink2, halo: colors.surface });
      }
    }
    dates(context, { labels: data.labels, when: data.when, x, y: horizon + BAND / 2 + 1, from: edge, to: width - edge, color: colors.ink });
    words(context, data.above.name, width - edge, HEAD - 14, { color: colors.ink, halo: colors.surface, align: "right", weight: 640, size: 15 });
    words(context, data.below.name, width - edge, shore + WATER - 2, { color: colors.ink, halo: colors.surface, align: "right", weight: 640, size: 15 });

    // the coin rolls over the ridge to the moment that is shown
    const lower = Math.floor(view.coin);
    const level = (list) => (list[lower] ?? 0) + ((list[lower + 1] ?? list[lower] ?? 0) - (list[lower] ?? 0)) * (view.coin - lower);
    const spot = Math.max(16, Math.min(width - 16, x(view.coin)));
    const ridge = up(level(view.above));
    context.strokeStyle = colors.ink;
    context.lineWidth = 1.2;
    context.beginPath();
    context.moveTo(x(view.coin), ridge);
    context.lineTo(x(view.coin), horizon + 4);
    context.moveTo(x(view.coin), shore - 4);
    context.lineTo(x(view.coin), down(level(view.below)));
    context.stroke();
    const glow = context.createRadialGradient(spot, ridge - 17, 6, spot, ridge - 17, 42);
    glow.addColorStop(0, fade(colors.beam, 0.6));
    glow.addColorStop(1, fade(colors.beam, 0));
    context.fillStyle = glow;
    context.fillRect(spot - 42, ridge - 59, 84, 84);
    const coin = picture("coin-sun.webp", time.wake);
    if (coin) {
      context.save();
      context.translate(spot, ridge - 17);
      context.rotate(spot / 17);
      context.drawImage(coin, -17, -17, 34, 34);
      context.restore();
    }
    if (place.said !== at) {
      place.said = at;
      fill(reading, h("strong", data.when.xLong(data.labels[at])), h("span", `${data.above.format(data.above.values[at])} ${data.above.noun}`), h("span", data.part.format(data.part.values[at])), h("span", data.below.format(data.below.values[at])));
    }
    return moving;
  } });
  const node = h("div.land", reading, time.canvas);

  function update(next) {
    data = next;
    tops = { above: reduce(data.above.values, 1) * 1.02, below: reduce(data.below.values, 1) * 1.02 };
    for (const key of ["above", "part", "below"]) { // the same number of moments moves to its new height, another one grows from the horizon
      const { values } = data[key];
      if (view[key].length !== values.length) view[key] = values.map((value) => (calm ? value : 0));
    }
    time.place.count = data.labels.length;
    time.place.said = null;
    view.coin = Math.min(view.coin, data.labels.length - 1);
    time.reset();
  }
  update(first);
  return { node, update };
}

/* ------------------------------------------------------------ one range for each member of a group */
const [STEP, CREST, FOOT] = [82, 124, 32];

/** data = {labels, when, rows: [{name, values, rate}], usual, format} */
export function ranges(first) {
  let data = first;
  let top = 1;
  let shown = [];
  let past = null;
  const rows = h("div.range-rows");
  const say = (index) => `${data.when.xLong(data.labels[index])}: ${data.rows.map((row) => `${row.name} ${data.format(row.values[index])}`).join(", ")}`;
  let looking = false;

  const time = timeCanvas({ className: "range-canvas", name: "Moment shown", say, usual: () => data.labels.length - 1, draw(context, { width, step, colors }, { x, place, at }) {
    Object.assign(place, { from: 0, to: width, count: data.labels.length });
    let moving = false;
    const color = colors.color("series-1");
    const light = colors.color("accent");
    const dark = isDark();
    data.rows.forEach((row, order) => {
      const ground = CREST + order * STEP;
      const y = (value) => ground - (value / top) * CREST;
      row.values.forEach((value, index) => { if (value !== null) moving = glide(shown[order], index, value, step, 5.5) || moving; });
      // stretches without enough payments leave a gap
      const parts = [];
      row.values.forEach((value, index) => {
        if (value === null) return;
        if (index && row.values[index - 1] !== null) parts.at(-1).push(index);
        else parts.push([index]);
      });
      const trace = (closed) => {
        context.beginPath();
        for (const part of parts) {
          if (closed) context.moveTo(x(part[0]), ground);
          part.forEach((index, first_) => context[first_ || closed ? "lineTo" : "moveTo"](x(index), y(shown[order][index])));
          if (closed) context.lineTo(x(part.at(-1)), ground);
        }
      };
      trace(true);
      context.fillStyle = colors.surface; // a nearer range hides the one behind it
      context.fill();
      const wash = context.createLinearGradient(0, ground - CREST, 0, ground);
      wash.addColorStop(0, fade(color, dark ? 0.95 : 0.85));
      wash.addColorStop(1, fade(color, 0.12));
      context.fillStyle = wash;
      context.fill();
      const line = y(data.usual);
      context.save();
      context.beginPath();
      context.rect(0, ground - CREST - 8, width, line - ground + CREST + 8);
      context.clip();
      trace(true);
      const lit = context.createLinearGradient(0, ground - CREST, 0, line);
      lit.addColorStop(0, fade(colors.beam, 0.95));
      lit.addColorStop(1, fade(colors.beam, 0.5));
      context.fillStyle = lit;
      context.fill();
      trace(false);
      context.strokeStyle = light;
      context.lineWidth = 2.4;
      context.lineJoin = "round";
      context.stroke();
      context.restore();
      context.save();
      context.beginPath();
      context.rect(0, line, width, ground - line + 2);
      context.clip();
      trace(false);
      context.strokeStyle = color;
      context.lineWidth = 2.4;
      context.stroke();
      context.restore();
      context.strokeStyle = colors.rule;
      context.lineWidth = 1;
      context.setLineDash([4, 5]);
      context.beginPath();
      context.moveTo(0, Math.round(line) + 0.5);
      context.lineTo(width, Math.round(line) + 0.5);
      context.stroke();
      context.setLineDash([]);
      context.beginPath();
      context.moveTo(0, ground + 0.5);
      context.lineTo(width, ground + 0.5);
      context.stroke();
    });
    const foot = CREST + (data.rows.length - 1) * STEP;
    if (looking) {
      context.strokeStyle = colors.ink;
      context.lineWidth = 1.2;
      context.beginPath();
      context.moveTo(x(at), 6);
      context.lineTo(x(at), foot + 6);
      context.stroke();
      words(context, data.when.xLong(data.labels[at]), Math.max(60, Math.min(width - 60, x(at))), foot + 22, { color: colors.ink, halo: colors.surface, align: "center", weight: 640 });
    } else dates(context, { labels: data.labels, when: data.when, x, y: foot + 18, from: 0, to: width, color: colors.ink2 });
    const key = looking ? at : -1;
    if (past !== key) {
      past = key;
      [...rows.children].forEach((row, order) => { row.lastChild.textContent = data.format(looking ? data.rows[order].values[at] : data.rows[order].rate); });
    }
    return moving;
  } });
  for (const [name, on] of [["pointerenter", true], ["focus", true], ["pointerleave", false], ["blur", false]]) time.canvas.addEventListener(name, () => {
    looking = on || document.activeElement === time.canvas;
    time.wake();
  });
  const node = h("div.ranges", time.canvas, rows);

  function update(next) {
    data = next;
    top = reduce(data.rows.flatMap((row) => row.values), data.usual) * 1.03;
    if (shown.length !== data.rows.length || shown[0]?.length !== data.labels.length) shown = data.rows.map((row) => row.values.map((value) => (calm ? value : 0)));
    data.rows.forEach((row, order) => row.values.forEach((value, index) => { shown[order][index] ??= value; }));
    past = null;
    node.style.setProperty("--tall", `${CREST + (data.rows.length - 1) * STEP + FOOT}px`);
    fill(rows, data.rows.map((row, order) => h("div", { vars: { "--y": `${CREST + order * STEP}px` } }, h("strong", row.name), h("span.num", data.format(row.rate)))));
    time.place.count = data.labels.length;
    time.reset();
  }
  update(first);
  return { node, update };
}
