"""Read-only Telegram Mini App using bot-token validation per Telegram Bot API."""
import hmac
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qsl

STATIC = {
    "/app/": ("index.html", "text/html"),
    "/app/index.html": ("index.html", "text/html"),
    "/app/style.css": ("style.css", "text/css"),
    "/app/app.js": ("app.js", "text/javascript"),
}
MAX_INIT_DATA = 8192


def verified_user(raw, token, *, now=None):
    """Return only the authenticated account, or None on a bad/expired payload."""
    if not isinstance(raw, str) or not 0 < len(raw) <= MAX_INIT_DATA:
        return None
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True,
                          max_num_fields=30, errors="strict")
        fields = dict(pairs)
        digest = fields.pop("hash")
        if len(pairs) != len(fields) + 1 or not re.fullmatch(r"[0-9a-f]{64}", digest):
            return None
        message = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
        key = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected = hmac.digest(key, message.encode(), "sha256").hex()
        if not hmac.compare_digest(expected, digest):
            return None
        age = (time.time() if now is None else now) - int(fields["auth_date"])
        if not -30 <= age <= 900:
            return None
        user = json.loads(fields["user"])
        if not isinstance(user, dict) or type(user.get("id")) is not int or user["id"] <= 0:
            return None
        return user
    except (KeyError, ValueError, OverflowError, RecursionError):
        return None


def dashboard(db, user):
    from games.cultural_game.league import standings
    from games.cultural_game.scoring import profile_data

    name = " ".join(str(user.get(field) or "").strip() for field in ("first_name", "last_name")).strip()
    profile = profile_data(db, user["id"], display_name=name or None)
    league = {
        period: {
            mode: [
                {"name": row["name"], "score": row["score"]}
                for row in standings(db, period=period, mode=mode)
            ]
            for mode in ("easy", "classic", "expert")
        }
        for period in ("week", "month")
    }
    mode_scores = {mode: 0 for mode in ("easy", "classic", "expert")}
    for row in db.cultural_scores.aggregate([
        {"$match": {"user": user["id"], "award": "main"}},
        {"$group": {"_id": {"$ifNull": ["$mode", "classic"]}, "total": {"$sum": "$points"}}},
    ]):
        if row["_id"] in mode_scores:
            mode_scores[row["_id"]] = row["total"]
    return {"profile": profile, "league": league, "mode_scores": mode_scores}


def send(handler, status, body=b"", mime="text/plain", *, head=False):
    handler.send_response(status)
    handler.send_header("Content-Type", mime + "; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header("Content-Security-Policy", "default-src 'none'; "
                        "script-src 'self' https://telegram.org; style-src 'self'; "
                        "connect-src 'self'; base-uri 'none'; form-action 'none'")
    handler.end_headers()
    if not head:
        handler.wfile.write(body)


def get(handler, path, *, head=False):
    if path == "/app":
        handler.send_response(302)
        handler.send_header("Location", "/app/")
        handler.send_header("Content-Length", "0")
        handler.end_headers()
        return True
    if path not in STATIC:
        return False
    asset, mime = STATIC[path]
    send(handler, 200, (Path(__file__).with_name("web") / asset).read_bytes(), mime, head=head)
    return True


def post(handler, path):
    if path != "/app/api/dashboard":
        return False
    app = getattr(handler.server, "mini_app", None)
    if not app:
        send(handler, 503)
        return True
    if handler.headers.get_content_type() != "text/plain":
        send(handler, 415)
        return True
    try:
        size = int(handler.headers.get("Content-Length", "0"))
        if not 0 < size <= MAX_INIT_DATA:
            send(handler, 400)
            return True
        handler.connection.settimeout(5)
        raw = handler.rfile.read(size).decode("utf8")
    except (ValueError, TimeoutError):
        send(handler, 400)
        return True
    token, db = app
    user = verified_user(raw, token)
    if user is None:
        send(handler, 401)
        return True
    try:
        payload = json.dumps(dashboard(db, user), ensure_ascii=False).encode()
    except Exception:
        # No credentials, init data, or player details in the HTTP response.
        import logging
        logging.getLogger(__name__).exception("Mini App dashboard unavailable")
        send(handler, 503)
        return True
    send(handler, 200, payload, "application/json")
    return True
