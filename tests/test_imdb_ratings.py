import io
import time

import pytest
from culture import imdb_ratings as imdb


def test_dataset_exact_id_and_rating():
    data = b"tconst\taverageRating\tnumVotes\ntt0085858\t5.2\t300\ntt0085859\t7.3\t600\n"
    assert imdb.parse(io.BytesIO(data), {"tt0085859"}, deadline=time.monotonic()+10) == {"tt0085859": "7.3"}


def test_rating_is_bounded_and_no_fabricated_fallback(monkeypatch):
    monkeypatch.setattr(imdb, "_cache", {})
    monkeypatch.setattr(imdb, "_attempt", {})
    calls = []
    def fetch(ids):
        calls.append(ids)
        return {"tt0085859": "7.3"}
    monkeypatch.setattr(imdb, "fetch", fetch)
    assert imdb.rating("tt0085859") == imdb.rating("tt0085859") == "7.3"
    assert calls == [{"tt0085859"}]
    with pytest.raises(ValueError):
        imdb.rating("tt0000000")
    with pytest.raises(OSError):
        imdb.rating("tt0000000")
