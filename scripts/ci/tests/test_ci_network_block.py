"""Checks the CI network block, the dummy keys and that workflows hold no secrets."""

import os
import socket
import unittest
from pathlib import Path

HOSTS = [
    "api-protect.opami.ai",
    "api.openai.com",
    "api.anthropic.com",
    "api.smith.langchain.com",
]
KEYS = ["OPAMI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"]
LOOPBACK = {"127.0.0.1", "::1"}
ROOT = Path(__file__).resolve().parents[3]

IN_CI = os.environ.get("GITHUB_ACTIONS") == "true"


@unittest.skipUnless(IN_CI, "runs only in GitHub Actions")
class CiEnvironmentTest(unittest.TestCase):
    def test_hosts_resolve_to_loopback_only(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                infos = socket.getaddrinfo(host, 443)
                addrs = {str(i[4][0]) for i in infos}
                self.assertTrue(addrs)
                self.assertTrue(addrs <= LOOPBACK, addrs)

    def test_hosts_refuse_connections(self) -> None:
        for host in HOSTS:
            with self.subTest(host=host):
                with self.assertRaises(OSError):
                    socket.create_connection((host, 443), timeout=5).close()

    def test_keys_are_dummy(self) -> None:
        for key in KEYS:
            with self.subTest(key=key):
                value = os.environ.get(key)
                self.assertTrue(value is None or value == "dummy", key)


class WorkflowSecretsTest(unittest.TestCase):
    def test_no_secrets_in_workflows(self) -> None:
        folder = ROOT / ".github" / "workflows"
        if not folder.is_dir():
            return
        for path in folder.rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
                self.assertNotIn("secrets.", text, str(path))


if __name__ == "__main__":
    unittest.main()
