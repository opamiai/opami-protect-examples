"""README opens with a short intro: the four steps and where to read more (TS-40, R-40). Stdlib only."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

WARNING = "**Warning: placeholders are pseudonymisation, not anonymity.**"
DOCS = "https://console.opami.ai/docs"
STEPS = ("send text", "get badges back", "call your model", "put real details back")
MAX_LINES = 8


def check_intro(text: str) -> list[str]:
    problems: list[str] = []
    if "work in progress" in text.lower():
        problems.append('README.md: "Work in progress" must not appear (R-40)')

    lines = text.splitlines()
    warning = next((i for i, ln in enumerate(lines) if ln.startswith(WARNING)), -1)
    if warning < 0:
        problems.append("README.md: no pseudonymisation warning line, so the intro cannot be found (R-40)")
        return problems

    intro_lines = lines[1:warning]
    while intro_lines and not intro_lines[0].strip():
        intro_lines.pop(0)
    while intro_lines and not intro_lines[-1].strip():
        intro_lines.pop()
    if not intro_lines:
        problems.append("README.md: the intro above the warning is empty (R-40)")
        return problems

    if len(intro_lines) > MAX_LINES:
        problems.append(f"README.md: the intro is {len(intro_lines)} lines; keep it to {MAX_LINES} or fewer (R-40)")

    intro = "\n".join(intro_lines)
    lowered = intro.lower()
    pos = 0
    for step in STEPS:
        found = lowered.find(step, pos)
        if found < 0:
            if step in lowered:
                problems.append(f'README.md: the intro has "{step}" out of order (R-40)')
            else:
                problems.append(f'README.md: the intro is missing the step "{step}" (R-40)')
        else:
            pos = found + len(step)

    if DOCS not in intro:
        problems.append(f"README.md: the intro is missing the docs link {DOCS} (R-40)")
    return problems


class ReadmeIntroTest(unittest.TestCase):
    def test_r1_readme_intro(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        problems = check_intro(text)
        self.assertEqual(problems, [], "\n".join(problems))


PARAS = [
    "These programs hide private data and put it back.",
    "The steps: 1. send text, 2. get badges back, 3. call your model, 4. put real details back.",
    "Start with python/raw_http.py.",
    f"Docs: <{DOCS}>.",
]


def sample(intro: str | None = None, warning: bool = True, extra: str = "") -> str:
    body = intro if intro is not None else "\n\n".join(PARAS)
    tail = f"\n\n{WARNING} More text.\n" if warning else "\n"
    return f"# t\n\n{body}{tail}\n## Examples\n{extra}"


class SelfCheckTest(unittest.TestCase):
    def test_1_valid(self) -> None:
        self.assertEqual(check_intro(sample()), [])

    def test_2_work_in_progress(self) -> None:
        text = sample(intro="\n\n".join(PARAS[:3] + [PARAS[3] + " Work in progress."]))
        self.assertEqual(check_intro(text), ['README.md: "Work in progress" must not appear (R-40)'])

    def test_3_no_warning(self) -> None:
        self.assertEqual(
            check_intro(sample(warning=False)),
            ["README.md: no pseudonymisation warning line, so the intro cannot be found (R-40)"],
        )

    def test_4_nine_lines(self) -> None:
        text = sample(intro="\n\n".join(PARAS) + "\n\nOne more paragraph.")
        self.assertEqual(
            check_intro(text),
            ["README.md: the intro is 9 lines; keep it to 8 or fewer (R-40)"],
        )

    def test_5_out_of_order(self) -> None:
        swapped = PARAS[1].replace("get badges back, 3. call your model", "call your model, 3. get badges back")
        text = sample(intro="\n\n".join([PARAS[0], swapped, *PARAS[2:]]))
        self.assertEqual(
            check_intro(text),
            ['README.md: the intro has "call your model" out of order (R-40)'],
        )

    def test_6_missing_step(self) -> None:
        missing = PARAS[1].replace("get badges back", "get placeholders back")
        text = sample(intro="\n\n".join([PARAS[0], missing, *PARAS[2:]]))
        self.assertEqual(
            check_intro(text),
            ['README.md: the intro is missing the step "get badges back" (R-40)'],
        )

    def test_7_docs_link_missing(self) -> None:
        text = sample(intro="\n\n".join(PARAS[:3] + ["Docs: elsewhere."]))
        self.assertEqual(
            check_intro(text),
            [f"README.md: the intro is missing the docs link {DOCS} (R-40)"],
        )

    def test_8_empty_intro(self) -> None:
        self.assertEqual(
            check_intro(f"# t\n\n{WARNING}\n"),
            ["README.md: the intro above the warning is empty (R-40)"],
        )


if __name__ == "__main__":
    unittest.main()
