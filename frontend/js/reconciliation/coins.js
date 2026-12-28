/* Two files as two coins that roll towards each other. The size of a coin is its number of records, and the part they share is exactly
   the part that matches. What stays uncovered on either side is still open. */
import { fill, h } from "../core/dom.js";
import { moneyShort, number, percent, plural } from "../core/format.js";
import { calm, fade, isDark } from "../core/palette.js";
import { glide, picture, stage } from "../core/stage.js";
import { button, tally } from "../core/ui.js";

/** The area that two circles with radius a and b share when their centres are d apart. */
function shared(a, b, d) {
  if (d >= a + b) return 0;
  if (d <= Math.abs(a - b)) return Math.PI * Math.min(a, b) ** 2;
  const one = a * a * Math.acos((d * d + a * a - b * b) / (2 * d * a));
  const two = b * b * Math.acos((d * d + b * b - a * a) / (2 * d * b));
  return one + two - 0.5 * Math.sqrt((a + b - d) * (d + a - b) * (d - a + b) * (d + a + b));
}

/** How far apart two coins on one floor have to stand to share the wanted area. */
export function distance(a, b, area) {
  let [near, far] = [Math.abs(a - b), a + b];
  for (let round = 0; round < 40; round++) {
    const middle = (near + far) / 2;
    if (shared(a, b, middle) > area) near = middle;
    else far = middle;
  }
  return Math.sqrt(Math.max(0, near * near - (a - b) ** 2));
}

