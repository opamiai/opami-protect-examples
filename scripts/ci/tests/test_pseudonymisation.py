"""Every example and the README must say placeholders are pseudonymisation (TS-8, R-8). Stdlib only."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

GLOBS = (("python/*.py", "#"), ("js/*.mjs", "//"), ("curl/*.sh", "#"))

README_PHRASE_A = "placeholders are pseudonymisation, not anonymity"
README_PHRASE_B = (
    "Anything the model misses stays in the text, and the rest of the text can still identify a person."
)


def has_warning(lines: list[str], prefix: str) -> bool:
    head = lines[:5]
    comments = [ln.strip() for ln in head if ln.strip().startswith(prefix)]
    word = any("pseudonymisation" in c.lower() for c in comments)
    return word and "not anonymity" in "\n".join(head).lower()


def readme_has_warning(text: str) -> bool:
    if text.count(README_PHRASE_A) != 1 or text.count(README_PHRASE_B) != 1:
        return False
    first_heading = len(text)
    pos = 0
    for line in text.splitlines(keepends=True):
        if line.startswith("## "):
            first_heading = pos
            break
        pos += len(line)
    return text.index(README_PHRASE_A) < first_heading and text.index(README_PHRASE_B) < first_heading


def example_files() -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    for pattern, prefix in GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file():
                found.append((path, prefix))
    return found


class ExamplesWarningTest(unittest.TestCase):
    def test_e1_every_example_has_warning(self) -> None:
        for path, prefix in example_files():
            name = path.relative_to(ROOT).as_posix()
            with self.subTest(file=name):
                try:
                    text = path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    self.fail(f"{name} is not valid UTF-8")
                self.assertTrue(
                    has_warning(text.splitlines(), prefix),
                    f"{name}: pseudonymisation must be in a comment within the first five lines (R-8)",
                )

    def test_e2_readme_has_warning(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue(readme_has_warning(text))

    def test_e3_each_glob_matches(self) -> None:
        for pattern, _ in GLOBS:
            with self.subTest(glob=pattern):
                self.assertTrue([p for p in ROOT.glob(pattern) if p.is_file()], f"{pattern} matches no file")


class SelfCheckTest(unittest.TestCase):
    def test_warning_on_line_six(self) -> None:
        lines = ["# a"] * 5 + ["# Fakes are pseudonymisation, not anonymity"]
        self.assertFalse(has_warning(lines, "#"))

    def test_string_literal_only(self) -> None:
        lines = ['print("pseudonymisation, not anonymity")']
        self.assertFalse(has_warning(lines, "#"))

    def test_hash_comment(self) -> None:
        self.assertTrue(has_warning(["# Fakes are pseudonymisation, not anonymity"], "#"))

    def test_slash_comment(self) -> None:
        self.assertTrue(has_warning(["// Placeholders are pseudonymisation, not anonymity"], "//"))

    def test_wrong_prefix(self) -> None:
        self.assertFalse(has_warning(["# Fakes are pseudonymisation, not anonymity"], "//"))

    def test_word_without_not_anonymity(self) -> None:
        lines = ["# a", "# this is pseudonymisation", "x = 1"]
        self.assertFalse(has_warning(lines, "#"))

    def test_readme_under_heading(self) -> None:
        text = f"intro\n\n## Heading\n\n{README_PHRASE_A}. {README_PHRASE_B}\n"
        self.assertFalse(readme_has_warning(text))

    def test_readme_twice(self) -> None:
        warn = f"Warning: {README_PHRASE_A}. {README_PHRASE_B}\n"
        self.assertFalse(readme_has_warning(f"intro\n\n{warn}\n{warn}\n## H\n"))

    def test_readme_in_intro(self) -> None:
        text = f"intro\n\nWarning: {README_PHRASE_A}. {README_PHRASE_B}\n\n## H\n"
        self.assertTrue(readme_has_warning(text))


if __name__ == "__main__":
    unittest.main()
