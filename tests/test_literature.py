from collections import Counter
from culture import mini_game
from culture.transport import Telegram
from games.cultural_game import scoring
from games.cultural_game.handlers import menu
from games.cultural_game.models import CATEGORIES, LITERATURE_KINDS, Player, primary
from games.cultural_game.questions import choose
from test_telegram import update


def expected_labels(db, category, key):
    sources = db.cultural_questions.find({"category": category, "enabled": True})
    if key.startswith("x_"):
        return {x["answers"]["creator"][0] for x in sources if x["answers"].get("creator")}
    return {primary(x) for x in sources}


def test_new_menu_and_legacy_callbacks(app):
    buttons = menu(app.db, 1).to_dict()["inline_keyboard"]
    visible = {b["callback_data"].split(":")[-1]: b["text"] for row in buttons for b in row}
    assert visible["literature"] == "📚 Ədəbiyyat"
    assert not LITERATURE_KINDS.intersection(visible)
    assert set(CATEGORIES) <= visible.keys()
    # Existing custom menu snapshots collapse multiple old category selections.
    app.db.bot_runtime.insert_one({"_id": "menu:-1:9", "chosen": ["book", "poetry", "theatre"], "custom": True})
    app.handlers.handle(update(cb="go:1:selected", mid=9))
    assert app.state()["categories"] == ["literature"]
    assert "Ədəbiyyat" in Telegram.invitation(app.state())[0]
    assert not LITERATURE_KINDS.intersection(app.state()["categories"])


def test_old_callback_easy_keeps_original_question_kind(app):
    # The stale direct callback still starts the new combined literature game.
    app.handlers.handle(update(cb="mode:1:easy", mid=10))
    app.handlers.handle(update(cb="go:1:theatre", mid=10))
    assert app.state()["categories"] == ["literature"]
    assert app.state()["mode"] == "easy"
    questions = app.state()["questions"]
    assert all(q["category"] in LITERATURE_KINDS for q in questions)
    for q in questions:
        originals = expected_labels(app.db, q["category"], q["_id"])
        assert set(q["choices"]) <= originals
        assert q["choices"][q["correct_choice"]] == primary(q)
    p = Player(1, "Aysel")
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    assert "Ədəbiyyat" in app.bot.messages[-1][1]


def test_complete_literature_pool_and_recovered_old_invitation(app):
    questions = choose(app.db, -1, ["literature", "book"], 500)
    assert len({q["_id"] for q in questions}) == 350
    assert Counter(q["category"] for q in questions) == {"book": 117, "poetry": 117, "theatre": 116}
    # Old persistent lobby records can contain old categories; no crash or
    # repeated public label on invitation rendering.
    assert not app.game.start(-1, 1, ["book", "poetry", "theatre"])
    invite = Telegram.invitation(app.state())[0]
    assert invite.count("Ədəbiyyat") == 1
    p = Player(1, "Aysel")
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    assert "Ədəbiyyat" in app.bot.messages[-1][1]
    q = app.state()["questions"][0]
    app.game.answer(-1, p, primary(q))
    assert app.db.cultural_scores.find_one({"award": "main"})["category"] == q["category"]


def test_profile_unions_sessions_and_preserves_specialist_title(app):
    db = app.db
    for kind, number in (("book", 20), ("poetry", 4), ("theatre", 3)):
        for i in range(number):
            db.cultural_scores.insert_one({
                "_id": f"{kind}-{i}", "user": 5000, "name": "Ad", "category": kind,
                "session": "shared" if i == 0 else f"{kind}-session-{i}",
                "award": "main", "points": 10, "at": i,
            })
    before = list(db.cultural_scores.find({"user": 5000}))
    profile = scoring.profile_data(db, 5000)
    assert profile["categories"] == [{
        "id": "literature", "name": "📚 Ədəbiyyat", "games": 25,
        "correct": 27, "score": 270,
    }]
    assert profile["games"] == 25 and profile["score"] == 270 and profile["correct"] == 27
    assert {"Kitab qurdu", "Ədəbiyyat bilicisi"} <= set(profile["achievements"])
    assert "Poeziya bilicisi" not in profile["achievements"]
    assert scoring.totals(db, category="literature")[0]["score"] == 270
    assert list(db.cultural_scores.find({"user": 5000})) == before


def test_mini_app_new_and_old_category_entrypoints(app):
    for uid, category in enumerate(("literature", "book", "poetry", "theatre"), 9870):
        status, visible = mini_game.play(app.db, {"id": uid, "first_name": "Test"},
                                        {"action": "start", "category": category}, now=1000)
        assert status == 200
        assert visible["question"]["category"] == "literature"
        doc = app.db.mini_quizzes.find_one({"user": uid})
        assert len(doc["rounds"]) == 10
        for q in doc["rounds"]:
            assert q["category"] in LITERATURE_KINDS
            assert set(q["options"]) <= expected_labels(app.db, q["category"], q["id"])
        status, result = mini_game.play(app.db, {"id": uid}, {"action": "answer", "session": visible["session"],
                              "round": 0, "choice": doc["rounds"][0]["correct"]}, now=1001)
        assert status == 200 and result["score"] == 10
        assert result["question"]["category"] == "literature"
        assert scoring.profile_data(app.db, uid)["categories"][0]["id"] == "literature"