/** onopen() shows the open items of the pair, onmatched() those that match. */
export function conjunction({ onopen, onmatched }) {
  let now = null; // the pair that is shown: {left, right, both, tone}
  let next = null; // the pair whose coin comes in after the old one has left
  const view = { gap: 4.6, away: 0, light: 0 };
  let place = null;
  let hover = "";

  const floor = h("div.coins-floor");
  const names = { left: h("div.coins-name"), right: h("div.coins-name") };
  const facts = { left: h("p.coins-facts"), right: h("p.coins-facts") };
  const rate = h("div.coins-rate");
  const mark = (side) => h("button.coins-label", { type: "button", class: side, onclick: onopen, onpointerenter: () => look(side), onpointerleave: () => look(""), onfocus: () => look(side), onblur: () => look("") });
  const labels = { left: mark("left"), right: mark("right") };
  function look(part) {
    if (part === hover) return;
    hover = part;
    scene.wake();
  }

  /** The second and third file have coins of the same stone in another colour. */
  const tinted = new Map();
  function coin(name, tone) {
    const image = picture(name, scene.wake);
    if (!image || !tone) return image;
    const key = `${name}|${tone}`;
    if (!tinted.has(key)) {
      const canvas = h("canvas", { width: image.width, height: image.height });
      const context = canvas.getContext("2d");
      context.drawImage(image, 0, 0);
      context.globalCompositeOperation = "hue";
      context.fillStyle = tone;
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.globalCompositeOperation = "destination-in";
      context.drawImage(image, 0, 0);
      tinted.set(key, canvas);
    }
    return tinted.get(key);
  }

  const scene = stage({ className: "coins-canvas", rate: 36, label: "Two overlapping coins. The part they share stands for the records that match, the rest of each coin for records that are still open.", draw(context, { width, height, step, colors }) {
    if (!now) return false;
    const dark = isDark();
    const line = floor.offsetTop - scene.canvas.offsetTop || height * 0.8; // on small screens the picture starts lower than its frame
    const wide = width > 1040;
    const most = Math.max(now.left, now.right);
    const size = Math.min((line - (wide ? 92 : 16)) / 2, width * (wide ? 0.165 : 0.4));
    const [a, b] = [size * Math.sqrt(now.left / most), size * Math.sqrt(now.right / most)];
    const goal = distance(a, b, (Math.PI * a * a * now.both) / Math.max(1, now.left)) / size;
    const first = coin(`coin-left-${dark ? "night" : "day"}.webp`);
    const second = coin(`coin-right-${dark ? "night" : "day"}.webp`, now.tone && colors.color(now.tone));
    if (!first || !second) return false;

    let moving = glide(view, "away", next ? 1 : 0, step, next ? 3.6 : 3);
    if (next && view.away > 0.94) {
      now = next;
      next = null;
      describe();
      moving = true;
    }
    moving = glide(view, "gap", goal, step, 2.7) || moving;
    const met = !next && view.away < 0.05 && Math.abs(view.gap - goal) < 0.06;
    moving = glide(view, "light", met ? 1 : 0, step, 4) || moving;

    const outside = view.away * (width / 2 + 2 * size);
    const [x1, x2] = [width / 2 - (view.gap * size) / 2, width / 2 + (view.gap * size) / 2 + outside];
    const [y1, y2] = [line - a, line - b];
    place = { x1, x2, y1, y2, a, b, line, met };

    // shadows on the floor, in the direction of this hour
    const style = getComputedStyle(document.documentElement);
    const [lean, reach] = [Number(style.getPropertyValue("--sun-x")), Number(style.getPropertyValue("--sun-reach"))];
    const shadow = (x, r) => {
      context.save();
      context.beginPath();
      context.rect(0, line, width, height - line);
      context.clip();
      context.translate(x, line);
      context.transform(1, 0, -lean * 0.62, -0.46 * reach, 0, 0);
      const dim = context.createLinearGradient(0, 0, 0, -2 * r);
      dim.addColorStop(0, dark ? "rgb(0 0 0 / 0.62)" : "rgb(58 26 30 / 0.42)");
      dim.addColorStop(1, dark ? "rgb(0 0 0 / 0.05)" : "rgb(58 26 30 / 0.04)");
      context.fillStyle = dim;
      context.beginPath();
      context.arc(0, -r, r, 0, 7);
      context.fill();
      context.restore();
    };
    shadow(x2, b);
    shadow(x1, a);

    const disc = (image, x, y, r, way) => {
      context.save();
      context.translate(x, y);
      context.rotate(way);
      context.drawImage(image, -r * 1.03, -r * 1.03, r * 2.06, r * 2.06);
      context.restore();
    };
    const final = [width / 2 - (goal * size) / 2, width / 2 + (goal * size) / 2];
    disc(second, x2, y2, b, (x2 - final[1]) / b);
    // the front coin throws a soft shadow on the one behind it
    context.save();
    context.beginPath();
    context.arc(x2, y2, b, 0, 7);
    context.clip();
    const dim = context.createRadialGradient(x1 + 6, y1 + 5, a * 0.94, x1 + 6, y1 + 5, a * 1.1);
    dim.addColorStop(0, "rgb(8 10 18 / 0.6)");
    dim.addColorStop(1, "rgb(8 10 18 / 0)");
    context.fillStyle = dim;
    context.fillRect(x2 - b, y2 - b, 2 * b, 2 * b);
    context.restore();
    disc(first, x1, y1, a, (x1 - final[0]) / a);

    // the shared part stands in the light, what is left over in the shade
    if (view.light > 0.01) {
      context.save();
      context.beginPath();
      context.arc(x1, y1, a, 0, 7);
      context.clip();
      context.beginPath();
      context.arc(x2, y2, b, 0, 7);
      const wash = context.createRadialGradient(x1 + a * 0.2, y1 - a * 0.5, 0, x1, y1, a * 1.5);
      const glow = hover === "both" ? 1.3 : 1;
      wash.addColorStop(0, `rgb(255 226 190 / ${0.42 * view.light * glow})`);
      wash.addColorStop(1, `rgb(255 190 130 / ${0.12 * view.light * glow})`);
      context.fillStyle = wash;
      context.fill();
      context.beginPath(); // the left crescent
      context.arc(x1, y1, a + 2, 0, 7);
      context.arc(x2, y2, b, 0, 7);
      context.fillStyle = `rgb(6 10 16 / ${(hover === "left" ? 0.06 : 0.34) * view.light})`;
      context.fill("evenodd");
      context.beginPath();
      context.arc(x2, y2, b, 0, 7);
      context.lineWidth = 3;
      context.strokeStyle = `rgb(255 244 226 / ${0.95 * view.light})`;
      context.stroke();
      context.restore();
      context.beginPath();
      context.arc(x1, y1, a - 0.5, Math.PI * 1.5, Math.PI * 2.5);
      context.lineWidth = 2;
      context.strokeStyle = `rgb(255 244 226 / ${0.7 * view.light})`;
      context.stroke();
      if (hover === "right") {
        context.save();
        context.beginPath();
        context.arc(x2, y2, b, 0, 7);
        context.arc(x1, y1, a, 0, 7, true);
        context.fillStyle = "rgb(255 236 210 / 0.22)";
        context.fill("evenodd");
        context.restore();
      }
      // a line from each crescent to its label
      if (wide) {
        const [inside, out] = [Math.max(10, (x2 - b - (x1 - a)) / 2), 46];
        context.lineWidth = 1.4;
        context.strokeStyle = context.fillStyle = fade(colors.ink, 0.85 * view.light);
        for (const [x, way] of [[x1 - a + inside, -1], [x2 + b - Math.max(10, (x2 + b - (x1 + a)) / 2), 1]]) {
          const y = line - size * 1.08;
          const edge = way < 0 ? x1 - Math.sqrt(Math.max(0, a * a - (y - y1) ** 2)) : x2 + Math.sqrt(Math.max(0, b * b - (y - y2) ** 2));
          context.beginPath();
          context.arc(x, y, 3.4, 0, 7);
          context.fill();
          context.beginPath();
          context.moveTo(x, y);
          context.lineTo(edge + way * out, y);
          context.stroke();
        }
      }
    }
    for (const [side, edge] of [["left", x1 - a - 58], ["right", x2 + b + 58]]) {
      labels[side].style.setProperty("--x", `${edge.toFixed(1)}px`);
      labels[side].style.setProperty("--y", `${(line - size * 1.08).toFixed(1)}px`);
      labels[side].classList.toggle("shown", met);
    }
    rate.classList.toggle("shown", met || calm);
    return moving;
  } });

  /* ------------------------------------------------------------ the pointer on the coins */
  const inside = (event) => {
    if (!place?.met) return "";
    const box = scene.canvas.getBoundingClientRect();
    const [x, y] = [event.clientX - box.left, event.clientY - box.top];
    const one = Math.hypot(x - place.x1, y - place.y1) < place.a;
    const two = Math.hypot(x - place.x2, y - place.y2) < place.b;
    return one && two ? "both" : one ? "left" : two ? "right" : "";
  };
  scene.canvas.addEventListener("pointermove", (event) => {
    const part = inside(event);
    scene.canvas.style.cursor = part ? "pointer" : "";
    look(part);
  });
  scene.canvas.addEventListener("pointerleave", () => look(""));
  scene.canvas.addEventListener("click", (event) => {
    const part = inside(event);
    if (part === "both") onmatched();
    else if (part) onopen();
  });

  /* ------------------------------------------------------------ the words around them */
  const standing = (name) => [h("span", name), h("span.cast", { "aria-hidden": "true" }, name)];
  function describe() {
    const { leg } = now;
    const { summary, review } = leg;
    const all = now.left + now.right;
    for (const side of ["left", "right"]) {
      const name = summary[`${side}_name`];
      fill(names[side], standing(name));
      names[side].classList.toggle("long", name.length > 26);
      fill(facts[side], h("strong", plural(summary[`${side}_records`], "record")), h("span", moneyShort(summary[`${side}_value`])));
      const open = summary[`${side}_records`] - now.both;
      fill(labels[side], h("strong", number(open)), h("span", `${open === 1 ? "record" : "records"} not matched`));
      labels[side].setAttribute("aria-label", `${plural(open, "record")} of ${name} not matched. Show the open items.`);
    }
    fill(rate, h("strong", tally((2 * now.both) / Math.max(1, all), percent)),
      h("div", h("p", "of the records in these two files match"), h("p.small.quiet", `${plural(now.both, "pair")}`, review.accepted > 0 && `, ${percent((2 * (now.both + review.accepted)) / all)} with the ${number(review.accepted)} you accepted`),
        h("div.row", button(review.open ? `Work through ${plural(review.open, "open item")}` : "See the matches", { kind: "primary", onclick: review.open ? onopen : onmatched }))));
  }

  const node = (extra) => h("div.coins-scene", floor, scene.canvas, h("div.coins-side.left", names.left, facts.left), h("div.coins-side.right", names.right, facts.right), labels.left, labels.right, rate, extra);
  return {
    node,
    /** tone: colour of the second coin when it is not the first one to be compared with. */
    show(leg, tone) {
      const pair = { leg, tone, left: leg.summary.left_records, right: leg.summary.right_records, both: leg.summary.groups.matched ?? 0 };
      if (now) next = pair;
      else {
        now = pair;
        describe();
      }
      scene.wake();
    },
  };
}
