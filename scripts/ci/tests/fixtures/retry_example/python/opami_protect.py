"""Fake opami_protect for the retry example contract test. Not the real SDK.

FAKE_RECORD: JSONL file, one record per constructor and protect() call.
FAKE_SCRIPT: JSON list of outcomes, one per protect() call, in order:
ok, drop, timeout, reused, credit.
"""

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import retry_fakes as fx  # noqa: E402


class OpamiProtectError(Exception):
    pass


class APIError(OpamiProtectError):
    pass


class APIConnectionError(OpamiProtectError):
    pass


class APITimeoutError(APIConnectionError):
    pass


class IdempotencyKeyReusedError(APIError):
    pass


class InsufficientCreditError(APIError):
    pass


def _record(call, args, kwargs):
    with open(os.environ["FAKE_RECORD"], "a", encoding="utf-8") as f:
        f.write(json.dumps({"call": call, "args": list(args), "kwargs": kwargs}) + "\n")


class _Result:
    text = fx.PLACEHOLDER_TEXT
    placeholders = dict(fx.PLACEHOLDERS)
    detections: list[object] = []

    def restore(self, s):
        return fx.restore(s)


_ERRORS = {
    "drop": APIConnectionError,
    "timeout": APITimeoutError,
    "reused": IdempotencyKeyReusedError,
    "credit": InsufficientCreditError,
}


class OpamiProtect:
    def __init__(self, *args, **kwargs):
        _record("OpamiProtect", args, kwargs)
        self._calls = 0

    def protect(self, *args, **kwargs):
        _record("protect", args, kwargs)
        script = json.loads(os.environ["FAKE_SCRIPT"])
        if self._calls >= len(script):
            raise AssertionError("unexpected extra protect call")
        outcome = script[self._calls]
        self._calls += 1
        if outcome == "ok":
            return _Result()
        raise _ERRORS[outcome](outcome)
