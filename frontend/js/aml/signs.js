/* A sign for each pattern, drawn the way the pattern looks in the network: points are accounts, lines are transfers. */
import { svg } from "../core/dom.js";

// points: x, y and, for the account in the middle of things, a size. lines: from which point to which one; true for the many that are only hinted at.
const SIGNS = {
  circular: { points: [[24, 6, 4.6], [39, 15], [39, 32], [24, 41], [9, 32], [9, 15]], lines: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 0]] },
  chain: { points: [[5, 34, 4.6], [14, 16], [24, 31], [34, 12], [43, 26]], lines: [[0, 1], [1, 2], [2, 3], [3, 4]] },
  fan_in: { points: [[39, 24, 5.4], [18, 4], [8, 12], [4, 22], [6, 33], [16, 43]], lines: [[1, 0], [2, 0], [3, 0], [4, 0], [5, 0]] },
  fan_out: { points: [[9, 24, 5.4], [30, 4], [40, 12], [44, 22], [42, 33], [32, 43]], lines: [[0, 1], [0, 2], [0, 3], [0, 4], [0, 5]] },
  structuring: { points: [[24, 42, 4.8], [6, 19], [15, 18], [24, 19.5], [33, 18], [42, 19]], lines: [[1, 0], [2, 0], [3, 0], [4, 0], [5, 0]], limit: 9 },
  dormant: { points: [[29, 27, 5.2], [3, 27, 1.8], [40, 10], [45, 24], [40, 41]], lines: [[1, 0, true], [0, 2], [0, 3], [0, 4]] },
  link: { points: [[10, 35, 5], [38, 13, 5], [9, 10, 1.8], [22, 5, 1.8], [44, 33, 1.8], [30, 43, 1.8]], lines: [[0, 1]] },
  behaviour: { points: [[37, 12, 4.8], [9, 29], [18, 25], [15, 36], [26, 35], [8, 41], [22, 44]], lines: [[1, 2, true], [2, 4, true], [1, 3, true], [3, 4, true], [3, 5, true], [3, 6, true]], ring: 0 },
};

export function sign(pattern) {
  const { points, lines, limit, ring } = SIGNS[pattern];
  return svg("svg.sign", { viewBox: "0 0 48 48", "aria-hidden": "true" },
    limit && svg("path.sign-limit", { d: `M2 ${limit}H46` }),
    lines.map(([from, to, faint]) => svg(faint ? "path.sign-faint" : "path.sign-line", { pathLength: faint ? undefined : 1, d: `M${points[from][0]} ${points[from][1]}L${points[to][0]} ${points[to][1]}` })),
    ring !== undefined && svg("circle.sign-ring", { cx: points[ring][0], cy: points[ring][1], r: 9 }),
    points.map(([x, y, size], index) => svg(index === 0 ? "circle.sign-heart" : "circle", { cx: x, cy: y, r: size ?? 2.7 })));
}
