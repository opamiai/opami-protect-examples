"""README says where to get the Opami key and how to set it (TS-47, R-47). Stdlib only."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

CONSOLE = "https://console.opami.ai"
EXPORT = "export OPAMI_API_KEY="
HEADING = "## Examples"
ANCHOR_END = "after the install steps above."
OPENAI = "OPENAI_API_KEY"
ANTHROPIC = "ANTHROPIC_API_KEY"

P_R1 = "README.md: no single ## Examples heading to hold the key paragraph (R-47)"
P_R2 = "README.md: ## Examples does not say where to get the key (https://console.opami.ai) (R-47)"
P_R3 = "README.md: ## Examples does not show how to set the key (export OPAMI_API_KEY=) (R-47)"
P_R5_NONE = (
    'README.md: ## Examples has no line ending "after the install steps above." '
    "to put the key paragraph after (R-47)"
)


def p_r4(n: int) -> str:
    return f"README.md:{n}: the key paragraph must be a plain paragraph, not a list item (R-47)"


def p_r5(n: int) -> str:
    return (
        f'README.md:{n}: the key paragraph must be the first paragraph right after the '
        '"after the install steps above." line (R-47)'
    )


def p_r6_names(n: int) -> str:
    return f"README.md:{n}: the key paragraph must also name OPENAI_API_KEY and ANTHROPIC_API_KEY (R-47)"


def p_r6_order(n: int) -> str:
    return (
        f"README.md:{n}: the key paragraph must say where to get and set the Opami key "
        "before the OPENAI_API_KEY and ANTHROPIC_API_KEY sentence (R-47)"
    )


def check_key(text: str) -> list[str]:
    lines = text.splitlines()
    headings = [i for i, ln in enumerate(lines) if ln == HEADING]
    if len(headings) != 1:
        return [P_R1]
    start = headings[0] + 1
    end = len(lines)
    for i in range(start, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    section = lines[start:end]
    body = "\n".join(section)

    problems: list[str] = []
    if CONSOLE not in body:
        problems.append(P_R2)
    if EXPORT not in body:
        problems.append(P_R3)
    for i in range(start, end):
        if EXPORT in lines[i] and lines[i].startswith("- "):
            problems.append(p_r4(i + 1))
    if problems:
        return problems

    anchor = -1
    for i in range(start, end):
        if lines[i].rstrip().endswith(ANCHOR_END):
            anchor = i
            break
    if anchor < 0:
        return [P_R5_NONE]
    key = -1
    for i in range(anchor + 1, end):
        if lines[i].strip():
            key = i
            break
    if key < 0 or EXPORT not in lines[key]:
        return [p_r5(anchor + 1)]

    line = lines[key]
    n = key + 1
    openai_pos = line.find(OPENAI)
    anthropic_pos = line.find(ANTHROPIC)
    if openai_pos < 0 or anthropic_pos < 0:
        return [p_r6_names(n)]
    console_pos = line.find(CONSOLE)
    export_pos = line.find(EXPORT)
    first_vendor = min(openai_pos, anthropic_pos)
    if console_pos < 0 or console_pos > first_vendor or export_pos > first_vendor:
        return [p_r6_order(n)]
    return []


class ReadmeKeyTest(unittest.TestCase):
    def test_r1_readme_has_key(self) -> None:
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        problems = check_key(text)
        self.assertEqual(problems, [], "\n".join(problems))


INTRO = "Run each command from the `examples` folder, after the install steps above."
INTRO_ROOT = "Run each command from the repo root, after the install steps above."
KEY = (
    "Create an Opami API key in the console at <https://console.opami.ai>, then set it in your "
    'shell: `export OPAMI_API_KEY="opk_..."`. The OpenAI, LiteLLM and LangChain examples also '
    "need `OPENAI_API_KEY`; the Claude examples need `ANTHROPIC_API_KEY`. Keys come only from "
    "the environment; local `.env` files are git-ignored and are not read by the examples."
)
NOTE_LINE = "**Note:** placeholder numbers restart in each call; restore each turn with its own map."
ENTRY = "- `python/detect.py`: shows it. Run: `python python/detect.py`"


def readme(*examples_body: str, before: str = "", after: str = "## Licence\n\nMIT\n") -> str:
    return f"# t\n\n{before}{HEADING}\n\n" + "\n".join(examples_body) + f"\n\n{after}"


def good(intro: str = INTRO) -> str:
    return readme(intro, "", KEY, "", NOTE_LINE, "", ENTRY)


class SelfCheckTest(unittest.TestCase):
    def test_1_correct(self) -> None:
        self.assertEqual(check_key(good()), [])

    def test_2_no_console(self) -> None:
        key = KEY.replace(CONSOLE, "the console")
        self.assertEqual(check_key(readme(INTRO, "", key, "", NOTE_LINE, "", ENTRY)), [P_R2])

    def test_3_no_export(self) -> None:
        key = KEY.replace(EXPORT, "OPAMI_API_KEY=")
        self.assertEqual(check_key(readme(INTRO, "", key, "", NOTE_LINE, "", ENTRY)), [P_R3])

    def test_4_outside_section(self) -> None:
        above = readme(INTRO, "", NOTE_LINE, "", ENTRY, before=KEY + "\n\n")
        under = readme(INTRO, "", NOTE_LINE, "", ENTRY, after=f"## Licence\n\n{KEY}\n")
        for text in (above, under):
            self.assertEqual(check_key(text), [P_R2, P_R3])

    def test_5_heading_count(self) -> None:
        none = f"# t\n\n{KEY}\n"
        two = f"# t\n\n{HEADING}\n\n{KEY}\n\n{HEADING}\n"
        self.assertEqual(check_key(none), [P_R1])
        self.assertEqual(check_key(two), [P_R1])

    def test_6_bullet(self) -> None:
        text = readme(INTRO, "", "- " + KEY, "", NOTE_LINE, "", ENTRY)
        self.assertEqual(check_key(text), [p_r4(7)])

    def test_7_no_raise(self) -> None:
        self.assertTrue(check_key(""))
        self.assertTrue(check_key("no newline at all"))

    def test_8_not_right_after(self) -> None:
        after_note = readme(INTRO, "", NOTE_LINE, "", KEY, "", ENTRY)
        above_anchor = readme(KEY, "", INTRO, "", NOTE_LINE, "", ENTRY)
        self.assertEqual(check_key(after_note), [p_r5(5)])
        self.assertEqual(check_key(above_anchor), [p_r5(7)])

    def test_9_no_anchor(self) -> None:
        self.assertEqual(check_key(readme(KEY, "", NOTE_LINE, "", ENTRY)), [P_R5_NONE])

    def test_10_wrong_order(self) -> None:
        head, tail = KEY.split(". The OpenAI", 1)
        vendors, rest = ("The OpenAI" + tail).split(". Keys come", 1)
        swapped = f"{vendors}. Keys come{rest} {head}."
        self.assertLess(swapped.find(OPENAI), swapped.find(CONSOLE))
        text = readme(INTRO, "", swapped, "", NOTE_LINE, "", ENTRY)
        self.assertEqual(check_key(text), [p_r6_order(7)])

    def test_11_missing_name(self) -> None:
        no_claude = KEY.replace("; the Claude examples need `ANTHROPIC_API_KEY`", "")
        no_openai = KEY.replace("`OPENAI_API_KEY`", "`OPENAI_KEY`")
        self.assertNotEqual(no_claude, KEY)
        self.assertNotEqual(no_openai, KEY)
        for key in (no_claude, no_openai):
            text = readme(INTRO, "", key, "", NOTE_LINE, "", ENTRY)
            self.assertEqual(check_key(text), [p_r6_names(7)])

    def test_12_repo_root_wording(self) -> None:
        self.assertEqual(check_key(good(INTRO_ROOT)), [])


if __name__ == "__main__":
    unittest.main()
