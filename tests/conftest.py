import os
from types import SimpleNamespace as NS
from uuid import uuid4

import mongomock
import pytest
from pymongo import MongoClient

from config import Settings
from culture.daily import Culture
from culture.transport import Telegram
from database import prepare
from games.cultural_game.engine import Engine
from games.cultural_game.handlers import Handlers
from games.cultural_game.questions import load, seed


class FakeBot:
    def __init__(self):
        self.messages = []
        self.pictures = []
        self.photo_keys = []
        self.answers = []
        self.keys = []
        self.edits = []
        self.deleted = []
        self.fail = False
        self.seq = 100

    def send_message(self, chat, text, **kw):
        self.seq += 1
        self.messages.append((chat, text, kw.get("reply_markup")))
        return NS(message_id=self.seq)

    def send_photo(self, chat, photo, **kw):
        if self.fail:
            raise OSError("offline")
        self.seq += 1
        self.photo_keys.append(kw.get("reply_markup"))
        self.pictures.append(
            (chat, photo if isinstance(photo, str) else photo.read(), kw.get("caption"))
        )
        return NS(message_id=self.seq, photo=[NS(file_id="valid-file-id")])

    def edit_message_caption(self, caption, chat_id, message_id, reply_markup=None):
        self.edits.append(("photo", chat_id, message_id, caption, reply_markup))

    def edit_message_text(self, text, chat_id, message_id, reply_markup=None, **kw):
        self.edits.append(("text", chat_id, message_id, text, reply_markup))

    def delete_message(self, chat, mid):
        self.deleted.append((chat, mid))
        return True

    def answer_callback_query(self, id, text=None):
        self.answers.append(text)

    def edit_message_reply_markup(self, chat, mid, reply_markup=None):
        self.keys.append(reply_markup)

    def get_chat_member(self, chat, uid):
        return NS(status="administrator" if uid == 10 else "member")


class Clock:
    def __init__(self):
        self.now = 1756800000

    def __call__(self):
        return self.now

    def advance(self, n):
        self.now += n


@pytest.fixture(scope="session")
def data():
    return list(load().values())


@pytest.fixture(scope="session")
def client():
    uri = os.getenv("TEST_MONGO_URI", "").strip()
    c = (
        MongoClient(uri, serverSelectionTimeoutMS=6000)
        if uri
        else mongomock.MongoClient()
    )
    yield c
    c.close()


@pytest.fixture
def db(client):
    name = "ozan_test_" + uuid4().hex
    db = client[name]
    prepare(db)
    seed(db)
    yield db
    client.drop_database(name)


@pytest.fixture
def app(db):
    clock = Clock()
    bot = FakeBot()
    io = Telegram(bot, db)
    cfg = Settings()
    game = Engine(db, io, cfg, clock)
    culture = Culture(db, io, cfg, clock)
    return NS(
        bot=bot,
        io=io,
        game=game,
        cfg=cfg,
        clock=clock,
        culture=culture,
        handlers=Handlers(game, culture),
        db=db,
        state=lambda chat=-1: db.cultural_games.find_one({"_id": chat}),
    )
