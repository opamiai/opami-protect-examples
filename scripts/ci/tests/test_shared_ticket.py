"""Every example carries SB-3's shared ticket exactly (R-38, TS-38).

Static test: reads source text only. Stdlib, no SDK, no subprocess, no Node.
The ticket text lives here once. It is deliberately not imported from any
`*_fakes.py`, so a fake that drifts cannot move the target.
"""

from __future__ import annotations

import ast
import json
import re
import unittest
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parents[3]

SHARED_TICKET_LINES = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on ",
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants ",
    "Bruno Costa to call her. Ana also asked Marta Reis to join.",
)
SHARED_TICKET = "".join(SHARED_TICKET_LINES)

_LIT = r'"((?:[^"\\\n]|\\.)*)"'
_JS_RE = re.compile(
    r"^const ticket =\n  " + _LIT + r" \+\n  " + _LIT + r" \+\n  " + _LIT + r";$",
    re.M,
)
_CURL_RE = re.compile(r'^TEXT="\$\{TEXT:-(.*?)\}"$', re.M | re.S)


def python_ticket(source: str) -> Optional[str]:
    tree = ast.parse(source)
    found = []
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "ticket"
        ):
            found.append(node)
    if len(found) != 1:
        return None
    value = found[0].value
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    return None


def js_ticket(source: str) -> Optional[str]:
    match = _JS_RE.search(source)
    if match is None:
        return None
    return "".join(json.loads('"' + lit + '"') for lit in match.groups())


def curl_ticket(source: str) -> Optional[str]:
    match = _CURL_RE.search(source)
    if match is None:
        return None
    return match.group(1).replace("\\\n", "")


def problems(name: str, extracted: Optional[str], expected: str) -> List[str]:
    if extracted is None:
        if name.endswith(".sh"):
            return [f"{name}: no TEXT default (R-38)"]
        return [f"{name}: no top-level ticket (R-38)"]
    if extracted == expected:
        return []
    message = f"{name}: ticket is not SB-3's shared ticket (R-38)"
    if not expected.startswith(extracted):
        index = next(
            (
                i
                for i, (a, b) in enumerate(zip(extracted, expected))
                if a != b
            ),
            min(len(extracted), len(expected)),
        )
        message += f", first difference at index {index}"
    return [message]


def _python_source(lines: tuple[str, ...]) -> str:
    body = "\n".join(f"    {json.dumps(line, ensure_ascii=False)}" for line in lines)
    return f"ticket = (\n{body}\n)\n"


def _js_source(lines: tuple[str, ...]) -> str:
    lits = [json.dumps(line, ensure_ascii=False) for line in lines]
    return (
        "const ticket =\n"
        f"  {lits[0]} +\n"
        f"  {lits[1]} +\n"
        f"  {lits[2]};\n"
    )


def _curl_source(lines: tuple[str, ...]) -> str:
    return 'TEXT="${TEXT:-' + "\\\n".join(lines) + '}"\n'


def _without_wave(lines: tuple[str, ...]) -> tuple[str, ...]:
    assert lines[0].startswith("👋 ")
    return (lines[0][len("👋 "):],) + lines[1:]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as err:
        raise AssertionError(f"{path.relative_to(ROOT)}: not UTF-8: {err}")


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


PY_FILES = sorted((ROOT / "python").glob("*.py"))
JS_FILES = sorted((ROOT / "js").glob("*.mjs"))
CURL_FILES = sorted((ROOT / "curl").glob("detect.sh"))


class RealRepoTests(unittest.TestCase):
    def test_s1_python_examples(self) -> None:
        for path in PY_FILES:
            with self.subTest(file=_rel(path)):
                found = python_ticket(_read(path))
                self.assertEqual(problems(_rel(path), found, SHARED_TICKET), [])

    def test_s2_js_examples(self) -> None:
        for path in JS_FILES:
            with self.subTest(file=_rel(path)):
                found = js_ticket(_read(path))
                self.assertEqual(problems(_rel(path), found, SHARED_TICKET), [])

    def test_s3_curl_example(self) -> None:
        for path in CURL_FILES:
            with self.subTest(file=_rel(path)):
                found = curl_ticket(_read(path))
                self.assertEqual(problems(_rel(path), found, SHARED_TICKET), [])

    def test_s4_globs_not_empty(self) -> None:
        self.assertTrue(PY_FILES, "python/*.py matches no file")
        self.assertTrue(JS_FILES, "js/*.mjs matches no file")
        self.assertTrue(CURL_FILES, "curl/detect.sh does not exist")


class SelfChecks(unittest.TestCase):
    def test_n1_missing_wave_fails_in_all_forms(self) -> None:
        lines = _without_wave(SHARED_TICKET_LINES)
        cases = [
            ("python/x.py", python_ticket(_python_source(lines))),
            ("js/x.mjs", js_ticket(_js_source(lines))),
            ("curl/detect.sh", curl_ticket(_curl_source(lines))),
        ]
        for name, found in cases:
            with self.subTest(file=name):
                result = problems(name, found, SHARED_TICKET)
                self.assertEqual(len(result), 1, result)
                self.assertIn("not SB-3's shared ticket", result[0])
                self.assertIn(name, result[0])

    def test_n2_correct_sources_pass(self) -> None:
        lines = SHARED_TICKET_LINES
        cases = [
            ("python/x.py", python_ticket(_python_source(lines))),
            ("js/x.mjs", js_ticket(_js_source(lines))),
            ("curl/detect.sh", curl_ticket(_curl_source(lines))),
        ]
        for name, found in cases:
            with self.subTest(file=name):
                self.assertEqual(problems(name, found, SHARED_TICKET), [])

    def test_n3_missing_ticket_names_the_file(self) -> None:
        two_literals = (
            'const ticket =\n  "a" +\n  "b";\n'
        )
        cases = [
            ("python/none.py", python_ticket("x = 1\n"), "no top-level ticket"),
            ("js/two.mjs", js_ticket(two_literals), "no top-level ticket"),
            ("curl/detect.sh", curl_ticket("echo hi\n"), "no TEXT default"),
        ]
        for name, found, text in cases:
            with self.subTest(file=name):
                result = problems(name, found, SHARED_TICKET)
                self.assertEqual(len(result), 1, result)
                self.assertIn(name, result[0])
                self.assertIn(text, result[0])

    def test_n4_constant_keeps_non_bmp_wave(self) -> None:
        self.assertTrue(SHARED_TICKET.startswith("👋 "))
        self.assertTrue(any(ord(ch) > 0xFFFF for ch in SHARED_TICKET))


if __name__ == "__main__":
    unittest.main()
