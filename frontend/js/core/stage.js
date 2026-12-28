/* A canvas that keeps its size and sharpness, draws only when something changes, and rests while nobody can see it. */
import { h } from "./dom.js";
import { calm, theme } from "./palette.js";

/**
 * draw(context, {width, height, now, step, colors}) paints one picture and returns true while it wants to go on moving.
 * step is the time since the last picture in seconds. rate limits the pictures per second.
 */
export function stage({ draw, label, rate = 40, className = "", focusable = false }) {
  const canvas = h("canvas", { class: className, role: label ? "img" : undefined, "aria-label": label, "aria-hidden": label ? undefined : "true", tabindex: focusable ? 0 : undefined });
  const context = canvas.getContext("2d");
  const frame = { width: 0, height: 0, now: 0, step: 0, colors: theme() };
  let ratio = 1;
  let queued = 0;
  let before = 0;
  let seen = true;
  let restless = false;
  let cost = 0;
  let late = 0; // the share of the last pictures that came too late
  let slow = false; // this computer needs too long for this picture: fewer points while it moves, all of them once it rests
  let coarse = 1;

  function resize() {
    [frame.width, frame.height] = [canvas.clientWidth, canvas.clientHeight];
    ratio = Math.min(2, devicePixelRatio || 1) * coarse;
    canvas.width = Math.max(1, Math.round(frame.width * ratio));
    canvas.height = Math.max(1, Math.round(frame.height * ratio));
  }
  function paint() {
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, frame.width, frame.height);
    return draw(context, frame) === true && !calm;
  }
  /** A canvas is empty after its size changed, so it is painted again at once. */
  function fresh() {
    resize();
    frame.step = 0;
    if (frame.now && frame.width) paint();
  }
  function sharpness(share) {
    coarse = share;
    fresh();
  }
  function tick(now) {
    queued = 0;
    if (!canvas.isConnected) {
      if (frame.width) leave();
      return;
    }
    if (!seen || document.hidden || !frame.width) return;
    if (restless && before && now - before < 1000 / rate - 3) {
      wake();
      return;
    }
    const passed = restless && before ? now - before : 0;
    frame.step = Math.min(0.12, passed / 1000);
    frame.now = now / 1000;
    before = now;
    const started = performance.now();
    restless = paint();
    if (restless) {
      cost = cost * 0.9 + (performance.now() - started) * 0.1;
      late = late * 0.8 + (passed > Math.max(42, 1400 / rate) ? 0.2 : 0); // two steps of a usual screen take 33 ms
      slow ||= cost > 19 || late > 0.55;
      if (slow && coarse === 1 && ratio >= 1) sharpness(0.72);
      wake();
    } else {
      before = 0;
      if (coarse < 1) sharpness(1);
    }
  }
  function wake() {
    queued ||= requestAnimationFrame(tick);
  }

  const size = new ResizeObserver(() => {
    fresh();
    wake();
  });
  const sight = new IntersectionObserver(([entry]) => {
    seen = entry.isIntersecting;
    if (seen) wake();
  });
  const recolor = () => {
    frame.colors = theme();
    wake();
  };
  const back = () => !document.hidden && wake();
  function leave() {
    size.disconnect();
    sight.disconnect();
    cancelAnimationFrame(queued);
    document.removeEventListener("themechange", recolor);
    document.removeEventListener("visibilitychange", back);
  }
  size.observe(canvas);
  sight.observe(canvas);
  document.addEventListener("themechange", recolor);
  document.addEventListener("visibilitychange", back);
  document.fonts.ready.then(wake);
  return { canvas, frame, wake, leave };
}

/** Moves a value towards its goal and says whether it is still on its way. */
export function glide(holder, key, goal, step, speed = 7) {
  const gap = goal - holder[key];
  if (calm || Math.abs(gap) < 0.0015 * Math.max(1, Math.abs(goal))) {
    const moved = holder[key] !== goal;
    holder[key] = goal;
    return moved;
  }
  holder[key] += gap * Math.min(1, 1 - Math.exp(-speed * Math.max(step, 0.016)));
  return true;
}

const pictures = new Map();
/** A picture from the img folder, loaded once. Calls back when it is ready. */
export function picture(name, ready) {
  let item = pictures.get(name);
  if (!item) {
    item = { image: new Image(), done: false, waiting: [] };
    item.image.onload = () => {
      item.done = true;
      item.waiting.splice(0).forEach((call) => call());
    };
    item.image.src = `/img/${name}`;
    pictures.set(name, item);
  }
  if (item.done) return item.image;
  if (ready) item.waiting.push(ready);
  return null;
}
