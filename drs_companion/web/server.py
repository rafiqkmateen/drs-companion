"""The local web server for the page (stdlib only, 127.0.0.1, one token).

Every request needs the per-launch token (header ``X-DRS-Token``, or
``?t=`` for the page, its static files and pictures). A wrong Host or any
foreign Origin is refused, there are no CORS headers, only a fixed list of
static files is served, and request bodies are size-limited.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from drs_companion.logic import requirements

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "static")
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
}
MAX_BODY = 64 * 1024


def new_token():
    """Return a fresh random token for this launch."""
    return secrets.token_urlsafe(24)


def _blocked(controller):
    """True while the controller says DRS may not be used (never raises)."""
    try:
        return getattr(controller, "blocked", False) is True
    except Exception:  # noqa: BLE001 - doubt: the controller decides
        return False


class CompanionServer(ThreadingHTTPServer):
    """Holds the controller, token and last-seen time for the handler."""

    daemon_threads = True

    def __init__(self, controller, token=None, static_dir=STATIC_DIR,
                 port=0):
        """Set up the server."""
        super().__init__(("127.0.0.1", port), Handler)
        self.controller = controller
        self.token = token or new_token()
        self.static_dir = static_dir
        self.last_seen = time.monotonic()
        self.rescue = None  # the stuck-DRS helper (rescue.py), if started
        # Set once the page has been sent a state reply that carries the
        # helper's details (any reply when there is no helper): from then
        # on a DRS call that hangs can no longer leave the page blank.
        self.page_ready = threading.Event()

    @property
    def port(self):
        """Return or do port."""
        return self.server_address[1]

    @property
    def url(self):
        """The page address with its token."""
        return "http://127.0.0.1:%d/?t=%s" % (self.port, self.token)

    def allowed_hosts(self):
        """Return or do allowed hosts."""
        return {"127.0.0.1:%d" % self.port, "localhost:%d" % self.port}

    def rescue_info(self):
        """The helper's {"port", "token"} for the page, or None."""
        try:
            return self.rescue.info() if self.rescue is not None else None
        except Exception:  # noqa: BLE001 - no helper; the page goes on
            return None

    def start(self):
        """Serve on a background thread; return the thread."""
        thread = threading.Thread(target=self.serve_forever, daemon=True,
                                  name="web-server")
        thread.start()
        return thread


class Handler(BaseHTTPRequestHandler):
    """Answers the page's requests."""

    server_version = "DRSCompanion"
    sys_version = ""

    def log_message(self, format, *args):  # noqa: A002 - quiet console
        """Return or do log message."""
        pass

    # ----- checks ---------------------------------------------------------

    def _checked(self, allow_query):
        server = self.server
        if self.headers.get("Host", "") not in server.allowed_hosts():
            self._send(403, b"Wrong host.", "text/plain")
            return None
        origin = self.headers.get("Origin")
        if origin is not None and origin not in {
                "http://" + h for h in server.allowed_hosts()}:
            self._send(403, b"Foreign origin.", "text/plain")
            return None
        parts = urlsplit(self.path)
        given = self.headers.get("X-DRS-Token", "")
        if not given and allow_query:
            given = parse_qs(parts.query).get("t", [""])[0]
        if not hmac.compare_digest(given.encode(), server.token.encode()):
            self._send(403, b"Missing or wrong token.", "text/plain")
            return None
        server.last_seen = time.monotonic()
        return parts.path

    def _send(self, code, body, kind, cache=False):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "private, max-age=3600" if cache
                         else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, data):
        self._send(code, json.dumps(data).encode("utf-8"),
                   "application/json; charset=utf-8")

    # ----- verbs ----------------------------------------------------------

    def do_GET(self):  # noqa: N802
        """Answer a GET request."""
        path = urlsplit(self.path).path
        is_page = path in STATIC_FILES or path.startswith("/api/thumb/")
        path = self._checked(allow_query=is_page)
        if path is None:
            return
        if path in STATIC_FILES:
            name, kind = STATIC_FILES[path]
            try:
                with open(os.path.join(self.server.static_dir, name),
                          "rb") as handle:
                    body = handle.read()
            except OSError:
                self._send(404, b"Not found.", "text/plain")
                return
            self._send(200, body, kind)
        elif path == "/api/state":
            data = self.server.controller.state()
            info = self.server.rescue_info()
            if info:
                data = dict(data, rescue=info)
            ready = bool(info) or self.server.rescue is None
            self._json(200, data)
            if ready:  # only after the reply has been written
                self.server.page_ready.set()
        elif path.startswith("/api/thumb/"):
            data = None if _blocked(self.server.controller) else \
                self.server.controller.thumb(path[len("/api/thumb/"):])
            if data is None:
                self._send(404, b"Not found.", "text/plain")
            else:
                kind = "image/jpeg" if data[:2] == b"\xff\xd8" \
                    else "image/png"
                self._send(200, data, kind, cache=True)
        else:
            self._send(404, b"Not found.", "text/plain")

    def do_POST(self):  # noqa: N802
        """Answer a POST request."""
        path = self._checked(allow_query=False)
        if path is None:
            return
        if path != "/api/action":
            self._send(404, b"Not found.", "text/plain")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 < length <= MAX_BODY:
            if 0 < length <= 16 * MAX_BODY:
                self.rfile.read(length)  # drain so the reply is not reset
            self.close_connection = True
            self._send(413, b"Body missing or too large.", "text/plain")
            return
        try:
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            name = request["name"]
            args = request.get("args") or {}
            if not isinstance(args, dict):
                raise ValueError
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            self._json(400, {"ok": False, "error": "Bad request."})
            return
        if _blocked(self.server.controller) and \
                name not in requirements.BLOCKED_ALLOWED:
            # Refused here too, not only by the controller and the page.
            self._json(200, {"ok": False,
                             "error": requirements.BLOCKED_REFUSED_TEXT})
            return
        ok, error = self.server.controller.action(name, args)
        self._json(200, {"ok": ok, "error": error})

    def do_PUT(self):  # noqa: N802
        """Answer a PUT request."""
        self._send(405, b"Not allowed.", "text/plain")

    do_DELETE = do_PATCH = do_OPTIONS = do_PUT
