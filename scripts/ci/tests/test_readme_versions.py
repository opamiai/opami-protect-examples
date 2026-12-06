"""README Install states the minimum Python and Node versions (TS-65, R-65, R-73). Stdlib only."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

HEADING = "## Install"
# token -> word the sentence must use to say what the version applies to
REQUIRED = {"3.10": "Python", "3.11": "LangChain", "22": "Node"}


def _has_token(prose: str, token: str) -> bool:
    return re.search(rf"(?<![\w.]){re.escape(token)}(?![\w]|\.\d)", prose) is not None


def check_install(text: str) -> list[str]:
    lines = text.splitlines()
    headings = [i for i, ln in enumerate(lines) if ln == HEADING]
    if len(headings) != 1:
        return [f"README.md: expected exactly one {HEADING} heading, found {len(headings)} (R-65)"]
    prose_lines: list[str] = []
    for ln in lines[headings[0] + 1 :]:
        if ln.startswith("```") or ln.startswith("## "):
            break
        prose_lines.append(ln)
    prose = "\n".join(prose_lines)
    problems: list[str] = []
    for token, word in REQUIRED.items():
        if not _has_token(prose, token):
            problems.append(f"README.md: {HEADING} prose before the first code block must mention {token} (R-65)")
        elif word not in prose:
            problems.append(f"README.md: {HEADING} must say that {token} applies to {word} (R-65)")
    if "guardrail" not in prose:
        problems.append("README.md: ## Install must say the LiteLLM guardrail needs 3.11+ (R-65, R-73)")
    return problems


class ReadmeVersionsTest(unittest.TestCase):
    def test_real_readme(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        problems = check_install(text)
        self.assertEqual(problems, [], "\n".join(problems))


OLD = "Needs Python 3.10+ (the LangChain example needs 3.11+) and Node 22+."
GOOD = "Needs Python 3.10+ (the LangChain example and the LiteLLM guardrail need 3.11+) and Node 22+."


def readme(prose: str) -> str:
    return f"# t\n\n{HEADING}\n\n{prose}\n\n```sh\ngit clone x\n```\n\n## Examples\n"


class SelfCheckTest(unittest.TestCase):
    def test_1_correct(self) -> None:
        self.assertEqual(check_install(readme(GOOD)), [])

    def test_2_no_heading(self) -> None:
        self.assertTrue(check_install(f"# t\n\n{GOOD}\n"))

    def test_3_two_headings(self) -> None:
        self.assertTrue(check_install(readme(GOOD) + f"\n{HEADING}\n\n{GOOD}\n"))

    def test_4_missing_each(self) -> None:
        for token in ("3.10", "3.11", "22"):
            problems = check_install(readme(GOOD.replace(token, "9")))
            self.assertTrue(any(token in p for p in problems), (token, problems))

    def test_5_lookalikes(self) -> None:
        bad = "Needs Python 3.100 (the LangChain example and guardrail need 3.110) and Node 220."
        self.assertEqual(len(check_install(readme(bad))), 3)

    def test_6_after_fence_does_not_count(self) -> None:
        text = f"# t\n\n{HEADING}\n\n```sh\nx\n```\n\n{GOOD}\n"
        self.assertEqual(len(check_install(text)), 4)

    def test_8_old_sentence_lacks_guardrail(self) -> None:
        self.assertEqual(
            check_install(readme(OLD)),
            ["README.md: ## Install must say the LiteLLM guardrail needs 3.11+ (R-65, R-73)"],
        )

    def test_7_no_raise(self) -> None:
        self.assertTrue(check_install(""))


if __name__ == "__main__":
    unittest.main()
