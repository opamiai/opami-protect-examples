"""The live-check docs give the portable command and no machine-specific notes (R-74). No network."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "live_separator_check.py"
COMMAND = "cd litellm-guardrail && OPAMI_API_KEY=... uv run --locked python scripts/live_separator_check.py [--record]"
BANNED = ["rosetta", "arch -arm64", "uname -m", "aarch64-apple-darwin", "x86_64", "cryptography", ".venv"]


def _texts() -> dict[str, str]:
    doc = ast.get_docstring(ast.parse(SCRIPT.read_text(encoding="utf-8")))
    assert doc
    return {"README.md": (ROOT / "README.md").read_text(encoding="utf-8"), "docstring": doc}


def test_portable_command_everywhere():
    for name, text in _texts().items():
        assert COMMAND in text, name


def test_no_machine_specific_notes():
    for name, text in _texts().items():
        low = text.lower()
        for term in BANNED:
            assert term not in low, f"{name}: {term}"


def test_still_says_manual_20_calls():
    for name, text in _texts().items():
        assert "20 " in text and "calls" in text, name
        assert "not part of the tests" in text, name
