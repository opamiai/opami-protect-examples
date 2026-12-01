"""Contract test for js/raw-http.mjs (R-14, TS-14). Spawns node, no network, no npm."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "js" / "raw-http.mjs"
PY_EXAMPLE = ROOT / "python" / "raw_http.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "raw_http_js"
FAKE = FIXTURES / "fake_fetch.mjs"
URL = "https://api-protect.opami.ai/v1/detect"

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
PLACEHOLDER_TEXT = (
    "👋 [PERSON_1] from [ORGANIZATION_1] says her tax number [TAX_ID_1] is "
    "wrong on invoice 2041. She wrote from [EMAIL_1] and wants [PERSON_2] to "
    "call her. [PERSON_1] also asked [PERSON_3] to join."
)
ORIGINALS = {
    "[PERSON_1]": "Ana Silva",
    "[ORGANIZATION_1]": "Lusomar",
    "[TAX_ID_1]": "123 456 789",
    "[EMAIL_1]": "ana.silva@lusomar.example",
    "[PERSON_2]": "Bruno Costa",
    "[PERSON_3]": "Marta Reis",
}
SENTENCE = "Thanks for writing. We are checking this:\n"
FIXED_LINES = [
    'const response = await fetch("https://api-protect.opami.ai/v1/detect", {',
    'method: "POST",',
    "Authorization: `Bearer ${process.env.OPAMI_API_KEY}`,",
    '"Content-Type": "application/json",',
    'body: JSON.stringify({ model: "protect-v1", text: ticket, output: "placeholders" }),',
    "signal: AbortSignal.timeout(65_000),",
    "if (!response.ok) {",
    "const result = await response.json();",
    "const safeText = result.placeholder_text;",
    "const real = new Map(result.placeholders.map((p) => [p.placeholder, p.text]));",
    "function callModel(prompt) {",
    "answer = answer.split(badge).join(original);",
    'const answer = callModel("Draft a short reply to this ticket:\\n" + safeText);',
    'console.log("Answer:", restore(answer, real));',
]
PARITY = [
    '"👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "',
    '"invoice 2041. She wrote from ana.silva@lusomar.example and wants "',
    '"Bruno Costa to call her. Ana also asked Marta Reis to join."',
    '"Thanks for writing. We are checking this:\\n"',
    '"Draft a short reply to this ticket:\\n"',
    '"Sent to the model:"',
    '"Answer:"',
    '"protect-v1"',
    '"placeholders"',
    '"https://api-protect.opami.ai/v1/detect"',
    '"Set OPAMI_API_KEY first"',
]
MARKERS = [
    "// 1. Send text",
    "// 2. Get badges back",
    "// 3. Call your model",
    "// 4. Put real details back",
]


def node_ok() -> bool:
    node = shutil.which("node")
    if node is None:
        return False
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True).stdout
        return int(out.strip().lstrip("v").split(".")[0]) >= 22
    except (OSError, ValueError):
        return False


NODE_OK = node_ok()


def restore(text: str, originals: dict[str, str]) -> str:
    for badge, original in originals.items():
        text = text.replace(badge, original)
    return text


class Run:
    def __init__(self, code: int, stdout: str, stderr: str, calls: list[dict[str, Any]], logged: bool):
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
        self.calls = calls
        self.logged = logged


def run_example(fixture: str, key: str | None = "dummy") -> Run:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(EXAMPLE, work / "raw-http.mjs")
        log = work.parent / (work.name + ".log")
        env = {
            "PATH": os.environ.get("PATH", ""),
            "FAKE_FETCH_RESPONSE": str(FIXTURES / fixture),
            "FAKE_FETCH_LOG": str(log),
        }
        if key is not None:
            env["OPAMI_API_KEY"] = key
        try:
            proc = subprocess.run(
                ["node", "--import", str(FAKE), "raw-http.mjs"],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
            logged = log.exists()
            text = log.read_text(encoding="utf-8") if logged else ""
        finally:
            log.unlink(missing_ok=True)
    calls = [json.loads(line) for line in text.splitlines() if line.strip()]
    return Run(proc.returncode, proc.stdout, proc.stderr, calls, logged)


def run_js(script: Path, response: dict[str, Any], extra_env: dict[str, str] | None = None) -> Run:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        resp = work / "response.json"
        resp.write_text(
            json.dumps({"status": 200, "body": response}, ensure_ascii=False), encoding="utf-8"
        )
        log = work / "calls.log"
        env = {
            "PATH": os.environ.get("PATH", ""),
            "OPAMI_API_KEY": "dummy",
            "FAKE_FETCH_RESPONSE": str(resp),
            "FAKE_FETCH_LOG": str(log),
            **(extra_env or {}),
        }
        proc = subprocess.run(
            ["node", "--import", str(FAKE), str(script)],
            cwd=work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        logged = log.exists()
        text = log.read_text(encoding="utf-8") if logged else ""
    calls = []
    for line in text.splitlines():
        if line.strip():
            full = json.loads(line)
            calls.append({k: full.get(k) for k in ("url", "method", "body")})
    return Run(proc.returncode, proc.stdout, proc.stderr, calls, logged)


MENTIONS = [
    ("Ana Silva", "person.name.full", "person.name#1", "[PERSON_1]"),
    ("Lusomar", "organization.name", "organization#1", "[ORGANIZATION_1]"),
    ("123 456 789", "id.tax", "id.tax#1", "[TAX_ID_1]"),
    ("ana.silva@lusomar.example", "contact.email", "contact.email#1", "[EMAIL_1]"),
    ("Bruno Costa", "person.name.full", "person.name#2", "[PERSON_2]"),
    ("Ana", "person.name.first", "person.name#1", "[PERSON_1]"),
    ("Marta Reis", "person.name.full", "person.name#3", "[PERSON_3]"),
]
ANCHORS = [("Bruno Costa", "🙏 "), ("Marta Reis", "👩\u200d💻 ")]
NAMES = ["👋 Ana Silva from Lusomar", "🙏 Bruno Costa", "👩\u200d💻 Marta Reis"]


def fake_response(text: str) -> dict[str, Any]:
    detections: list[dict[str, Any]] = []
    cursor = 0
    for value, kind, entity, _badge in MENTIONS:
        start = text.index(value, cursor)
        end = start + len(value)
        detections.append(
            {"text": value, "type": kind, "start": start, "end": end, "entity_id": entity}
        )
        cursor = end
    badge_of = {m[2]: m[3] for m in MENTIONS}
    placeholder_text = text
    for d in reversed(detections):
        placeholder_text = (
            placeholder_text[: d["start"]] + badge_of[d["entity_id"]] + placeholder_text[d["end"] :]
        )
    placeholders: list[dict[str, Any]] = []
    seen: set[str] = set()
    for d in detections:
        if d["entity_id"] not in seen:
            seen.add(d["entity_id"])
            placeholders.append(
                {
                    "placeholder": badge_of[d["entity_id"]],
                    "entity_id": d["entity_id"],
                    "type": d["type"],
                    "text": d["text"],
                }
            )
    return {
        "request_id": "req_nonbmp",
        "model": "protect-v1",
        "detections": detections,
        "placeholder_text": placeholder_text,
        "placeholders": placeholders,
        "usage": {"characters": len(text), "cost_usd": "0.00012000", "cost_eur": "0.00012000"},
    }


def _once(src: str, anchor: str, where: str) -> None:
    if src.count(anchor) != 1:
        raise AssertionError(
            f"sample anchor '{anchor}' not found once in {where}; move the TS-15 variant "
            "anchors to names in the shared sample (SB-3, R-31)"
        )


def make_variant(src: str, where: str = "js/raw-http.mjs") -> str:
    _once(src, "👋 Ana Silva", where)
    for anchor, _prefix in ANCHORS:
        _once(src, anchor, where)
    for anchor, prefix in ANCHORS:
        src = src.replace(anchor, prefix + anchor)
    return src


EMOJI_TICKET = make_variant(TICKET, "TICKET")


def round_trip_problems(run: Run, text: str, response: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    ok_call = (
        len(run.calls) == 1 and run.calls[0]["url"] == URL and run.calls[0]["method"] == "POST"
    )
    if not ok_call:
        problems.append(f"check 1: expected one POST to {URL}, got {run.calls!r}")
    elif json.loads(run.calls[0]["body"]) != {
        "model": "protect-v1",
        "text": text,
        "output": "placeholders",
    }:
        problems.append("check 2: request body differs from the expected JSON")
    if "\ufffd" in run.stdout:
        problems.append("check 3: stdout contains U+FFFD")
    pt = response["placeholder_text"]
    real = {p["placeholder"]: p["text"] for p in response["placeholders"]}
    expected = "Sent to the model: " + pt + "\nAnswer: " + SENTENCE + restore(pt, real) + "\n"
    if run.stdout != expected:
        problems.append(f"check 4: stdout {run.stdout!r} != {expected!r}")
    answer = run.stdout[run.stdout.find("Answer: ") :] if "Answer: " in run.stdout else ""
    if re.search(r"\[[^\W\d]+_[1-9]\d*\]", answer):
        problems.append("check 5: a badge is left in the answer")
    for name in NAMES:
        if name in text and name not in answer:
            problems.append(f"check 6: {name!r} missing from the answer")
    if run.code != 0 or run.stderr != "":
        problems.append(f"check 7: exit {run.code}, stderr {run.stderr!r}")
    return problems


class NodeCase(unittest.TestCase):
    def setUp(self) -> None:
        if not NODE_OK:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail("node >= 22 is required in CI")
            self.skipTest("node >= 22 not available")


class RunTest(NodeCase):
    def test_no_package_needed(self) -> None:
        run = run_example("ok.json")
        self.assertEqual(run.code, 0, run.stderr)
        self.assertEqual(run.stderr, "")

    def test_request(self) -> None:
        run = run_example("ok.json")
        self.assertEqual(len(run.calls), 1)
        call = run.calls[0]
        self.assertEqual(call["url"], URL)
        self.assertEqual(call["method"], "POST")
        self.assertEqual(
            call["headers"],
            {"authorization": "Bearer dummy", "content-type": "application/json"},
        )
        self.assertEqual(
            json.loads(call["body"]),
            {"model": "protect-v1", "text": TICKET, "output": "placeholders"},
        )
        self.assertIs(call["signal"], True)

    def test_output(self) -> None:
        run = run_example("ok.json")
        expected = SENTENCE + restore(PLACEHOLDER_TEXT, ORIGINALS)
        self.assertEqual(
            run.stdout,
            "Sent to the model: " + PLACEHOLDER_TEXT + "\nAnswer: " + expected + "\n",
        )
        answer = run.stdout[run.stdout.index("Answer: ") :]
        self.assertIsNone(re.search(r"\[[^\W\d]+_[1-9]\d*\]", answer))
        self.assertIn("\n👋 Ana Silva from Lusomar", answer)
        for original in ORIGINALS.values():
            self.assertIn(original, answer)
        self.assertNotIn("�", run.stdout)
        self.assertEqual(run.stderr, "")

    def test_literal_restore(self) -> None:
        run = run_example("literal.json")
        self.assertEqual(run.code, 0, run.stderr)
        answer = run.stdout[run.stdout.index("Answer: ") :]
        self.assertIn("Lu$&omar $1 $$", answer)
        self.assertNotIn("[ORGANIZATION_1]", answer)

    def test_api_errors(self) -> None:
        cases = [
            (401, "unauthorized", "Missing or invalid credentials."),
            (402, "insufficient_credit", "Not enough credit."),
            (413, "text_too_long", "Text is too long."),
            (429, "rate_limited", "Too many requests."),
        ]
        for status, code, message in cases:
            with self.subTest(status=status):
                run = run_example(f"error_{status}.json")
                self.assertEqual(run.code, 1)
                self.assertEqual(run.stdout, "")
                self.assertEqual(
                    run.stderr,
                    f"Opami API error {status} {code}: {message} (request_id req_err)\n",
                )
                self.assertNotIn("dummy", run.stderr)
                for original in list(ORIGINALS.values()) + ["Ana"]:
                    self.assertNotIn(original, run.stderr)
                self.assertEqual(len(run.calls), 1)

    def test_non_json_error(self) -> None:
        run = run_example("error_502.json")
        self.assertEqual(run.code, 1)
        self.assertEqual(run.stdout, "")
        self.assertEqual(
            run.stderr, "Opami API error 502 no JSON error body (request_id none)\n"
        )

    def test_network_failure(self) -> None:
        run = run_example("network.json")
        self.assertNotEqual(run.code, 0)
        self.assertEqual(run.stdout, "")

    def test_missing_key(self) -> None:
        for key in (None, ""):
            with self.subTest(key=key):
                run = run_example("ok.json", key=key)
                self.assertEqual(run.code, 1)
                self.assertEqual(run.stderr, "Set OPAMI_API_KEY first\n")
                self.assertEqual(run.stdout, "")
                self.assertFalse(run.logged)


class SourceContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = EXAMPLE.read_text(encoding="utf-8")
        self.lines = self.text.splitlines()

    def test_no_imports(self) -> None:
        for line in self.lines:
            self.assertIsNone(re.match(r"^\s*import\b", line), line)
        for bad in ("import(", "require(", "createRequire", "opami-protect", "opami_protect"):
            self.assertNotIn(bad, self.text)

    def test_fixed_lines(self) -> None:
        stripped = {ln.strip() for ln in self.lines}
        for line in FIXED_LINES:
            self.assertIn(line, stripped)

    def test_parity(self) -> None:
        py = PY_EXAMPLE.read_text(encoding="utf-8")
        for literal in PARITY:
            self.assertIn(literal, self.text)
            self.assertIn(literal, py)

    def test_size_and_warning(self) -> None:
        self.assertLess(len(self.lines), 60)
        self.assertIn("pseudonymisation", "\n".join(self.lines[:5]))

    def test_markers(self) -> None:
        pos = []
        for marker in MARKERS:
            hits = [i for i, ln in enumerate(self.lines) if ln.startswith(marker)]
            self.assertEqual(len(hits), 1, marker)
            pos.append(hits[0])
        self.assertEqual(pos, sorted(pos))
        fetch = [i for i, ln in enumerate(self.lines) if "fetch(" in ln]
        self.assertTrue(fetch)
        ok = self.lines.index("if (!response.ok) {")
        for i in fetch + [ok]:
            self.assertTrue(pos[0] < i < pos[1])

    def test_guard_first(self) -> None:
        code = [
            ln for ln in self.lines if ln.strip() and not ln.lstrip().startswith("//")
        ]
        self.assertEqual(
            code[:4],
            [
                "if (!process.env.OPAMI_API_KEY) {",
                '  console.error("Set OPAMI_API_KEY first");',
                "  process.exit(1);",
                "}",
            ],
        )

    def test_call_model_column_zero(self) -> None:
        self.assertIn("function callModel(prompt) {", self.lines)

    def test_forbidden(self) -> None:
        self.assertIsNone(re.search(r"\.(start|end)\b", self.text))
        for bad in ("api_key", "apiKey", ".replace(", ".replaceAll("):
            self.assertNotIn(bad, self.text)

    def test_fixed_sentences_hold_no_original(self) -> None:
        for sentence in ("Thanks for writing. We are checking this:", "Draft a short reply to this ticket:"):
            self.assertIn(sentence, self.text)
            for original in list(ORIGINALS.values()) + ["Ana"]:
                self.assertNotIn(original, sentence)

    def test_ticket(self) -> None:
        match = re.search(r"const ticket =\n((?:  \".*\"(?: \+|;)\n?){3})", self.text)
        self.assertIsNotNone(match)
        assert match is not None
        parts = re.findall(r'^  "(.*)"(?: \+|;)$', match.group(1), re.M)
        self.assertEqual("".join(parts), TICKET)

    def test_no_offsets(self) -> None:
        self.assertIsNone(re.search(r"\[\s*[\"'](start|end)[\"']\s*\]", self.text))
        for bad in ("codePointStart", "codePointEnd", "detections", ".substring(", ".substr("):
            self.assertNotIn(bad, self.text)
        stand_in = (
            'return "Thanks for writing. We are checking this:\\n" '
            '+ prompt.slice(prompt.indexOf("\\n") + 1);'
        )
        slices = [ln.strip() for ln in self.lines if ".slice(" in ln]
        self.assertEqual(slices, [stand_in])


class NonBmpTest(NodeCase):
    def test_emoji_variant_round_trips(self) -> None:
        source = EXAMPLE.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "raw-http.mjs"
            script.write_text(make_variant(source), encoding="utf-8")
            response = fake_response(EMOJI_TICKET)
            run = run_js(script, response)
        self.assertEqual(round_trip_problems(run, EMOJI_TICKET, response), [])

    def test_bad_slice_is_caught(self) -> None:
        response = fake_response(EMOJI_TICKET)
        run = run_js(FIXTURES / "bad_slice.mjs", response, {"NONBMP_TEXT": EMOJI_TICKET})
        problems = round_trip_problems(run, EMOJI_TICKET, response)
        self.assertTrue(any(p.startswith("check 4") for p in problems), problems)
        self.assertTrue(any(p.startswith("check 6") for p in problems), problems)


class FakeResponseTest(unittest.TestCase):
    def test_slices_hold(self) -> None:
        for text in (TICKET, EMOJI_TICKET):
            response = fake_response(text)
            for d in response["detections"]:
                self.assertEqual(text[d["start"] : d["end"]], d["text"])
                self.assertNotIn(d["text"], response["placeholder_text"])

    def test_matches_ticket_constants(self) -> None:
        response = fake_response(TICKET)
        self.assertEqual(response["placeholder_text"], PLACEHOLDER_TEXT)
        self.assertEqual({p["placeholder"]: p["text"] for p in response["placeholders"]}, ORIGINALS)

    def test_utf16_gap(self) -> None:
        marta = [d for d in fake_response(EMOJI_TICKET)["detections"] if d["text"] == "Marta Reis"]
        self.assertEqual(len(marta), 1)
        start = marta[0]["start"]
        utf16 = len(EMOJI_TICKET[:start].encode("utf-16-le")) // 2
        self.assertNotEqual(start, utf16)
        self.assertEqual(utf16 - start, 4)

    def test_variant_and_anchors(self) -> None:
        self.assertEqual(make_variant(TICKET), EMOJI_TICKET)
        self.assertEqual(TICKET.count("👋 Ana Silva"), 1)
        source = EXAMPLE.read_text(encoding="utf-8")
        self.assertEqual(source.count("👋 Ana Silva"), 1)
        for anchor, _prefix in ANCHORS:
            self.assertEqual(TICKET.count(anchor), 1)
            self.assertEqual(source.count(anchor), 1)
        self.assertEqual(len(make_variant(source)), len(source) + sum(len(p) for _, p in ANCHORS))


if __name__ == "__main__":
    unittest.main()
