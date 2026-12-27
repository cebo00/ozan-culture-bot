import pytest
from games.cultural_game import questions
from games.cultural_game.models import primary


@pytest.mark.parametrize("qid,cohort", [
    ("film_002", "wedding-social-comedy"),
    ("architecture_022", "bridge"),
    ("architecture_036", "mosque"),
    ("history_084", "battle"),
    ("history_031", "document"),
    ("history_030", "inscription"),
    ("history_041", "publication"),
    ("music_006", "western-ballet"),
    ("art_020", "post-impressionism"),
    ("book_008", "dystopian"),
    ("theatre_006", "shakespeare-tragedy"),
    ("philosophy_001", "early-modern-knowledge"),
])
def test_actual_bank_similar_options(qid, cohort):
    bank = questions.load()["cultural_questions"]
    row = next(q for q in bank if q["_id"] == qid)
    cohort_titles = {primary(x) for x in (*bank, *questions.supplemental_bank())
                     if cohort in questions._related_features(x)[-1]}
    choices, correct = questions.choice_options(row, bank)
    assert choices[correct] == primary(row)
    if qid == "art_020":
        # The visual class is stricter than the previous era-only grouping:
        # offer other domestic/interior paintings, not unrelated landscapes.
        entity = questions._related_features(row)[0]
        matched = {primary(x) for x in (*bank, *questions.supplemental_bank())
                   if x["category"] == "art" and questions._related_features(x)[0] == entity}
        assert set(choices) <= matched
    else:
        assert set(choices) <= cohort_titles
    if qid == "architecture_036":
        assert "Təbriz Göy məscidi" not in choices  # Shares the Blue Mosque alias.


def test_archive_music_prefers_same_artist_without_classical_works():
    def track(id, title, artist):
        return {"_id": str(id), "category": "music", "audio_post": id,
                "explanation": f"İfaçı · {artist}", "answers": {"title": [title]}}
    target = track(1, "Köhnə məktub", "Müğənni")
    peers = [track(2, "Dağ çiçəyi", "Müğənni"), track(3, "Gün doğanda", "Müğənni"),
             track(4, "Küləkli axşam", "Müğənni")]
    classical = questions.load()["cultural_questions"]
    choices, _ = questions.choice_options(target, [*classical, *peers,
                                          track(5, "Yağış damlası", "Başqa ifaçı")])
    assert set(choices) == {primary(x) for x in [target, *peers]}


def test_seed_film_metadata_preserves_existing_content(db, monkeypatch):
    original = db.cultural_questions.find_one({"_id": "film_001"})
    updated = original | {
        "film_tags": {"genre": ["comedy"], "country": ["AZ"]},
        "film_lookup": {"title": "Arshin Mal Alan", "year": 1945},
    }
    monkeypatch.setattr(questions, "load",
                        lambda *_: {"cultural_questions": [updated]})
    db.cultural_questions.update_one(
        {"_id": original["_id"]},
        {"$set": {"enabled": False, "text": "Yerli redaktə",
                  "film_tags": {"genre": ["musical"], "country": ["AZ"]}},
         "$unset": {"film_lookup": ""}},
    )
    questions.seed(db)
    row = db.cultural_questions.find_one({"_id": original["_id"]})
    assert row["text"] == "Yerli redaktə"
    assert row["enabled"] is False
    assert row["answers"] == original["answers"]
    assert row["film_lookup"] == updated["film_lookup"]
    assert row["film_tags"]["genre"] == ["musical"]
