/* The chance of failure on the scale of an instrument. The coin moves to it; the lines mark the usual rate and the level from which a warning is given.
   Low chances are the common ones, so the scale gives them more room (its marks stand at the square root of the chance). */
import { h } from "../core/dom.js";
import { percent } from "../core/format.js";
import { calm, fade, FONT } from "../core/palette.js";
import { picture, stage } from "../core/stage.js";

const NAMED = [0, 0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1];

export function chanceGauge() {
  let marks = { usual: null, threshold: null };
  let goal = null;
  const needle = { at: 0, speed: 0 };
  const angle = (chance) => Math.PI * (1 - Math.sqrt(chance)); // from the left end of the half circle to the right one

  const scene = stage({ className: "gauge-canvas", label: "Scale from 0 to 100 percent", rate: 50, draw(context, { width, height, step, colors }) {
    const radius = Math.min(width / 2 - 46, height - 78);
    const [cx, cy] = [width / 2, height - 22];
    const small = radius < 170; // too little room for names inside, so they stand below
    names.hidden = !small;
    const point = (way, far) => [cx + Math.cos(way) * far, cy - Math.sin(way) * far];
    let moving = false;
    const wanted = goal === null ? 0 : Math.sqrt(goal);
    if (calm) needle.at = wanted;
    else if (Math.abs(wanted - needle.at) > 0.0006 || Math.abs(needle.speed) > 0.002) { // a needle swings a little past its goal
      const part = Math.min(step || 0.016, 0.05);
      needle.speed += ((wanted - needle.at) * 58 - needle.speed * 8.5) * part;
      needle.at = Math.max(0, Math.min(1, needle.at + needle.speed * part));
      moving = true;
    } else [needle.at, needle.speed] = [wanted, 0];

    const ring = (from, to, inner, outer, color) => {
      context.beginPath();
      context.arc(cx, cy, outer, -from, -to, false);
      context.arc(cx, cy, inner, -to, -from, true);
      context.fillStyle = color;
      context.fill();
    };
    ring(Math.PI, 0, radius - 26, radius, fade(colors.color("series-1"), 0.2));
    if (marks.threshold !== null) ring(angle(marks.threshold), 0, radius - 26, radius, fade(colors.color("warning"), 0.62));

    // the scale
    context.strokeStyle = colors.ink;
    context.fillStyle = colors.ink2;
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.font = `520 13.5px ${FONT}`;
    for (let share = 0; share <= 100; share += share < 10 ? 1 : share < 30 ? 2 : 5) {
      const way = angle(share / 100);
      const named = NAMED.includes(share / 100);
      context.lineWidth = named ? 1.6 : 0.8;
      context.beginPath();
      context.moveTo(...point(way, radius - 26));
      context.lineTo(...point(way, radius - (named ? 8 : 17)));
      context.stroke();
      if (named && share % 100) context.fillText(`${share}%`, ...point(way, radius + 17));
      else if (named) context.fillText(`${share}%`, point(way, radius - 13)[0], cy + 13); // the two ends stand under the ground line
    }
    context.lineWidth = 1.2;
    context.beginPath();
    context.arc(cx, cy, radius - 26, Math.PI, 0);
    context.moveTo(cx - radius - 14, cy);
    context.lineTo(cx + radius + 14, cy);
    context.stroke();

    const label = (chance, text) => { // a line with its name inside the half circle
      const way = angle(chance);
      context.strokeStyle = colors.ink;
      context.setLineDash([4, 4]);
      context.beginPath();
      context.moveTo(...point(way, radius - 30));
      context.lineTo(...point(way, radius - (small ? 46 : 62)));
      context.stroke();
      context.setLineDash([]);
      if (small) return;
      const [x, y] = point(way, radius - 70);
      context.textAlign = Math.cos(way) < -0.3 ? "left" : Math.cos(way) > 0.3 ? "right" : "center";
      context.fillStyle = colors.ink;
      context.font = `560 13.5px ${FONT}`;
      context.fillText(text, x, y + 4);
    };
    if (marks.usual !== null) label(marks.usual, `usual ${percent(marks.usual)}`);
    if (marks.threshold !== null) label(marks.threshold, `warning from ${percent(marks.threshold)}`);

    // the needle and the coin at its end
    const way = Math.PI * (1 - needle.at);
    const [tx, ty] = point(way, radius - 13);
    const thin = [Math.cos(way + Math.PI / 2) * 5, -Math.sin(way + Math.PI / 2) * 5];
    context.beginPath();
    context.moveTo(cx + thin[0], cy + thin[1]);
    context.lineTo(tx, ty);
    context.lineTo(cx - thin[0], cy - thin[1]);
    context.fillStyle = fade(colors.ink, goal === null ? 0.28 : 0.85);
    context.fill();
    const glow = context.createRadialGradient(tx, ty, 6, tx, ty, 58);
    glow.addColorStop(0, fade(colors.beam, goal === null ? 0.25 : 0.7));
    glow.addColorStop(1, fade(colors.beam, 0));
    context.fillStyle = glow;
    context.fillRect(tx - 58, ty - 58, 116, 116);
    const coin = picture("coin-sun.webp", scene.wake);
    if (coin) context.drawImage(coin, tx - 21, ty - 21, 42, 42);
    return moving;
  } });
  const names = h("p.small.gauge-names", { hidden: true });
  const node = h("div.gauge", scene.canvas, names);
  return {
    node,
    /** What is known before a prediction: the usual rate and the warning level of the chosen model. */
    mark(next) {
      marks = next;
      names.textContent = [marks.usual !== null && `Usual: ${percent(marks.usual)}.`, marks.threshold !== null && `A warning is given from ${percent(marks.threshold)}.`].filter(Boolean).join(" ");
      scene.wake();
    },
    show(chance) {
      goal = chance;
      scene.canvas.setAttribute("aria-label", chance === null ? "Scale from 0 to 100 percent" : `${percent(chance)} on a scale from 0 to 100 percent`);
      scene.wake();
    },
  };
}
