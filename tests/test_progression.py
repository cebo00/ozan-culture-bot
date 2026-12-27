from culture.progression import MAX_LEVEL, threshold, level_for, rank_for, details, tier_for
from games.cultural_game import scoring


def test_thresholds_are_exact_and_progressive():
    assert [threshold(n) for n in (1,2,3,5,10,20,50)] == [0,150,330,780,2430,7980,42630]
    for level in range(2,MAX_LEVEL+1):
        assert level_for(threshold(level)-1) == level-1
        assert level_for(threshold(level)) == level
        assert threshold(level+1)-threshold(level) == 150 + (level-1)*30
    assert rank_for(4) != rank_for(5)
    assert rank_for(99) != rank_for(100)
    assert rank_for(100) == rank_for(250)
    assert threshold(100) == 160380
    assert level_for(threshold(100) + 10_000_000) == 100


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



def test_tier_boundaries_are_exact_and_level_100_is_capped():
    for level, tier in ((1,"Silver"), (35,"Silver"), (36,"Platinum"), (75,"Platinum"),
                        (76,"Gold"), (99,"Gold"), (100,"Gold")):
        p = details({"score": threshold(level)})
        assert p["level"] == level and p["tier"] == tier_for(level) == tier
        assert p["max_level"] == 100
        if level < 100:
            assert p["next_level_xp"] == threshold(level+1)
            assert p["xp_to_next"] > 0
        else:
            assert p["next_level_xp"] is None and p["xp_to_next"] == 0
    xp = threshold(500)
    p = {"score": xp}
    highest = details(p)
    assert highest["level"] == 100 and highest["tier"] == "Gold"
    assert highest["rank"] == rank_for(100)
    assert highest["xp_to_next"] == 0 and highest["next_level_xp"] is None
    assert "Zirvə nişanı" in highest["achievements"]
    assert "Əfsanə nişanı" not in highest["achievements"]
    assert p["score"] == xp
