"""The LiteLLM guardrail needs Python 3.11+ (R-73, TS-73).

`litellm-guardrail/pyproject.toml` says `>=3.11`, its `uv.lock` has no
`python_full_version < '3.11'` branch and one fixed `filelock` and `dnspython`,
the `litellm-guardrail` CI job tests 3.11 and 3.14 only, and its README says
"Python 3.11+".

Static test: stdlib only (no tomllib), runs on Python 3.10. The inline
self-checks prove each check can fail.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parents[3]
GUARDRAIL = ROOT / "litellm-guardrail"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

REQUIRES = 'requires-python = ">=3.11"'
MATRIX = 'python: ["3.11", "3.14"]'
OLD_MARKER = "python_full_version < '3.11'"
MIN_VERSIONS = {"filelock": (4, 3, 0), "dnspython": (2, 9, 2)}


def version_tuple(text: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def check_pyproject(text: str) -> List[str]:
    if REQUIRES not in text.splitlines():
        return [f"litellm-guardrail/pyproject.toml must contain {REQUIRES}"]
    return []


def check_lock(text: str) -> List[str]:
    problems: List[str] = []
    top = re.search(r'^requires-python = "([^"]*)"', text, re.M)
    if not top or top.group(1) != ">=3.11":
        problems.append('uv.lock top-level requires-python must be ">=3.11"')
    if OLD_MARKER in text:
        problems.append(f"uv.lock must not contain {OLD_MARKER}")
    for name, minimum in MIN_VERSIONS.items():
        versions = re.findall(
            r'^name = "%s"\nversion = "([^"]+)"' % re.escape(name), text, re.M
        )
        if len(versions) != 1:
            problems.append(f"uv.lock must have exactly one {name} package, found {len(versions)}")
        elif version_tuple(versions[0]) < minimum:
            problems.append(f"uv.lock {name} {versions[0]} is below {'.'.join(map(str, minimum))}")
    return problems


def guardrail_job(text: str) -> str:
    lines: List[str] = []
    in_jobs = in_job = False
    for line in text.splitlines():
        if line.startswith("jobs:"):
            in_jobs = True
        elif in_jobs and re.match(r"^  [\w-]+:\s*$", line):
            in_job = line.strip() == "litellm-guardrail:"
        elif in_job:
            lines.append(line)
    return "\n".join(lines)


def check_workflow(text: str) -> List[str]:
    job = guardrail_job(text)
    if not job:
        return ["ci.yml has no litellm-guardrail job"]
    problems: List[str] = []
    if MATRIX not in job:
        problems.append(f"litellm-guardrail job matrix must be {MATRIX}")
    if '"3.10"' in job:
        problems.append('litellm-guardrail job must not test "3.10"')
    return problems


def check_readme(text: str) -> List[str]:
    if "Python 3.11+" not in text:
        return ["litellm-guardrail/README.md must say Python 3.11+"]
    return []


GOOD_PYPROJECT = '[project]\nrequires-python = ">=3.11"\n'
GOOD_LOCK = (
    'version = 1\nrequires-python = ">=3.11"\n\n'
    '[[package]]\nname = "dnspython"\nversion = "2.9.2"\n\n'
    '[[package]]\nname = "filelock"\nversion = "4.3.2"\n'
)
GOOD_WORKFLOW = (
    "jobs:\n  other:\n    steps:\n      - run: x\n"
    "  litellm-guardrail:\n    strategy:\n      matrix:\n"
    '        python: ["3.11", "3.14"]\n'
)


class TestGuardrailPython(unittest.TestCase):
    def test_pyproject(self) -> None:
        text = (GUARDRAIL / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(check_pyproject(text), [])

    def test_lock(self) -> None:
        text = (GUARDRAIL / "uv.lock").read_text(encoding="utf-8")
        self.assertEqual(check_lock(text), [])

    def test_workflow(self) -> None:
        self.assertEqual(check_workflow(WORKFLOW.read_text(encoding="utf-8")), [])

    def test_readme(self) -> None:
        self.assertEqual(check_readme((GUARDRAIL / "README.md").read_text(encoding="utf-8")), [])


class TestSelfChecks(unittest.TestCase):
    def test_good_samples_pass(self) -> None:
        self.assertEqual(check_pyproject(GOOD_PYPROJECT), [])
        self.assertEqual(check_lock(GOOD_LOCK), [])
        self.assertEqual(check_workflow(GOOD_WORKFLOW), [])
        self.assertEqual(check_readme("Needs Python 3.11+."), [])

    def test_old_requires_python(self) -> None:
        self.assertEqual(len(check_pyproject(GOOD_PYPROJECT.replace("3.11", "3.10"))), 1)
        self.assertEqual(len(check_lock(GOOD_LOCK.replace('">=3.11"', '">=3.10"'))), 1)

    def test_old_marker(self) -> None:
        bad = GOOD_LOCK + "resolution-markers = [\"python_full_version < '3.11'\"]\n"
        self.assertEqual(len(check_lock(bad)), 1)

    def test_old_matrix(self) -> None:
        bad = GOOD_WORKFLOW.replace('"3.11"', '"3.10"')
        self.assertEqual(len(check_workflow(bad)), 2)
        other = GOOD_WORKFLOW.replace("other:", "other:\n    x: \"3.10\"")
        self.assertEqual(check_workflow(other), [])

    def test_lock_package_counts_and_versions(self) -> None:
        dup = GOOD_LOCK + '\n[[package]]\nname = "filelock"\nversion = "4.1.0"\n'
        self.assertEqual(len(check_lock(dup)), 1)
        old = GOOD_LOCK.replace("4.3.2", "4.2.9")
        self.assertEqual(len(check_lock(old)), 1)
        self.assertEqual(len(check_lock(GOOD_LOCK.replace("dnspython", "dnspythonx"))), 1)

    def test_readme_missing(self) -> None:
        self.assertEqual(len(check_readme("Needs Python 3.10+.")), 1)


if __name__ == "__main__":
    unittest.main()
