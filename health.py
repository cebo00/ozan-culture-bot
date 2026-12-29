from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic
from urllib.parse import urlsplit

from culture import miniapp

_last_poll = None
_channel = "checking"
_profile = "checking"
_automatic = "checking"
_app_channel = "checking"
_channel_posts = "checking"
_weekly_status = {"film": "none", "top3": "disabled"}
_special_poster = "checking"
_discussion_permission = "checking"
_discussion_status = "none"
_posters = 0
_aphorisms = 0
_poster_cache = (0, 0)
_visuals = {"art": 0, "architecture": 0, "world_culture": 0, "flags": 0, "animals": 0}
_poster_retries = {"rate": 0, "image": 0, "telegram": 0}
_archive = ("checking", 0, 0, "checking", 0, 0)


def record_archive(state, total, older, intake, scanned, target):
    global _archive
    if state in {"idle", "running", "admin_required", "paused", "done", "exhausted"}:
        _archive = (state, int(total), int(older), intake, int(scanned), int(target))


def record_profile(ready):
    global _profile
    _profile = "ready" if ready else "pending"


def record_channel(ready):
    global _channel
    _channel = "ready" if ready else "unavailable"


def record_app_channel(state):
    global _app_channel
    if state in {"ready", "admin_required", "unavailable", "unconfigured"}:
        _app_channel = state


def record_automatic(enabled):
    global _automatic
    _automatic = "on" if enabled else "off"


def record_channel_posts(state):
    global _channel_posts
    _channel_posts = state


def record_discussion_permission(state):
    global _discussion_permission
    if state in {"ready", "disabled", "admin_required", "unavailable"}:
        _discussion_permission = state


def record_discussion_status(day, state):
    global _discussion_status
    from datetime import date
    if state in {"ready", "sending", "done", "unknown"}:
        try:
            _discussion_status = f"{date.fromisoformat(day).isoformat()}; {state}"
        except ValueError:
            pass


def record_special_poster(state):
    global _special_poster
    if state in ("ready","retry"):
        _special_poster = state


def record_weekly_status(kind, day, state):
    if kind == "film" and state in {"ready", "sending", "photo_sent", "done", "skipped", "unknown"}:
        # Values are generated from fixed Baku ISO-date slot keys.
        from datetime import date
        try:
            day = date.fromisoformat(day).isoformat()
        except ValueError:
            return
        _weekly_status[kind] = f"{day}; {state}"


def record_posters(count):
    global _posters
    _posters = int(count)


def record_aphorisms(count):
    global _aphorisms
    _aphorisms = int(count)


def record_visuals(counts):
    for category in _visuals:
        _visuals[category] = int(counts.get(category, 0))


def record_poster_cache(ready, total):
    global _poster_cache
    _poster_cache = (int(ready), int(total))


def record_poster_retry(kind):
    if kind in _poster_retries:
        _poster_retries[kind] += 1


def record_poll():
    global _last_poll
    _last_poll = monotonic()


class Health(BaseHTTPRequestHandler):
    def do_HEAD(self):
        if miniapp.get(self, urlsplit(self.path).path, head=True):
            return False
        ok = self.path in ("/", "/health")
        self.send_response(200 if ok else 404)
        if ok:
            # A 200 response alone only confirms that the web server started.
            recent = _last_poll is not None and monotonic() - _last_poll < 60
            state, total, older, intake, scanned, target = _archive
            self.send_header("X-Culture-Target", str(target))
            self.send_header("X-Culture-Scanned", str(scanned))
            self.send_header("X-Culture-Intake", intake)
            self.send_header("X-Culture-Archive", state)
            self.send_header("X-Culture-Tracks", str(total))
            self.send_header("X-Culture-Older", str(older))
            self.send_header("X-Culture-Music", _channel)
            self.send_header("X-Culture-Profile", _profile)
            self.send_header("X-Culture-App-Channel", _app_channel)
            self.send_header("X-Culture-Auto", _automatic)
            self.send_header("X-Culture-Posters", str(_posters))
            self.send_header("X-Culture-Art-Images", str(_visuals["art"]))
            self.send_header("X-Culture-Architecture-Images", str(_visuals["architecture"]))
            self.send_header("X-Culture-World-Culture-Images", str(_visuals["world_culture"]))
            self.send_header("X-Culture-Flag-Images", str(_visuals["flags"]))
            self.send_header("X-Culture-Animal-Images", str(_visuals["animals"]))
            self.send_header("X-Culture-Aphorisms", str(_aphorisms))
            from culture.progression import MAX_LEVEL
            self.send_header("X-Culture-Max-Level", str(MAX_LEVEL))
            self.send_header("X-Culture-Mastery", "1")
            self.send_header("X-Culture-Card-Panel", "1")
            self.send_header("X-Culture-Shared-Menu", "1")
            self.send_header("X-Culture-Settings-Panel", "1")
            self.send_header("X-Culture-Lobby-Refresh", "1")
            self.send_header("X-Culture-Channel-Posts", _channel_posts)
            self.send_header("X-Culture-Special-Poster", _special_poster)
            self.send_header("X-Culture-Weekly-Film", _weekly_status["film"])
            self.send_header("X-Culture-Weekly-Top3", _weekly_status["top3"])
            self.send_header("X-Culture-Discussion-Posts", _discussion_permission)
            self.send_header("X-Culture-Discussion-Latest", _discussion_status)
            self.send_header("X-Culture-Poster-Cache", f"{_poster_cache[0]}/{_poster_cache[1]}")
            for kind, count in _poster_retries.items():
                self.send_header(f"X-Culture-Poster-Retry-{kind.title()}", str(count))
            self.send_header("X-Culture-Poll", "recent" if recent else "waiting")
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", "2" if ok else "0")
        self.end_headers()
        return ok

    def do_GET(self):
        if miniapp.get(self, urlsplit(self.path).path):
            return
        if self.do_HEAD():
            self.wfile.write(b"OK")

    def do_POST(self):
        if not miniapp.post(self, urlsplit(self.path).path):
            miniapp.send(self, 404)

    def log_message(self, *args):
        pass


def serve(port):
    server = ThreadingHTTPServer(("0.0.0.0", port), Health)
    Thread(target=server.serve_forever, daemon=True, name="health").start()
    return server
