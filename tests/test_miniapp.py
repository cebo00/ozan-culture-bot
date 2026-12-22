import hmac
import json
import time
from http.client import HTTPConnection
from urllib.parse import urlencode

import health
from culture import miniapp

TOKEN = "test-token"
USER = {"id": 4294967297, "first_name": "Göyçək"}


def signed(token=TOKEN, user=USER, at=None):
    fields = {"user": json.dumps(user), "auth_date": str(at or int(time.time())),
              "query_id": "test"}
    key = hmac.digest(b"WebAppData", token.encode(), "sha256")
    payload = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    return urlencode(fields | {"hash": hmac.digest(key, payload.encode(), "sha256").hex()})


def test_validation_includes_expiration_and_tampering():
    raw = signed(at=1000)
    assert miniapp.verified_user(raw, TOKEN, now=1000) == USER
    assert miniapp.verified_user(raw, TOKEN, now=1901) is None
    assert miniapp.verified_user(raw, TOKEN, now=969) is None
    assert miniapp.verified_user(raw.replace("1000", "1001"), TOKEN, now=1000) is None
    assert miniapp.verified_user(raw, "another-token", now=1000) is None
    assert miniapp.verified_user(raw + "&auth_date=1000", TOKEN, now=1000) is None
    assert miniapp.verified_user(signed(user=[]), TOKEN) is None


def test_http_entrypoint(monkeypatch):
    monkeypatch.setattr(miniapp, "dashboard", lambda db, user: {"name": user["first_name"]})
    server = health.serve(0)
    server.mini_app = (TOKEN, object())

    def call(method, url, body=None):
        with_context = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            with_context.request(method, url, body, {"Content-Type": "text/plain; charset=utf-8"})
            response = with_context.getresponse()
            return response.status, response.headers, response.read()
        finally:
            with_context.close()

    try:
        assert call("GET", "/health")[2] == b"OK"
        status, headers, body = call("GET", "/app/")
        assert status == 200 and b"OzanCulture" in body
        assert headers["Content-Security-Policy"]
        assert call("HEAD", "/app/app.js")[2] == b""
        assert call("GET", "/app/api/dashboard")[0] == 404
        assert call("GET", "/app/../.env")[0] == 404
        assert call("POST", "/app/api/dashboard", signed(token="wrong"))[0] == 401
        status, headers, body = call("POST", "/app/api/dashboard?user_id=321", signed())
        assert status == 200 and headers["Cache-Control"] == "no-store"
        assert json.loads(body) == {"name": USER["first_name"]}
    finally:
        server.shutdown()
        server.server_close()


def test_dashboard_with_real_scoring_functions():
    import mongomock

    db = mongomock.MongoClient()["mini_app_test"]
    db.cultural_scores.insert_one({
        "name": "Köhnə ad", "user": USER["id"], "points": 10, "award": "main",
        "session": "s1", "category": "history", "at": time.time(),
    })
    result = miniapp.dashboard(db, USER)
    assert result["profile"]["name"] == USER["first_name"]
    assert result["profile"]["achievements"] == ["İlk düzgün cavab"]
    assert result["mode_scores"]["classic"] == 10
    assert result["league"]["week"]["classic"] == [{"name": "Köhnə ad", "score": 10}]
