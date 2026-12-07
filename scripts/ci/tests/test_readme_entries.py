"""Every example has one README entry with its exact run command (TS-4, R-4). Stdlib only."""

import re
import unittest
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

GLOBS = ("python/*.py", "js/*.mjs", "curl/*.sh")

ENTRY_RE = re.compile(
    r"^- `(?P<path>python/[^`/\s]+\.py|js/[^`/\s]+\.mjs|curl/[^`/\s]+\.sh)`: "
    r"(?P<desc>\S.*?) Run: `(?P<cmd>[^`]+)`$"
)
CANDIDATE_RE = re.compile(r"^- `(?:python|js|curl)/")

DIR_ENTRIES = {"litellm-guardrail/": "litellm-guardrail/README.md"}

FORM = "- `python|js|curl/<name>.py|.mjs|.sh`: what it shows. Run: `command`"


def example_files(root: Path) -> list[str]:
    found: list[str] = []
    for pattern in GLOBS:
        found.extend(p.relative_to(root).as_posix() for p in root.glob(pattern) if p.is_file())
    return sorted(found)


def expected_command(path: str) -> str:
    if path.endswith(".py"):
        return f"python {path}"
    if path.endswith(".mjs"):
        return f"node {path}"
    if path.endswith(".sh"):
        return f"bash {path}"
    raise ValueError(f"no run command for {path}")


def section_bounds(lines: list[str]) -> tuple[int, int, list[str]]:
    """Return (start, end, problems) for the single "## Examples" section; start is -1 if not unique."""
    headings = [i for i, ln in enumerate(lines) if ln == "## Examples"]
    if len(headings) != 1:
        return -1, -1, [f'README must have exactly one "## Examples" heading, found {len(headings)}']
    start = headings[0]
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    return start, end, []


def check_dir_entries(text: str, exists: Callable[[str], bool]) -> list[str]:
    lines = text.splitlines()
    start, end, problems = section_bounds(lines)
    for name, readme in DIR_ENTRIES.items():
        prefix = f"- `{name}`"
        hits = [i for i, ln in enumerate(lines) if ln.startswith(prefix)]
        inside = [i for i in hits if start >= 0 and start < i < end]
        if len(inside) != 1 or len(hits) != 1:
            problems.append(f"README must have exactly one `{name}` entry inside ## Examples, found {len(inside)} inside and {len(hits)} in all")
            continue
        line = lines[inside[0]].rstrip()
        if f"[{readme}]({readme})" not in line:
            problems.append(f"README `{name}` entry must link [{readme}]({readme})")
        if not exists(readme):
            problems.append(f"README `{name}` entry: `{readme}` does not exist")
        if "Run:" in line:
            problems.append(f"README `{name}` entry must not have a Run: command")
        if "\u2014" in line:
            problems.append(f"README `{name}` entry must not contain an em dash")
        if "BerriAI" in line:
            problems.append(f"README `{name}` entry must not mention BerriAI")
    return problems


def check_readme(text: str, files: list[str], exists: Callable[[str], bool]) -> list[str]:
    lines = text.splitlines()
    start, end, problems = section_bounds(lines)

    seen: set[str] = set()
    for i, raw in enumerate(lines):
        line = raw.rstrip()
        if not CANDIDATE_RE.match(line):
            continue
        n = i + 1
        m = ENTRY_RE.match(line)
        if not m:
            problems.append(f'README line {n}: not in the form "{FORM}"')
            continue
        if start >= 0 and not (start < i < end):
            problems.append(f"README line {n}: entry is outside the ## Examples section")
        path = m.group("path")
        if not exists(path):
            problems.append(f"README line {n}: `{path}` does not exist")
        want = expected_command(path)
        if m.group("cmd") != want:
            problems.append(f"README line {n}: command for {path} must be `{want}`, got `{m.group('cmd')}`")
        if path in seen:
            problems.append(f"README line {n}: second entry for {path}")
        seen.add(path)

    for path in files:
        if path not in seen:
            problems.append(f"{path} has no README entry (R-4)")
    return problems


SAMPLE_FILES = ["python/a.py", "js/a.mjs"]
ENTRY_PY = "- `python/a.py`: shows a. Run: `python python/a.py`"
ENTRY_JS = "- `js/a.mjs`: the same in JS. Run: `node js/a.mjs`"


def sample(*entries: str, tail: str = "") -> str:
    body = "\n".join(entries)
    return f"# T\n\n- `../python` in `python/requirements.txt`\n\n## Examples\n\nIntro.\n\n{body}\n{tail}\n## Licence\n\nMIT.\n"


def run(text: str, files: list[str] | None = None, missing: tuple[str, ...] = ("python/gone.py",)) -> list[str]:
    return check_readme(text, SAMPLE_FILES if files is None else files, lambda p: p not in missing)


