"""Shared fake data for the OpenAI and Claude round-trip contract tests (TS-17)."""

from typing import Any

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
INSTRUCTION = "Draft a short reply to this ticket:\n"

PLACEHOLDERS: list[dict[str, str]] = [
    {"token": "[PERSON_1]", "text": "Ana Silva"},
    {"token": "[ORGANIZATION_1]", "text": "Lusomar"},
    {"token": "[TAX_ID_1]", "text": "123 456 789"},
    {"token": "[EMAIL_1]", "text": "ana.silva@lusomar.example"},
    {"token": "[PERSON_2]", "text": "Bruno Costa"},
    {"token": "[PERSON_3]", "text": "Marta Reis"},
]


def _detection(token: str, text: str) -> dict[str, Any]:
    start = TICKET.index(text)
    return {"token": token, "text": text, "start": start, "end": start + len(text)}


DETECTIONS: list[dict[str, Any]] = [_detection(p["token"], p["text"]) for p in PLACEHOLDERS]
_second_ana = TICKET.index("Ana also")
DETECTIONS.append(
    {"token": "[PERSON_1]", "text": "Ana", "start": _second_ana, "end": _second_ana + 3}
)

PLACEHOLDER_TEXT = (
    "👋 [PERSON_1] from [ORGANIZATION_1] says her tax number [TAX_ID_1] is wrong on "
    "invoice 2041. She wrote from [EMAIL_1] and wants [PERSON_2] to call her. "
    "[PERSON_1] also asked [PERSON_3] to join."
)

ORIGINALS: list[str] = [p["text"] for p in PLACEHOLDERS] + [d["text"] for d in DETECTIONS]


def fake_answer(content: str) -> str:
    return "Reply: " + content.split("\n", 1)[-1]


def restore(text: str) -> str:
    for p in PLACEHOLDERS:
        text = text.replace(p["token"], p["text"])
    return text
