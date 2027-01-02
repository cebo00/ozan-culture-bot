from base64 import b64decode
from io import BytesIO
import json
import pytest
from PIL import Image

from config import ROOT
from culture import mini_game
from culture.visual_media import read_visual, ready
from games.cultural_game.engine import Engine
from games.cultural_game.models import Player, primary
from games.cultural_game.questions import choose, load, seed


@pytest.mark.parametrize("category", ("art", "architecture", "world_culture", "flags", "animals"))
def test_all_playable_questions_have_verified_visuals(db, category):
    classic = choose(db, -9, [category], 300)
    easy = choose(db, -9, [category], 300, mode="easy")
    assert len(classic) == len(easy) == (250 if category == "animals" else 195 if category == "flags" else 90 if category == "world_culture" else 130)
    assert {q.get("parent", q["_id"]) for q in classic} == {q.get("parent", q["_id"]) for q in easy}
    assert all(ready(q) and q["media"]["clue"] for q in classic)
    for q in classic:
        data = read_visual(q["media"])
        with Image.open(BytesIO(data)) as im:
            assert im.format == "JPEG"
            im.verify()


def test_all_legacy_art_records_preserved_and_unlicensed_not_played(db):
    original = json.loads((ROOT / "data" / "cultural_questions.json").read_text())
    bank = load()["cultural_questions"]
    base = {q["_id"]: q for q in original if q["category"] == "art"}
    loaded = {q["_id"]: q for q in bank if q["category"] == "art"}
    assert base.keys() <= loaded.keys()
    retained = {i for i,q in base.items() if not ready(loaded[i])}
    assert len(retained) == 19
    assert retained.isdisjoint(q["_id"] for q in choose(db, -1, ["art"], 200))
    assert all(loaded[i]["answers"] == q["answers"] for i,q in base.items())


def test_seed_upgrades_existing_questions_without_changing_local_edits(app):
    q = app.db.cultural_questions.find_one({"_id": "art_041"})
    assert q["media"]["clue"]
    app.db.cultural_questions.update_one({"_id": q["_id"]},
        {"$set": {"media": None, "question_type": "clue", "text": "Local edit.", "enabled": False}})
    seed(app.db)
    upgraded = app.db.cultural_questions.find_one({"_id": q["_id"]})
    assert upgraded["media"] == q["media"]
    assert upgraded["question_type"] == "image"
    assert upgraded["text"] == "Local edit." and not upgraded["enabled"]


@pytest.mark.parametrize("category", ("art", "architecture", "world_culture", "flags", "animals"))
def test_group_visual_rounds_never_fall_back_to_text(app, category):
    p = Player(1, "Aysel")
    assert not app.game.start(-1, 1, [category], mode="easy")
    app.game.lobby(-1, None, p, "join")
    g = app.state()
    q = g["questions"][0]
    assert q["media"]["clue"]
    app.game.lobby(-1, None, p, "play")
    assert app.state()["phase"] == "question"
    assert app.bot.pictures and len(app.bot.photo_keys[-1].keyboard) == 2
    assert primary(q).casefold() not in app.bot.pictures[-1][2].casefold()
    # Network errors during another image delivery cannot reveal a text clue.
    app.bot.fail = True
    assert app.io.prompt(-1, q, "hidden fallback", game=app.state()) is None
    assert not any(m[1] == "hidden fallback" for m in app.bot.messages)


def test_saved_visual_question_upgrades_before_send(app):
    assert not app.game.start(-1, 1, ["art"], mode="classic")
    p = Player(1, "Aysel")
    g = app.state()
    g["questions"][0].pop("media", None)
    g["questions"][0]["question_type"] = "clue"
    app.db.cultural_games.update_one({"_id": -1}, {"$set": {"questions": g["questions"]}})
    app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, p, "play")
    assert app.state()["phase"] == "question"
    assert app.state()["questions"][0]["media"]["clue"]
    assert app.bot.pictures


@pytest.mark.parametrize("category", ("art", "architecture", "world_culture", "flags", "animals"))
def test_app_shows_actual_image_and_credits_only_after_answer(app, category):
    user={"id":99, "first_name":"Aysel"}
    status, state=mini_game.play(app.db, user, {"action":"start", "category":category}, now=1000)
    assert status == 200
    q=state["question"]
    assert q["poster_data"].startswith("data:image/jpeg;base64,")
    assert not {"image_credit", "media", "answer", "correct"} & q.keys()
    Image.open(BytesIO(b64decode(q["poster_data"].split(",",1)[1]))).verify()
    doc=app.db.mini_quizzes.find_one({"user":99})
    answer=doc["rounds"][0]["correct"]
    code, after=mini_game.play(app.db,user, {"action":"answer", "session":state["session"],
                 "round":0,"choice":answer,"question_token":q["question_token"]}, now=1001)
    assert code == 200 and after["score"] == 10
    assert after["feedback"]["image_credit"]["source"].startswith("https://")
    assert after["question"]["poster_data"].startswith("data:image/jpeg;base64,")


def test_bundle_integrity_and_safe_names():
    from culture.visual_media import bundled, materialized, pack_index

    entries=pack_index()
    assert len(entries) == 715
    for name, item in entries.items():
        assert not (ROOT / "assets" / "media" / name).exists()
        data=read_visual({"file":name, "sha256":item["sha256"]})
        assert len(data) == item["bytes"]
    entry=bundled("art_041.jpg")
    with pytest.raises(ValueError):
        read_visual({"file":"art_041.jpg", "sha256":"0"*64})
    with pytest.raises(ValueError):
        materialized({"file":"../art_041.jpg", "sha256":entry["sha256"]})


def test_group_image_delivery_retry_preserves_category(app):
    p = Player(1, "Aysel")
    assert not app.game.start(-1, 1, ["architecture"], mode="classic")
    first=app.state()["questions"][0]["_id"]
    app.bot.fail=True
    app.game.lobby(-1,None,p,"join")
    app.game.lobby(-1,None,p,"play")
    g=app.state()
    assert g["phase"] == "sending"
    assert g["questions"][0]["category"] == "architecture"
    assert g["questions"][0]["_id"] != first
    assert ready(g["questions"][0]) and not g["awards"]
    app.bot.fail=False
    app.clock.advance(max(1, g["due"] - app.clock()))
    app.game.tick(-1)
    g=app.state()
    assert g["phase"] == "question" and g["deadline"] - g["started"] == g["duration"]
    assert app.bot.pictures


def test_old_app_visual_round_upgrades_without_answer_or_score_loss(app):
    user={"id":99}
    code,state=mini_game.play(app.db,user, {"action":"start","category":"art"}, now=1000)
    assert code == 200
    doc=app.db.mini_quizzes.find_one({"user":99})
    q=doc["rounds"][0]
    old={k:v for k,v in q.items() if k not in ("media","question_token")}
    app.db.mini_quizzes.update_one({"_id":doc["_id"]},
        {"$set":{"rounds.0":old}, "$unset":{"poster_ready":""}})
    code,current=mini_game.play(app.db,user, {"action":"state"}, now=1001)
    assert code==200 and current["round"]==0 and current["score"]==0
    assert current["question"]["poster_data"].startswith("data:image/jpeg;base64,")
    assert current["question"]["deadline"]==1031
    assert current["question"]["question_token"]
    assert current["question"]["options"]==q["options"]
