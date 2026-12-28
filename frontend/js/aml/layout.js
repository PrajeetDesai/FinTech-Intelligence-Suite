/* A small force layout: linked accounts pull together, all accounts push apart. */

/** aspect: how much wider than tall the picture should become. */
export function forceLayout(nodes, links, { spread = 1, aspect = 1 } = {}) {
  // A fixed starting spiral gives the same picture every time for the same data.
  nodes.forEach((node, index) => {
    const angle = index * 2.399963;
    const radius = 14 * spread * Math.sqrt(index + 0.5);
    Object.assign(node, { x: radius * Math.cos(angle), y: radius * Math.sin(angle), vx: 0, vy: 0, pinned: false });
  });
  const degree = new Map(nodes.map((node) => [node.id, 0]));
  links.forEach((link) => {
    degree.set(link.source.id, degree.get(link.source.id) + 1);
    degree.set(link.target.id, degree.get(link.target.id) + 1);
  });
  const springs = links.filter((link) => link.source !== link.target).map((link) => {
    const [a, b] = [degree.get(link.source.id), degree.get(link.target.id)];
    return { a: link.source, b: link.target, strength: 0.7 / Math.min(a, b), share: a / (a + b), length: (link.marked ? 58 : 46) * spread };
  });
  const push = -210 * spread * spread;

  let heat = 1;
  function step() {
    heat *= 0.975;
    for (const { a, b, strength, share, length } of springs) {
      const dx = b.x + b.vx - a.x - a.vx || 0.01;
      const dy = b.y + b.vy - a.y - a.vy || 0.01;
      const distance = Math.hypot(dx, dy);
      const pull = ((distance - length) / distance) * heat * strength;
      b.vx -= dx * pull * share;
      b.vy -= dy * pull * share;
      a.vx += dx * pull * (1 - share);
      a.vy += dy * pull * (1 - share);
    }
    for (let i = 0; i < nodes.length; i++) {
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {
        const b = nodes[j];
        const dx = b.x - a.x || 0.01;
        const dy = b.y - a.y || 0.01;
        const square = Math.max(60, dx * dx + dy * dy);
        if (square > 260_000) continue;
        const force = (push * heat) / square;
        a.vx += dx * force;
        a.vy += dy * force;
        b.vx -= dx * force;
        b.vy -= dy * force;
        // Keep circles from covering each other.
        const room = a.r + b.r + 5;
        if (square < room * room) {
          const distance = Math.sqrt(square);
          const shift = ((room - distance) / distance) * 0.28;
          a.vx -= dx * shift;
          a.vy -= dy * shift;
          b.vx += dx * shift;
          b.vy += dy * shift;
        }
      }
      a.vx -= (a.x * 0.027 * heat) / aspect;
      a.vy -= a.y * 0.027 * heat * aspect;
    }
    for (const node of nodes) {
      if (node.pinned) {
        node.vx = node.vy = 0;
        continue;
      }
      node.vx *= 0.6;
      node.vy *= 0.6;
      node.x += node.vx;
      node.y += node.vy;
    }
  }
  return {
    step,
    get active() {
      return heat > 0.02;
    },
    /** Lets the drawing settle again, for example after a drag. */
    warm(level = 0.3) {
      heat = Math.max(heat, level);
    },
  };
}
