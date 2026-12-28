/* Every place in the suite: its name, and one line that says what it is for. The section scale and the command line use the same list. */

const place = (id, label, lede) => ({ id, label, lede });

export const PLACES = {
  upi: { page: "/upi.html", title: "UPI Transaction Intelligence", sections: [
    place("overview", "Overview", "A day of payments on a dial of 24 hours."),
    place("trends", "Trends", "How payments, value and failures move over time, split by any column."),
    place("volume", "Volume", "Each hour is compared with the usual level for the same time and kind of day. Hours outside the expected range are marked."),
    place("banks", "Banks", "Which banks fail more often than the rest, and between whom."),
    place("failures", "Failures", "Why payments fail, which combinations are risky, and when a bank was probably down."),
    place("unusual", "Unusual payments", "Payments that do not fit the payer’s own habits or everyone else’s. Unusual does not mean wrong."),
    place("predict", "Prediction", "How likely one payment, or a whole file of them, is to fail."),
    place("payments", "Payments", "Every payment in the dataset, with search, filters and downloads."),
    place("data", "Data", "Use synthetic or anonymised files only. Raw uploads are deleted after import; the cleaned rows stay in the local database."),
    place("reports", "Reports", "Files to keep or pass on: PDF, Excel and CSV."),
  ] },
  aml: { page: "/aml.html", title: "AML Graph Intelligence", sections: [
    place("overview", "Overview", "What waits for a person to look at it."),
    place("network", "Network", "Accounts and the money between them. Drag, zoom, select, or replay the transfers in the order they happened."),
    place("alerts", "Alerts", "Possible indicators for a person to review. An alert is not proof of a crime."),
    place("accounts", "Accounts", "Every account with its score and the reasons behind it."),
    place("rules", "Rules and models", "What counts as a pattern, and what the score is made of."),
    place("data", "Data", "Use synthetic or anonymised files only. Raw uploads are deleted after import; the cleaned rows stay in the local database."),
    place("reports", "Reports", "Files to keep or pass on: PDF, Excel and CSV."),
  ] },
  recon: { page: "/reconciliation.html", title: "Automated Financial Reconciliation", sections: [
    place("overview", "Overview", "Two sets of records, and how nearly they cover each other."),
    place("results", "Results", "Every pair and every record that has none, with your decisions."),
    place("run", "New comparison", "Choose the files, and how strict the matching should be."),
    place("model", "Matching model", "Uncertain pairs are scored by weighted rules unless a comparison is told to use a trained model."),
    place("data", "Data", "Use synthetic or anonymised files only. Raw uploads are deleted after import; the cleaned rows stay in the local database."),
    place("reports", "Reports", "Files to keep or pass on: PDF, Excel and CSV."),
  ] },
};
