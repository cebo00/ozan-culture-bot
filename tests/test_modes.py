from time import time
from types import SimpleNamespace as NS

from games.cultural_game.models import Player, primary
from games.cultural_game.questions import choice_options

P = Player(1, "Aysel")
Q = Player(2, "Rəna")


def click(app, data, mid, player=P):
    cb = NS(
        id="callback",
        data=data,
        message=NS(message_id=mid, chat=NS(id=-1, type="group"), date=time()),
        from_user=NS(id=player.uid, first_name=player.name, last_name=None, is_bot=False),
    )
    app.handlers.handle(NS(callback_query=cb, channel_post=None))


def test_easy_menu_votes_private_and_once(app):
    click(app, "mode:1:easy", 50)
    click(app, "go:1:book", 50)
    assert app.state()["mode"] == "easy"
    for player in (P, Q):
        app.game.lobby(-1, None, player, "join")
    app.game.lobby(-1, None, P, "play")
    g = app.state()
    q = g["questions"][0]
    keyboard = app.bot.messages[-1][2].keyboard
    assert [len(row) for row in keyboard] == [2, 2]
    options = [button for row in keyboard for button in row]
    assert [button.text for button in options] == q["choices"]
    assert len(set(q["choices"])) == 4
    assert q["choices"][q["correct_choice"]] == primary(q)
    correct = options[q["correct_choice"]].callback_data
    wrong = options[(q["correct_choice"] + 1) % 4].callback_data

    app.game.answer(-1, P, primary(q))
    assert app.state()["players"] == {}
    click(app, correct, g["last_id"], Player(3, "Kənar"))
    assert app.state()["players"] == {}
    click(app, wrong, g["last_id"], P)
    click(app, correct, g["last_id"], P)
    assert "artıq" in app.bot.answers[-1]
    assert app.state()["deadline"] == g["deadline"]
    click(app, correct, g["last_id"], Q)
    assert app.bot.answers[-1] == "Cavabınız qəbul edildi."
    assert set(app.state()["awards"]) == {"main:2"}


def test_easy_recovery_does_not_end_vote_window(app):
    assert not app.game.start(-1, 1, ["book"], mode="easy")
    for player in (P, Q):
        app.game.lobby(-1, None, player, "join")
    app.game.lobby(-1, None, P, "play")
    g = app.state()
    q = g["questions"][0]
    app.game.vote(-1, P, g["sid"], 0, q["correct_choice"], g["last_id"])
    app.game.recover()
    assert app.state()["deadline"] == g["deadline"]


def test_expert_cannot_start_new_game_but_old_game_scores(app):
    click(app, "mode:1:expert", 50)
    assert "Yanlış oyun rejimi" in app.bot.answers[-1]
    assert app.state() is None
    assert app.game.start(-1, 1, ["book"], mode="expert")
    assert not app.game.start(-1, 1, ["book"])
    app.db.cultural_games.update_one({"_id": -1}, {"$set": {"mode": "expert", "schedule": []}})
    app.game.lobby(-1, None, P, "join")
    app.game.lobby(-1, None, P, "play")
    g = app.state()
    assert g["schedule"] == []
    assert g["due"] == g["deadline"]
    app.clock.advance(25)
    app.game.tick(-1)
    assert not any("İpucu" in message[1] for message in app.bot.messages)
    app.game.answer(-1, P, primary(g["questions"][0]))
    assert app.state()["awards"]["main:1"]["points"] == 10


def test_easy_has_four_distinct_choices_across_categories(db):
    from games.cultural_game.answer_validator import normalize
    from games.cultural_game.models import CATEGORIES
    from games.cultural_game.questions import choose

    for category in CATEGORIES:
        questions = choose(db, -1, [category], 30, mode="easy")
        assert len(questions) == 30
        for q in questions:
            assert len({normalize(a) for a in q["choices"]}) == 4
            assert q["choices"][q["correct_choice"]] == primary(q)


def test_related_choices_prefer_similar_works_and_reject_aliases():
    def work(title, *, category="music", genre="Opera", creator="Müəllif", year="1910", alias=None):
        return {
            "_id": title, "category": category, "question_type": "clue",
            "answers": {"title": [title] + ([alias] if alias else []), "creator": [creator]},
            "bonus": {"year": [year], "genre": [genre]},
        }

    correct = work("Birinci opera", alias="Məlum əsər")
    siblings = [work("İkinci opera"), work("Üçüncü opera"), work("Dördüncü opera")]
    options, selected = choice_options(correct, [
        work("Məlum əsər"),
        work("Eyni adda film", category="film"),
        work("Müasir mahnı", genre="Pop", creator="İfaçı", year="2020"),
        *siblings,
    ])
    assert options[selected] == "Birinci opera"
    assert set(options) == {"Birinci opera", *(primary(x) for x in siblings)}


