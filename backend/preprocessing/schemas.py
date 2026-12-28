"""What each project needs from an uploaded file.

A file never has to use these names: the column-mapping step connects its headers to them.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str  # id | datetime | time | amount | direction | status | category | account | text | number | flag
    required: bool = False
    synonyms: tuple[str, ...] = ()
    help: str = ""
    never: tuple[str, ...] = ()  # a header with one of these words is not suggested for the field


@dataclass(frozen=True)
class Schema:
    module: str
    title: str
    fields: tuple[Field, ...]
    # At least one complete group must be mapped, e.g. one amount column OR debit + credit.
    one_of: tuple[tuple[tuple[str, ...], ...], ...] = field(default_factory=tuple)
    # (sender, receiver) fields. When two headers are alike, the first column is the sender.
    pairs: tuple[tuple[str, str], ...] = ()

    def field(self, name: str) -> Field:
        return next(item for item in self.fields if item.name == name)

    @property
    def names(self) -> list[str]:
        return [item.name for item in self.fields]


UPI_SCHEMA = Schema(
    module="upi",
    title="UPI transactions",
    fields=(
        Field("txn_id", "Transaction ID", "id", False,
              ("transaction id", "txn id", "txnid", "upi transaction id", "payment id", "upi ref", "rrn", "utr",
               "reference", "ref no", "order id"), "Unique ID of each payment. Line numbers are used when there is none"),
        Field("timestamp", "Date and time", "datetime", True,
              ("timestamp", "transaction time", "txn time", "date time", "datetime", "transaction date",
               "txn date", "date", "created at", "initiated at", "time"), "When the payment was started"),
        Field("time_part", "Time (if separate)", "time", False, ("time", "time of day", "clock time"),
              "Only when the date and the time are in two columns"),
        Field("amount", "Amount", "amount", True,
              ("amount", "amount inr", "txn amount", "transaction amount", "value", "amt"),
              "Payment amount in rupees", never=("balance", "fee", "tax")),
        Field("status", "Status", "status", True,
              ("status", "transaction status", "txn status", "payment status", "result", "outcome",
               "response"), "Whether the payment succeeded or failed"),
        Field("payer_bank", "Payer bank", "category", True,
              ("payer bank", "sender bank", "remitter bank", "remitter", "from bank", "issuer bank",
               "debit bank"), "Bank the money leaves"),
        Field("payee_bank", "Payee bank", "category", True,
              ("payee bank", "receiver bank", "beneficiary bank", "beneficiary", "to bank",
               "acquirer bank", "credit bank"), "Bank the money goes to"),
        Field("payer_id", "Payer", "account", False,
              ("payer id", "sender id", "customer id", "user id", "payer vpa", "sender vpa",
               "sender upi id", "payer account", "sender"), "Used for per-payer behaviour"),
        Field("payee_id", "Payee", "account", False,
              ("payee id", "receiver id", "merchant id", "payee vpa", "receiver vpa", "receiver upi id",
               "payee account", "receiver"), "Used to spot first-time payees"),
        Field("psp_app", "UPI app", "category", False,
              ("psp app", "upi app", "app", "app name", "psp", "payment app", "platform"),
              "App used to pay"),
        Field("txn_type", "Payment type", "category", False,
              ("transaction type", "txn type", "payment type", "type", "mode"),
              "For example P2P, P2M or collect request"),
        Field("merchant_category", "Merchant category", "category", False,
              ("merchant category", "category", "mcc", "merchant type", "purpose"), ""),
        Field("device_type", "Device", "category", False,
              ("device type", "device", "os", "device os", "handset"), ""),
        Field("network_type", "Network", "category", False,
              ("network type", "network", "connectivity", "connection type"), "4G, 5G, Wi-Fi and so on"),
        Field("state", "State", "category", False,
              ("state", "sender state", "location", "region", "payer state", "city"), ""),
        Field("failure_reason", "Failure reason", "category", False,
              ("failure reason", "error", "error message", "decline reason", "response code",
               "error code", "reason", "remarks"), "Filled in for failed payments"),
        Field("response_ms", "Response time (ms)", "number", False,
              ("response ms", "response time", "response time ms", "latency", "latency ms", "duration ms"),
              ""),
        Field("anomaly_label", "Planted anomaly label", "flag", False,
              ("anomaly label", "is anomaly", "planted anomaly"),
              "Test data only: used to measure the detector, never as an input"),
    ),
    pairs=(("payer_bank", "payee_bank"), ("payer_id", "payee_id")),
)

AML_SCHEMA = Schema(
    module="aml",
    title="Account-to-account transfers",
    fields=(
        Field("txn_id", "Transaction ID", "id", False,
              ("transaction id", "txn id", "txnid", "transfer id", "reference", "id"),
              "Unique ID of each transfer. Line numbers are used when there is none"),
        Field("timestamp", "Date and time", "datetime", True,
              ("timestamp", "transfer time", "transaction time", "date time", "datetime",
               "transaction date", "value date", "date", "time"), "When the transfer happened"),
        Field("time_part", "Time (if separate)", "time", False, ("time", "time of day", "clock time"),
              "Only when the date and the time are in two columns"),
        Field("from_account", "From account", "account", True,
              ("from account", "source account", "sender account", "originator", "from", "sender",
               "debit account", "nameorig", "account origin", "payer account"), "Account the money leaves"),
        Field("to_account", "To account", "account", True,
              ("to account", "destination account", "target account", "receiver account", "beneficiary",
               "to", "receiver", "credit account", "namedest", "payee account"), "Account the money reaches"),
        Field("amount", "Amount", "amount", True,
              ("amount", "amount inr", "value", "transfer amount", "transaction amount", "amount paid"),
              "Transfer amount in rupees", never=("balance", "fee", "tax")),
        Field("channel", "Channel", "category", False,
              ("channel", "payment format", "type", "transfer type", "mode", "instrument"),
              "For example NEFT, IMPS or cash"),
        Field("from_region", "From region", "category", False,
              ("from region", "origin region", "sender region", "from country", "sender country",
               "from branch"), ""),
        Field("to_region", "To region", "category", False,
              ("to region", "destination region", "receiver region", "to country", "receiver country",
               "to branch"), ""),
        Field("label_suspicious", "Known label", "flag", False,
              ("label suspicious", "is laundering", "is fraud", "isfraud", "label", "suspicious"),
              "Optional 0/1 label. Needed only to train the supervised model"),
        Field("pattern_tag", "Planted pattern", "category", False,
              ("pattern tag", "pattern", "typology"),
              "Test data only: used to measure detection, never as an input"),
    ),
    pairs=(("from_account", "to_account"), ("from_region", "to_region")),
)

RECON_SCHEMA = Schema(
    module="recon",
    title="Statement or ledger records",
    fields=(
        Field("txn_date", "Date", "datetime", True,
              ("transaction date", "txn date", "date", "value date", "posting date", "booking date",
               "settlement date", "created at", "voucher date"), "Date of the entry"),
        Field("amount", "Amount", "amount", False,
              ("amount", "amount inr", "net amount", "transaction amount", "value", "settled amount",
               "amt", "gross amount"), "One amount column, or use debit and credit instead",
              never=("withdrawal", "deposit", "debit", "credit", "balance", "fee", "tax")),
        Field("direction", "Dr / Cr marker", "direction", False,
              ("dr cr", "cr dr", "debit credit", "transaction type", "entry type", "type", "indicator", "sign"),
              "Only when a separate column says whether the amount is a debit or a credit"),
        Field("debit", "Debit / withdrawal", "amount", False,
              ("debit", "withdrawal", "withdrawal amt", "withdrawal amount", "dr", "debit amount",
               "paid out", "money out"), "Counted as money out", never=("balance",)),
        Field("credit", "Credit / deposit", "amount", False,
              ("credit", "deposit", "deposit amt", "deposit amount", "cr", "credit amount", "paid in",
               "money in"), "Counted as money in", never=("balance",)),
        Field("reference", "Reference", "id", False,
              ("reference", "utr", "bank reference", "reference no", "ref no", "chq ref no",
               "payment reference", "merchant reference", "transaction id", "txn id", "invoice no",
               "voucher no"),
              "Strongest key for matching. Pick the one both files share"),
        Field("description", "Description", "text", False,
              ("description", "narration", "particulars", "details", "remarks", "memo", "notes"), ""),
        Field("counterparty", "Counterparty", "text", False,
              ("counterparty", "party", "party name", "customer", "customer name", "vendor", "merchant",
               "payee", "beneficiary", "name"), ""),
        Field("currency", "Currency", "category", False, ("currency", "ccy", "currency code"),
              "Taken as INR when missing"),
        Field("truth_id", "Known match ID", "id", False, ("truth id", "ground truth", "known match id"),
              "Test data only: used to measure accuracy, never as an input"),
    ),
    one_of=((("amount",), ("debit", "credit"), ("debit",), ("credit",)),
            (("reference",), ("description",), ("counterparty",))),
)

# Payments to be scored have no outcome yet, so the status is optional.
UPI_SCORING_SCHEMA = replace(
    UPI_SCHEMA, module="upi_scoring", title="Payments to score",
    fields=tuple(replace(item, required=False, help="Optional. Used only as history for later rows")
                 if item.name == "status" else item for item in UPI_SCHEMA.fields if item.name != "anomaly_label"),
)

SCHEMAS: dict[str, Schema] = {
    "upi": UPI_SCHEMA,
    "upi_scoring": UPI_SCORING_SCHEMA,
    "aml": AML_SCHEMA,
    "recon": RECON_SCHEMA,
}


def schema_payload(schema: Schema) -> dict:
    return {
        "module": schema.module,
        "title": schema.title,
        "fields": [
            {"name": f.name, "label": f.label, "kind": f.kind, "required": f.required, "help": f.help}
            for f in schema.fields
        ],
        "one_of": [[list(option) for option in group] for group in schema.one_of],
    }
