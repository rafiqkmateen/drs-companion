"""Ask once per start whether a newer DRS Companion is out (inform only).

Wired only by a real start (never tests, ``--demo``, ``--check`` or the
rescue helper). One GET to GitHub's "latest release" address, with no
query and nothing about the person, a 5 second timeout and the reply read
up to 1 MB. Redirects are not followed. Every failure is silent; the
answer is only a version number. Nothing is downloaded or installed, and
the notice links to the fixed RELEASES_PAGE, never an address from the
reply.
"""

from __future__ import annotations

import json
import threading
import urllib.request

RELEASES_API = (
    "https://api.github.com/repos/rafiqkmateen/drs-companion/releases/latest")
RELEASES_PAGE = "https://github.com/rafiqkmateen/drs-companion/releases/latest"
USER_AGENT = "DRS-Companion"
TIMEOUT_SECONDS = 5
MAX_REPLY_BYTES = 1024 * 1024


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect: only the one fixed address is asked."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Return None, so a redirect ends the request as a failure."""
        return None


def _open(request, timeout=TIMEOUT_SECONDS):
    """Open ``request`` with redirects refused."""
    return urllib.request.build_opener(_NoRedirect).open(request,
                                                         timeout=timeout)


def fetch_latest_tag(open_url=None):
    """Return the newest release's tag text, or None on any failure.

    ``open_url(request, timeout=...)`` replaces the real opener in tests.
    """
    request = urllib.request.Request(
        RELEASES_API, method="GET",
        headers={"User-Agent": USER_AGENT,
                 "Accept": "application/vnd.github+json"})
    try:
        with (open_url or _open)(request, timeout=TIMEOUT_SECONDS) as reply:
            if getattr(reply, "status", None) != 200:
                return None
            body = reply.read(MAX_REPLY_BYTES + 1)
        if len(body) > MAX_REPLY_BYTES:
            return None
        data = json.loads(body.decode("utf-8"))
    except Exception:  # noqa: BLE001 - no internet, 404, bad reply: silent
        return None
    tag = data.get("tag_name") if isinstance(data, dict) else None
    return tag if isinstance(tag, str) else None


def check_in_background(fetch, post):
    """Run ``fetch()`` on its own thread and ``post`` its answer.

    The thread is a daemon and never waited for, so it can delay neither
    the start nor the close. A fetch that raises posts None.
    """
    def work():
        try:
            answer = fetch()
        except Exception:  # noqa: BLE001 - silent, like every failure
            answer = None
        post(answer)
    thread = threading.Thread(target=work, daemon=True, name="newer-check")
    thread.start()
    return thread
