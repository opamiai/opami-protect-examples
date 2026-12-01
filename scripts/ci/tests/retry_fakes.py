"""Shared fake data for the retry example tests (TS-23, T-38, T-39).

Made-up data only: the blog sample ticket and `.example` emails. No `exclude`,
so Lusomar is also a placeholder.
"""

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
INSTRUCTION = "Draft a short reply to this ticket:\n"

RETRY_LINE = "No answer, so the call may have run. Retrying once with the same key."
REUSED_MESSAGE = "The first call may have run and was not charged again. Its result is lost."
# 32 hex from Python's uuid4().hex, 36 with dashes from JS crypto.randomUUID().
KEY_RE = r"^ticket-2041-[0-9a-f-]{32,36}$"

PLACEHOLDERS = {
    "[PERSON_1]": "Ana Silva",
    "[ORGANIZATION_1]": "Lusomar",
    "[TAX_ID_1]": "123 456 789",
    "[EMAIL_1]": "ana.silva@lusomar.example",
    "[PERSON_2]": "Bruno Costa",
    "[PERSON_3]": "Marta Reis",
}

PLACEHOLDER_TEXT = (
    "👋 [PERSON_1] from [ORGANIZATION_1] says her tax number [TAX_ID_1] is wrong on "
    "invoice 2041. She wrote from [EMAIL_1] and wants [PERSON_2] to call her. "
    "[PERSON_1] also asked [PERSON_3] to join."
)

STAND_IN_SENTENCE = "Thanks for writing. We are checking this:\n"


def restore(text: str) -> str:
    """Put each placeholder's real text back, as the SDK's restore does."""
    for token, original in PLACEHOLDERS.items():
        text = text.replace(token, original)
    return text


# The exact stdout of steps 2 to 4. It can only appear if call_model got
# INSTRUCTION + PLACEHOLDER_TEXT, because the stand-in echoes what follows the
# first newline of its prompt.
EXPECTED_STEPS = (
    "Sent to the model: " + PLACEHOLDER_TEXT + "\n"
    + "Answer: " + restore(STAND_IN_SENTENCE + PLACEHOLDER_TEXT) + "\n"
)
