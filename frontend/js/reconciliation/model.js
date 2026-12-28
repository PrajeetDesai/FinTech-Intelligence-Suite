/* The learned matcher: trained on example files with known answers and on the decisions made here. */
import { fill, h } from "../core/dom.js";
import { get } from "../core/api.js";
import { number, percent, plural } from "../core/format.js";
import { runJob } from "../core/jobs.js";
import { toast } from "../core/ui.js";
import { modelsView } from "../shared/models-view.js";

export default async function render(host) {
  const { accepted, rejected } = await get("recon/decisions/count");
  const body = h("div.stack");
  const decisions = accepted + rejected ? `So far that is ${plural(accepted, "accepted pair")} and ${plural(rejected, "rejected pair")}.` : "None has been made yet.";
  fill(host, body);
  modelsView(body, {
    module: "recon", usedFor: "A new comparison uses the active one when you choose “Trained model”.",
    trainNote: `Learns from synthetic example files with known answers, never from the samples shown here. Your decisions on possible matches count five times as much. ${decisions}`,
    words: { one: "pair", thing: "pairs", positive: "true matches", are: "are true matches", always: "Always matching", tested: "Tested on three sets of synthetic files that played no part in training. The best score to draw the line at was chosen on the training files.", caught: "True matches found", missed: "True matches missed", falseAlarms: "Wrongly paired", rest: "Rightly kept apart", warning: "suggestion",
      threshold: (model) => `Test results at different scores. ${percent(model.metrics.threshold)} balances both kinds of mistake best; a comparison uses the scores set in its own rules.` },
    caveat: (model) => {
      const others = model.metrics.confusion.fp + model.metrics.confusion.tn;
      return others < 60 && `Only ${number(others)} of the ${number(model.metrics.rows)} test pairs are not true matches, because most wrong pairs are ruled out before scoring. One pair more or less changes these figures noticeably, so read them as a rough guide.`;
    },
    train: (_picked, onprogress) => runJob("recon/train", {}, onprogress),
    changed: () => toast("Choose “Trained model” in a new comparison to use it.", "info"),
  });
}
