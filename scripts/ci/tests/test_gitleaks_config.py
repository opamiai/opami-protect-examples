"""The gitleaks config and the secret-scan job stay narrow (R-72, TS-72).

`.gitleaks.toml` may allowlist only the two curl argv canaries, each scoped
by path AND exact value (the old one also by commit), never a whole file or
directory. The `secret-scan` job in ci.yml installs one pinned gitleaks
release, checks its sha256, scans with `--redact` and prints only commit,
path and rule.

Static test: stdlib plus tomllib (tomli on Python 3.10, already locked as a
pytest dependency). The inline self-checks prove each check can fail.
"""

from __future__ import annotations

import copy
import re
import sys
import unittest
from pathlib import Path
from typing import Any, Dict, List

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / ".gitleaks.toml"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
IGNORE_FILE = ROOT / ".gitleaksignore"

CURL_TEST_PATH = "^scripts/ci/tests/test_curl_example\\.py$"
NEW_CANARY = "^canary-argv-key-7f3e$"
OLD_CANARY = "^sk-argv-canary-7f3e$"
OLD_CANARY_COMMIT = "5f10f8e36c8bee5925de66c703ba8b181ade617f"
ALLOWED_ENTRY_KEYS = {
    "description",
    "condition",
    "paths",
    "regexTarget",
    "regexes",
    "commits",
}
FORBIDDEN_KEYS = ("rules", "stopwords", "disabledRules")


