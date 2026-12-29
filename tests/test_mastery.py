from datetime import datetime, timezone
from io import BytesIO

from PIL import Image, ImageChops

from culture import mastery, passport, miniapp
from culture.progression import threshold
from games.cultural_game import scoring
from test_telegram import update


def category(result, key):
    return next(row for row in result if row["category"] == key)


def rounds(kind, count, *, start=0, correct=True):
    return [(kind, f"{kind}_{i}", correct) for i in range(start, start+count)]


def test_unique_questions_accuracy_and_permanent_milestones():
    # 30 distinct attempts required; 20/30 meets 65%.
    events = rounds("world_culture", 20)
    events += [events[0]] * 500
    p = category(mastery.evaluate(events), "world_culture")
    assert p["rank"] == 0 and p["distinct_correct"] == p["recent_total"] == 20
    events += rounds("world_culture", 10, start=20, correct=False)
    p = category(mastery.evaluate(events), "world_culture")
    assert p["rank"] == 1 and p["distinct_correct"] == 20 and p["points"] == 25
    events += rounds("world_culture", 25, start=30)
    p = category(mastery.evaluate(events), "world_culture")
    assert p["rank"] == 2 and p["distinct_correct"] == 45 and p["points"] == 100
    events += rounds("world_culture", 25, start=55)
    p = category(mastery.evaluate(events), "world_culture")
    assert p["rank"] == 3 and p["distinct_correct"] == 70 and p["points"] == 300
    events += rounds("world_culture", 30, correct=False)
    p = category(mastery.evaluate(events), "world_culture")
    assert p["rank"] == 3 and p["accuracy"] == 0 and p["distinct_correct"] == 70
    assert p["next_correct"] is None


def test_high_correct_count_requires_accuracy_and_category_specific_targets():
    events = []
    for i in range(80):
        events.append(("flags", f"valid{i}", True))
        events.append(("flags", f"wrong{i}", False))
    p = category(mastery.evaluate(events), "flags")
    assert p["distinct_correct"] == 80 and p["accuracy"] == 50 and p["rank"] == 0
    # A new attempt updates a distinct question in the rolling window, never
    # counts it twice for the lifetime correct-answer requirement.
    events += [("flags", f"wrong{i}", True) for i in range(60,80)]
    p = category(mastery.evaluate(events), "flags")
    assert p["distinct_correct"] == 100 and p["rank"] >= 1
    assert mastery.TARGETS["film"] == (50,120,220)
    assert mastery.TARGETS["flags"] == (40,90,150)


def insert_events(db, kind, n, *, start=0, prefix=None, user=1, at=100, correct=True):
    for i in range(start, start+n):
        q = f"{prefix or kind}_{i:03d}"
        record = dict(user=user, category=kind, question=q, session=f"{kind}:{at}:{i}",
                      round=0, at=at+i, name="Ozan")
        db.cultural_scores.insert_one(record | {"award":"player", "points":0})
        if correct:
            db.cultural_scores.insert_one(record | {"award":"main", "points":10})


def test_real_ledger_old_flag_category_and_immutable_scores(db):
    insert_events(db, "world_culture", 40, prefix="world_flag", start=1)
    insert_events(db, "book", 25)
    insert_events(db, "poetry", 25, at=200)
    insert_events(db, "world_culture", 30, prefix="world_food", at=300)
    # Missing question identity must not inflate distinct achievement counts.
    db.cultural_scores.insert_one(dict(user=1, category="art", session="legacy", round=1,
                                      award="main", points=10, at=500, name="Ozan"))
    before = list(db.cultural_scores.find({"user":1}))
    p = scoring.profile_data(db,1)
    assert category(p["mastery"], "flags")["distinct_correct"] == 40
    assert category(p["mastery"], "flags")["rank"] == 1
    assert category(p["mastery"], "literature")["distinct_correct"] == 50
    assert category(p["mastery"], "literature")["rank"] == 1
    assert category(p["mastery"], "world_culture")["distinct_correct"] == 30
    assert category(p["mastery"], "art")["distinct_correct"] == 0
    assert p["mastery_points"] == 75 and p["score"] == 1210
    assert list(db.cultural_scores.find({"user":1})) == before
    assert scoring.profile_data(db,1)["mastery_points"] == 75
    assert db.cultural_mastery.count_documents({"_id":1}) == 1
    # Even a late historical repair cannot revoke a previously earned tier.
    db.cultural_scores.delete_many({"user":1, "category":"world_culture"})
    assert category(scoring.profile_data(db,1)["mastery"], "flags")["rank"] == 1
    assert category(scoring.profile_data(db,1)["mastery"], "world_culture")["rank"] == 1


