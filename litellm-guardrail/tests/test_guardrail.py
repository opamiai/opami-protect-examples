"""Unit tests for OpamiProtectGuardrail against the real litellm package.

Only the Opami client is replaced (by a stub with the SDK's protect/restore
shape), so the LiteLLM side is the installed release.
"""

import asyncio
import inspect
import re
import types
import unittest
from typing import Any, Optional
from unittest import mock

import litellm
import opami_protect
from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.proxy.guardrails.guardrail_registry import InMemoryGuardrailHandler
from litellm.types.guardrails import LitellmParams

from opami_protect_litellm import OpamiProtectGuardrail, initialize_guardrail
from opami_protect_litellm.guardrail import MAX_CHARS, SPLIT, REF_KEY


NAMES = {"Ana Silva": "PERSON", "Rui Costa": "PERSON", "Lusomar": "ORGANIZATION"}


class StubClient:
    """Numbers badges from 1 per call and type, in order of first appearance."""

    def __init__(self, types_by_call: Optional[dict[int, dict[str, str]]] = None, fail_on: int = 0) -> None:
        self.calls: list[str] = []
        self.types_by_call = types_by_call or {}
        self.fail_on = fail_on

    async def protect(self, text: str) -> Any:
        self.calls.append(text)
        call = len(self.calls)
        if call == self.fail_on:
            raise opami_protect.RateLimitedError("busy", status=429, code="rate_limited")
        names = {**NAMES, **self.types_by_call.get(call, {})}
        found = sorted((text.index(n), n) for n in names if n in text)
        counts: dict[str, int] = {}
        placeholders = []
        out = text
        for _, real in found:
            kind = names[real]
            counts[kind] = counts.get(kind, 0) + 1
            badge = f"[{kind}_{counts[kind]}]"
            placeholders.append(opami_protect.Placeholder(badge, f"e{real}", kind, real))
            out = out.replace(real, badge)
        return types.SimpleNamespace(text=out, placeholders=placeholders)


def guardrail(**kw: Any) -> OpamiProtectGuardrail:
    g = OpamiProtectGuardrail(api_key="k", guardrail_name="opami-protect", **kw)
    g.client = StubClient()  # type: ignore[assignment]
    return g


def run(coro: Any) -> Any:
    return asyncio.run(coro)


