"""Shared fake data for the replace example tests (TS-22, T-34, T-35, T-36).

Made-up data only: the shared sample ticket and `.example` emails. One source
for the Python and JS contract tests. Offsets are code points into the ticket.
"""

from typing import Any

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
INSTRUCTION = "Draft a short reply to this ticket:\n"
STAND_IN_SENTENCE = "Thanks for writing. We are checking this:\n"

# (original, occurrence (0-based), type, fake)
Sub = tuple[str, int, str, str]

SUBS: list[Sub] = [
    ("Ana Silva", 0, "person.name", "Joana Pereira"),
    ("Lusomar", 0, "organization.name", "Atlantis Mar"),
    ("123 456 789", 0, "id.tax", "[TAX_ID_1]"),
    ("ana.silva@lusomar.example", 0, "contact.email", "joana.pereira@mail.example"),
    ("Bruno Costa", 0, "person.name", "Rui Matos"),
    ("Ana", 1, "person.name", "Joana"),
    ("Marta Reis", 0, "person.name", "Inês Rocha"),
]

AMBIGUOUS: list[Sub] = [
    (o, n, "unknown" if o in ("Bruno Costa", "Marta Reis") else t,
     "[REDACTED]" if o in ("Bruno Costa", "Marta Reis") else f)
    for o, n, t, f in SUBS
]
CASCADE: list[Sub] = [
    (o, n, t, "Silva" if o == "Bruno Costa" else f) for o, n, t, f in SUBS
]
EMPTY: list[Sub] = []

VARIANTS: dict[str, list[Sub]] = {
    "main": SUBS, "ambiguous": AMBIGUOUS, "cascade": CASCADE, "empty": EMPTY,
}


def _locate(ticket: str, original: str, occurrence: int) -> int:
    at = -1
    for _ in range(occurrence + 1):
        at = ticket.index(original, at + 1)
    return at


def replacements(subs: list[Sub], ticket: str = TICKET) -> list[dict[str, Any]]:
    """The `replacements` list of the response, in text order (code points)."""
    out = []
    for original, occurrence, kind, fake in subs:
        start = _locate(ticket, original, occurrence)
        out.append({"start": start, "end": start + len(original), "type": kind, "value": fake})
    return sorted(out, key=lambda r: r["start"])


def replaced_text(subs: list[Sub], ticket: str = TICKET) -> str:
    """The ticket with each replacement written in, as the API returns it."""
    text, last = "", 0
    for r in replacements(subs, ticket):
        text += ticket[last:r["start"]] + r["value"]
        last = r["end"]
    return text + ticket[last:]


# Literals, not computed with any restore code, so the tests stay independent.
EXPECTED_ANSWER = {
    "main": STAND_IN_SENTENCE + (
        "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
        "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
        "Bruno Costa to call her. Ana also asked Marta Reis to join."
    ),
    "ambiguous": STAND_IN_SENTENCE + (
        "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
        "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
        "[REDACTED] to call her. Ana also asked [REDACTED] to join."
    ),
    "cascade": STAND_IN_SENTENCE + (
        "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
        "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
        "Bruno Costa to call her. Ana also asked Marta Reis to join."
    ),
    "empty": STAND_IN_SENTENCE + (
        "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
        "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
        "Bruno Costa to call her. Ana also asked Marta Reis to join."
    ),
}

# Same sample with a different non-BMP emoji first, offsets recomputed (JS case).
TICKET_NON_BMP = "🙂 " + TICKET[len("👋 "):]