def test_top_three_prioritize_tier_then_accuracy():
    results = rounds("film",220) + rounds("history",115) + rounds("flags",90)
    results += rounds("literature",50) + rounds("art",30)
    p = mastery.evaluate(results)
    top = mastery.strongest(p)
    assert {r["category"] for r in top[:2]} == {"film","history"}
    assert top[2]["category"] == "flags"
    assert len(top) == 3
    assert not mastery.strongest(mastery.evaluate([]))


def test_baku_year_and_cache_rollover(app, monkeypatch):
    assert passport.card_year(datetime(2026,12,31,19,59,tzinfo=timezone.utc)) == 2026
    assert passport.card_year(datetime(2026,12,31,20,0,tzinfo=timezone.utc)) == 2027
    monkeypatch.setattr(passport, "card_year", lambda:2026)
    p = passport.data(app.db,1,"Ozan","ozan")
    h = passport.card_hash(p)
    card = Image.open(passport.render(p)).copy()
    app.handlers.handle(update("/cultureme"))
    app.handlers.handle(update("/cultureme"))
    assert app.bot.pictures[-1][1] == "valid-file-id"
    monkeypatch.setattr(passport, "card_year", lambda:2027)
    p2 = passport.data(app.db,1,"Ozan","ozan")
    assert p2["card_year"] == 2027 and passport.card_hash(p2) != h
    new_card = Image.open(passport.render(p2)).copy()
    box = ImageChops.difference(card, new_card).getbbox()
    assert box is not None and box[0] >= 160 and box[1] >= 620 and box[2] <= 320 and box[3] <= 670
    app.handlers.handle(update("/cultureme"))
    assert isinstance(app.bot.pictures[-1][1], bytes)


def test_card_and_miniapp_show_mastery_not_generic_rosettes(app):
    insert_events(app.db,"film",220)
    insert_events(app.db,"history",115,at=1000)
    insert_events(app.db,"flags",90,at=2000)
    insert_events(app.db,"art",30,at=3000)
    p = passport.data(app.db,1,"Ozan","ozan")
    assert len(p["mastery_badges"]) == 3 and p["mastery_points"] == 725
    assert {b["category"] for b in p["mastery_badges"]} == {"film","history","flags"}
    assert "İlk düzgün cavab" in p["achievements"]  # retained, not shown
    app.handlers.handle(update("/cultureme"))
    card = app.bot.pictures[-1]
    assert Image.open(BytesIO(card[1])).size == (1440,900)
    assert "İlk düzgün cavab" not in card[2] and "bölməni seç" in card[2]
    app.handlers.handle(update(cb="card:1:awards", mid=app.bot.seq))
    detail = app.bot.edits[-1][3]
    assert "Kateqoriya ustalığı" in detail and "Film/Serial · Ustad" in detail
    assert "Ustalıq xalı · 725" in detail and "Nailiyyət xalı" not in detail
    profile = miniapp.dashboard(app.db, {"id":1,"first_name":"Ozan"})["profile"]
    assert len(profile["mastery"]) == 11
    assert profile["mastery_points"] == 725 and profile["score"] == p["score"]


def test_three_card_positions_without_inventing_unearned_badges(app):
    insert_events(app.db,"film",50)
    insert_events(app.db,"history",30,at=1000)
    p = passport.data(app.db,1,"Ozan","ozan")
    assert len(p["mastery_badges"]) == 2
    assert p["mastery_points"] == 50
    two = Image.open(passport.render(p)).copy()
    # A third locked slot is visibly drawn even though only two awards exist.
    from culture import mastery_badges
    from PIL import ImageDraw
    canvas = Image.new("RGB",(1440,900),"black")
    mastery_badges.draw(ImageDraw.Draw(canvas),p["mastery_badges"],"white","#b8b8b8")
    assert canvas.crop((1060,697,1130,768)).getbbox() is not None
    old_hash = passport.card_hash(p)
    insert_events(app.db,"art",30,at=2000)
    updated = passport.data(app.db,1,"Ozan","ozan")
    assert len(updated["mastery_badges"]) == 3 and updated["mastery_points"] == 75
    assert passport.card_hash(updated) != old_hash
    three = Image.open(passport.render(updated)).copy()
    assert ImageChops.difference(two.crop((1060,697,1355,768)),
                                 three.crop((1060,697,1355,768))).getbbox()
