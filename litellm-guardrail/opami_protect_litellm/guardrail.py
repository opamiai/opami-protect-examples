"""Opami Protect guardrail for LiteLLM.

Request: every text sent to the model goes through ``AsyncOpamiProtect.protect``
in one call, so the model only sees badged text such as ``[PERSON_1]``.
Response: the placeholder map from that call puts the real details back.

The map holds the real private details. It stays in this process's memory,
keyed by an opaque id in the request metadata, and is dropped after the answer
is restored (or after ``map_ttl_seconds`` for streamed answers). The Opami API
keeps neither the text nor what it found. Placeholders are pseudonymisation,
not anonymity.

Streaming: set ``streaming_transform_mode: incremental_diff`` on the guardrail
(the default here). LiteLLM then sends the streamed text through
``apply_guardrail`` as it grows, and this guardrail holds back a placeholder that
is only half streamed (``[PERS``) until it is complete. LiteLLM supports this on
``/chat/completions`` only; on other streamed routes the client gets the
badged answer, never the real details.
"""

import os
import re
import time
import uuid
from collections import OrderedDict
from typing import Any, Literal, Optional

from litellm.integrations.custom_guardrail import CustomGuardrail
from opami_protect import AsyncOpamiProtect

REF_KEY = "opami_protect_ref"
SPLIT = "\n<<<OPAMI_SPLIT>>>\n"
# A trailing "[" + placeholder characters with no closing "]" yet.
_PARTIAL = re.compile(r"\[[A-Z0-9_]*$")


class OpamiProtectGuardrail(CustomGuardrail):
    # Read by LiteLLM's streaming hook: restore placeholders inside streamed
    # chat completions instead of only scanning them.
    streaming_transform_mode = "incremental_diff"

    def __init__(
        self,
        api_key: Optional[str] = None,
        api_base: Optional[str] = None,
        map_ttl_seconds: float = 900.0,
        max_maps: int = 10_000,
        **kwargs: Any,
    ) -> None:
        key = api_key or os.environ.get("OPAMI_API_KEY")
        if not key:
            raise ValueError("Opami Protect needs an API key: set OPAMI_API_KEY or api_key")
        options: dict[str, Any] = {"api_key": key}
        base = api_base or os.environ.get("OPAMI_BASE_URL")
        if base:
            options["base_url"] = base
        self.client = AsyncOpamiProtect(**options)
        self.map_ttl_seconds = map_ttl_seconds
        self.max_maps = max_maps
        self._maps: "OrderedDict[str, tuple[float, Any]]" = OrderedDict()
        super().__init__(**kwargs)

    # --- placeholder maps, in memory only ---------------------------------

    def _put(self, result: Any) -> str:
        self._expire()
        ref = uuid.uuid4().hex
        self._maps[ref] = (time.monotonic(), result)
        while len(self._maps) > self.max_maps:
            self._maps.popitem(last=False)
        return ref

    def _get(self, ref: Any) -> Any:
        self._expire()
        entry = self._maps.get(ref) if isinstance(ref, str) else None
        return entry[1] if entry else None

    def _expire(self) -> None:
        cutoff = time.monotonic() - self.map_ttl_seconds
        while self._maps:
            ref, (stamp, _) = next(iter(self._maps.items()))
            if stamp >= cutoff:
                break
            del self._maps[ref]

    @staticmethod
    def _metadata(request_data: dict[str, Any]) -> dict[str, Any]:
        for name in ("litellm_metadata", "metadata"):
            value = request_data.get(name)
            if isinstance(value, dict):
                return value
        return request_data.setdefault("metadata", {})

    # --- the guardrail -------------------------------------------------------

    async def apply_guardrail(
        self,
        inputs: Any,
        request_data: dict,
        input_type: Literal["request", "response"],
        logging_obj: Any = None,
    ) -> Any:
        if input_type == "request":
            # The client controls request metadata. Drop any id it sent, in
            # every metadata dict, so only an id this guardrail wrote is read
            # back on the response path.
            for name in ("litellm_metadata", "metadata"):
                value = request_data.get(name)
                if isinstance(value, dict):
                    value.pop(REF_KEY, None)
        texts = inputs.get("texts") or []
        if not texts:
            return inputs
        metadata = self._metadata(request_data)
        if input_type == "request":
            if any(SPLIT in t for t in texts):
                # Never send a text we could not map back; fail closed.
                raise ValueError(
                    "Opami Protect: a message contains the reserved separator "
                    + repr(SPLIT.strip())
                    + "; the request was not sent"
                )
            # One protect call for the whole request, so a placeholder such as
            # [PERSON_1] means the same person in every message.
            result = await self.client.protect(SPLIT.join(texts))
            parts = result.text.split(SPLIT)
            if len(parts) != len(texts):
                raise ValueError("Opami Protect changed the message boundaries; the request was not sent")
            metadata[REF_KEY] = self._put(result)
            inputs["texts"] = parts
            return inputs

        ref = metadata.get(REF_KEY)
        result = self._get(ref)
        if result is None:
            return inputs
        restored = [result.restore(t) for t in texts]
        inputs["texts"] = restored
        if request_data.get("stream") is True:
            # Streaming round: hold back a half-streamed placeholder until a
            # later round completes it (LiteLLM flushes it on the last round).
            # The map stays until map_ttl_seconds, as later rounds need it.
            inputs["stream_holdback_chars"] = [
                len(m.group(0)) if (m := _PARTIAL.search(t)) else 0 for t in restored
            ]
        else:
            self._maps.pop(ref, None)
        return inputs


def initialize_guardrail(litellm_params: Any, guardrail: Any) -> OpamiProtectGuardrail:
    """Initializer in the shape LiteLLM's guardrail registry expects."""
    import litellm

    cb = OpamiProtectGuardrail(
        api_key=litellm_params.api_key,
        api_base=litellm_params.api_base,
        guardrail_name=guardrail.get("guardrail_name", ""),
        event_hook=litellm_params.mode,
        default_on=litellm_params.default_on,
    )
    litellm.logging_callback_manager.add_litellm_callback(cb)
    return cb
