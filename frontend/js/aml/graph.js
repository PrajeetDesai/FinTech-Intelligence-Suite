/* The transfer network as a chart of stars, drawn on a canvas: pan, zoom, drag, select, highlight and replay.
   Accounts and links are drawn once onto a still picture; only the money that moves is drawn again and again. */
import { fill, h } from "../core/dom.js";
import { dateTime, money, moneyShort, number, plural } from "../core/format.js";
import { calm, fade, FONT, isDark, mix, theme } from "../core/palette.js";
import { forceLayout } from "./layout.js";

export const BANDS = { urgent: { label: "Urgent", color: "critical", tone: "critical" }, high: { label: "High", color: "serious", tone: "serious" }, medium: { label: "Medium", color: "warning", tone: "warning" }, low: { label: "Low", color: "neutral-mark", tone: "" } };
const REST = 25_000; // the money stops moving when nobody has touched the page for this long

/** options: {height, room(width): space kept free at the edges, before: result of another graph's leave(), from which this one takes over,
    aspect: how much wider than tall, colorBy: "risk"|"group", labels, onselect(node|null)} */
export function transferGraph(host, data, options = {}) {
  const canvas = h("canvas", { tabindex: 0, role: "img", "aria-label": `Transfer network with ${plural(data.nodes.length, "account")} and ${plural(data.links.length, "link")}. A table lists the same links. Use the arrow keys to move and plus or minus to zoom.` });
  const tip = h("div.tip.graph-tip", { hidden: true });
  const frame = h("div.graph-frame", canvas, tip);
  if (options.height) frame.style.height = `${options.height}px`;
  fill(host, frame);
  const context = canvas.getContext("2d");
  const still = h("canvas");
  const paper = still.getContext("2d");

  const busiest = Math.max(...data.nodes.map((node) => node.sent + node.received), 1);
  const nodes = data.nodes.map((node) => ({ ...node, r: 4.6 + 12 * Math.sqrt((node.sent + node.received) / busiest) + (node.focus ? 2 : 0) }));
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const largestNodes = new Set([...nodes].sort((a, b) => b.r - a.r).slice(0, 8)); // named even when the picture is crowded
  const largest = Math.max(...data.links.map((link) => link.total), 1);
  const pairs = new Set(data.links.map((link) => `${link.source}|${link.target}`));
  const links = data.links.map((link) => ({ ...link, source: byId.get(link.source), target: byId.get(link.target), firstTime: Date.parse(link.first), both: pairs.has(`${link.target}|${link.source}`),
    width: 0.7 + 2.8 * Math.sqrt(link.total / largest) }));
  const neighbours = new Map(nodes.map((node) => [node.id, new Set([node.id])]));
  links.forEach((link) => {
    neighbours.get(link.source.id).add(link.target.id);
    neighbours.get(link.target.id).add(link.source.id);
  });
  // The five largest groups get a colour. The rest stay grey, because more hues could not be told apart.
  const groupSizes = new Map();
  nodes.forEach((node) => groupSizes.set(node.community, (groupSizes.get(node.community) ?? 0) + 1));
  const groups = [...groupSizes].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([id], index) => ({ id, color: `series-${index + 1}` }));
  const groupColor = new Map(groups.map((group) => [group.id, group.color]));

  const transfers = data.replay.map(([time, from, to, amount, marked]) => ({ time: Date.parse(time), from: byId.get(from), to: byId.get(to), amount, marked }));
  // money on its way: links that belong to an alert first, then those that carried most
  const flow = [...links].sort((a, b) => Number(b.marked) - Number(a.marked) || b.total - a.total).slice(0, 80)
    .map((link, index) => ({ link, at: (index * 0.618) % 1, pace: 0.16 + 0.1 * ((index * 0.37) % 1) }));
  const layout = forceLayout(nodes, links, { spread: nodes.length < 30 ? 1.6 : 1.1, aspect: options.aspect ?? (innerWidth > 820 ? 1.7 : 0.9) });
  while (layout.active) layout.step();
  for (const node of nodes) {
    node.goal = { x: node.x, y: node.y };
    node.from = options.before?.places.get(node.id); // an account that was already in the picture travels to its new place
    if (node.from && !calm) Object.assign(node, node.from);
  }

  const state = { colorBy: options.colorBy ?? "risk", labels: options.labels ?? "auto", hover: null, selected: null, until: null };
  const view = { x: 0, y: 0, scale: 0 };
  let aim = null; // where the view is going
  let [width, height, ratio] = [0, 0, 1];
  let colors = theme();
  let queued = 0;
  let before = 0;
  let painted = 0;
  let stale = true;
  let touched = false;
  let seen = true;
  let born = calm ? 1 : 0; // grows from 0 to 1 when the picture opens
  let active = performance.now();

  const color = (node) => colors.color(state.colorBy === "group" ? groupColor.get(node.community) ?? "neutral-mark" : BANDS[node.band].color);
  const present = (link) => state.until === null || link.firstTime <= state.until;

  /** The view that shows every account inside the free part of the frame. */
  function fitted() {
    const room = { left: 34, right: 34, top: 34, bottom: 34, ...options.room?.(width) };
    const spots = nodes.map((node) => ({ ...(born < 1 ? node.goal : { x: node.x, y: node.y }), r: node.r }));
    const [left, right] = [Math.min(...spots.map((spot) => spot.x - spot.r)), Math.max(...spots.map((spot) => spot.x + spot.r))];
    const [top, bottom] = [Math.min(...spots.map((spot) => spot.y - spot.r)), Math.max(...spots.map((spot) => spot.y + spot.r))];
    const [wide, tall] = [Math.max(120, width - room.left - room.right), Math.max(120, height - room.top - room.bottom)];
    const scale = Math.min(2.4, wide / Math.max(1, right - left), tall / Math.max(1, bottom - top));
    return { scale, x: room.left + wide / 2 - (scale * (left + right)) / 2, y: room.top + tall / 2 - (scale * (top + bottom)) / 2 };
  }

  const redraw = () => {
    stale = true;
    plan();
  };
  function plan() {
    queued ||= requestAnimationFrame(paint);
  }
  const moves = (now) => !calm && state.until === null && seen && !document.hidden && flow.length > 0 && now - active < REST;

  function paint(now) {
    queued = 0;
    if (!canvas.isConnected || !width) return;
    const settling = layout.active || aim || born < 1 || replay.running;
    if (!stale && !settling && moves(now) && now - painted < 31) { // about 30 pictures a second are enough for the moving money
      plan();
      return;
    }
    const step = Math.min(0.1, (now - before) / 1000 || 0.016);
    before = painted = now;
    if (layout.active) {
      layout.step();
      if (!touched) aim = fitted();
      stale = true;
    }
    if (aim) {
      if (!view.scale || calm) Object.assign(view, aim);
      const part = 1 - Math.exp(-9 * step);
      for (const key of ["x", "y", "scale"]) view[key] += (aim[key] - view[key]) * part;
      if (Math.abs(aim.x - view.x) + Math.abs(aim.y - view.y) < 0.6 && Math.abs(aim.scale / view.scale - 1) < 0.002) {
        Object.assign(view, aim);
        aim = null;
      }
      stale = true;
    }
    if (born < 1) {
      born = Math.min(1, born + step * 1.4);
      const part = 1 - (1 - born) ** 3;
      for (const node of nodes) {
        if (!node.from) continue;
        node.x = node.from.x + (node.goal.x - node.from.x) * part;
        node.y = node.from.y + (node.goal.y - node.from.y) * part;
      }
      stale = true;
    }
    if (stale) drawStill();
    stale = false;
    context.setTransform(1, 0, 0, 1, 0, 0);
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.drawImage(still, 0, 0);
    context.setTransform(ratio * view.scale, 0, 0, ratio * view.scale, ratio * view.x, ratio * view.y);
    if (state.until !== null) drawReplay();
    else if (moves(now)) drawFlow(step);
    if (layout.active || aim || born < 1 || moves(now)) plan();
  }

  /** Where a link starts, bends and ends, so that arrows touch the circles and two-way links do not overlap. */
  function shape(link) {
    const { source: a, target: b } = link;
    const [dx, dy] = [b.x - a.x, b.y - a.y];
    const distance = Math.hypot(dx, dy) || 1;
    const bend = link.both ? 0.17 : 0.05;
    const [cx, cy] = [(a.x + b.x) / 2 - dy * bend, (a.y + b.y) / 2 + dx * bend];
    const toward = Math.hypot(b.x - cx, b.y - cy) || 1;
    const [ux, uy] = [(b.x - cx) / toward, (b.y - cy) / toward];
    const reach = b.r + 2.5;
    return { cx, cy, ex: b.x - ux * reach, ey: b.y - uy * reach, ux, uy, short: distance < a.r + b.r + 6 };
  }
  const along = ({ source }, { cx, cy, ex, ey }, t) => [(1 - t) ** 2 * source.x + 2 * (1 - t) * t * cx + t * t * ex, (1 - t) ** 2 * source.y + 2 * (1 - t) * t * cy + t * t * ey];

  /* ------------------------------------------------------------ the still picture */
  const glows = new Map();
  /** A soft ball of light in one colour, drawn once. */
  function glow(tone) {
    if (!glows.has(tone)) {
      const ball = h("canvas", { width: 64, height: 64 });
      const brush = ball.getContext("2d");
      const wash = brush.createRadialGradient(32, 32, 0, 32, 32, 32);
      [[0, 0.85], [0.3, 0.34], [0.62, 0.09], [1, 0]].forEach(([at, alpha]) => wash.addColorStop(at, fade(tone, alpha)));
      brush.fillStyle = wash;
      brush.fillRect(0, 0, 64, 64);
      glows.set(tone, ball);
    }
    return glows.get(tone);
  }

  function drawStill() {
    paper.setTransform(1, 0, 0, 1, 0, 0);
    paper.clearRect(0, 0, still.width, still.height);
    paper.setTransform(ratio * view.scale, 0, 0, ratio * view.scale, ratio * view.x, ratio * view.y);
    const dark = isDark();
    const chosen = state.hover ?? state.selected;
    const near = chosen && neighbours.get(chosen.id);
    const line = 1 / Math.sqrt(view.scale);

    // the lines of the chart: circles and spokes around the middle
    paper.strokeStyle = colors.ink;
    paper.lineWidth = 1 / view.scale;
    paper.globalAlpha = dark ? 0.085 : 0.1;
    const outer = 150 * Math.ceil(Math.max(width, height) / view.scale / 150);
    for (let radius = 150; radius <= Math.min(outer, 2400); radius += 150) {
      paper.beginPath();
      paper.arc(0, 0, radius, 0, 7);
      paper.stroke();
    }
    paper.beginPath();
    for (let spoke = 0; spoke < 12; spoke++) {
      const angle = (spoke * Math.PI) / 6;
      paper.moveTo(Math.cos(angle) * 150, Math.sin(angle) * 150);
      paper.lineTo(Math.cos(angle) * 2400, Math.sin(angle) * 2400);
    }
    paper.stroke();

    for (const pass of [false, true]) {
      for (const link of links) {
        if (link.marked !== pass || !present(link)) continue;
        const part = !chosen || link.source === chosen || link.target === chosen;
        const { cx, cy, ex, ey, ux, uy, short } = shape(link);
        paper.globalAlpha = (part ? (link.marked ? 0.95 : chosen ? 0.85 : dark ? 0.42 : 0.5) : 0.07) * born;
        paper.strokeStyle = paper.fillStyle = link.marked ? colors.color("series-1") : chosen && part ? colors.ink : dark ? "#8793bd" : "#7d809b";
        paper.lineWidth = link.width * line * (link.marked ? 1.3 : 1);
        paper.beginPath();
        paper.moveTo(link.source.x, link.source.y);
        paper.quadraticCurveTo(cx, cy, ex - ux * 4 * line, ey - uy * 4 * line);
        paper.stroke();
        if (short) continue;
        const size = (3.6 + link.width) * line;
        paper.beginPath();
        paper.moveTo(ex, ey);
        paper.lineTo(ex - ux * size * 1.8 - uy * size * 0.7, ey - uy * size * 1.8 + ux * size * 0.7);
        paper.lineTo(ex - ux * size * 1.8 + uy * size * 0.7, ey - uy * size * 1.8 - ux * size * 0.7);
        paper.fill();
      }
    }

    nodes.forEach((node, index) => {
      const grown = node.from ? 1 : Math.max(0, Math.min(1, born * 2 - index / nodes.length));
      if (!grown) return;
      const tone = color(node);
      const shine = !near || near.has(node.id) ? 1 : 0.16;
      const r = node.r * grown;
      const plain = state.colorBy === "risk" ? node.band === "low" : !groupColor.has(node.community);
      paper.globalAlpha = shine * (plain ? 0.35 : dark ? 0.8 : 0.55);
      paper.drawImage(glow(tone), node.x - r * 3, node.y - r * 3, r * 6, r * 6);
      paper.globalAlpha = shine;
      if (node.band === "urgent" && state.colorBy === "risk") { // the brightest stars carry a cross of light
        paper.strokeStyle = mix(tone, dark ? "#ffffff" : "#5a0d0d", 0.35);
        paper.lineWidth = 0.9 * line;
        paper.globalAlpha = shine * 0.6;
        paper.beginPath();
        paper.moveTo(node.x - r * 2.5, node.y);
        paper.lineTo(node.x + r * 2.5, node.y);
        paper.moveTo(node.x, node.y - r * 2.5);
        paper.lineTo(node.x, node.y + r * 2.5);
        paper.stroke();
        paper.globalAlpha = shine;
      }
      paper.beginPath();
      paper.arc(node.x, node.y, r, 0, 7);
      const ball = paper.createRadialGradient(node.x - r * 0.35, node.y - r * 0.4, 0, node.x, node.y, r);
      ball.addColorStop(0, mix(tone, "#ffffff", dark ? 0.55 : 0.45));
      ball.addColorStop(1, tone);
      paper.fillStyle = ball;
      paper.fill();
      paper.lineWidth = 1.5 * line;
      paper.strokeStyle = colors.surface;
      paper.stroke();
      if (node.focus || node === state.selected) {
        paper.beginPath();
        paper.arc(node.x, node.y, r + 5 * line, 0, 7);
        paper.strokeStyle = colors.ink;
        paper.lineWidth = 1.6 * line;
        paper.stroke();
      }
    });
    drawNames(near, line);
    paper.globalAlpha = 1;
  }

  function drawNames(near, line) {
    const size = 13 / view.scale;
    paper.font = `600 ${size}px ${FONT}`;
    paper.textAlign = "center";
    paper.lineJoin = "round";
    const wanted = nodes.filter((node) => (near ? near.has(node.id) && near.size < 40 : state.labels === "all" || (state.labels === "auto" && (node.focus || node.in_alert || nodes.length <= 26 || largestNodes.has(node) || (view.scale > 1.6 && node.r > 6)))));
    const taken = [];
    for (const node of wanted.sort((a, b) => Number(b === state.hover) - Number(a === state.hover) || b.r - a.r)) {
      const half = paper.measureText(node.id).width / 2;
      const y = node.y + node.r + size * 1.25;
      const box = [node.x - half, y - size, node.x + half, y + size * 0.3];
      if (taken.some((other) => box[0] < other[2] && box[2] > other[0] && box[1] < other[3] && box[3] > other[1])) continue;
      taken.push(box);
      paper.globalAlpha = born;
      paper.lineWidth = 3.5 * line;
      paper.strokeStyle = colors.surface;
      paper.strokeText(node.id, node.x, y);
      paper.fillStyle = colors.ink;
      paper.fillText(node.id, node.x, y);
    }
  }

  /* ------------------------------------------------------------ what moves */
  function drawFlow(step) {
    const chosen = state.hover ?? state.selected;
    const line = 1 / Math.sqrt(view.scale);
    for (const item of flow) {
      item.at = (item.at + step * item.pace) % 1;
      const { link } = item;
      if (chosen && link.source !== chosen && link.target !== chosen) continue;
      const [x, y] = along(link, shape(link), item.at);
      context.globalAlpha = Math.min(1, 5 * item.at, 5 * (1 - item.at)) * born;
      context.fillStyle = link.marked ? mix(colors.color("series-1"), "#ffffff", 0.35) : colors.beam;
      context.beginPath();
      context.arc(x, y, (1.4 + link.width * 0.62) * line, 0, 7);
      context.fill();
    }
    context.globalAlpha = 1;
  }

  /** During a replay, money that moved just now travels along its link as a dot. */
  function drawReplay() {
    const line = 1 / Math.sqrt(view.scale);
    const window = replay.step * 26;
    for (const transfer of transfers) {
      const age = state.until - transfer.time;
      if (age < 0) break;
      if (age > window) continue;
      const link = links.find((item) => item.source === transfer.from && item.target === transfer.to);
      if (!link) continue;
      const [x, y] = along(link, shape(link), age / window);
      const r = (3 + 5 * Math.sqrt(transfer.amount / largest)) * line;
      context.drawImage(glow(colors.beam), x - r * 3, y - r * 3, r * 6, r * 6);
      context.beginPath();
      context.arc(x, y, r, 0, 7);
      context.fillStyle = mix(colors.beam, "#ffffff", 0.4);
      context.fill();
      context.strokeStyle = colors.surface;
      context.lineWidth = 1.2 * line;
      context.stroke();
    }
  }

  /* ---------------------------------------------------------- replay */
  const times = transfers.map((item) => item.time);
  const replay = {
    first: times[0] ?? 0, last: times.at(-1) ?? 0, step: Math.max(1, ((times.at(-1) ?? 0) - (times[0] ?? 0)) / 900), running: false, onframe: null,
    /** time null shows the whole period again */
    show(time) {
      state.until = time;
      redraw();
    },
    /** What had happened by a point in time. */
    so_far(time) {
      const done = transfers.filter((item) => item.time <= time);
      return { count: done.length, total: done.reduce((sum, item) => sum + item.amount, 0) };
    },
    play(onframe) {
      if (state.until === null || state.until >= replay.last) state.until = replay.first;
      replay.running = true;
      let last = performance.now();
      const tick = (now) => {
        if (!replay.running || !canvas.isConnected) return;
        state.until = Math.min(replay.last, state.until + replay.step * ((now - last) / 1000) * (calm ? 90 : 45));
        last = now;
        redraw();
        if (state.until >= replay.last) replay.running = false;
        onframe(state.until, replay.running);
        if (replay.running) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    },
    pause() {
      replay.running = false;
    },
  };

  /* ---------------------------------------------------------- pointer and keyboard */
  const place = (event) => {
    const box = canvas.getBoundingClientRect();
    return { px: event.clientX - box.left, py: event.clientY - box.top };
  };
  const world = ({ px, py }) => ({ x: (px - view.x) / view.scale, y: (py - view.y) / view.scale });
  function find(at) {
    const { x, y } = world(at);
    const slack = 5 / view.scale;
    return nodes.findLast((node) => Math.hypot(node.x - x, node.y - y) <= node.r + slack) ?? null;
  }
  function zoom(factor, at = { px: width / 2, py: height / 2 }, smooth = true) {
    const now = aim ?? view;
    const scale = Math.max(0.15, Math.min(6, now.scale * factor));
    const [x, y] = [(at.px - now.x) / now.scale, (at.py - now.y) / now.scale];
    aim = { scale, x: at.px - x * scale, y: at.py - y * scale };
    if (!smooth) Object.assign(view, aim);
    touched = true;
    redraw();
  }
  function select(node) {
    state.selected = node;
    options.onselect?.(node);
    redraw();
  }
  function describe(node, at) {
    tip.hidden = !node;
    if (!node) return;
    fill(tip, h("b", node.id), h("div", `${BANDS[node.band].label} score, ${node.risk.toFixed(0)} of 100`), h("div", `Sent ${moneyShort(node.sent)}, received ${moneyShort(node.received)}`));
    tip.style.left = `${Math.min(at.px + 14, width - tip.offsetWidth - 6)}px`;
    tip.style.top = `${at.py + 16 + tip.offsetHeight > height ? at.py - tip.offsetHeight - 10 : at.py + 16}px`;
  }

  const fingers = new Map();
  let drag = null;
  canvas.addEventListener("pointerdown", (event) => {
    canvas.setPointerCapture(event.pointerId);
    const at = place(event);
    fingers.set(event.pointerId, at);
    drag = { node: find(at), at, start: at, moved: false };
  });
  canvas.addEventListener("pointermove", (event) => {
    const at = place(event);
    if (fingers.size === 2 && fingers.has(event.pointerId)) {
      const other = [...fingers].find(([id]) => id !== event.pointerId)[1];
      const last = fingers.get(event.pointerId);
      zoom(Math.hypot(at.px - other.px, at.py - other.py) / Math.max(1, Math.hypot(last.px - other.px, last.py - other.py)), { px: (at.px + other.px) / 2, py: (at.py + other.py) / 2 }, false);
      fingers.set(event.pointerId, at);
      drag = null;
      return;
    }
    if (drag && fingers.has(event.pointerId)) {
      if (Math.hypot(at.px - drag.start.px, at.py - drag.start.py) > 4) drag.moved = true;
      if (drag.moved && drag.node) {
        born = 1;
        Object.assign(drag.node, world(at), { pinned: true });
        layout.warm(0.12);
        touched = true;
      } else if (drag.moved) {
        aim = null;
        view.x += at.px - drag.at.px;
        view.y += at.py - drag.at.py;
        touched = true;
      }
      drag.at = at;
      describe(null);
      redraw();
      return;
    }
    const node = find(at);
    canvas.style.cursor = node ? "pointer" : "grab";
    describe(node, at);
    if (node !== state.hover) {
      state.hover = node;
      redraw();
    }
  });
  const release = (event) => {
    fingers.delete(event.pointerId);
    if (drag && !drag.moved && event.type === "pointerup") select(drag.node === state.selected ? null : drag.node);
    drag = null;
  };
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("pointerleave", () => {
    describe(null);
    state.hover = null;
    redraw();
  });
  canvas.addEventListener("wheel", (event) => {
    if (!event.ctrlKey && !event.metaKey) return; // a plain wheel keeps scrolling the page
    event.preventDefault();
    zoom(Math.exp(-event.deltaY * 0.0022), place(event));
  }, { passive: false });
  canvas.addEventListener("keydown", (event) => {
    const steps = { ArrowLeft: [40, 0], ArrowRight: [-40, 0], ArrowUp: [0, 40], ArrowDown: [0, -40] };
    if (steps[event.key]) {
      const now = aim ?? view;
      aim = { scale: now.scale, x: now.x + steps[event.key][0], y: now.y + steps[event.key][1] };
      touched = true;
      redraw();
    } else if (["+", "="].includes(event.key)) zoom(1.25);
    else if (event.key === "-") zoom(0.8);
    else if (event.key === "0") api.fit();
    else return;
    event.preventDefault();
  });

  function resize() {
    ratio = Math.min(2, devicePixelRatio || 1);
    [width, height] = [frame.clientWidth, frame.clientHeight];
    if (!width) return;
    canvas.width = still.width = Math.round(width * ratio);
    canvas.height = still.height = Math.round(height * ratio);
    if (!view.scale && options.before && !calm) {
      Object.assign(view, options.before.view);
      aim = fitted();
    } else if (!touched) {
      Object.assign(view, fitted());
      aim = null;
    }
    redraw();
  }
  const watcher = new ResizeObserver(resize);
  watcher.observe(frame);
  const sight = new IntersectionObserver(([entry]) => {
    seen = entry.isIntersecting;
    if (seen) plan();
  });
  sight.observe(frame);
  const recolor = () => {
    colors = theme();
    redraw();
  };
  const awake = () => {
    const resting = performance.now() - active >= REST;
    active = performance.now();
    if (resting || !document.hidden) plan();
  };
  document.addEventListener("themechange", recolor);
  document.addEventListener("pointermove", awake, { passive: true });
  document.addEventListener("keydown", awake);
  document.addEventListener("visibilitychange", awake);
  document.fonts.ready.then(redraw);

  const api = {
    groups, replay, zoom,
    get selected() {
      return state.selected;
    },
    set(changes) {
      Object.assign(state, changes);
      redraw();
    },
    /** Selects an account and brings it into the picture when it lies outside. */
    select(id) {
      const node = byId.get(id) ?? null;
      if (node) {
        const [px, py] = [node.x * view.scale + view.x, node.y * view.scale + view.y];
        const room = { left: 40, right: 40, top: 40, bottom: 40, ...options.room?.(width) };
        if (px < room.left || px > width - room.right || py < room.top || py > height - room.bottom) {
          aim = { scale: view.scale, x: (room.left + width - room.right) / 2 - node.x * view.scale, y: (room.top + height - room.bottom) / 2 - node.y * view.scale };
          touched = true;
        }
      }
      select(node);
    },
    fit() {
      touched = false;
      aim = fitted();
      redraw();
    },
    /** The current picture on a solid background. */
    async picture() {
      const copy = h("canvas", { width: still.width, height: still.height });
      const sheet = copy.getContext("2d");
      sheet.fillStyle = colors.surface;
      sheet.fillRect(0, 0, copy.width, copy.height);
      sheet.drawImage(still, 0, 0);
      return new Promise((resolve) => copy.toBlob(resolve, "image/png"));
    },
    /** Ends this graph and says where everything was, so that the next one can start from there. */
    leave() {
      api.destroy();
      return { places: new Map(nodes.map((node) => [node.id, { x: node.x, y: node.y }])), view: { ...view } };
    },
    destroy() {
      replay.running = false;
      watcher.disconnect();
      sight.disconnect();
      cancelAnimationFrame(queued);
      document.removeEventListener("themechange", recolor);
      document.removeEventListener("pointermove", awake);
      document.removeEventListener("keydown", awake);
      document.removeEventListener("visibilitychange", awake);
    },
  };
  resize(); // the first picture is ready before the browser shows the page again
  paint(performance.now());
  return api;
}

/** The links behind the picture, largest first. */
export function linkTable(data) {
  return { rows: [...data.links].sort((a, b) => Number(b.marked) - Number(a.marked) || b.total - a.total), columns: [
    { label: "From", class: "nowrap", cell: (row) => row.source }, { label: "To", class: "nowrap", cell: (row) => row.target }, { label: "Transfers", align: "right", cell: (row) => number(row.count) },
    { label: "Total", align: "right", cell: (row) => money(row.total) }, { label: "First", class: "nowrap", cell: (row) => dateTime(row.first, false) }, { label: "Last", class: "nowrap", cell: (row) => dateTime(row.last, false) }] };
}
