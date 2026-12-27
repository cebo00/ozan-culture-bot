"""Complete expansion and semantically related choice regression checks."""
import json
from collections import Counter, defaultdict

import mongomock
from config import ROOT
from culture.film_posters import apply
from culture.visual_media import read_visual, ready
from games.cultural_game import questions
from games.cultural_game.handlers import menu
from games.cultural_game.models import CATEGORIES, primary, public_category


def test_v27_added_records_and_menu():
    rows = json.loads((ROOT / "data/questions_v27.json").read_text())
    counts = Counter(public_category(q["category"]) for q in rows)
    assert counts == {c: 130 if c == "world_culture" else 20 for c in CATEGORIES}
    bank = questions.load()["cultural_questions"]
    assert len(bank) == len({q["_id"] for q in bank}) == 1778
    visual = [q for q in rows if q["category"] in ("art", "architecture", "world_culture")]
    assert len(visual) == 170
    for q in visual:
        assert ready(q) and q["media"]["clue"] and read_visual(q["media"])
    db = mongomock.MongoClient().db
    questions.seed(db)
    buttons = menu(db, 42).to_dict()["inline_keyboard"]
    pair = next(row for row in buttons if any(b["callback_data"] == "go:42:world_culture" for b in row))
    assert [b["text"] for b in pair] == ["📜 Tarix", "🌎 Dünya Mədəniyyəti"]


def test_all_1710_playable_questions_have_three_meaningful_choices():
    db = mongomock.MongoClient().db
    questions.seed(db)
    assert apply(db) == 560
    candidates = list(db.cultural_questions.find({"enabled": True})) + list(questions.supplemental_bank())
    labels = defaultdict(list)
    for q in candidates:
        labels[q["category"], primary(q)].append(q)
    for category in CATEGORIES:
        classic = questions.choose(db, -1, [category], 2000)
        easy = questions.choose(db, -1, [category], 2000, mode="easy")
        target = 560 if category == "film" else 350 if category == "literature" else 150 if category == "history" else 130
        assert len(classic) == len(easy) == target, category
        assert {q["_id"] for q in classic} == {q["_id"] for q in easy}
        for q in easy:
            assert len(q["choices"]) == len(set(q["choices"])) == 4
            assert q["choices"][q["correct_choice"]] == primary(q)
            features = questions._related_features(q)
            for label in q["choices"]:
                if label == primary(q):
                    continue
                peers = labels[q["category"], label]
                assert any(questions.relation_tier(q, features, other, questions._related_features(other)) >= 3
                           for other in peers), (q["_id"], label)
                if category in ("world_culture", "art", "architecture"):
                    assert any(questions._related_features(other)[0] == features[0] for other in peers)