class SignatureTest(unittest.TestCase):
    def test_is_a_custom_guardrail(self) -> None:
        self.assertTrue(issubclass(OpamiProtectGuardrail, CustomGuardrail))

    def test_apply_guardrail_matches_litellm(self) -> None:
        ours = inspect.signature(OpamiProtectGuardrail.apply_guardrail)
        theirs = inspect.signature(CustomGuardrail.apply_guardrail)
        self.assertEqual(list(ours.parameters), list(theirs.parameters))

    def test_requires_key(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            with self.assertRaises(ValueError):
                OpamiProtectGuardrail()


class WiringTest(unittest.TestCase):
    def tearDown(self) -> None:
        for cb in list(litellm.callbacks):
            if isinstance(cb, OpamiProtectGuardrail):
                litellm.logging_callback_manager.remove_callback_from_all_lists(cb)

    def test_initialize_guardrail(self) -> None:
        params = LitellmParams(
            guardrail="opami_protect",
            mode=["pre_call", "post_call"],
            api_key="k",
            api_base="http://127.0.0.1:9",
            default_on=True,
        )
        cb = initialize_guardrail(params, {"guardrail_name": "opami-protect"})
        self.assertIsInstance(cb, OpamiProtectGuardrail)
        self.assertIn(cb, litellm.callbacks)
        self.assertEqual(cb.guardrail_name, "opami-protect")
        self.assertTrue(cb.default_on)
        self.assertEqual(cb.client.base_url, "http://127.0.0.1:9")

    def test_config_class_path(self) -> None:
        # The form a proxy config.yaml uses for a guardrail outside the litellm tree.
        handler = InMemoryGuardrailHandler()
        handler.initialize_guardrail(
            {
                "guardrail_name": "opami-protect",
                "litellm_params": {
                    "guardrail": "opami_protect_litellm.OpamiProtectGuardrail",
                    "mode": ["pre_call", "post_call"],
                    "api_key": "k",
                    "default_on": True,
                },
            },
            config_file_path=__file__,
        )
        cbs = [cb for cb in litellm.callbacks if isinstance(cb, OpamiProtectGuardrail)]
        self.assertEqual(len(cbs), 1)
        self.assertEqual(cbs[0].streaming_transform_mode, "incremental_diff")


class ApplyGuardrailTest(unittest.TestCase):
    def test_round_trip_and_map_dropped(self) -> None:
        g = guardrail()
        data: dict[str, Any] = {"metadata": {}}
        req = run(g.apply_guardrail({"texts": ["Ana Silva wrote"]}, data, "request"))
        self.assertEqual(req["texts"], ["[PERSON_1] wrote"])
        self.assertNotIn("Ana Silva", repr(data))
        resp = run(g.apply_guardrail({"texts": ["Hi [PERSON_1]"]}, data, "response"))
        self.assertEqual(resp["texts"], ["Hi Ana Silva"])
        self.assertEqual(len(g._maps), 0)

    def test_two_texts_one_call(self) -> None:
        g = guardrail()
        req = run(g.apply_guardrail({"texts": ["a", "Ana Silva at Lusomar"]}, {}, "request"))
        self.assertEqual(req["texts"], ["a", "[PERSON_1] at [ORGANIZATION_1]"])
        self.assertEqual(g.client.calls, ["a" + SPLIT + "Ana Silva at Lusomar"])  # type: ignore[attr-defined]

    def test_separator_in_text_fails_closed(self) -> None:
        g = guardrail()
        with self.assertRaises(ValueError):
            run(g.apply_guardrail({"texts": ["x" + SPLIT + "Ana Silva"]}, {}, "request"))
        self.assertEqual(g.client.calls, [])  # type: ignore[attr-defined]

    def test_boundaries_changed_fails_closed(self) -> None:
        g = guardrail()

        async def merged(text: str) -> Any:
            return types.SimpleNamespace(text=text.replace(SPLIT, " "), placeholders=[])

        g.client.protect = merged  # type: ignore[attr-defined]
        with self.assertRaises(ValueError):
            run(g.apply_guardrail({"texts": ["a", "b"]}, {}, "request"))

    def test_response_without_map_unchanged(self) -> None:
        g = guardrail()
        out = run(g.apply_guardrail({"texts": ["Hi [PERSON_1]"]}, {}, "response"))
        self.assertEqual(out["texts"], ["Hi [PERSON_1]"])

    def test_no_texts_skips_api(self) -> None:
        g = guardrail()
        run(g.apply_guardrail({}, {}, "request"))
        self.assertEqual(g.client.calls, [])  # type: ignore[attr-defined]

    def test_uses_litellm_metadata_when_present(self) -> None:
        g = guardrail()
        data: dict[str, Any] = {"litellm_metadata": {}}
        run(g.apply_guardrail({"texts": ["Ana Silva"]}, data, "request"))
        self.assertIn("opami_protect_ref", data["litellm_metadata"])

    def _forged_id_case(self, names: tuple[str, ...]) -> None:
        g = guardrail()
        a: dict[str, Any] = {"metadata": {}}
        run(g.apply_guardrail({"texts": ["Ana Silva wrote"]}, a, "request"))
        ref = a["metadata"]["opami_protect_ref"]
        forged = {n: {"opami_protect_ref": ref} for n in names}
        run(g.apply_guardrail({}, forged, "request"))
        out = run(g.apply_guardrail({"texts": ["Hi [PERSON_1]"]}, forged, "response"))
        self.assertEqual(out["texts"], ["Hi [PERSON_1]"])
        resp = run(g.apply_guardrail({"texts": ["Hi [PERSON_1]"]}, a, "response"))
        self.assertEqual(resp["texts"], ["Hi Ana Silva"])

    def test_forged_id_in_metadata_not_restored(self) -> None:
        self._forged_id_case(("metadata",))

    def test_forged_id_in_litellm_metadata_not_restored(self) -> None:
        self._forged_id_case(("litellm_metadata",))

    def test_forged_id_in_both_not_restored(self) -> None:
        self._forged_id_case(("litellm_metadata", "metadata"))

    def test_forged_id_replaced_by_own_id(self) -> None:
        g = guardrail()
        data: dict[str, Any] = {"metadata": {"opami_protect_ref": "forged"}}
        run(g.apply_guardrail({"texts": ["Ana Silva"]}, data, "request"))
        ref = data["metadata"]["opami_protect_ref"]
        self.assertNotEqual(ref, "forged")
        self.assertIn(ref, g._maps)

    def test_streaming_holds_back_half_placeholder(self) -> None:
        g = guardrail()
        data: dict[str, Any] = {"metadata": {}, "stream": True}
        run(g.apply_guardrail({"texts": ["Ana Silva"]}, data, "request"))
        mid = run(g.apply_guardrail({"texts": ["Hi [PERS"]}, data, "response"))
        self.assertEqual(mid["texts"], ["Hi [PERS"])
        self.assertEqual(mid["stream_holdback_chars"], [5])
        end = run(g.apply_guardrail({"texts": ["Hi [PERSON_1]."]}, data, "response"))
        self.assertEqual(end["texts"], ["Hi Ana Silva."])
        self.assertEqual(end["stream_holdback_chars"], [0])
        self.assertEqual(len(g._maps), 1)  # kept for later rounds until the TTL

    def test_maps_expire(self) -> None:
        g = guardrail(map_ttl_seconds=-1)
        data: dict[str, Any] = {"metadata": {}, "stream": True}
        run(g.apply_guardrail({"texts": ["Ana Silva"]}, data, "request"))
        out = run(g.apply_guardrail({"texts": ["[PERSON_1]"]}, data, "response"))
        self.assertEqual(out["texts"], ["[PERSON_1]"])
        self.assertEqual(len(g._maps), 0)

    def test_max_maps(self) -> None:
        g = guardrail(max_maps=2)
        for _ in range(3):
            run(g.apply_guardrail({"texts": ["Ana Silva"]}, {}, "request"))
        self.assertEqual(len(g._maps), 2)


def pad(start: str, n: int = 9_000) -> str:
    return start + " " + "x" * (n - len(start) - 1)


def names_in(texts: list[str]) -> list[str]:
    return [m for t in texts for m in re.findall(r"\[[A-Z_0-9a-z]+\]", t)]


class BatchingTest(unittest.TestCase):
    def check_map(self, g: OpamiProtectGuardrail, badged: list[str]) -> list[dict[str, str]]:
        (_, stored), = g._maps.values()
        keys = [e["placeholder"] for e in stored]
        self.assertEqual(len(keys), len(set(keys)), "a name appears twice in the stored map")
        for n in names_in(badged):
            self.assertIn(n, keys)
        return stored

    def three(self, third: str) -> tuple[OpamiProtectGuardrail, dict[str, Any], dict[str, Any]]:
        g = guardrail()
        data: dict[str, Any] = {"metadata": {}}
        texts = [pad("Ana Silva"), pad("Ana Silva"), pad(third)]
        out = run(g.apply_guardrail({"texts": texts}, data, "request"))
        return g, data, out

    def test_three_texts_two_calls(self) -> None:
        g, data, out = self.three("Ana Silva")
        calls = g.client.calls  # type: ignore[attr-defined]
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(len(c) <= MAX_CHARS for c in calls))
        self.assertEqual(calls[0], pad("Ana Silva") + SPLIT + pad("Ana Silva"))
        self.assertEqual(calls[1], pad("Ana Silva"))
        self.assertNotIn("Ana Silva", "".join(out["texts"]))
        resp = run(g.apply_guardrail({"texts": ["Hi [PERSON_1]"]}, data, "response"))
        self.assertEqual(resp["texts"], ["Hi Ana Silva"])

    def test_clash_is_renamed_and_restored(self) -> None:
        g, data, out = self.three("Rui Costa")
        self.assertIn("[PERSON_1_r2]", out["texts"][2])
        self.assertNotIn("[PERSON_1]", out["texts"][2])
        stored = self.check_map(g, out["texts"])
        self.assertEqual(len(stored), 2)
        resp = run(g.apply_guardrail({"texts": ["[PERSON_1] and [PERSON_1_r2]"]}, data, "response"))
        self.assertEqual(resp["texts"], ["Ana Silva and Rui Costa"])

    def test_same_detail_keeps_the_same_badge(self) -> None:
        g, data, out = self.three("Rui Costa then Ana Silva")
        for t in out["texts"][:2]:
            self.assertIn("[PERSON_1]", t)
        self.assertIn("[PERSON_1_r2] then [PERSON_1]", out["texts"][2])
        self.assertNotIn("[PERSON_2]", out["texts"][2])
        stored = self.check_map(g, out["texts"])
        self.assertEqual([e["text"] for e in stored], ["Ana Silva", "Rui Costa"])
        self.assertEqual([e["placeholder"] for e in stored], ["[PERSON_1]", "[PERSON_1_r2]"])
        resp = run(
            g.apply_guardrail({"texts": ["[PERSON_1] met [PERSON_1_r2]; [PERSON_1] left"]}, data, "response")
        )
        self.assertEqual(resp["texts"], ["Ana Silva met Rui Costa; Ana Silva left"])

    def test_same_text_other_type_is_not_reused(self) -> None:
        g = guardrail()
        g.client = StubClient(types_by_call={2: {"Lusomar": "LOCATION"}})  # type: ignore[assignment]
        data: dict[str, Any] = {"metadata": {}}
        texts = [pad("Lusomar"), pad("Lusomar"), pad("Lusomar")]
        out = run(g.apply_guardrail({"texts": texts}, data, "request"))
        self.assertIn("[ORGANIZATION_1]", out["texts"][0])
        self.assertIn("[LOCATION_1]", out["texts"][2])
        stored = self.check_map(g, out["texts"])
        self.assertEqual(len(stored), 2)
        resp = run(g.apply_guardrail({"texts": ["[ORGANIZATION_1] [LOCATION_1]"]}, data, "response"))
        self.assertEqual(resp["texts"], ["Lusomar Lusomar"])

    def test_boundary(self) -> None:
        for extra, calls in ((0, 1), (1, 2)):
            g = guardrail()
            a = "a" * 10_000
            b = "b" * (MAX_CHARS - len(SPLIT) - len(a) + extra)
            run(g.apply_guardrail({"texts": [a, b]}, {}, "request"))
            self.assertEqual(len(g.client.calls), calls)  # type: ignore[attr-defined]
        g = guardrail()
        self._fails_closed(g, ["z" * MAX_CHARS + "z"], ValueError)
        self.assertEqual(g.client.calls, [])  # type: ignore[attr-defined]

    def _fails_closed(self, g: OpamiProtectGuardrail, texts: list[str], exc: type) -> None:
        data: dict[str, Any] = {"metadata": {}}
        inputs = {"texts": list(texts)}
        with self.assertRaises(exc):
            run(g.apply_guardrail(inputs, data, "request"))
        self.assertEqual(len(g._maps), 0)
        self.assertNotIn(REF_KEY, data["metadata"])
        self.assertEqual(inputs["texts"], texts)

    def test_long_text_in_last_batch_raises_before_any_call(self) -> None:
        g = guardrail()
        long = "Ana Silva " + "y" * 20_001
        texts = [pad("Ana Silva"), pad("Ana Silva"), long]
        data: dict[str, Any] = {"metadata": {}}
        inputs = {"texts": list(texts)}
        with self.assertRaises(ValueError) as caught:
            run(g.apply_guardrail(inputs, data, "request"))
        message = str(caught.exception)
        self.assertEqual(message, "A message is longer than 20,000 characters; the request was not sent")
        self.assertEqual(g.client.calls, [])  # type: ignore[attr-defined]
        self.assertEqual(len(g._maps), 0)
        self.assertNotIn(REF_KEY, data["metadata"])
        self.assertEqual(inputs["texts"], texts)
        for t in texts:
            self.assertNotIn(t[:20], message)
        self.assertNotIn("Ana Silva", message)
        self.assertNotIn(str(len(long)), message)

    def test_error_on_batch_two(self) -> None:
        g = guardrail()
        g.client = StubClient(fail_on=2)  # type: ignore[assignment]
        self._fails_closed(g, [pad("Ana Silva"), pad("Ana Silva"), pad("x")], opami_protect.RateLimitedError)

    def test_separator_in_later_text_raises_before_any_call(self) -> None:
        g = guardrail()
        self._fails_closed(g, [pad("a"), pad("b"), "c" + SPLIT + "d"], ValueError)
        self.assertEqual(g.client.calls, [])  # type: ignore[attr-defined]

    def test_streaming_holds_back_renamed_badge(self) -> None:
        g = guardrail()
        data: dict[str, Any] = {"metadata": {}, "stream": True}
        run(g.apply_guardrail({"texts": [pad("Ana Silva"), pad("Ana Silva"), pad("Rui Costa")]}, data, "request"))
        mid = run(g.apply_guardrail({"texts": ["Hi [PERSON_1_r"]}, data, "response"))
        self.assertEqual(mid["stream_holdback_chars"], [len("[PERSON_1_r")])
        end = run(g.apply_guardrail({"texts": ["Hi [PERSON_1_r2]."]}, data, "response"))
        self.assertEqual(end["texts"], ["Hi Rui Costa."])

    def test_no_detections(self) -> None:
        g = guardrail()
        data: dict[str, Any] = {"metadata": {}}
        out = run(g.apply_guardrail({"texts": ["nothing here"]}, data, "request"))
        self.assertEqual(out["texts"], ["nothing here"])
        self.assertEqual([m for _, m in g._maps.values()], [[]])
        resp = run(g.apply_guardrail({"texts": ["nothing here"]}, data, "response"))
        self.assertEqual(resp["texts"], ["nothing here"])


if __name__ == "__main__":
    unittest.main()