class ReadmeEntriesTest(unittest.TestCase):
    def test_e1_real_readme(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        problems = check_readme(text, example_files(ROOT), lambda p: (ROOT / p).is_file())
        self.assertEqual([], problems, "\n".join(problems))

    def test_e2_globs_match(self) -> None:
        for pattern in GLOBS:
            self.assertTrue(list(ROOT.glob(pattern)), pattern)

    def test_expected_command(self) -> None:
        self.assertEqual("python python/a.py", expected_command("python/a.py"))
        self.assertEqual("node js/a.mjs", expected_command("js/a.mjs"))
        self.assertEqual("bash curl/a.sh", expected_command("curl/a.sh"))
        with self.assertRaises(ValueError):
            expected_command("python/requirements.txt")

    def test_valid_sample(self) -> None:
        self.assertEqual([], run(sample(ENTRY_PY, ENTRY_JS)))

    def test_missing_entry_r6(self) -> None:
        problems = run(sample(ENTRY_PY))
        self.assertEqual(1, len(problems))
        self.assertIn("js/a.mjs has no README entry", problems[0])

    def test_missing_file_r4(self) -> None:
        gone = "- `python/gone.py`: gone. Run: `python python/gone.py`"
        problems = run(sample(ENTRY_PY, ENTRY_JS, gone))
        self.assertEqual(1, len(problems))
        self.assertIn("`python/gone.py` does not exist", problems[0])

    def test_wrong_command_r5(self) -> None:
        bad = "- `python/a.py`: shows a. Run: `python3 python/a.py`"
        problems = run(sample(bad, ENTRY_JS))
        self.assertEqual(1, len(problems))
        self.assertIn("command for python/a.py must be `python python/a.py`", problems[0])

    def test_malformed_r2(self) -> None:
        cases = [
            "- `js/a.mjs`: the same. Run: `node js/a.mjs` (Node 22)",
            "- `js/a.mjs`: the same, no run command",
            "- `python/a.py`: Run: `python python/a.py`",
        ]
        for bad in cases:
            entries = (bad, ENTRY_JS) if "python/a.py" in bad else (ENTRY_PY, bad)
            problems = run(sample(*entries), files=[])
            self.assertEqual(1, len(problems), bad)
            self.assertIn("README line", problems[0])
            self.assertIn("not in the form", problems[0])

    def test_path_outside_table_r2(self) -> None:
        req = "- `python/requirements.txt`: pinned packages. Run: `pip install -r python/requirements.txt`"
        problems = run(sample(ENTRY_PY, ENTRY_JS, req), missing=())
        self.assertEqual(1, len(problems))
        self.assertIn("README line 11", problems[0])
        self.assertIn("not in the form", problems[0])

    def test_duplicate_r7(self) -> None:
        problems = run(sample(ENTRY_PY, ENTRY_PY, ENTRY_JS))
        self.assertEqual(1, len(problems))
        self.assertIn("second entry for python/a.py", problems[0])

    def test_outside_section_r3(self) -> None:
        text = sample(ENTRY_PY) + ENTRY_JS + "\n"
        problems = run(text)
        self.assertEqual(1, len(problems))
        self.assertIn("outside the ## Examples section", problems[0])

    def test_heading_count_r1(self) -> None:
        text = sample(ENTRY_PY, ENTRY_JS)
        for bad in (text.replace("## Examples", "## Other"), text + "\n## Examples\n"):
            problems = run(bad)
            self.assertTrue(any("exactly one" in p for p in problems), problems)

    def test_backticks_and_colon_in_description(self) -> None:
        entry = "- `python/a.py`: runs `curl` then: prints. Run: `python python/a.py`"
        self.assertEqual([], run(sample(entry, ENTRY_JS)))

    def test_new_file_without_entry_r6(self) -> None:
        problems = run(sample(ENTRY_PY, ENTRY_JS), files=[*SAMPLE_FILES, "python/foo.py"])
        self.assertEqual(["python/foo.py has no README entry (R-4)"], problems)


GUARD = (
    "- `litellm-guardrail/`: a LiteLLM proxy guardrail that protects every request before the model "
    "and restores the answer. Needs Python 3.11+. See [litellm-guardrail/README.md](litellm-guardrail/README.md)."
)


def dir_run(text: str, missing: tuple[str, ...] = ()) -> list[str]:
    return check_dir_entries(text, lambda p: p not in missing)


class DirEntriesTest(unittest.TestCase):
    def test_real_readme(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        problems = check_dir_entries(text, lambda p: (ROOT / p).is_file())
        self.assertEqual([], problems, "\n".join(problems))

    def test_sample_passes_both(self) -> None:
        text = sample(ENTRY_PY, ENTRY_JS, GUARD)
        self.assertEqual([], run(text))
        self.assertEqual([], dir_run(text))

    def test_missing_entry(self) -> None:
        self.assertEqual(1, len(dir_run(sample(ENTRY_PY, ENTRY_JS))))

    def test_duplicate_entry(self) -> None:
        problems = dir_run(sample(ENTRY_PY, GUARD, GUARD))
        self.assertEqual(1, len(problems))
        self.assertIn("exactly one", problems[0])

    def test_after_licence(self) -> None:
        text = sample(ENTRY_PY) + GUARD + "\n"
        problems = dir_run(text)
        self.assertEqual(1, len(problems))
        self.assertIn("exactly one", problems[0])

    def test_link_missing(self) -> None:
        bad = GUARD.replace("[litellm-guardrail/README.md](litellm-guardrail/README.md)", "the README")
        problems = dir_run(sample(ENTRY_PY, bad))
        self.assertEqual(1, len(problems))
        self.assertIn("must link", problems[0])

    def test_target_missing(self) -> None:
        problems = dir_run(sample(ENTRY_PY, GUARD), missing=("litellm-guardrail/README.md",))
        self.assertEqual(1, len(problems))
        self.assertIn("does not exist", problems[0])

    def test_run_command(self) -> None:
        problems = dir_run(sample(ENTRY_PY, GUARD + " Run: `litellm`"))
        self.assertEqual(1, len(problems))
        self.assertIn("Run:", problems[0])

    def test_em_dash(self) -> None:
        problems = dir_run(sample(ENTRY_PY, GUARD.replace("answer.", "answer \u2014 always.")))
        self.assertEqual(1, len(problems))
        self.assertIn("em dash", problems[0])

    def test_berriai(self) -> None:
        problems = dir_run(sample(ENTRY_PY, GUARD + " Upstream: BerriAI."))
        self.assertEqual(1, len(problems))
        self.assertIn("BerriAI", problems[0])


if __name__ == "__main__":
    unittest.main()
