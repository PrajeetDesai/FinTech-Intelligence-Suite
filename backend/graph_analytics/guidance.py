"""Wording shown beside alerts, so a reviewer always sees ordinary explanations and next steps."""
from __future__ import annotations

DISCLAIMER = (
    "Alerts are potential indicators that need human review. They are not evidence of a crime and must "
    "not be used on their own to accuse, block or report anyone."
)

PATTERNS: dict[str, dict] = {
    "circular": {
        "label": "Circular flow",
        "summary": "Money leaves an account and most of it returns through others.",
        "ordinary": ["Companies in one group settling balances with each other",
                     "A loan that was passed on and repaid",
                     "A refund or a cancelled deal"],
        "checks": ["Ask what business link the accounts in the loop have",
                   "Look for invoices or loan papers for each step",
                   "Compare the dates with group settlement dates"],
    },
    "chain": {
        "label": "Rapid chain",
        "summary": "Money is hurried through a line of accounts.",
        "ordinary": ["A supply chain where each firm pays the next on receipt",
                     "A family moving savings to one account",
                     "An agent passing on customer money"],
        "checks": ["Check whether the accounts in the middle do anything except pass money on",
                   "Find out who controls the first and the last account",
                   "Compare each account's usual activity with these transfers"],
    },
    "fan_in": {
        "label": "Many to one",
        "summary": "Many accounts pay into one account in a short time.",
        "ordinary": ["Event tickets, school fees or a group collection",
                     "A new shop or a seasonal sale",
                     "A wedding or medical fundraiser"],
        "checks": ["Ask what the payments were for",
                   "See whether the senders are connected to each other",
                   "Check where the money went next"],
    },
    "fan_out": {
        "label": "One to many",
        "summary": "One account splits money across many others in a short time.",
        "ordinary": ["Bonuses, prizes or one-time wages",
                     "Refunds after a cancelled event",
                     "Paying many small suppliers"],
        "checks": ["Find the source of the money that was split",
                   "See whether the receivers have been paid before",
                   "Check whether the receivers passed the money on"],
    },
    "structuring": {
        "label": "Just below threshold",
        "summary": "Repeated transfers stay just under a reporting threshold.",
        "ordinary": ["A daily transfer limit set by the bank or app",
                     "Instalments agreed in a contract",
                     "A price that happens to be close to the threshold"],
        "checks": ["Check the account's transfer limit",
                   "Ask why the payment was split",
                   "Add up the transfers and assess them as one"],
    },
    "dormant": {
        "label": "Quiet account wakes up",
        "summary": "A long-inactive account suddenly moves large amounts.",
        "ordinary": ["Sale of a house or vehicle",
                     "The owner returned from abroad",
                     "An old account reopened for a new business"],
        "checks": ["Confirm that the owner still controls the account",
                   "Ask where the new money came from",
                   "Check for recent changes to contact details"],
    },
    "link": {
        "label": "Unusual link",
        "summary": "Two unconnected accounts share an unusually large transfer.",
        "ordinary": ["A one-time purchase from a private seller",
                     "A property deposit",
                     "Help sent to a relative or friend"],
        "checks": ["Ask how the two parties know each other",
                   "Look for a contract or receipt",
                   "Watch whether the link repeats"],
    },
    "behaviour": {
        "label": "Unusual behaviour",
        "summary": "An account behaves unlike the others in this dataset.",
        "ordinary": ["A business account among personal accounts",
                     "A change in the owner's life or work",
                     "Too little history to judge"],
        "checks": ["Compare the account with others of the same kind",
                   "Review its largest transfers",
                   "Decide whether it needs monitoring at all"],
    },
}

STATUSES = {
    "new": "New",
    "in_review": "In review",
    "escalated": "Escalated for further review",
    "closed": "Closed, no concern",
}

BANDS = (("urgent", 75), ("high", 55), ("medium", 30), ("low", 0))


def band(score: float) -> str:
    return next(name for name, floor in BANDS if score >= floor)
