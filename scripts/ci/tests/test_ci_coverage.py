"""Every example file is run in ci.yml with its README command, or is deferred (R-28, TS-28). Stdlib only."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ".github/workflows/ci.yml"

# Same globs and commands as test_readme_entries.py.
GLOBS = ("python/*.py", "js/*.mjs", "curl/*.sh")

REASON = "imports the opami-protect SDK, which is not published yet (R-28)"
DEFERRED: dict[str, str] = {
    path: REASON
    for path in (
        "python/detect.py",
        "python/openai_roundtrip.py",
        "python/claude_roundtrip.py",
        "python/litellm_roundtrip.py",
        "python/langchain_roundtrip.py",
        "python/exclude.py",
        "python/replace.py",
        "python/retry.py",
        "python/errors.py",
        "js/detect.mjs",
        "js/openai-roundtrip.mjs",
        "js/claude-roundtrip.mjs",
        "js/langchain-roundtrip.mjs",
        "js/exclude.mjs",
        "js/replace.mjs",
        "js/retry.mjs",
        "js/errors.mjs",
    )
}

RUN_RE = re.compile(
    r"(?:^|\s)(?:bash )?scripts/ci/run_example\.sh (?:answer|json-lines \d+) "
    r"(?P<cmd>(?:python|node|bash) \S+)\s*$"
)
JOB_RE = re.compile(r"^  [A-Za-z0-9_-]+:\s*$")
FORBIDDEN = ("npm ci", "npm install", "pip install -r")
CURL_CMD = "bash curl/detect.sh"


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


def run_commands(text: str) -> list[str]:
    cmds = []
    for line in text.splitlines():
        m = RUN_RE.search(line)
        if m:
            cmds.append(m.group("cmd"))
    return cmds


def split_jobs(text: str) -> dict[str, list[str]]:
    jobs: dict[str, list[str]] = {}
    in_jobs = False
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("jobs:"):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        if JOB_RE.match(line):
            current = jobs.setdefault(line.strip().rstrip(":"), [])
        elif current is not None:
            current.append(line)
    return jobs


def check_coverage(text: str, files: list[str], deferred: dict[str, str]) -> list[str]:
    problems: list[str] = []
    cmds = run_commands(text)
    for path in files:
        runs = expected_command(path) in cmds
        if not runs and path not in deferred:
            problems.append(f"{path} has no CI run and is not deferred (R-28)")
        if runs and path in deferred:
            problems.append(f"{path} is deferred but also run in CI: remove it from DEFERRED")
    for path in deferred:
        if path not in files:
            problems.append(f"{path} is in DEFERRED but is not an example file: remove the stale entry")
    known = {expected_command(p) for p in files}
    for cmd in cmds:
        if cmd not in known:
            problems.append(f"ci.yml runs `{cmd}`, which is not an existing example file")
    return problems


def check_matrix(text: str) -> list[str]:
    problems: list[str] = []
    lines = {ln.strip() for ln in text.splitlines()}
    for want in ('python-version: ["3.10", "3.14"]', "node-version: [22, 24, 26]"):
        if want not in lines:
            problems.append(f"ci.yml lacks the line `{want}`")
    n = run_commands(text).count(CURL_CMD)
    if n != 1:
        problems.append(f"`{CURL_CMD}` must be run exactly once in ci.yml, found {n}")
    return problems


def check_forbidden(text: str) -> list[str]:
    return [f"ci.yml contains `{bad}`" for bad in FORBIDDEN if bad in text]


def check_job_order(text: str) -> list[str]:
    problems: list[str] = []
    for name, lines in split_jobs(text).items():
        def first(token: str) -> int | None:
            for i, ln in enumerate(lines):
                if token in ln:
                    return i
            return None

        checkout = first("actions/checkout")
        block = first("scripts/ci/block_hosts.sh")
        if checkout is None:
            problems.append(f"job {name}: no actions/checkout")
            continue
        if block is None:
            problems.append(f"job {name}: no scripts/ci/block_hosts.sh step")
            continue
        if checkout > block:
            problems.append(f"job {name}: actions/checkout must come before block_hosts.sh")
        for token in ("run_example.sh", "uv run pytest", "setup-"):
            i = first(token)
            if i is not None and i < block:
                problems.append(f"job {name}: `{token}` comes before block_hosts.sh")
        starts = [i for i in (first("run_example.sh"), first("uv run pytest"), first("setup-")) if i is not None]
        if starts and checkout > min(starts):
            problems.append(f"job {name}: actions/checkout must be first")
    return problems


def check_all(text: str, files: list[str], deferred: dict[str, str]) -> list[str]:
    return (
        check_coverage(text, files, deferred)
        + check_matrix(text)
        + check_forbidden(text)
        + check_job_order(text)
    )


JOB_HEAD = "    steps:\n      - uses: actions/checkout@v7\n      - run: bash scripts/ci/block_hosts.sh\n"
SAMPLE = (
    "jobs:\n"
    "  py:\n    strategy:\n      matrix:\n        python-version: [\"3.10\", \"3.14\"]\n"
    + JOB_HEAD
    + "      - run: bash scripts/ci/run_example.sh answer python python/a.py\n"
    "  node:\n    strategy:\n      matrix:\n        node-version: [22, 24, 26]\n"
    + JOB_HEAD
    + "      - run: bash scripts/ci/run_example.sh answer node js/a.mjs\n"
    "  curl:\n"
    + JOB_HEAD
    + "      - run: |\n          bash scripts/ci/run_example.sh json-lines 2 bash curl/detect.sh\n"
)
FILES = ["python/a.py", "js/a.mjs", "curl/detect.sh", "python/sdk.py"]
DEF = {"python/sdk.py": REASON}


def run(text: str = SAMPLE, files: list[str] | None = None, deferred: dict[str, str] | None = None) -> list[str]:
    return check_all(text, FILES if files is None else files, DEF if deferred is None else deferred)


class CiCoverageRealRepoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.path = ROOT / WORKFLOW
        self.assertTrue(self.path.is_file(), f"{WORKFLOW} does not exist")
        self.text = self.path.read_text(encoding="utf-8")

    def test_c1_workflow_exists(self) -> None:
        self.assertTrue(self.path.is_file())

    def test_c2_c3_c4_coverage(self) -> None:
        problems = check_coverage(self.text, example_files(ROOT), DEFERRED)
        self.assertEqual([], problems, "\n".join(problems))

    def test_c5_matrix_and_curl_once(self) -> None:
        problems = check_matrix(self.text)
        self.assertEqual([], problems, "\n".join(problems))

    def test_c6_no_forbidden_commands(self) -> None:
        problems = check_forbidden(self.text)
        self.assertEqual([], problems, "\n".join(problems))

    def test_c7_block_hosts_first(self) -> None:
        jobs = split_jobs(self.text)
        self.assertEqual(
            {"contract-tests", "examples-python", "examples-node", "examples-curl"}, set(jobs)
        )
        problems = check_job_order(self.text)
        self.assertEqual([], problems, "\n".join(problems))

    def test_deferred_count(self) -> None:
        self.assertEqual(17, len(DEFERRED))
        self.assertEqual({REASON}, set(DEFERRED.values()))


class CiCoverageSelfCheckTest(unittest.TestCase):
    def test_valid_sample(self) -> None:
        self.assertEqual([], run())

    def one(self, problems: list[str], needle: str) -> None:
        self.assertEqual(1, len(problems), problems)
        self.assertIn(needle, problems[0])

    def test_missing_run(self) -> None:
        text = SAMPLE.replace("      - run: bash scripts/ci/run_example.sh answer node js/a.mjs\n", "")
        self.one(run(text), "js/a.mjs has no CI run and is not deferred")

    def test_run_and_deferred(self) -> None:
        self.one(run(deferred={**DEF, "python/a.py": REASON}), "python/a.py is deferred but also run in CI")

    def test_stale_deferred(self) -> None:
        self.one(run(deferred={**DEF, "python/gone.py": REASON}), "python/gone.py")

    def test_wrong_command(self) -> None:
        text = SAMPLE.replace("answer python python/a.py", "answer python3 python/a.py")
        problems = run(text)
        # python3 is not a recognised command, so the run line is not counted at all.
        self.one(problems, "python/a.py has no CI run and is not deferred")

    def test_missing_matrix_line(self) -> None:
        text = SAMPLE.replace("node-version: [22, 24, 26]", "node-version: [22, 24]")
        self.one(run(text), "node-version: [22, 24, 26]")

    def test_curl_twice(self) -> None:
        text = SAMPLE + "      - run: bash scripts/ci/run_example.sh json-lines 2 bash curl/detect.sh\n"
        self.one(run(text), "exactly once")

    def test_npm_ci(self) -> None:
        self.one(run(SAMPLE + "      - run: npm ci\n"), "npm ci")

    def test_block_after_run(self) -> None:
        bad = (
            "  late:\n    steps:\n      - uses: actions/checkout@v7\n"
            "      - run: bash scripts/ci/run_example.sh answer python python/a.py\n"
            "      - run: bash scripts/ci/block_hosts.sh\n"
        )
        self.one(run(SAMPLE.replace("  curl:\n", bad + "  curl:\n")), "job late: `run_example.sh` comes before block_hosts.sh")


if __name__ == "__main__":
    unittest.main()
