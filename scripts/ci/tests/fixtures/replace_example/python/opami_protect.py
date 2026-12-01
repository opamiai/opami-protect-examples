"""Fake single-module SDK for the replace example contract test (TS-22).

Records every call to FAKE_RECORD (JSON lines) and reads FAKE_DETECT_RESULT
inside detect(). No protect or restore, so the example cannot use them.
"""

import json
import os
from types import SimpleNamespace


class APIError(Exception):
    pass


def _record(call, args, kwargs):
    path = os.environ.get("FAKE_RECORD")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"call": call, "args": list(args), "kwargs": kwargs}) + "\n")


class OpamiProtect:
    def __init__(self, *args, **kwargs):
        _record("OpamiProtect", args, kwargs)

    def detect(self, *args, **kwargs):
        _record("detect", args, kwargs)
        if os.environ.get("FAKE_DETECT_THROW") == "1":
            raise APIError("boom")
        data = json.loads(os.environ["FAKE_DETECT_RESULT"])
        return SimpleNamespace(
            replaced_text=data["replaced_text"],
            replacements=[SimpleNamespace(**r) for r in data["replacements"]],
            detections=[SimpleNamespace(**d) for d in data.get("detections", [])],
        )
