"""Opami Protect guardrail for LiteLLM.

Request: every text sent to the model goes through ``AsyncOpamiProtect.protect``
in batches of at most 20,000 characters (separators included), one call per
batch, so the model only sees badged text such as ``[PERSON_1]``. A text is never
split. Each call numbers its badges from 1, so a badge that clashes with an
earlier batch is renamed (``[PERSON_1_r2]``), and a detail seen again keeps its
earlier badge: a badge means one detail across the whole request.
Response: the merged placeholder list from those calls puts the real details back.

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

import dataclasses
import os
import re
import time
import uuid
from collections import OrderedDict
from typing import Any, Literal, Optional

from litellm.integrations.custom_guardrail import CustomGuardrail
from opami_protect import AsyncOpamiProtect, restore

REF_KEY = "opami_protect_ref"
SPLIT = "\n<<<OPAMI_SPLIT>>>\n"
# The most characters the API takes in one call (the SDK's DEFAULT_MAX_CHARS).
MAX_CHARS = 20_000
# A trailing "[" + placeholder characters with no closing "]" yet, including a
# renamed badge such as "[PERSON_1_r" or "[PERSON_1_r2".
_PARTIAL = re.compile(r"\[[A-Z0-9_]*(?:_r[0-9]*)?$")
_TYPE_TAIL = re.compile(r"(?:_r[0-9]+)?(?:_[0-9]+)?$")


def _replace_all(text: str, mapping: dict[str, str]) -> str:
    """One-pass, longest-key-first replacement; replaced text is never rescanned."""
    if not mapping or not text:
        return text
    pattern = re.compile("|".join(re.escape(k) for k in sorted(mapping, key=lambda k: (-len(k), k))))
    return pattern.sub(lambda m: mapping[m.group(0)], text)


def _suffixed(name: str, n: int) -> str:
    if name and name[-1] in "]>)}":
        return f"{name[:-1]}_r{n}{name[-1]}"
    return f"{name}_r{n}"


def _badge_type(name: str) -> str:
    """``[PERSON_1_r2]`` -> ``PERSON``: no brackets, no ``_rN``, no trailing number."""
    inner = name[1:-1] if name[:1] == "[" and name[-1:] == "]" else name
    return _TYPE_TAIL.sub("", inner, count=1)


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
        self._maps: "OrderedDict[str, tuple[float, list[dict[str, str]]]]" = OrderedDict()
        super().__init__(**kwargs)

    # --- placeholder maps, in memory only ---------------------------------

    def _put(self, placeholders: list[dict[str, str]]) -> str:
        self._expire()
        ref = uuid.uuid4().hex
        self._maps[ref] = (time.monotonic(), placeholders)
        while len(self._maps) > self.max_maps:
            self._maps.popitem(last=False)
        return ref

    def _get(self, ref: Any) -> Optional[list[dict[str, str]]]:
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

    # --- batching and merging, as in langchain-opami ----------------------

    @staticmethod
    def _batches(texts: list[str]) -> list[list[int]]:
        """Greedy, in-order groups of text indexes, each at most MAX_CHARS joined.

        It only groups: a text is never split, and the request path refuses any
        text over MAX_CHARS before it gets here, so no group is over MAX_CHARS.
        """
        batches: list[list[int]] = []
        size = 0
        for n, t in enumerate(texts):
            if batches and size + len(SPLIT) + len(t) <= MAX_CHARS:
                batches[-1].append(n)
                size += len(SPLIT) + len(t)
            else:
                batches.append([n])
                size = len(t)
        return batches

    @staticmethod
    def _merge(existing: list[dict[str, str]], new: Any) -> tuple[list[dict[str, str]], dict[str, str]]:
        """Add one protect call's placeholders to the request's list.

        Each call numbers its badges from 1, so a name can stand for another
        detail in a later batch: the clash is renamed in the new text
        (``[PERSON_1]`` -> ``[PERSON_1_r2]``). A detail with the same text and
        badge type as an existing entry reuses the earliest such name, with no
        new entry, so a badge means one detail across the whole request.
        """
        merged = list(existing)
        prior = {e["placeholder"]: e["text"] for e in existing}
        known: dict[tuple[str, str], str] = {}
        for e in existing:
            known.setdefault((e["text"], _badge_type(e["placeholder"])), e["placeholder"])
        taken = set(prior) | {p.placeholder for p in new}
        renames: dict[str, str] = {}
        finals: dict[str, str] = {}  # final name -> text, for names this call keeps
        added: set[str] = set()

        def settle(entry: dict[str, str]) -> None:
            """Keep, rename on a clash, or append a name that is not reused."""
            name = entry["placeholder"]
            current = prior.get(name)
            if current is None:
                finals[name] = entry["text"]
                if name not in added:  # the first entry wins, as in restore()
                    added.add(name)
                    merged.append(entry)
            elif current != entry["text"]:
                n = 2
                while _suffixed(name, n) in taken:
                    n += 1
                renamed = _suffixed(name, n)
                taken.add(renamed)
                renames[name] = renamed
                finals[renamed] = entry["text"]
                merged.append({**entry, "placeholder": renamed})
            else:
                finals[name] = entry["text"]

        reuses: list[tuple[dict[str, str], str]] = []
        seen: set[str] = set()
        for p in new:
            entry = dataclasses.asdict(p)
            name = entry["placeholder"]
            if name in seen:
                continue
            seen.add(name)
            target = known.get((entry["text"], _badge_type(name)))
            if target is not None and target != name:
                reuses.append((entry, target))
            else:
                settle(entry)
        for entry, target in reuses:
            # A reuse never lands on a name this call keeps for another text.
            if finals.get(target, entry["text"]) != entry["text"]:
                settle(entry)
            else:
                renames[entry["placeholder"]] = target
        return merged, renames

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
            if any(len(t) > MAX_CHARS for t in texts):
                # A message is never split, so one over the limit cannot be
                # sent. Refuse it before any call; the message names no text.
                raise ValueError("A message is longer than 20,000 characters; the request was not sent")
            # Batches of at most MAX_CHARS, one protect call each, in order and
            # one at a time (the order decides which badge keeps the plain name).
            # Nothing is stored or changed until every batch has succeeded.
            placeholders: list[dict[str, str]] = []
            badged: list[str] = [""] * len(texts)
            for batch in self._batches(texts):
                result = await self.client.protect(SPLIT.join(texts[n] for n in batch))
                parts = result.text.split(SPLIT)
                if len(parts) != len(batch):
                    raise ValueError("Opami Protect changed the message boundaries; the request was not sent")
                placeholders, renames = self._merge(placeholders, result.placeholders)
                for n, part in zip(batch, parts):
                    badged[n] = _replace_all(part, renames)
            metadata[REF_KEY] = self._put(placeholders)
            inputs["texts"] = badged
            return inputs

        ref = metadata.get(REF_KEY)
        placeholders_map = self._get(ref)
        if placeholders_map is None:
            return inputs
        restored = [restore(t, placeholders_map) for t in texts]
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
