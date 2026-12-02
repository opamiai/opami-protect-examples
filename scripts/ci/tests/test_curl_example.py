"""Contract test for curl/detect.sh (R-35, TS-35, R-42, TS-42, R-43, TS-43). Stdlib only, local mock server."""

import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
CI = ROOT / "scripts" / "ci"
SCRIPT = ROOT / "curl" / "detect.sh"

TICKET = (
    "👋 Ana Silva from Lusomar says her tax number 123 456 789 is wrong on "
    "invoice 2041. She wrote from ana.silva@lusomar.example and wants "
    "Bruno Costa to call her. Ana also asked Marta Reis to join."
)
NASTY = 'say "hi"\nline two \\ $HOME `date` 👋'


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mock_mod = _load("opami_mock", CI / "mock" / "opami_mock.py")


_VAR = re.compile(r"\$\{?(TEXT|BODY|OPAMI_API_KEY)\b")
_CUTS = ("|", "$(", "<(", ";", "&&")


def argv_leaks(source: str) -> list[str]:
    """Uses of TEXT, BODY or OPAMI_API_KEY that could reach a program's argv (R-42)."""
    logical = source.replace("\\\n", " ").splitlines()
    leaks: list[str] = []
    for line in logical:
        if line.lstrip().startswith("#"):
            continue
        for m in _VAR.finditer(line):
            before = line[: m.start()]
            if re.search(r"<<<\s*\"?$", before):
                continue
            cut = max(before.rfind(c) + len(c) if c in before else 0 for c in _CUTS)
            segment = before[cut:].lstrip()
            if (
                segment.startswith(("printf ", ": "))
                or re.match(r'^[A-Za-z_][A-Za-z0-9_]*="?$', segment)
            ):
                continue
            leaks.append(line.strip())
    return leaks


