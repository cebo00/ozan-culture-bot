from culture.progression import threshold, level_for, rank_for, details
from games.cultural_game import scoring


def test_thresholds_are_exact_and_progressive():
    assert [threshold(n) for n in (1,2,3,5,10,20,50)] == [0,150,330,780,2430,7980,42630]
    for level in range(2,1001):
        assert level_for(threshold(level)-1) == level-1
        assert level_for(threshold(level)) == level
        assert threshold(level+1)-threshold(level) == 150 + (level-1)*30
    assert rank_for(4) != rank_for(5)
    assert rank_for(199) != rank_for(200)
    assert rank_for(200) != rank_for(250)


def test_badges_do_not_inflate_xp_or_reissue():
    p={"score":2430,"games":40,"correct":250,"wins":15,"achievements":["İlk düzgün cavab"]}
    x=details(p)
    assert x["level"]==10 and x["xp_to_next"]==420
    assert x["achievement_points"]>0
    assert "Bilicinin nişanı" in x["achievements"]
    assert "15 Culture qələbəsi" in x["achievements"]
    assert details(p)==x
    assert p["score"]==2430


def test_profile_uses_actual_points_and_retains_legacy_badges(db):
    db.cultural_scores.insert_one({"user":1,"name":"Ozan","category":"film","session":"s1",
                                  "award":"main","points":780,"round":0,"at":1})
    p=scoring.profile_data(db,1)
    assert p["score"]==780 and p["level"]==5
    assert "İlk düzgün cavab" in p["achievements"]
    assert "Yolçunun nişanı" in p["achievements"]
    assert scoring.totals(db)[0]["score"]==780
    assert p["achievement_points"]>0
