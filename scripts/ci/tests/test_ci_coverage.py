"""Every example file is run in ci.yml with its README command, or is deferred (R-48, TS-48; nothing is deferred now). Stdlib only."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ".github/workflows/ci.yml"

# Same globs and commands as test_readme_entries.py.
GLOBS = ("python/*.py", "js/*.mjs", "curl/*.sh")

DEFERRED: dict[str, str] = {}

RUN_RE = re.compile(
    r"(?:^|\s)(?:bash )?scripts/ci/run_example\.sh (?:answer|json-lines \d+) "
    r"(?P<cmd>(?:python|node|bash) \S+)\s*$"
)
JOB_RE = re.compile(r"^  [A-Za-z0-9_-]+:\s*$")
NPM_CI = "npm ci --prefix js"
PIP_INSTALL = "python -m pip install -r python/requirements.txt"
RAW_HTTP_RUN = "node js/raw-http.mjs"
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


def _cmd_lines(lines: list[str], token: str) -> list[str]:
    out = []
    for ln in lines:
        s = ln.strip()
        if s.startswith("- "):
            s = s[2:].strip()
        if s.startswith("run:"):
            s = s[4:].strip()
        if token in s:
            out.append(s)
    return out


def check_installs(text: str) -> list[str]:
    problems: list[str] = []
    jobs = split_jobs(text)
    pip_jobs = 0
    npm_total = 0
    for name, lines in jobs.items():
        if any("npm install" in ln for ln in lines):
            problems.append(f"job {name}: contains `npm install`")
        npm = _cmd_lines(lines, "npm ci")
        for s in npm:
            if s != NPM_CI:
                problems.append(f"job {name}: `{s}` must be exactly `{NPM_CI}`")
        if npm and name != "examples-node":
            problems.append(f"job {name}: `npm ci` belongs only in examples-node")
        if name == "examples-node":
            npm_total += len(npm)
            if npm:
                raw = next((i for i, ln in enumerate(lines) if "run_example.sh" in ln and RAW_HTTP_RUN in ln), None)
                ci = next(i for i, ln in enumerate(lines) if "npm ci" in ln)
                if raw is None or ci < raw:
                    problems.append(f"job {name}: `{NPM_CI}` must come after the `{RAW_HTTP_RUN}` run")
        pip = _cmd_lines(lines, "pip install -r")
        for s in pip:
            if s != PIP_INSTALL:
                problems.append(f"job {name}: `{s}` must be exactly `{PIP_INSTALL}`")
        if pip:
            if name == "examples-python":
                pip_jobs += 1
            else:
                problems.append(f"job {name}: `pip install -r` belongs only in examples-python")
    if npm_total != 1:
        problems.append(f"`{NPM_CI}` must appear exactly once, in examples-node, found {npm_total}")
    if pip_jobs == 0:
        problems.append(f"examples-python has no `{PIP_INSTALL}` line")
    return problems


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
        + check_installs(text)
        + check_job_order(text)
    )


JOB_HEAD = "    steps:\n      - uses: actions/checkout@v7\n      - run: bash scripts/ci/block_hosts.sh\n"
SAMPLE = (
    "jobs:\n"
    "  examples-python:\n    strategy:\n      matrix:\n        python-version: [\"3.10\", \"3.14\"]\n"
    + JOB_HEAD
    + f"      - run: {PIP_INSTALL}\n"
    + "      - run: bash scripts/ci/run_example.sh answer python python/a.py\n"
    "  examples-node:\n    strategy:\n      matrix:\n        node-version: [22, 24, 26]\n"
    + JOB_HEAD
    + "      - run: bash scripts/ci/run_example.sh answer node js/raw-http.mjs\n"
    + f"      - run: {NPM_CI}\n"
    + "      - run: bash scripts/ci/run_example.sh answer node js/a.mjs\n"
    "  curl:\n"
    + JOB_HEAD
    + "      - run: |\n          bash scripts/ci/run_example.sh json-lines 2 bash curl/detect.sh\n"
)
FILES = ["python/a.py", "js/raw-http.mjs", "js/a.mjs", "curl/detect.sh", "python/sdk.py"]
REASON = "self-check sample only"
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

    def test_c6_install_rules(self) -> None:
        problems = check_installs(self.text)
        self.assertEqual([], problems, "\n".join(problems))

    def test_c7_block_hosts_first(self) -> None:
        jobs = split_jobs(self.text)
        self.assertEqual(
            {
                "contract-tests",
                "examples-python",
                "examples-node",
                "examples-curl",
                "litellm-guardrail",
                "secret-scan",
            },
            set(jobs),
        )
        problems = check_job_order(self.text)
        self.assertEqual([], problems, "\n".join(problems))

    def test_nothing_deferred(self) -> None:
        self.assertEqual({}, DEFERRED)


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

    def test_npm_install(self) -> None:
        self.one(run(SAMPLE + "      - run: npm install --prefix js\n"), "npm install")

    def test_npm_ci_without_prefix(self) -> None:
        text = SAMPLE.replace(f"run: {NPM_CI}", "run: npm ci")
        self.one(run(text), "must be exactly")

    def test_npm_ci_before_raw_http(self) -> None:
        raw = "      - run: bash scripts/ci/run_example.sh answer node js/raw-http.mjs\n"
        ci = f"      - run: {NPM_CI}\n"
        self.one(run(SAMPLE.replace(raw + ci, ci + raw)), "must come after")

    def test_npm_ci_in_other_job(self) -> None:
        text = SAMPLE.replace("  curl:\n" + JOB_HEAD, "  curl:\n" + JOB_HEAD + f"      - run: {NPM_CI}\n")
        problems = run(text)
        self.one(problems, "belongs only in examples-node")

    def test_pip_other_file(self) -> None:
        text = SAMPLE.replace("requirements.txt", "other.txt")
        self.one(run(text), "must be exactly")

    def test_pip_in_non_python_job(self) -> None:
        text = SAMPLE.replace("  curl:\n" + JOB_HEAD, "  curl:\n" + JOB_HEAD + f"      - run: {PIP_INSTALL}\n")
        self.one(run(text), "belongs only in examples-python")

    def test_block_after_run(self) -> None:
        bad = (
            "  late:\n    steps:\n      - uses: actions/checkout@v7\n"
            "      - run: bash scripts/ci/run_example.sh answer python python/a.py\n"
            "      - run: bash scripts/ci/block_hosts.sh\n"
        )
        self.one(run(SAMPLE.replace("  curl:\n", bad + "  curl:\n")), "job late: `run_example.sh` comes before block_hosts.sh")


if __name__ == "__main__":
    unittest.main()