class CurlExampleCase(unittest.TestCase):
    def setUp(self) -> None:
        missing = [t for t in ("curl", "jq") if shutil.which(t) is None]
        if missing:
            msg = "missing tools: " + ", ".join(missing)
            if os.environ.get("GITHUB_ACTIONS") == "true":
                self.fail(msg)
            self.skipTest(msg)

    def serve(self, server: HTTPServer) -> None:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def run_script(
        self, base: str, extra: dict[str, str] | None = None, path: str | None = None
    ) -> "subprocess.CompletedProcess[str]":
        env = {
            "PATH": path or str(CI / "bin") + os.pathsep + os.environ.get("PATH", ""),
            "OPAMI_API_KEY": "dummy",
            "OPAMI_CI_MOCK_URL": base,
            **(extra or {}),
        }
        return subprocess.run(
            ["bash", str(SCRIPT)],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )

    def mock(self) -> Any:
        server = mock_mod.make_server(0)
        self.serve(server)
        return server, "http://127.0.0.1:%d" % server.server_address[1]

    def test_k1_default_run(self) -> None:
        server, base = self.mock()
        proc = self.run_script(base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        bodies = [r["body"] for r in server.requests if r["path"] == "/v1/detect"]
        self.assertEqual(
            bodies,
            [
                {"model": "protect-v1", "text": TICKET},
                {"model": "protect-v1", "text": TICKET, "output": "placeholders"},
            ],
        )
        lines = proc.stdout.splitlines()
        second = json.loads(lines[1])
        self.assertIn("placeholder_text", second)
        self.assertIn("placeholders", second)

    def test_k2_awkward_text(self) -> None:
        server, base = self.mock()
        proc = self.run_script(base, {"TEXT": NASTY})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        bodies = [r["body"] for r in server.requests if r["path"] == "/v1/detect"]
        self.assertEqual(len(bodies), 2)
        for body in bodies:
            self.assertIsInstance(body, dict)
            self.assertEqual(body["text"], NASTY)

    def test_k3_error_stops_script(self) -> None:
        seen: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append(self.path)
                data = json.dumps(
                    {"error": {"code": "unauthorized", "message": "Invalid API key."}}
                ).encode()
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.serve(server)
        proc = self.run_script("http://127.0.0.1:%d" % server.server_address[1])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unauthorized", proc.stdout)
        self.assertEqual(len(seen), 1)

    def test_k4_missing_jq(self) -> None:
        server, base = self.mock()
        with tempfile.TemporaryDirectory() as tmp:
            for tool in ("bash", "curl"):
                found = shutil.which(tool)
                assert found
                os.symlink(found, os.path.join(tmp, tool))
            path = str(CI / "bin") + os.pathsep + tmp
            proc = self.run_script(base, path=path)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("needs jq", proc.stderr)
        self.assertEqual(len(server.requests), 0)

    def test_k5_static(self) -> None:
        text = SCRIPT.read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertLess(len(lines), 60)
        curls = [ln for ln in lines if re.search(r"(^|\|)\s*curl\s", ln)]
        self.assertEqual(len(curls), 2)
        for ln in curls:
            self.assertIn("--fail-with-body", ln)
            self.assertIn("--max-time 65", ln)
        self.assertEqual(text.count("--max-time 65"), 2)
        self.assertNotIn("--connect-timeout", text)
        self.assertNotIn("-m ", text)
        self.assertEqual(text.count("printf '%s' \"$TEXT\" | jq -Rsc"), 2)
        self.assertEqual(text.count("--data-binary @-"), 2)
        header = "-H @<(printf 'Authorization: Bearer %s' \"$OPAMI_API_KEY\")"
        self.assertEqual(text.count(header), 2)
        for banned in ("-d ", "--data ", "--arg"):
            self.assertNotIn(banned, text)
        comments = [ln for ln in lines if ln.lstrip().startswith("#")]
        self.assertTrue(any("needs jq" in ln for ln in comments))
        self.assertTrue(any("process list" in ln for ln in comments))
        self.assertFalse(any('\\"text\\"' in ln for ln in lines))

    def test_k6_argv_leaks(self) -> None:
        self.assertEqual(argv_leaks(SCRIPT.read_text(encoding="utf-8")), [])
        for bad in (
            "jq -nc --arg text \"$TEXT\" '.'",
            'curl -H "Authorization: Bearer $OPAMI_API_KEY" x',
            'curl -d "$BODY" x',
            'printf x | curl -d "$BODY" x',
            'X=$(jq -n --arg t "$TEXT")',
        ):
            self.assertNotEqual(argv_leaks(bad), [], bad)
        for good in (
            "printf '%s' \"$BODY\" | curl x",
            "-H @<(printf 'A %s' \"$OPAMI_API_KEY\")",
            'jq . <<< "$TEXT"',
            ': "${OPAMI_API_KEY:?x}"',
        ):
            self.assertEqual(argv_leaks(good), [], good)

    def test_k7_argv_log(self) -> None:
        key = "canary-argv-key-7f3e"
        text = 'argv canary 9b1d "q"\nline 2'
        records: list[dict[str, Any]] = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                records.append(
                    {
                        "path": self.path,
                        "body": json.loads(raw),
                        "authorization": self.headers.get("Authorization"),
                        "content_type": self.headers.get("Content-Type"),
                    }
                )
                data = b'{"detections":[]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.serve(server)
        base = "http://127.0.0.1:%d" % server.server_address[1]
        real_jq = shutil.which("jq")
        assert real_jq
        inherited = os.environ.get("PATH", "")
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "argv.log")
            shims = {
                "jq": 'exec "%s" "$@"' % real_jq,
                "curl": 'PATH="%s:%s" exec "%s" "$@"'
                % (CI / "bin", inherited, CI / "bin" / "curl"),
            }
            for name, action in shims.items():
                shim = os.path.join(tmp, name)
                with open(shim, "w", encoding="utf-8") as fh:
                    fh.write(
                        "#!/bin/bash\nprintf '%s\\0' \"$0\" \"$@\" >> \"$ARGV_LOG\"\n"
                        + action
                        + "\n"
                    )
                os.chmod(shim, 0o755)
            path = os.pathsep.join([tmp, str(CI / "bin"), inherited])
            proc = self.run_script(
                base,
                {"OPAMI_API_KEY": key, "TEXT": text, "ARGV_LOG": log},
                path=path,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            logged = Path(log).read_bytes()
        entries = logged.split(b"\0")
        self.assertGreaterEqual(sum(e.endswith(b"/jq") for e in entries), 2)
        self.assertGreaterEqual(sum(e.endswith(b"/curl") for e in entries), 2)
        self.assertNotIn(key.encode(), logged)
        self.assertNotIn(b"argv canary 9b1d", logged)
        self.assertEqual(len(records), 2)
        for rec in records:
            self.assertEqual(rec["path"], "/v1/detect")
            self.assertEqual(rec["body"]["text"], text)
            self.assertEqual(rec["body"]["model"], "protect-v1")
            self.assertEqual(rec["authorization"], "Bearer " + key)
            self.assertEqual(rec["content_type"], "application/json")
        self.assertNotIn("output", records[0]["body"])
        self.assertEqual(records[1]["body"]["output"], "placeholders")

    def test_k8_timeout_stops_script(self) -> None:
        sock = socket.create_server(("127.0.0.1", 0), backlog=4)
        self.addCleanup(sock.close)
        base = "http://127.0.0.1:%d" % sock.getsockname()[1]
        inherited = os.environ.get("PATH", "")
        with tempfile.TemporaryDirectory() as tmp:
            shim = os.path.join(tmp, "curl")
            body = (
                "#!/bin/bash\n"
                'echo call >> "%s/calls.log"\n'
                "args=()\n"
                "found=0\n"
                'while [ $# -gt 0 ]; do\n'
                '  if [ "$1" = "--max-time" ] && [ "${2-}" = "65" ]; then\n'
                "    found=1\n"
                "    args+=(--max-time 1)\n"
                "    shift 2\n"
                "  else\n"
                '    args+=("$1")\n'
                "    shift\n"
                "  fi\n"
                "done\n"
                "[ $found = 1 ] || exit 99\n"
                'PATH="%s:%s" exec "%s" "${args[@]}"\n'
            ) % (tmp, CI / "bin", inherited, CI / "bin" / "curl")
            with open(shim, "w", encoding="utf-8") as fh:
                fh.write(body)
            os.chmod(shim, 0o755)
            path = tmp + os.pathsep + str(CI / "bin") + os.pathsep + inherited
            proc = self.run_script(base, path=path)
            calls = Path(tmp, "calls.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(proc.returncode, 28, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertIn("timed out", proc.stderr.lower())
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
