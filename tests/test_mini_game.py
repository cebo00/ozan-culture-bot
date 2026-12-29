import json
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from types import SimpleNamespace

import mongomock

import health
from culture import mini_game
from test_miniapp import TOKEN, USER, signed


def make_rounds():
    return [
        {"id": f"hist-{i}", "text": f"Sual {i}", "category": "history",
         "options": ["A", "B", "C", "D"], "correct": 0, "answer": "A", "explanation": "İzah"}
        for i in range(10)
    ]


def test_ranked_once_concurrent_and_private(monkeypatch):
    monkeypatch.setattr(mini_game, "rounds", lambda *args: make_rounds())
    db = mongomock.MongoClient().quiz
    def game(action, t, user=USER, **kw):
        return mini_game.play(db, user, {"action": action, **kw}, now=t)[1]

    assert game("state", 1000)["status"] == "idle"
    first = game("start", 1000)
    assert first["ranked"] and first["round"] == 0
    assert set(first["question"]) == {"text", "options", "category", "deadline"}
    args = {"session": first["session"], "choice": 0, "round": 0}
    assert game("answer", 1001, user={"id": 99}, **args)["status"] == "idle"
    with ThreadPoolExecutor(6) as executor:
        replies = list(executor.map(lambda _: game("answer", 1001, **args), range(6)))
    assert all(reply["score"] == 10 for reply in replies)
    assert db.cultural_scores.count_documents({"mode": "app"}) == 1
    assert sum("feedback" in reply for reply in replies) == 1
    result = game("state", 1032)
    assert result["round"] == 2 and result["feedback"]["timeout"]
    assert result["score"] == 10
    for idx in range(2, 10):
        result = game("answer", 1033+idx, session=first["session"], choice=0, round=idx)
    assert result["status"] == "finished" and result["score"] == 90
    practice = game("start", 1050)
    assert not practice["ranked"]
    game("answer", 1051, session=practice["session"], choice=0, round=0)
    assert db.cultural_scores.count_documents({"mode": "app"}) == 10
    assert game("start", 1000 + 86400)["ranked"]


def test_play_http_requires_membership_and_rechecks(monkeypatch):
    monkeypatch.setattr(mini_game, "rounds", lambda *_: make_rounds())
    class Bot:
        status = "left"
        bot_status = "administrator"
        def get_chat_member(self, chat, uid):
            assert chat == "@ozanlar"
            if uid == 123:
                return SimpleNamespace(status=self.bot_status)
            assert uid == USER["id"]
            return SimpleNamespace(status=self.status)
    bot = Bot()
    db = mongomock.MongoClient().quiz
    server = health.serve(0)
    server.mini_app = (TOKEN, db)
    server.play_app = (bot, db, "@ozanlar", "https://t.me/ozanlar")

    def call(action, **params):
        from contextlib import closing
        with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
            conn.request("POST", "/app/api/play",
                         json.dumps({"init_data": signed(), "action": action, **params}),
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, json.loads(response.read())
    try:
        assert call("start") == (403, {"error": "subscription_required", "channel_url": "https://t.me/ozanlar"})
        bot.status = "member"
        bot.bot_status = "member"
        assert call("start") == (503, {"error": "membership_unavailable"})
        bot.bot_status = "administrator"
        status, payload = call("start")
        assert status == 200
        bot.status = "left"
        assert call("answer", choice=0, round=0, session=payload["session"])[0] == 403
        assert db.cultural_scores.count_documents({}) == 0
    finally:
        server.shutdown()
        server.server_close()


def test_real_bank_all_categories():
    from games.cultural_game import questions
    from games.cultural_game.models import CATEGORIES, public_category

    db = mongomock.MongoClient().quiz
    questions.seed(db)
    for cat in ["mixed", *CATEGORIES]:
        quiz = mini_game.rounds(db, cat, USER["id"])
        assert len(quiz) == 10
        assert len({q["id"] for q in quiz}) == 10
        assert all(len(set(q["options"])) == 4 and q["options"][q["correct"]] == q["answer"] for q in quiz)
        if cat != "mixed":
            assert all(public_category(q["category"]) == cat for q in quiz)
        else:
            actual = [public_category(q["category"]) for q in quiz]
            assert set(actual) <= set(CATEGORIES) and len(set(actual)) == min(len(CATEGORIES), len(actual))
            assert all(a != b for a, b in zip(actual, actual[1:]))


def test_midnight_ledger_reconciliation(monkeypatch):
    import pytest

    monkeypatch.setattr(mini_game, "rounds", lambda *args: make_rounds())
    db = mongomock.MongoClient().quiz
    # 1970-01-01 23:59:50 in Baku.
    day_end = 71990
    _, first = mini_game.play(db, USER, {"action": "start"}, now=day_end)
    real_sync = mini_game.sync

    def crash(database, doc):
        if doc.get("dirty"):
            raise RuntimeError("simulated crash between progress and score writes")

    with monkeypatch.context() as context:
        context.setattr(mini_game, "sync", crash)
        with pytest.raises(RuntimeError):
            mini_game.play(db, USER, {"action": "answer", "round": 0, "choice": 0,
                                     "session": first["session"]}, now=day_end+1)
    assert mini_game.sync is real_sync
    assert db.cultural_scores.count_documents({}) == 0
    for _ in range(2):
        assert mini_game.play(db, USER, {"action": "state"}, now=day_end+11)[1]["status"] == "idle"
    assert db.cultural_scores.count_documents({"points": 10}) == 1