def _find_keys(node: Any, names: tuple[str, ...], where: str = "") -> List[str]:
    """Every path at which one of `names` appears as a key, at any depth."""
    found: List[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{where}.{key}" if where else str(key)
            if key in names:
                found.append(here)
            found.extend(_find_keys(value, names, here))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(_find_keys(value, names, f"{where}[{index}]"))
    return found


def check_config(cfg: Dict[str, Any]) -> List[str]:
    """One problem per rule broken in a parsed `.gitleaks.toml`."""
    problems: List[str] = []

    extend = cfg.get("extend")
    if not isinstance(extend, dict) or extend.get("useDefault") is not True:
        problems.append("extend.useDefault must be true")
    elif set(extend) != {"useDefault"}:
        problems.append(
            f"extend has extra keys: {sorted(set(extend) - {'useDefault'})}"
        )

    if "allowlist" in cfg:
        problems.append(
            "legacy [allowlist] table is not allowed (it ORs paths and regexes)"
        )
    for where in _find_keys(cfg, FORBIDDEN_KEYS):
        problems.append(f"forbidden key: {where}")

    entries = cfg.get("allowlists")
    if not isinstance(entries, list) or len(entries) != 2:
        count = len(entries) if isinstance(entries, list) else 0
        problems.append(f"allowlists must have exactly 2 entries, has {count}")
        entries = entries if isinstance(entries, list) else []

    values: List[str] = []
    for index, entry in enumerate(entries):
        label = f"allowlists[{index}]"
        if not isinstance(entry, dict):
            problems.append(f"{label} is not a table")
            continue
        extra = set(entry) - ALLOWED_ENTRY_KEYS
        if extra:
            problems.append(f"{label} has keys that are not allowed: {sorted(extra)}")
        if entry.get("condition") != "AND":
            problems.append(f'{label}.condition must be "AND"')
        if entry.get("regexTarget") != "secret":
            problems.append(f'{label}.regexTarget must be "secret"')
        if entry.get("paths") != [CURL_TEST_PATH]:
            problems.append(f"{label}.paths must be exactly [{CURL_TEST_PATH!r}]")
        regexes = entry.get("regexes")
        if not isinstance(regexes, list) or len(regexes) != 1:
            problems.append(f"{label}.regexes must hold exactly one value")
            continue
        value = regexes[0]
        values.append(value)
        if value == NEW_CANARY and "commits" in entry:
            problems.append(
                f"{label}: the current canary must not be scoped by commits"
            )
        if value == OLD_CANARY and entry.get("commits") != [OLD_CANARY_COMMIT]:
            problems.append(
                f"{label}: the old canary must have commits == [{OLD_CANARY_COMMIT!r}]"
            )

    if sorted(values) != sorted([NEW_CANARY, OLD_CANARY]):
        problems.append(
            f"allowlisted values must be {{{NEW_CANARY!r}, {OLD_CANARY!r}}}, got {values}"
        )
    return problems


VERSION_LINE = re.compile(r'^\s*GITLEAKS_VERSION:\s*"8\.\d+\.\d+"\s*$', re.MULTILINE)
SHA_LINE = re.compile(r'^\s*GITLEAKS_SHA256:\s*"[0-9a-f]{64}"\s*$', re.MULTILINE)
JOB_LINE = re.compile(r"^  secret-scan:\s*$", re.MULTILINE)
VERBOSE = re.compile(r"(?:\s-v(?:\s|$)|--verbose)")


def check_workflow(text: str) -> List[str]:
    """One problem per rule broken in the ci.yml text."""
    problems: List[str] = []
    if not JOB_LINE.search(text):
        problems.append("no secret-scan job")
    if not VERSION_LINE.search(text):
        problems.append('no GITLEAKS_VERSION: "8.<n>.<n>" line')
    if not SHA_LINE.search(text):
        problems.append('no GITLEAKS_SHA256: "<64 lowercase hex>" line')
    if "sha256sum --check" not in text:
        problems.append("no sha256sum --check")
    if "gitleaks git --redact" not in text:
        problems.append("no gitleaks git --redact")
    if "--config .gitleaks.toml" not in text:
        problems.append("gitleaks does not use --config .gitleaks.toml")
    if "fetch-depth: 0" not in text:
        problems.append("checkout has no fetch-depth: 0")
    if "persist-credentials: false" not in text:
        problems.append("checkout has no persist-credentials: false")

    for forbidden in (
        "gitleaks/gitleaks-action",
        "GITLEAKS_LICENSE",
        "upload-artifact",
    ):
        if forbidden in text:
            problems.append(f"forbidden: {forbidden}")
    for number, line in enumerate(text.splitlines(), start=1):
        if "gitleaks" in line and VERBOSE.search(line):
            problems.append(f"line {number}: verbose gitleaks output")
        if "jq" in line and (".Secret" in line or ".Match" in line):
            problems.append(f"line {number}: jq prints the secret or match")
    return problems


def _load_config() -> Dict[str, Any]:
    with CONFIG.open("rb") as handle:
        return tomllib.load(handle)


class RepoFiles(unittest.TestCase):
    def test_repo_config_passes(self) -> None:
        self.assertEqual(check_config(_load_config()), [])

    def test_repo_workflow_passes(self) -> None:
        self.assertEqual(check_workflow(WORKFLOW.read_text(encoding="utf-8")), [])

    def test_no_gitleaksignore(self) -> None:
        self.assertFalse(
            IGNORE_FILE.exists(), ".gitleaksignore would bypass .gitleaks.toml"
        )


def _entry(cfg: Dict[str, Any], canary: str) -> Dict[str, Any]:
    for entry in cfg["allowlists"]:
        if entry["regexes"] == [canary]:
            found: Dict[str, Any] = entry
            return found
    raise AssertionError(f"no entry for {canary}")


class ConfigSelfChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.good = _load_config()

    def assertRejects(self, cfg: Dict[str, Any]) -> None:
        self.assertNotEqual(check_config(cfg), [])

    def test_good_copy_passes(self) -> None:
        self.assertEqual(check_config(copy.deepcopy(self.good)), [])

    def test_legacy_allowlist_table(self) -> None:
        text = CONFIG.read_text(encoding="utf-8")
        text += "\n[allowlist]\npaths = ['''^scripts/ci/tests/''']\n"
        self.assertRejects(tomllib.loads(text))

    def test_condition_or(self) -> None:
        cfg = copy.deepcopy(self.good)
        _entry(cfg, NEW_CANARY)["condition"] = "OR"
        self.assertRejects(cfg)

    def test_paths_without_regexes(self) -> None:
        cfg = copy.deepcopy(self.good)
        del _entry(cfg, NEW_CANARY)["regexes"]
        self.assertRejects(cfg)

    def test_directory_path(self) -> None:
        cfg = copy.deepcopy(self.good)
        _entry(cfg, NEW_CANARY)["paths"] = ["^scripts/ci/tests/"]
        self.assertRejects(cfg)

    def test_unanchored_regex(self) -> None:
        cfg = copy.deepcopy(self.good)
        _entry(cfg, NEW_CANARY)["regexes"] = ["canary-argv-key-7f3e"]
        self.assertRejects(cfg)

    def test_third_entry(self) -> None:
        cfg = copy.deepcopy(self.good)
        cfg["allowlists"].append(copy.deepcopy(_entry(cfg, NEW_CANARY)))
        self.assertRejects(cfg)

    def test_old_canary_without_commits(self) -> None:
        cfg = copy.deepcopy(self.good)
        del _entry(cfg, OLD_CANARY)["commits"]
        self.assertRejects(cfg)

    def test_short_sha_in_commits(self) -> None:
        cfg = copy.deepcopy(self.good)
        _entry(cfg, OLD_CANARY)["commits"] = ["5f10f8e"]
        self.assertRejects(cfg)

    def test_commits_on_new_canary(self) -> None:
        cfg = copy.deepcopy(self.good)
        _entry(cfg, NEW_CANARY)["commits"] = [OLD_CANARY_COMMIT]
        self.assertRejects(cfg)

    def test_stopwords(self) -> None:
        cfg = copy.deepcopy(self.good)
        _entry(cfg, NEW_CANARY)["stopwords"] = ["canary"]
        self.assertRejects(cfg)
        cfg = copy.deepcopy(self.good)
        cfg["stopwords"] = ["canary"]
        self.assertRejects(cfg)

    def test_use_default_false(self) -> None:
        cfg = copy.deepcopy(self.good)
        cfg["extend"]["useDefault"] = False
        self.assertRejects(cfg)


class WorkflowSelfChecks(unittest.TestCase):
    def setUp(self) -> None:
        self.good = WORKFLOW.read_text(encoding="utf-8")
        self.sha = SHA_LINE.search(self.good)
        assert self.sha is not None

    def assertRejects(self, text: str) -> None:
        self.assertNotEqual(text, self.good, "the mutation did not change the text")
        self.assertNotEqual(check_workflow(text), [])

    def test_gitleaks_action(self) -> None:
        self.assertRejects(
            self.good
            + "      - uses: gitleaks/gitleaks-action@"
            + "a" * 40
            + " # v2.3.9\n"
        )

    def test_no_sha256_check(self) -> None:
        self.assertRejects(self.good.replace("sha256sum --check", "sha256sum"))

    def test_short_hash(self) -> None:
        line = self.sha.group(0) if self.sha else ""
        short = re.sub(r'"([0-9a-f]{64})"', lambda m: f'"{m.group(1)[:40]}"', line)
        self.assertRejects(self.good.replace(line, short))

    def test_uppercase_hash(self) -> None:
        line = self.sha.group(0) if self.sha else ""
        upper = re.sub(r'"([0-9a-f]{64})"', lambda m: f'"{m.group(1).upper()}"', line)
        self.assertRejects(self.good.replace(line, upper))

    def test_upload_artifact(self) -> None:
        step = (
            "      - uses: actions/upload-artifact@" + "b" * 40 + " # v4.0.0\n"
            "        with:\n          path: ${{ runner.temp }}/gitleaks.json\n"
        )
        self.assertRejects(self.good + step)

    def test_jq_prints_secret(self) -> None:
        self.assertRejects(self.good.replace(r"\(.RuleID)", r"\(.RuleID) \(.Secret)"))

    def test_verbose_gitleaks(self) -> None:
        self.assertRejects(
            self.good.replace("gitleaks git --redact", "gitleaks git -v --redact")
        )


if __name__ == "__main__":
    unittest.main()
