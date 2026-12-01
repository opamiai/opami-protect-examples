"""Self-hosted CI jobs never run fork pull requests (T-75).

Every job on a self-hosted runner needs the fork guard, and no self-hosted job
may live in a workflow triggered by `pull_request_target` or `workflow_run`.
A job is self-hosted if its `runs-on` contains `self-hosted` or a label
starting with `opami-`, compared case-insensitively as GitHub does. A
`runs-on` holding an expression (`${{ ... }}`) fails closed: the check cannot
tell where it runs, so it must use literal labels.

Static test: stdlib only (no YAML library), reads workflow text. Comment-only
lines are dropped before parsing, keys may be quoted, and anything the small
parser cannot read fails closed: a `runs-on` key outside a block-style job, an
alias, escape or merge key in a job, or unreadable triggers. It passes when no
workflow exists. The fixtures prove the check can fail.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "workflows"

GUARD = (
    "(github.event_name != 'pull_request' && "
    "github.event_name != 'pull_request_target') || "
    "github.event.pull_request.head.repo.full_name == github.repository"
)
FORBIDDEN_TRIGGERS = {"pull_request_target", "workflow_run"}


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _strip(line: str) -> str:
    """Line without a trailing comment or trailing whitespace."""
    return re.sub(r"\s+#.*$", "", line).rstrip()


def _lines(text: str) -> List[str]:
    """Workflow lines without blank or comment-only lines.

    A comment line may sit at any indent, so leaving it in would end a block
    early or set the wrong key indent.
    """
    text = text.lstrip("﻿")
    return [
        _strip(x)
        for x in text.splitlines()
        if x.strip() and not x.strip().startswith("#")
    ]


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        quote, value = value[0], value[1:-1]
        if quote == "'":
            value = value.replace("''", "'")
    return value


# A block-mapping key: plain, "double" or 'single' quoted, then `:` followed by
# a space or the end of the line.
_KEY = re.compile(
    r"""^(?:-\s+)?(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)'|(?P<plain>[^\s"'\[{#][^#]*?))"""
    r"""\s*:(?:\s+(?P<value>.*))?$"""
)


def _key(line: str) -> Optional[Tuple[str, str]]:
    m = _KEY.match(line.strip())
    if not m:
        return None
    key = m.group("dq") if m.group("dq") is not None else m.group("sq")
    if key is None:
        key = m.group("plain")
    return key.strip(), (m.group("value") or "").strip()


def _empty(value: str) -> bool:
    """True if a key's inline value is empty or only an anchor or tag."""
    return all(t.startswith(("&", "!")) for t in value.split())


def _block(lines: List[str], start: int) -> Tuple[List[str], int]:
    """Value lines of the key on lines[start]: lines indented deeper, plus a
    block list at the same indent (`key:` then `- item`), which YAML allows.
    Returns (body, next index)."""
    base = _indent(lines[start])
    kv = _key(lines[start])
    same_indent_list = kv is not None and _empty(kv[1])
    i = start + 1
    while i < len(lines):
        ind = _indent(lines[i])
        s = lines[i].strip()
        if ind > base or (
            same_indent_list and ind == base and (s == "-" or s.startswith("- "))
        ):
            i += 1
        else:
            break
    return lines[start + 1 : i], i


def _balanced(text: str) -> bool:
    """Flow brackets are closed (quoted text ignored)."""
    depth, quote = 0, ""
    for c in text:
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
    return depth == 0 and not quote


def _flow_entries(text: str) -> List[str]:
    """Top-level entries of a flow list or mapping such as `[a, b]`."""
    inner = text.strip()[1:-1]
    out: List[str] = []
    depth, quote, cur = 0, "", ""
    for c in inner:
        if quote:
            if c == quote:
                quote = ""
        elif c in "'\"":
            quote = c
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
        elif c == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
            continue
        cur += c
    if cur.strip():
        out.append(cur.strip())
    return out


def _scalar(value: str, body: List[str]) -> str:
    """A key's scalar value: inline, quoted or plain multi-line, folded or
    literal. Every continuation line is kept, so `if: <guard>` followed by
    `|| true` on the next line is not read as the guard alone."""
    parts = [value] if value else []
    if parts and re.fullmatch(r"[|>][-+0-9]*", parts[0]):
        parts = []
    parts += [b.strip() for b in body]
    return _unquote(" ".join(parts))


def triggers(lines: List[str]) -> Optional[List[str]]:
    """Trigger names, or None if the `on` key is missing or unreadable."""
    for i, line in enumerate(lines):
        kv = _key(line)
        if _indent(line) != 0 or kv is None or kv[0] != "on":
            continue
        body, _ = _block(lines, i)
        value = kv[1]
        if value[:1] in ("[", "{"):
            value = " ".join([value] + [b.strip() for b in body])
            if not _balanced(value):
                return None
            entries = _flow_entries(value)
            if value.startswith("{"):
                keys = [_key(e + ("" if ":" in e else ":")) for e in entries]
                return [k[0].lower() for k in keys if k]
            return [_unquote(e).lower() for e in entries]
        if not _empty(value):
            return [_unquote(value).lower()]
        if not body:
            return []
        top = min(_indent(b) for b in body)
        names: List[str] = []
        for b in body:
            if _indent(b) != top:
                continue
            s = b.strip()
            if s == "-" or s.startswith("- "):
                names.append(_unquote(s[1:]).lower())
            else:
                kb = _key(b)
                names.append((kb[0] if kb else _unquote(s)).lower())
        return names
    return None


def jobs(lines: List[str]) -> Dict[str, Dict[str, object]]:
    """Jobs written in block style under a top-level `jobs:`."""
    found: Dict[str, Dict[str, object]] = {}
    for i, line in enumerate(lines):
        kv = _key(line)
        if _indent(line) == 0 and kv is not None and kv[0] == "jobs":
            if not _empty(kv[1]):
                return found  # flow-style jobs: left to the runs-on count
            body, _ = _block(lines, i)
            break
    else:
        return found
    if not body:
        return found
    job_indent = _indent(body[0])
    j = 0
    while j < len(body):
        kv = _key(body[j])
        if _indent(body[j]) == job_indent and kv is not None and _empty(kv[1]):
            jbody, nxt = _block(body, j)
            found[kv[0]] = _job_fields(jbody)
            j = nxt
        else:
            j += 1
    return found


def _job_fields(jbody: List[str]) -> Dict[str, object]:
    key_indent = _indent(jbody[0]) if jbody else 0
    fields: Dict[str, object] = {
        "runs_on_raw": "",
        "runs_on_keys": 0,
        "if": None,
        "merge": False,
    }
    for k, line in enumerate(jbody):
        kv = _key(line)
        if _indent(line) != key_indent or kv is None:
            continue
        key, value = kv
        body, _ = _block(jbody, k)
        if key == "runs-on":
            fields["runs_on_keys"] = int(fields["runs_on_keys"]) + 1  # type: ignore[call-overload]
            fields["runs_on_raw"] = " ".join([value] + [b.strip() for b in body])
        elif key == "if":
            fields["if"] = _scalar(value, body)
        elif key == "<<":
            fields["merge"] = True
    return fields


# Every `runs-on` key in the file, block or flow style, quoted or not.
_RUNS_ON_KEY = re.compile(r"""(?:^|[\s{,\[])["']?runs-on["']?\s*:""", re.I)


def runs_on_keys(lines: List[str]) -> int:
    return sum(len(_RUNS_ON_KEY.findall(x)) for x in lines)


def is_self_hosted(runs_on_raw: str) -> bool:
    # Any mention of `self-hosted` or an `opami-` label in runs-on counts,
    # in any letter case, since GitHub matches labels case-insensitively.
    return re.search(r"self-hosted|opami-", runs_on_raw, re.I) is not None


def _unreadable(runs_on_raw: str) -> bool:
    """runs-on the check cannot resolve: an expression, an alias, an escape
    sequence, or an unclosed flow collection."""
    return (
        "${{" in runs_on_raw
        or "\\" in runs_on_raw
        or re.search(r"(?:^|[\s\[{,:])\*", runs_on_raw) is not None
        or not _balanced(runs_on_raw)
    )


def _norm(expr: str) -> str:
    expr = expr.strip()
    m = re.fullmatch(r"\$\{\{(.*)\}\}", expr)
    if m:
        expr = m.group(1)
    return " ".join(expr.split())


def problems(text: str, name: str = "workflow") -> List[str]:
    lines = _lines(text)
    found: List[str] = []
    for line in lines:
        s = line.strip()
        if s == "?" or s.startswith(("? ", "- ? ")):
            found.append(f"{name}: explicit YAML key (?) is not supported")
            break
    trig = triggers(lines)
    bad_triggers = FORBIDDEN_TRIGGERS & set(trig or [])
    parsed = jobs(lines)
    attributed = sum(int(f["runs_on_keys"]) for f in parsed.values())  # type: ignore[call-overload]
    total = runs_on_keys(lines)
    if total > attributed:
        # Fail closed: a runs-on the parser did not tie to a block-style job
        # (flow-style job, odd indent, ...) may be self-hosted and unguarded.
        found.append(
            f"{name}: {total - attributed} runs-on key(s) not in a block-style "
            "job the check can read; write jobs in block style"
        )
    for job, fields in parsed.items():
        raw = fields["runs_on_raw"]
        assert isinstance(raw, str)
        if fields["merge"]:
            found.append(
                f"{name}: job {job!r} uses a YAML merge key (<<); write "
                "runs-on and if in the job itself"
            )
            continue
        if _unreadable(raw):
            # Fail closed: an expression or alias may resolve to a
            # self-hosted label.
            found.append(
                f"{name}: job {job!r}: cannot tell whether runs-on is "
                "self-hosted; use literal labels"
            )
            continue
        if not is_self_hosted(raw):
            continue
        if trig is None:
            found.append(
                f"{name}: self-hosted job {job!r} in a workflow whose "
                "triggers the check cannot read"
            )
        elif bad_triggers:
            found.append(
                f"{name}: self-hosted job {job!r} in a workflow triggered by "
                + ", ".join(sorted(bad_triggers))
            )
        cond = fields["if"]
        if not isinstance(cond, str) or _norm(cond) != _norm(GUARD):
            found.append(f"{name}: self-hosted job {job!r} lacks the fork guard")
    return found


def workflow_files() -> List[Path]:
    d = ROOT / ".github" / "workflows"
    if not d.is_dir():
        return []
    return sorted([*d.glob("*.yml"), *d.glob("*.yaml")])


class RepoWorkflowsTest(unittest.TestCase):
    def test_every_self_hosted_job_is_guarded(self) -> None:
        found: List[str] = []
        for f in workflow_files():
            found += problems(f.read_text(encoding="utf-8"), f.name)
        self.assertEqual(found, [])


class CheckCanFailTest(unittest.TestCase):
    def fixture(self, name: str) -> List[str]:
        return problems((FIXTURES / name).read_text(encoding="utf-8"), name)

    def test_guarded_self_hosted_job_passes(self) -> None:
        self.assertEqual(self.fixture("guarded.yml"), [])

    def test_hosted_job_needs_no_guard(self) -> None:
        self.assertEqual(self.fixture("hosted.yml"), [])

    def test_unguarded_self_hosted_job_fails(self) -> None:
        self.assertEqual(len(self.fixture("unguarded.yml")), 1)

    def test_opami_label_counts_as_self_hosted(self) -> None:
        self.assertEqual(len(self.fixture("unguarded_opami_label.yml")), 1)

    def test_wrong_guard_fails(self) -> None:
        self.assertEqual(len(self.fixture("wrong_guard.yml")), 1)

    def test_pull_request_target_rejects_even_guarded_job(self) -> None:
        self.assertEqual(len(self.fixture("target_guarded.yml")), 1)

    def test_workflow_run_rejects_even_guarded_job(self) -> None:
        self.assertEqual(len(self.fixture("workflow_run_guarded.yml")), 1)

    def test_flow_mapping_labels_count(self) -> None:
        self.assertEqual(len(self.fixture("unguarded_flow_mapping.yml")), 1)

    def test_guarded_flow_mapping_passes(self) -> None:
        self.assertEqual(self.fixture("guarded_flow_mapping.yml"), [])

    def test_labels_match_case_insensitively(self) -> None:
        self.assertEqual(len(self.fixture("unguarded_mixed_case.yml")), 2)

    def test_expression_in_runs_on_fails_closed(self) -> None:
        found = self.fixture("expression_runs_on.yml")
        self.assertEqual(len(found), 1)
        self.assertIn("cannot tell whether runs-on is self-hosted", found[0])

    def test_comment_lines_do_not_end_a_block(self) -> None:
        # Column-0 comments inside `jobs:` and inside a job body.
        self.assertEqual(len(self.fixture("comment_in_jobs.yml")), 2)

    def test_comment_in_on_does_not_hide_a_trigger(self) -> None:
        found = self.fixture("comment_in_on.yml")
        self.assertEqual(len(found), 1)
        self.assertIn("pull_request_target", found[0])

    def test_comment_indent_does_not_set_key_indent(self) -> None:
        self.assertEqual(len(self.fixture("comment_indent_job.yml")), 1)

    def test_comment_indent_in_on_does_not_hide_a_trigger(self) -> None:
        found = self.fixture("comment_indent_on.yml")
        self.assertEqual(len(found), 1)
        self.assertIn("workflow_run", found[0])

    def test_quoted_keys_are_read(self) -> None:
        self.assertEqual(len(self.fixture("quoted_keys.yml")), 2)

    def test_guarded_quoted_keys_pass(self) -> None:
        self.assertEqual(self.fixture("guarded_quoted_keys.yml"), [])

    def test_flow_style_job_fails_closed(self) -> None:
        found = self.fixture("flow_style_job.yml")
        self.assertEqual(len(found), 1)
        self.assertIn("not in a block-style job", found[0])

    def test_same_indent_runs_on_list_counts(self) -> None:
        self.assertEqual(len(self.fixture("same_indent_list.yml")), 1)

    def test_guard_continued_on_next_line_fails(self) -> None:
        self.assertEqual(len(self.fixture("guard_or_true.yml")), 1)

    def test_comments_and_opami_step_text_pass(self) -> None:
        # Comments everywhere and `opami-` in step text cause no false failure.
        self.assertEqual(self.fixture("guarded_with_comments.yml"), [])

    def test_no_workflow_passes(self) -> None:
        self.assertEqual(problems(""), [])


if __name__ == "__main__":
    unittest.main()
