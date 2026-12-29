
import pytest

from culture import mastery, mini_game
from games.cultural_game import questions
from games.cultural_game.handlers import menu
from games.cultural_game.models import CATEGORIES, Player, primary, public_category
from test_telegram import update


@pytest.mark.parametrize("category", ["aphorisms", "animals"])
def test_new_category_shared_group_menu_and_ledger(app, category):
    db = app.db
    markup = menu(db, 1).to_dict()["inline_keyboard"]
    assert any(b["callback_data"] == f"go:1:{category}" for row in markup for b in row)
    new_row = next(r for r in markup if any(b["callback_data"] == "go:1:aphorisms" for b in r))
    assert [b["callback_data"] for b in new_row] == ["go:1:aphorisms", "go:1:animals"]
    assert all("style" not in b for row in markup for b in row)
    assert any(b["callback_data"] == "mode:1:easy" and b["text"].startswith("✓ ")
               for row in markup for b in row)
    app.handlers.handle(update(cb=f"go:1:{category}", uid=4, mid=2))
    p = Player(4, "Ozan")
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    state = app.state()
    assert state["mode"] == "easy" and state["phase"] == "question"
    q = state["questions"][0]
    assert q["category"] == category
    assert q["choices"][q["correct_choice"]] == primary(q)
    if category == "animals":
        assert app.bot.pictures and q["media"]["clue"]
    else:
        assert "Aforizmlər" in app.bot.messages[-1][1]
    assert app.game.vote(-1, p, state["sid"], 0, q["correct_choice"], state["last_id"]) == "Cavabınız qəbul edildi."
    assert db.cultural_scores.find_one({"user": 4, "award": "main"})["points"] == 10


def test_new_mastery_balanced_and_visible():
    events = []
    for category in ("aphorisms", "animals"):
        for i in range(mastery.TARGETS[category][2]):
            events.append((category, f"{category}_{i}", True))
    result = mastery.evaluate(events)
    for category in ("aphorisms", "animals"):
        row = next(r for r in result if r["category"] == category)
        assert row["rank"] == 3
    assert len(result) == 11


def test_mixed_partial_rounds_rotate_categories(db):
    n = len(CATEGORIES)
    assert n == 11
    for cat in CATEGORIES:
        assert cat in mastery.TARGETS
    rounds = questions.choose(db, -1, CATEGORIES, 10, mode="easy")
    seen = {public_category(q["category"]) for q in rounds}
    assert len(seen) == 10
    for q in rounds:
        db.cultural_history.insert_one({"question": q["_id"], "chat": -1, "ended": 1})
    again = questions.choose(db, -1, CATEGORIES, 10, mode="easy")
    assert (set(CATEGORIES) - seen) <= {public_category(q["category"]) for q in again}
    first = mini_game.rounds(db, "mixed", 123)
    omitted = set(CATEGORIES) - {public_category(q["category"]) for q in first}
    assert len(omitted) == 1
    db.mini_quizzes.insert_one({"user": 123, "day": "2027-01-01", "rounds": first})
    second = mini_game.rounds(db, "mixed", 123)
    assert omitted <= {public_category(q["category"]) for q in second}

def test_verified_new_banks_and_mastery_targets():
    bank = questions.load()["cultural_questions"]
    quotes = [q for q in bank if q["category"] == "aphorisms"]
    animals = [q for q in bank if q["category"] == "animals"]
    assert len(quotes) == len({q["text"] for q in quotes}) == 150
    assert len({primary(q) for q in quotes}) >= 15
    assert all(q["source_url"].startswith("https://") and q.get("aphorism_source") for q in quotes)
    assert len(animals) == len({primary(q) for q in animals}) == 250
    assert len({q["media"]["sha256"] for q in animals}) == 250
    assert all(q["media"].get("license") and q["media"].get("creator") for q in animals)
    for category, rows in (("aphorisms", quotes), ("animals", animals)):
        assert len(rows) >= mastery.TARGETS[category][-1]

def test_category_picker_plain_background():
    from config import ROOT
    css = (ROOT / "culture/web/style.css").read_text(encoding="utf8")
    assert "data:image/svg" not in css and "--category-art" not in css
    assert ".categoryChoice[data-category=\"flags\"]" in css
    assert ".categoryChoice[data-category=\"mixed\"]" in css
    html = (ROOT / "culture/web/index.html").read_text(encoding="utf8")
    assert all(f'value="{category}"' in html for category in CATEGORIES)