def test_default_menu_easy_resets_for_each_new_menu_and_classic_is_optional(app):
    from games.cultural_game.handlers import menu

    def checked(keyboard):
        return [b.callback_data for row in keyboard.keyboard for b in row
                if b.callback_data.startswith("mode:") and b.text.startswith("✓ ")]

    assert checked(menu(app.db, 1)) == ["mode:1:easy"]
    click(app, "go:1:custom", 50)
    assert checked(app.bot.keys[-1]) == ["mode:1:easy"]
    click(app, "mode:1:classic", 50)
    assert checked(app.bot.keys[-1]) == ["mode:1:classic"]
    click(app, "pick:1:book", 50)
    assert checked(app.bot.keys[-1]) == ["mode:1:classic"]
    click(app, "go:1:selected", 50)
    assert app.state()["mode"] == "classic"
    app.game.stop(-1, 1, False)
    assert checked(menu(app.db, 1)) == ["mode:1:easy"]
    click(app, "go:1:book", 51)
    assert app.state()["mode"] == "easy"


def test_easy_speed_awards_persist_through_restart_and_reset_each_round(app):
    from games.cultural_game.engine import Engine
    from games.cultural_game.handlers import Handlers
    from games.cultural_game import scoring
    from culture.profile import rules

    players = [Player(uid, f"Oyunçu {uid}") for uid in (10, 20, 30, 40, 50)]
    app.db.group_settings.insert_one({"_id": -1, "rounds": 2})
    click(app, "go:10:book", 50, players[0])
    for p in players:
        app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, players[0], "play")
    first = app.state()
    q = first["questions"][0]
    correct = f"vote:{first['sid']}:0:{q['correct_choice']}"
    wrong = f"vote:{first['sid']}:0:{(q['correct_choice'] + 1) % 4}"

    assert "10, ikinci 8" in rules(app.cfg)
    # A wrong answer consumes that player's vote but does not take a rank.
    click(app, wrong, first["last_id"], players[0])
    click(app, correct, first["last_id"], players[1])
    assert app.state()["pending"]["20"]["points"] == 10
    click(app, correct, first["last_id"], players[1])
    assert "artıq" in app.bot.answers[-1]
    assert app.state()["pending"]["20"]["points"] == 10
    assert not list(app.db.cultural_scores.find({"award": "main"}))

    app.game = Engine(app.db, app.io, app.cfg, app.clock)
    app.handlers = Handlers(app.game, app.culture)
    app.game.recover()
    assert app.state()["deadline"] == first["deadline"]
    # Same-clock callbacks still have distinct rank, following acceptance order.
    for p in players[2:]:
        click(app, correct, first["last_id"], p)
    assert app.state()["phase"] == "pause"
    points = {row["user"]: row["points"] for row in app.db.cultural_scores.find({"award": "main"})}
    assert points == {20: 10, 30: 8, 40: 6, 50: 6}
    assert app.db.cultural_scores.find_one({"award": "player", "user": 10})["points"] == 0
    caption = app.bot.pictures[-1][2]
    assert "Oyunçu 20  +10 xal" in caption and "Oyunçu 30  +8 xal" in caption
    assert "Oyunçu 40  +6 xal" in caption and "Oyunçu 50  +6 xal" in caption
    assert "Oyunçu 10" not in caption
    click(app, correct, first["last_id"], players[2])
    app.game.recover()
    assert {row["user"]: row["points"] for row in app.db.cultural_scores.find({"award": "main"})} == points

    app.clock.advance(3)
    app.game.tick(-1)
    second = app.state()
    assert second["phase"] == "question" and second["index"] == 1
    correct_second = f"vote:{second['sid']}:1:{second['questions'][1]['correct_choice']}"
    click(app, correct, first["last_id"], players[0])
    assert app.state()["players"] == {}
    for p in reversed(players):
        click(app, correct_second, second["last_id"], p)
    assert app.state()["phase"] == "pause"
    assert {row["user"]: row["points"] for row in app.db.cultural_scores.find({"award": "main", "round": 1})} == {
        50: 10, 40: 8, 30: 6, 20: 6, 10: 6,
    }
    totals = {r["_id"]: r["score"] for r in scoring.totals(app.db)}
    assert totals == {10: 6, 20: 16, 30: 14, 40: 14, 50: 16}


