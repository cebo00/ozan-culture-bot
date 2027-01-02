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
    assert counts == {c: 90 if c == "world_culture" else 40 if c == "flags" else 20 for c in CATEGORIES if c not in {"aphorisms", "animals"}}
    bank = questions.load()["cultural_questions"]
    assert len(bank) == len({q["_id"] for q in bank}) == 2333
    visual = [q for q in rows if q["category"] in ("art", "architecture", "world_culture", "flags")]
    assert len(visual) == 170
    for q in visual:
        assert ready(q) and q["media"]["clue"] and read_visual(q["media"])
    db = mongomock.MongoClient().db
    questions.seed(db)
    buttons = menu(db, 42).to_dict()["inline_keyboard"]
    pair = next(row for row in buttons if any(b["callback_data"] == "go:42:world_culture" for b in row))
    assert [b["text"] for b in pair] == ["📜 Tarix", "🌎 Dünya Mədəniyyəti"]


def test_all_2265_playable_questions_have_three_meaningful_choices():
    db = mongomock.MongoClient().db
    questions.seed(db, include_variants=False)
    assert apply(db) == 560
    candidates = list(db.cultural_questions.find({"enabled": True})) + list(questions.supplemental_bank())
    labels = defaultdict(list)
    for q in candidates:
        labels[q["category"], primary(q)].append(q)
    for category in CATEGORIES:
        classic = questions.choose(db, -1, [category], 2000)
        easy = questions.choose(db, -1, [category], 2000, mode="easy")
        target = 560 if category == "film" else 350 if category == "literature" else 150 if category == "history" else 90 if category == "world_culture" else 195 if category == "flags" else 250 if category == "animals" else 150 if category == "aphorisms" else 130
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
                if category in ("world_culture", "art", "architecture", "flags", "animals", "aphorisms"):
                    assert any(questions._related_features(other)[0] == features[0] for other in peers)



def test_flag_category_upgrade_and_all_countries():
    db = mongomock.MongoClient().db
    rows = questions.load()["cultural_questions"]
    flags = [q for q in rows if q["category"] == "flags"]
    assert len(flags) == len({q["flag_code"] for q in flags}) == 195
    assert {"az", "va", "ps", "af", "sy", "np", "us", "cn"} <= {q["flag_code"] for q in flags}
    assert len([q for q in rows if q["category"] == "world_culture"]) == 90
    assert all("flag" not in q.get("quiz_tags", {}).get("entity", ()) for q in rows
               if q["category"] == "world_culture")
    transferred = [q for q in flags if q["_id"].startswith("world_flag_")]
    assert len(transferred) == 40
    # Simulate the live v2.7 bank and prove we never rewrite history or scores.
    old = [{**q, "category": "world_culture"} for q in transferred]
    db.cultural_questions.insert_many(old)
    db.cultural_questions.update_one({"_id": old[0]["_id"]}, {"$set": {"enabled": False, "text": "local edit"}})
    db.cultural_scores.insert_one({"_id": "past-score", "category": "world_culture", "points": 10})
    db.cultural_history.insert_one({"_id": "past-round", "question": old[0]["_id"], "chat": 1})
    questions.seed(db)
    questions.seed(db)
    saved = db.cultural_questions.find_one({"_id": old[0]["_id"]})
    assert saved["category"] == "flags" and not saved["enabled"] and saved["text"] == "local edit"
    assert saved["media"] == old[0]["media"] and saved["answers"] == old[0]["answers"]
    assert db.cultural_scores.find_one({"_id": "past-score"})["points"] == 10
    assert db.cultural_scores.find_one({"_id": "past-score"})["category"] == "world_culture"
    assert db.cultural_history.find_one({"_id": "past-round"})["question"] == old[0]["_id"]
    assert db.cultural_questions.count_documents({"category": "flags"}) == 195
    assert db.cultural_questions.count_documents({"category": "world_culture"}) == 90


def test_flag_choices_visual_similarity_and_menu():
    from html.parser import HTMLParser
    db = mongomock.MongoClient().db
    questions.seed(db, include_variants=False)
    flags = {primary(q): q for q in db.cultural_questions.find({"category": "flags"})}
    assert len(flags) == 195
    for q in questions.choose(db, -1, ["flags"], 195, mode="easy"):
        peers = [flags[label] for label in q["choices"] if label != primary(q)]
        assert len(peers) == 3
        assert all(other["flag_code"] in q["flag_peers"] for other in peers)
        assert all(frozenset((q["flag_code"], other["flag_code"])) not in
                   {frozenset(("ro", "td")), frozenset(("id", "mc")), frozenset(("nl", "lu"))}
                   for other in peers)
    buttons = menu(db, 42).to_dict()["inline_keyboard"]
    assert any(b["text"] == "🏳️ Bayraqlar" and b["callback_data"] == "go:42:flags"
               for row in buttons for b in row)
    class Select(HTMLParser):
        category = False
        values = set()
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "select":
                self.category = attrs.get("id") == "category"
            elif tag == "option" and self.category:
                self.values.add(attrs["value"])
        def handle_endtag(self, tag):
            if tag == "select":
                self.category = False
    parser = Select()
    parser.feed((ROOT / "culture/web/index.html").read_text())
    assert parser.values == {"mixed", *CATEGORIES}
