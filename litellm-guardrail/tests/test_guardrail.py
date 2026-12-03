"""Unit tests for OpamiProtectGuardrail against the real litellm package.

Only the Opami client is replaced (by a stub with the SDK's protect/restore
shape), so the LiteLLM side is the installed release.
"""

import asyncio
import inspect
import types
import unittest
from typing import Any
from unittest import mock

import litellm
from litellm.integrations.custom_guardrail import CustomGuardrail
from litellm.proxy.guardrails.guardrail_registry import InMemoryGuardrailHandler
from litellm.types.guardrails import LitellmParams

from opami_protect_litellm import OpamiProtectGuardrail, initialize_guardrail
from opami_protect_litellm.guardrail import SPLIT


class StubClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def protect(self, text: str) -> Any:
        self.calls.append(text)
        mapping = {"Ana Silva": "[PERSON_1]", "Lusomar": "[ORGANIZATION_1]"}
        out = text
        for real, badge in mapping.items():
            out = out.replace(real, badge)

        def restore(answer: str) -> str:
            for real, badge in mapping.items():
                answer = answer.replace(badge, real)
            return answer

        return types.SimpleNamespace(text=out, restore=restore)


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
            return types.SimpleNamespace(text=text.replace(SPLIT, " "), restore=lambda a: a)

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


if __name__ == "__main__":
    unittest.main()
