from io import BytesIO
from PIL import Image
from culture import passport
from games.cultural_game import scoring
from test_telegram import update


def test_passport_command_cache_and_data_refresh(app):
    app.handlers.handle(update("/cultureme"))
    photo = app.bot.pictures[-1]
    assert Image.open(BytesIO(photo[1])).size == (1440,900)
    assert "Statistikam" in photo[2]
    app.handlers.handle(update("/cultureme"))
    assert app.bot.pictures[-1][1] == "valid-file-id"
    app.db.cultural_scores.insert_one({"user":1,"name":"Şəbnəm","award":"main",
        "category":"music","session":"x","round":0,"points":10,"at":app.clock()})
    app.handlers.handle(update("/cultureme"))
    assert isinstance(app.bot.pictures[-1][1],bytes)
    app.handlers.handle(update(cb="card:1:games", mid=app.bot.seq))
    assert "100%" in app.bot.edits[-1][3]
    assert app.db.passport_cache.count_documents({"_id":1}) == 1


def test_private_and_disable(app, monkeypatch):
    app.handlers.handle(update("/passport"))
    assert not app.bot.pictures and app.bot.messages[-1][2]
    app.handlers.handle(update("/passport",chat=1))
    assert app.bot.pictures[-1][0] == 1
    monkeypatch.setenv("PASSPORT_ENABLED","off")
    app.handlers.handle(update("/cultureme"))
    assert "Statistikam" in app.bot.messages[-1][1]


def test_wins_idempotence_and_ties(db):
    rows=[{"_id":1,"score":10},{"_id":2,"score":10},{"_id":3,"score":5}]
    for _ in range(2):
        scoring.record_game_winners(db,"game",rows)
    assert passport.data(db,1)["wins"] == passport.data(db,2)["wins"] == 1
    assert passport.data(db,3)["wins"] == 0


def test_avatar_and_username_change_refreshes_cache(app, monkeypatch):
    from types import SimpleNamespace
    def image_bytes(color):
        image = Image.new("RGB",(64,64),color)
        f=BytesIO()
        image.save(f,"PNG")
        return f.getvalue()
    img=[image_bytes("red")]
    monkeypatch.setattr(app.bot,"get_user_profile_photos",
                        lambda uid, limit: SimpleNamespace(photos=[[SimpleNamespace(file_id="avatar")]]),
                        raising=False)
    monkeypatch.setattr(app.bot,"get_file",lambda _: SimpleNamespace(file_path="photos/avatar"),raising=False)
    monkeypatch.setattr(app.bot,"download_file",lambda _: img[0],raising=False)
    passport.send(app.bot,app.db,1,1,"Oyunçu","ozan")
    passport.send(app.bot,app.db,1,1,"Oyunçu","ozan")
    assert app.bot.pictures[-1][1]=="valid-file-id"
    img[0]=image_bytes("blue")
    passport.send(app.bot,app.db,1,1,"Oyunçu","ozan")
    assert isinstance(app.bot.pictures[-1][1],bytes)
    passport.send(app.bot,app.db,1,1,"Oyunçu","ozan2")
    assert isinstance(app.bot.pictures[-1][1],bytes)
    row=app.db.passport_cache.find_one({"_id":1})
    assert set(row)=={"_id","card_hash","file_id"}


def test_telegram_stable_avatar_id_avoids_download_on_cache_hit(app, monkeypatch):
    from types import SimpleNamespace as NS
    avatar_ids=["original"]
    downloads=[]
    f=BytesIO()
    Image.new("RGB",(64,64),"green").save(f,"PNG")
    monkeypatch.setattr(app.bot,"get_user_profile_photos",
                        lambda *_args, **_kw: NS(photos=[[NS(file_id="avatar",file_unique_id=avatar_ids[0])]]),raising=False)
    monkeypatch.setattr(app.bot,"get_file",lambda _: NS(file_path="photos/avatar"),raising=False)
    def download(_):
        downloads.append(1)
        return f.getvalue()
    monkeypatch.setattr(app.bot,"download_file",download,raising=False)
    passport.send(app.bot,app.db,1,1,"Ozan","ozan")
    passport.send(app.bot,app.db,1,1,"Ozan","ozan")
    assert len(downloads)==1
    assert app.bot.pictures[-1][1]=="valid-file-id"
    avatar_ids[0]="new"
    passport.send(app.bot,app.db,1,1,"Ozan","ozan")
    assert len(downloads)==2
    assert isinstance(app.bot.pictures[-1][1], bytes)


def test_card_uses_telegram_nick_instead_of_full_name(app):
    p=passport.data(app.db,1,"Test name surname","ozan_example")
    assert p["nick"]=="@ozan_example"
    assert passport.data(app.db,1,"Görünən nick",None)["nick"]=="Görünən nick"



def test_tier_card_automatic_crossings_and_cap(app):
    from culture.progression import threshold
    old = None
    colors = {}
    for level, tier in ((35,"Silver"), (36,"Platinum"), (75,"Platinum"),
                        (76,"Gold"), (100,"Gold"), (101,"Gold")):
        total = threshold(level)
        app.db.cultural_scores.update_one({"_id":"tier-xp"}, {"$set":{
            "user":1,"name":"Ozan","award":"main","category":"book",
            "session":"tier-test","round":0,"points":total,"at":1,
        }}, upsert=True)
        p = passport.data(app.db,1,"Ozan","ozan")
        assert p["level"] == min(level,100) and p["tier"] == tier
        h = passport.card_hash(p)
        # Every level/score boundary (including score gains at the cap) refreshes.
        assert h != old
        old = h
        app.handlers.handle(update("/cultureme"))
        photo = app.bot.pictures[-1]
        assert isinstance(photo[1],bytes)
        with Image.open(BytesIO(photo[1])) as card:
            assert card.size == (1440,900)
            colors.setdefault(tier,card.getpixel((15,15)))
        app.handlers.handle(update(cb="card:1:level", mid=app.bot.seq))
        detail = app.bot.edits[-1][3]
        assert f"LVL {min(level,100)} · {tier}" in detail
        assert passport.template_for(p).is_file()
        if level >= 100:
            assert "Maksimum səviyyə · LVL 100" in detail
            assert "Növbəti səviyyəyə" not in detail and "LVL 101" not in detail
            assert p["score"] == total
        app.handlers.handle(update("/cultureme"))
        assert app.bot.pictures[-1][1] == "valid-file-id"
    assert len(set(colors.values())) == 3
    assert app.db.passport_cache.count_documents({"_id":1}) == 1
