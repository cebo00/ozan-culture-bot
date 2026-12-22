from time import time
from types import SimpleNamespace as NS

from games.cultural_game.models import Player, primary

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
    assert len(keyboard) == 4
    assert len(set(q["choices"])) == 4
    assert q["choices"][q["correct_choice"]] == primary(q)
    correct = keyboard[q["correct_choice"]][0].callback_data
    wrong = keyboard[(q["correct_choice"] + 1) % 4][0].callback_data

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


def test_expert_no_hints_and_text_scoring(app):
    assert not app.game.start(-1, 1, ["book"], mode="expert")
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
