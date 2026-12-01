"""README warns that placeholder numbers restart in each call (TS-36, R-36). Stdlib only."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

NOTE = "placeholder numbers restart in each call; restore each turn with its own map"
HEADING = "## Examples"


def check_note(text: str) -> list[str]:
    count = text.count(NOTE)
    if count == 0:
        return [f'README.md: missing the note "{NOTE}" (R-36)']
    problems: list[str] = []
    if count > 1:
        problems.append(f"README.md: the restart note appears {count} times; keep one (R-36)")

    lines = text.splitlines()
    headings = [i for i, ln in enumerate(lines) if ln == HEADING]
    start = end = -1
    if len(headings) == 1:
        start = headings[0]
        end = len(lines)
        for i in range(start + 1, len(lines)):
            if lines[i].startswith("## "):
                end = i
                break
    else:
        problems.append("README.md: no single ## Examples heading to hold the restart note (R-36)")

    for i, line in enumerate(lines):
        if NOTE not in line:
            continue
        n = i + 1
        if start >= 0 and not (start < i < end):
            problems.append(f"README.md:{n}: the restart note must be in the ## Examples section (R-36)")
        if line.startswith("- "):
            problems.append(f"README.md:{n}: the restart note must be a plain paragraph, not a list item (R-36)")
    return problems


class ReadmeRestartNoteTest(unittest.TestCase):
    def test_r1_readme_has_note(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        problems = check_note(text)
        self.assertEqual(problems, [], "\n".join(problems))


LINE = f"**Note:** {NOTE}."
INTRO = "Run each command from the `examples` folder, after the install steps above."
ENTRY = "- `python/detect.py`: shows it. Run: `python python/detect.py`"


def readme(*examples_body: str, before: str = "", after: str = "## Licence\n\nMIT\n") -> str:
    return f"# t\n\n{before}{HEADING}\n\n" + "\n".join(examples_body) + f"\n\n{after}"


class SelfCheckTest(unittest.TestCase):
    def assert_problem(self, text: str, fragment: str) -> list[str]:
        problems = check_note(text)
        self.assertTrue(problems, "expected a problem")
        self.assertTrue(any(fragment in p for p in problems), problems)
        for p in problems:
            self.assertTrue(p.startswith("README.md"), p)
            self.assertIn("R-36", p)
        return problems

    def test_1_missing(self) -> None:
        self.assertEqual(len(self.assert_problem(readme(INTRO, "", ENTRY), "missing the note")), 1)

    def test_2_split(self) -> None:
        split = LINE.replace("in each call", "in each\ncall")
        self.assert_problem(readme(INTRO, "", split, "", ENTRY), "missing the note")

    def test_3_drift(self) -> None:
        for bad in (
            LINE.replace("restart", "reset"),
            LINE.replace("placeholder", "Placeholder"),
            LINE.replace(";", ","),
        ):
            self.assert_problem(readme(INTRO, "", bad, "", ENTRY), "missing the note")

    def test_4_twice(self) -> None:
        self.assert_problem(readme(INTRO, "", LINE, "", LINE, "", ENTRY), "appears 2 times")

    def test_5_above_heading(self) -> None:
        self.assert_problem(readme(INTRO, "", ENTRY, before=LINE + "\n\n"), "README.md:3:")

    def test_6_under_licence(self) -> None:
        self.assert_problem(
            readme(INTRO, "", ENTRY, after=f"## Licence\n\n{LINE}\n"), "must be in the ## Examples section"
        )

    def test_7_heading_count(self) -> None:
        none = f"# t\n\n{LINE}\n"
        two = f"# t\n\n{HEADING}\n\n{LINE}\n\n{HEADING}\n"
        self.assert_problem(none, "no single ## Examples heading")
        self.assert_problem(two, "no single ## Examples heading")

    def test_8_bullet(self) -> None:
        self.assert_problem(readme(INTRO, "", "- " + LINE, "", ENTRY), "plain paragraph")

    def test_9_correct(self) -> None:
        self.assertEqual(check_note(readme(INTRO, "", LINE, "", ENTRY)), [])

    def test_10_no_raise(self) -> None:
        self.assertTrue(check_note(""))
        self.assertTrue(check_note("no newline at all"))


if __name__ == "__main__":
    unittest.main()
