"""Checks that the root pyproject.toml stays tooling-only (R-37, TS-37)."""

import re
import sys
import unittest
from pathlib import Path
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib

ROOT = Path(__file__).resolve().parents[3]
BANNED = ("opami-protect", "requests", "openai", "anthropic", "litellm", "langchain")


class PyprojectTest(unittest.TestCase):
    data: dict[str, Any]

    def setUp(self) -> None:
        if sys.version_info >= (3, 11):
            self.data = tomllib.loads((ROOT / "pyproject.toml").read_text())
        else:
            self.skipTest("tomllib needs Python 3.11+")

    def test_no_project_dependencies(self) -> None:
        self.assertEqual(self.data["project"]["dependencies"], [])

    def test_no_build_system(self) -> None:
        self.assertNotIn("build-system", self.data)

    def test_uv_package_false(self) -> None:
        self.assertIs(self.data["tool"]["uv"]["package"], False)

    def test_dev_group_is_pinned_tools(self) -> None:
        dev = self.data["dependency-groups"]["dev"]
        self.assertEqual(len(dev), 3)
        names = []
        for entry in dev:
            match = re.fullmatch(r"([A-Za-z0-9_.-]+)==[A-Za-z0-9_.!+-]+", entry)
            self.assertIsNotNone(match, entry)
            assert match is not None
            names.append(match.group(1))
        self.assertEqual(sorted(names), ["mypy", "pytest", "ruff"])

    def test_no_banned_dependencies(self) -> None:
        entries = list(self.data["project"]["dependencies"])
        entries += self.data["dependency-groups"]["dev"]
        for entry in entries:
            self.assertFalse(entry.lower().startswith(BANNED), entry)

    def test_no_root_package_json(self) -> None:
        self.assertFalse((ROOT / "package.json").exists())
