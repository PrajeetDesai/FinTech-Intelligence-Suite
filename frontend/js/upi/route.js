/* The way of one payment: a coin crosses from the payer’s bank to the payee’s. When the payment failed it turns back, because the money stays with the payer. */
import { h, svg } from "../core/dom.js";
import { money } from "../core/format.js";

const [RISE, FALL] = ["M34 138C102 60 201 21 300 21", "M300 21C399 21 498 60 566 138"];

export function route(row, result) {
  const failed = row.status === "FAILED";
  const end = (word, bank, person) => h("div.route-end", h("span.quiet", word), h("strong", bank), h("span", person ?? "Not given"));
  return h("div.route", { class: failed ? "failed" : "" },
    svg("svg", { viewBox: "0 0 600 152", "aria-hidden": "true" }, svg("path.route-ground", { d: "M0 138H600" }), svg("path.route-stop", { d: "M20 138a14 14 0 0 1 28 0ZM552 138a14 14 0 0 1 28 0Z" }),
      svg("path.route-rise", { d: RISE, pathLength: 100 }), svg("path.route-fall", { d: FALL, pathLength: 100 }),
      svg("g.route-coin", svg("circle", { r: 15 }), svg("text", { y: 6.6, "text-anchor": "middle" }, "₹"))),
    h("div.route-amount", h("strong", money(row.amount, true)), result), end("From", row.payer_bank, row.payer_id), end("To", row.payee_bank, row.payee_id));
}
