"""Shared fake data and fake SDK for the errors example tests (TS-24, TS-25).

Made-up data only: the SB-3 sample ticket, `.example` emails, request ids
like `req_fake_1`. Used by the Python and JS contract tests, so the data has
one source.
"""

import types
from typing import Any

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
INSTRUCTION = "Draft a short reply to this ticket:\n"
STAND_IN_SENTENCE = "Thanks for writing. We are checking this:\n"

# Default options (Lusomar is hidden), in order of first appearance.
PLACEHOLDERS = {
    "[PERSON_1]": "Ana Silva",
    "[ORGANIZATION_1]": "Lusomar",
    "[TAX_ID_1]": "123 456 789",
    "[EMAIL_1]": "ana.silva@lusomar.example",
    "[PERSON_2]": "Bruno Costa",
    "[PERSON_3]": "Marta Reis",
}

# Offsets are code points into TICKET. The second "Ana" links to [PERSON_1].
DETECTIONS: list[dict[str, Any]] = [
    {"type": "PERSON", "start": 2, "end": 11, "text": "Ana Silva", "placeholder": "[PERSON_1]"},
    {"type": "ORGANIZATION", "start": 17, "end": 24, "text": "Lusomar",
     "placeholder": "[ORGANIZATION_1]"},
    {"type": "TAX_ID", "start": 45, "end": 56, "text": "123 456 789", "placeholder": "[TAX_ID_1]"},
    {"type": "EMAIL", "start": 98, "end": 123, "text": "ana.silva@lusomar.example",
     "placeholder": "[EMAIL_1]"},
    {"type": "PERSON", "start": 134, "end": 145, "text": "Bruno Costa", "placeholder": "[PERSON_2]"},
    {"type": "PERSON", "start": 159, "end": 162, "text": "Ana", "placeholder": "[PERSON_1]"},
    {"type": "PERSON", "start": 174, "end": 184, "text": "Marta Reis", "placeholder": "[PERSON_3]"},
]

PLACEHOLDER_TEXT = (
    "👋 [PERSON_1] from [ORGANIZATION_1] says her tax number [TAX_ID_1] is wrong on "
    "invoice 2041. She wrote from [EMAIL_1] and wants [PERSON_2] to call her. "
    "[PERSON_1] also asked [PERSON_3] to join."
)

REQUEST_ID = "req_fake_1"

# The API's fixed messages, keyed by code (TS-25).
API_MESSAGES = {
    "unauthorized": "Missing or invalid credentials.",
    "insufficient_credit": "The available credit cannot cover this request. Add credit and retry.",
    "text_too_long": "The text is over the character limit (counted in Unicode code points).",
}
TOP_UP = "Top up at console.opami.ai"
CONNECTION_LINE = {
    "py": "The call may have run. Retry it with the same Idempotency-Key: see python/retry.py",
    "js": "The call may have run. Retry it with the same Idempotency-Key: see js/retry.mjs",
}
# Nothing from the submitted text may reach stdout or stderr.
PRIVATE_VALUES = [
    TICKET, "Ana Silva", "Lusomar", "123 456 789", "ana.silva@lusomar.example",
    "Bruno Costa", "Marta Reis",
]


def error_line(code: str, message: str, request_id: str) -> str:
    """The one line the example prints for an API error."""
    top_up = " " + TOP_UP if code == "insufficient_credit" else ""
    return f"{code}: {message}{top_up} (request_id {request_id})"


def fail_spec(
    cls: str, code: str | None = None, request_id: str | None = None, message: str | None = None
) -> dict[str, Any]:
    """Describe a FAKE_FAIL entry: the error class, its code, request id and message."""
    if message is None:
        message = API_MESSAGES.get(code or "", "Fake message.")
    return {"class": cls, "code": code, "request_id": request_id, "message": message}


def restore(text: str) -> str:
    """Put each placeholder's real text back, as the SDK's restore does."""
    for token, original in PLACEHOLDERS.items():
        text = text.replace(token, original)
    return text


# The exact stdout of steps 2 to 4.
EXPECTED_STEPS = (
    "Sent to the model: " + PLACEHOLDER_TEXT + "\n"
    + "Answer: " + restore(STAND_IN_SENTENCE + PLACEHOLDER_TEXT) + "\n"
)


# Fake SDK error tree, shaped like the real Python SDK's.
class OpamiProtectError(Exception):
    pass


class APIError(OpamiProtectError):
    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        request_id: str | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.request_id = request_id
        self.retry_after = retry_after

    def __str__(self) -> str:
        return f"{self.code}: {self.message} (request_id {self.request_id})"


class InsufficientCreditError(APIError):
    pass


class UnauthorizedError(APIError):
    pass


class TextTooLongError(APIError):
    pass


class APIConnectionError(OpamiProtectError):
    """No API answer, so no code and no request id."""

    def __init__(self, message: str, *, may_have_run: bool = False) -> None:
        super().__init__(message)
        self.may_have_run = may_have_run


class APITimeoutError(APIConnectionError):
    pass


class RateLimitedError(APIError):
    pass


class ModelBusyError(RateLimitedError):
    pass


class FakeProtected:
    """What the fake `protect` returns once its outcome list is used up."""

    def __init__(self) -> None:
        self.text = PLACEHOLDER_TEXT
        self.placeholders = dict(PLACEHOLDERS)
        self.detections = [dict(d) for d in DETECTIONS]
        self.request_id = REQUEST_ID

    def restore(self, answer: str) -> str:
        return restore(answer)


Call = tuple[str, tuple[Any, ...], dict[str, Any]]


def make_fake_sdk(calls: list[Call], outcomes: list[BaseException]) -> types.ModuleType:
    """Build a fake `opami_protect` module.

    Every `OpamiProtect(...)` and `protect(...)` call is appended to `calls`.
    Each `protect` call raises the next exception in `outcomes`; when the list
    is empty it returns a `FakeProtected`.
    """

    class OpamiProtect:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.append(("OpamiProtect", args, kwargs))

        def protect(self, *args: Any, **kwargs: Any) -> FakeProtected:
            calls.append(("protect", args, kwargs))
            if outcomes:
                raise outcomes.pop(0)
            return FakeProtected()

    module = types.ModuleType("opami_protect")
    for name, value in {
        "OpamiProtect": OpamiProtect,
        "OpamiProtectError": OpamiProtectError,
        "APIError": APIError,
        "RateLimitedError": RateLimitedError,
        "ModelBusyError": ModelBusyError,
        "InsufficientCreditError": InsufficientCreditError,
        "UnauthorizedError": UnauthorizedError,
        "TextTooLongError": TextTooLongError,
        "APIConnectionError": APIConnectionError,
        "APITimeoutError": APITimeoutError,
    }.items():
        setattr(module, name, value)
    return module
