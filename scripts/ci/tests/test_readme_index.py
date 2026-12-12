"""README has one question-to-example index between the warning and ## Install (TS-66, P-104). Stdlib only."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

WARNING = "**Warning: placeholders are pseudonymisation, not anonymity.**"
HEADING = "## Which example answers your question"
INSTALL = "## Install"
REQUIRED = ("python/rag.py", "js/mcp-client.mjs")
PATH_RE = re.compile(r"`((?:python|js|curl)/[^`\s]+)`")


def section_of(text: str) -> str:
    lines = text.splitlines()
    start = lines.index(HEADING) + 1
    end = len(lines)
    for i in range(start, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    return "\n".join(lines[start:end])


def check_index(text: str, root: Path = ROOT) -> list[str]:
    lines = text.splitlines()
    heads = [i for i, ln in enumerate(lines) if ln == HEADING]
    if len(heads) != 1:
        return [f"README.md: expected exactly one '{HEADING}' section, found {len(heads)} (P-104)"]
    problems: list[str] = []
    warning = next((i for i, ln in enumerate(lines) if ln.startswith(WARNING)), -1)
    install = next((i for i, ln in enumerate(lines) if ln == INSTALL), -1)
    if not (0 <= warning < heads[0] < install):
        problems.append("README.md: the index must sit after the warning and before ## Install (P-104)")
    body = section_of(text)
    paths = PATH_RE.findall(body)
    for path in paths:
        if not (root / path).exists():
            problems.append(f"README.md: the index names `{path}`, which does not exist (P-104)")
    for need in REQUIRED:
        if need not in paths:
            problems.append(f"README.md: the index does not name `{need}` (P-104)")
    return problems


GOOD = f"""# t

intro

{WARNING}

{HEADING}

- Question: `python/rag.py`, `js/mcp-client.mjs`.

{INSTALL}
"""


class ReadmeIndexTest(unittest.TestCase):
    def test_readme(self) -> None:
        self.assertEqual(check_index((ROOT / "README.md").read_text(encoding="utf-8")), [])

    def _root(self) -> Path:
        import tempfile

        d = Path(tempfile.mkdtemp())
        for rel in REQUIRED:
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text("")
        return d

    def test_self_good(self) -> None:
        self.assertEqual(check_index(GOOD, self._root()), [])

    def test_self_missing_section(self) -> None:
        self.assertTrue(check_index(GOOD.replace(HEADING, "## Other"), self._root()))

    def test_self_wrong_position(self) -> None:
        bad = GOOD.replace(INSTALL, "").replace(WARNING, WARNING + "\n\n" + INSTALL, 1)
        self.assertTrue(any("after the warning" in p for p in check_index(bad, self._root())))

    def test_self_missing_path(self) -> None:
        root = self._root()
        (root / "js/mcp-client.mjs").unlink()
        self.assertTrue(any("does not exist" in p for p in check_index(GOOD, root)))

    def test_self_missing_required(self) -> None:
        self.assertTrue(check_index(GOOD.replace("`js/mcp-client.mjs`", "`python/rag.py`"), self._root()))


if __name__ == "__main__":
    unittest.main()
