"""CI routing hook (TS-27 part 2). Stdlib only. Does nothing unless OPAMI_CI_MOCK_URL is set.

Rewrites `https://api-protect.opami.ai` URLs to the mock for `requests`, so
python/raw_http.py runs unchanged. Prints nothing.
"""

import os

ORIGIN = "https://api-protect.opami.ai"


def rewrite_url(url: str, mock: str) -> str:
    if url == ORIGIN or (url.startswith(ORIGIN) and url[len(ORIGIN)] in "/?#"):
        return mock.rstrip("/") + url[len(ORIGIN) :]
    return url


def _install() -> None:
    mock = os.environ.get("OPAMI_CI_MOCK_URL")
    if not mock:
        return
    try:
        import requests
    except Exception:
        return
    original = requests.Session.send

    def send(self, request, **kwargs):  # type: ignore[no-untyped-def]
        request.url = rewrite_url(request.url, mock)
        return original(self, request, **kwargs)

    requests.Session.send = send


_install()
