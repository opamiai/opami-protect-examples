"""Every `uses:` in the workflows is pinned by full commit SHA (R-71, TS-71).

The only accepted form is `owner/repo[/path]@<40 lowercase hex>` followed by a
`# vX.Y.Z` comment. There is no exception for local or docker actions. Only
the block form of `uses` is supported: any other spelling of the key (flow
style, for example) is a problem, even when its value is a valid pin.

Static test: stdlib only, reads workflow text. The inline self-checks prove
the check can fail.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parents[3]
WORKFLOWS = ROOT / ".github" / "workflows"

BLOCK_USES = re.compile(r"""^\s*(?:-\s+)?["']?uses["']?\s*:\s*(.+)$""")
KEY_DETECTOR = re.compile(r"""(?:^|[\s{,\[-])["']?uses["']?\s*:""")
PIN = re.compile(r"^[\w.-]+/[\w.-]+(?:/[\w./-]+)?@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"#\s*v\d+(?:\.\d+)*\b")

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"


def check_text(text: str) -> List[str]:
    """One problem per bad line, with its line number."""
    problems: List[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("#"):
            continue
        match = BLOCK_USES.match(line)
        if match is None:
            if KEY_DETECTOR.search(line):
                problems.append(f"line {number}: unsupported `uses` form: {line.strip()}")
            continue
        value, sep, comment = match.group(1).partition(" #")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if not PIN.match(value):
            problems.append(f"line {number}: not a full commit SHA pin: {value}")
        elif not sep or not VERSION_COMMENT.match("#" + comment.lstrip()):
            problems.append(f"line {number}: pin lacks a `# vX.Y.Z` comment: {value}")
    return problems


def check_repo() -> List[str]:
    problems: List[str] = []
    for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        text = path.read_text(encoding="utf-8")
        problems += [f"{path.relative_to(ROOT)}: {p}" for p in check_text(text)]
    return problems


class ActionsPinnedTest(unittest.TestCase):
    def test_workflows_are_pinned(self) -> None:
        self.assertEqual(check_repo(), [])

    def test_ci_yml_has_uses_lines(self) -> None:
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
        self.assertTrue(any(BLOCK_USES.match(line) for line in text.splitlines()))

    def test_self_checks_accept(self) -> None:
        good = [
            f"      - uses: actions/checkout@{SHA} # v7.0.1",
            f"      - uses: 'actions/checkout@{SHA}' # v7.0.1",
            f'      - uses: "actions/checkout@{SHA}" # v7.0.1',
            f'      - "uses" : actions/checkout@{SHA} # v7.0.1',
        ]
        for line in good:
            with self.subTest(line=line):
                self.assertEqual(check_text(line), [])

    def test_self_checks_reject(self) -> None:
        bad = [
            "- uses: actions/checkout@v7",
            "- uses: actions/checkout@v10.4.0",
            "- uses: actions/checkout@main",
            f"- uses: actions/checkout@{SHA[:7]} # v7.0.1",
            f"- uses: actions/checkout@{SHA.upper()} # v7.0.1",
            f"- uses: actions/checkout@{SHA}",
            f"- uses: actions/checkout@{SHA} # latest",
            "- uses: actions/checkout",
            "- uses: ./local-action",
            "- uses: docker://alpine@sha256:" + "a" * 64,
            "- {uses: actions/checkout@v7}",
            '- {"uses": "actions/checkout@v7"}',
            "- { uses : actions/checkout@v7 }",
            f"- {{uses: actions/checkout@{SHA}}} # v7.0.1",
        ]
        for line in bad:
            with self.subTest(line=line):
                self.assertNotEqual(check_text(line), [])

    def test_swapped_line_reports_file_and_line(self) -> None:
        text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(text) if BLOCK_USES.match(line))
        text[index] = "      - uses: actions/checkout@v7"
        problems = check_text("\n".join(text))
        self.assertEqual(len(problems), 1)
        self.assertTrue(problems[0].startswith(f"line {index + 1}:"))


if __name__ == "__main__":
    unittest.main()