def test_easy_concurrent_workers_assign_distinct_ranks(app):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from games.cultural_game.engine import Engine
    from games.cultural_game.handlers import Handlers

    players = [Player(uid, str(uid)) for uid in range(1, 7)]
    app.game.start(-1, 1, ["book"], mode="easy")
    for p in players:
        app.game.lobby(-1, None, p, "join")
    app.game.lobby(-1, None, players[0], "play")
    g = app.state()
    mid = g["last_id"]
    correct = f"vote:{g['sid']}:0:{g['questions'][0]['correct_choice']}"
    barrier = Barrier(len(players))

    class ContendedCollection:
        """Force the very first read of each process's vote to be stale."""
        def __init__(self, collection):
            self.collection = collection
            self.first = True

        def __getattr__(self, attr):
            return getattr(self.collection, attr)

        def update_one(self, query, changes):
            if self.first and query.get("phase") == "question":
                self.first = False
                barrier.wait(5)
            return self.collection.update_one(query, changes)

    def vote(p):
        engine = Engine(app.db, app.io, app.cfg, app.clock)
        engine.games = ContendedCollection(engine.games)
        worker = NS(handlers=Handlers(engine, app.culture))
        click(worker, correct, mid, p)

    with ThreadPoolExecutor(max_workers=len(players)) as executor:
        list(executor.map(vote, players))

    assert app.state()["phase"] == "pause"
    rows = list(app.db.cultural_scores.find({"award": "main"}))
    assert len(rows) == len(players)
    assert sorted(row["points"] for row in rows) == [6, 6, 6, 6, 8, 10]
    assert len({row["user"] for row in rows}) == len(players)
    assert len([caption for _, _, caption in app.bot.pictures if "Düzgün cavab verənlər" in caption]) == 1


def test_every_wrong_vote_advances_early(app):
    click(app, "mode:1:easy", 50)
    click(app, "go:1:book", 50)
    for player in (P, Q):
        app.game.lobby(-1, None, player, "join")
    app.game.lobby(-1, None, P, "play")
    first = app.state()
    wrong = (first["questions"][0]["correct_choice"] + 1) % 4
    cb = f"vote:{first['sid']}:0:{wrong}"
    click(app, cb, first["last_id"], P)
    assert app.state()["phase"] == "question"
    click(app, cb, first["last_id"], Q)
    paused = app.state()
    assert paused["phase"] == "pause" and not paused["awards"]
    assert paused["due"] == app.clock() + 2
    assert paused["due"] < first["deadline"]
    app.clock.advance(2)
    app.game.tick(-1)
    assert app.state()["phase"] == "question" and app.state()["index"] == 1
    assert app.state()["players"] == {}


def test_recover_all_easy_answers_with_stale_due(app):
    app.game.start(-1, 1, ["book"], mode="easy")
    for player in (P, Q):
        app.game.lobby(-1, None, player, "join")
    app.game.lobby(-1, None, P, "play")
    first = app.state()
    app.db.cultural_games.update_one({"_id": -1}, {"$set": {
        "players": {str(p.uid): {"name": p.name, "at": app.clock()} for p in (P, Q)},
        "due": first["deadline"],
    }})
    app.game.recover()
    assert app.state()["phase"] == "pause"
    app.clock.advance(2)
    app.game.tick(-1)
    assert app.state()["index"] == 1


def test_mixed_with_oversized_music_archive(db):
    from collections import Counter
    from culture.clips import question
    from games.cultural_game.models import CATEGORIES, public_category
    from games.cultural_game.questions import choose

    db.cultural_questions.insert_many([
        question(i, {"title": f"Sınaq əsəri {i}", "artist": "Sınaq müəllifi"})
        for i in range(1, 401)
    ])
    for mode in ("easy", "classic"):
        rounds = choose(db, -1, CATEGORIES, 2 * len(CATEGORIES), mode=mode)
        cats = [public_category(q["category"]) for q in rounds]
        n = len(CATEGORIES)
        assert len(rounds) == len({q["_id"] for q in rounds}) == 2 * n
        assert set(cats[:n]) == set(cats[n:2*n]) == set(CATEGORIES)
        assert all(a != b for a, b in zip(cats, cats[1:]))
        assert max(Counter(cats).values()) - min(Counter(cats).values()) <= 1
        if mode == "easy":
            assert all(len(q["choices"]) == 4 for q in rounds)
    assert all("audio_post" in q for q in choose(db, -1, ["music"], 30, listen=True))
