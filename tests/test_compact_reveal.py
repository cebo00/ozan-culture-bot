from http.client import HTTPConnection

from culture import mini_game
from games.cultural_game.models import Player, primary
from games.cultural_game.questions import question_bank
from games.cultural_game.variants import source_id
import health


def test_group_reveal_is_compact_and_keeps_awards(app):
    for category in ("history", "art"):
        chat = -1 if category == "history" else -2
        assert not app.game.start(chat, 1, [category], mode="easy")
        p = Player(1, "Aysel")
        app.game.lobby(chat, None, p, "join")
        app.game.lobby(chat, None, p, "play")
        game = app.state(chat)
        q = game["questions"][0]
        app.game.vote(chat, p, game["sid"], 0, q["correct_choice"], game["last_id"])
        caption = app.bot.pictures[-1][2]
        assert primary(q) in caption and "Aysel  +10 xal" in caption
        assert q["explanation"] not in caption
        assert "Mənbə" not in caption and "Lisenziya" not in caption
        if category == "art":
            assert "/app/image-credits#" + q.get("parent", q["_id"]) in caption


def test_visual_credits_and_compact_app_feedback(app):
    user = {"id": 99, "first_name": "Aysel"}
    code, state = mini_game.play(app.db, user, {"action": "start", "category": "art"}, now=1000)
    assert code == 200
    q = app.db.mini_quizzes.find_one({"user": 99})["rounds"][0]
    code, state = mini_game.play(app.db, user, {"action": "answer", "session": state["session"],
        "round": 0, "choice": q["correct"], "question_token": q["question_token"]}, now=1001)
    assert code == 200
    f = state["feedback"]
    assert f["correct"] and f["points"] == 10 and f["answer"] == q["answer"]
    assert "explanation" not in f and f["image_credit"]["path"].endswith("#" + source_id(q["id"]))
    server = health.serve(0)
    conn = HTTPConnection("127.0.0.1", server.server_port)
    try:
        conn.request("GET", "/app/image-credits")
        result = conn.getresponse()
        body = result.read().decode()
        assert result.status == 200
        assert f'id="{source_id(q["id"])}"' in body
        assert all(f'id="{row["_id"]}"' in body for row in question_bank() if row.get("media"))
    finally:
        conn.close()
        server.shutdown()
        server.server_close()
