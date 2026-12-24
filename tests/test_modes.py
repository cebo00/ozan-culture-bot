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
