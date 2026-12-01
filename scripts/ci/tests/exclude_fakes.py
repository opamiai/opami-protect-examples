"""Shared fake data for the exclude example tests (TS-20, TS-21, T-25, T-26).

Made-up data only: the SB-3 sample ticket and `.example` emails. One source for
the Python and JS contract tests.
"""

import re
from typing import Any

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
INSTRUCTION = "Draft a short reply to this ticket:\n"

EXCLUDE = ["organization"]
VISIBLE = "Lusomar"
HIDDEN = [
    ("person name", "Ana Silva"),
    ("person name", "Bruno Costa"),
    ("person name", "Marta Reis"),
    ("email", "ana.silva@lusomar.example"),
    ("tax number", "123 456 789"),
]

# Order of first appearance. No organisation entry: it is excluded.
PLACEHOLDERS = {
    "[PERSON_1]": "Ana Silva",
    "[TAX_ID_1]": "123 456 789",
    "[EMAIL_1]": "ana.silva@lusomar.example",
    "[PERSON_2]": "Bruno Costa",
    "[PERSON_3]": "Marta Reis",
}

# Offsets are code points into TICKET (the emoji counts as one). The second
# "Ana" links to [PERSON_1].
DETECTIONS: list[dict[str, Any]] = [
    {"type": "person.name", "start": 2, "end": 11, "text": "Ana Silva",
     "placeholder": "[PERSON_1]"},
    {"type": "id.tax", "start": 45, "end": 56, "text": "123 456 789",
     "placeholder": "[TAX_ID_1]"},
    {"type": "contact.email", "start": 98, "end": 123, "text": "ana.silva@lusomar.example",
     "placeholder": "[EMAIL_1]"},
    {"type": "person.name", "start": 134, "end": 145, "text": "Bruno Costa",
     "placeholder": "[PERSON_2]"},
    {"type": "person.name", "start": 159, "end": 162, "text": "Ana",
     "placeholder": "[PERSON_1]"},
    {"type": "person.name", "start": 174, "end": 184, "text": "Marta Reis",
     "placeholder": "[PERSON_3]"},
]

# What the API returns when it honours exclude: "Lusomar" stays readable.
PLACEHOLDER_TEXT = (
    "👋 [PERSON_1] from Lusomar says her tax number [TAX_ID_1] is wrong on "
    "invoice 2041. She wrote from [EMAIL_1] and wants [PERSON_2] to call her. "
    "[PERSON_1] also asked [PERSON_3] to join."
)

STAND_IN_SENTENCE = "Thanks for writing. We are checking this:\n"

TOKEN_RE = r"\[[^\W\d]+_[1-9]\d*\]"
assert re.compile(TOKEN_RE).findall(PLACEHOLDER_TEXT)


def restore(text: str) -> str:
    """Put each placeholder's real text back, as the SDK's restore does."""
    for token, original in PLACEHOLDERS.items():
        text = text.replace(token, original)
    return text


ANSWER_BLOCK = "Answer: " + restore(STAND_IN_SENTENCE + PLACEHOLDER_TEXT)
EXPECTED_PREFIX = "Sent to the model: " + PLACEHOLDER_TEXT + "\n" + ANSWER_BLOCK + "\n"
