"""IMDb's official non-commercial dataset; no API key or fabricated fallback."""
import gzip
import re
import threading
import time

import requests
from urllib3.exceptions import HTTPError

URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"
TTL = 3600
BACKOFF = 120
LIMIT = 96 * 1024 * 1024
MAX_COMPRESSED = 32 * 1024 * 1024
_lock = threading.Lock()
_cache = {}
_attempt = {}


def parse(stream, ids, *, deadline):
    found = {}
    total = 0
    if stream.readline(1024) != b"tconst\taverageRating\tnumVotes\n":
        raise ValueError("IMDb ratings header changed")
    while True:
        if time.monotonic() > deadline:
            raise TimeoutError("IMDb dataset deadline")
        line = stream.readline(256)
        if not line:
            break
        total += len(line)
        if total > LIMIT or not line.endswith(b"\n"):
            raise ValueError("IMDb dataset size exceeded")
        qid, score, *_ = line.strip().split(b"\t")
        key = qid.decode("ascii")
        if key in ids and re.fullmatch(rb"(?:[1-9]|10)\.\d", score):
            value = float(score)
            if 1 <= value <= 10:
                found[key] = score.decode("ascii")
        if len(found) == len(ids):
            return found
    return found


def fetch(ids):
    deadline = time.monotonic() + 60
    with requests.get(URL, stream=True, timeout=(10, 15), allow_redirects=False) as response:
        if response.status_code != 200:
            raise OSError("IMDb dataset HTTP " + str(response.status_code))
        length = response.headers.get("Content-Length")
        if length is not None and not 0 < int(length) <= MAX_COMPRESSED:
            raise ValueError("IMDb compressed size too large")
        # Streaming parse also caps decompressed bytes and wall time even
        # if the server uses chunked transfer without a content-length.
        with gzip.GzipFile(fileobj=response.raw) as stream:
            return parse(stream, ids, deadline=deadline)


def rating(imdb_id):
    """Only the current editorial title's official score, cached one hour in memory."""
    if not re.fullmatch(r"tt\d{7,10}", imdb_id):
        raise ValueError("Invalid IMDb identifier")
    with _lock:
        now = time.monotonic()
        cached = _cache.get(imdb_id)
        if cached and now - cached[0] < TTL:
            return cached[1]
        if imdb_id in _attempt and now - _attempt[imdb_id] < BACKOFF:
            raise OSError("IMDb dataset retry pending")
        # Bounded memory; raw data and vote counts are never persisted.
        for key in list(_attempt):
            if now - _attempt[key] >= BACKOFF:
                del _attempt[key]
        for key in list(_cache):
            if now - _cache[key][0] >= TTL:
                del _cache[key]
        if len(_cache) >= 8:
            del _cache[min(_cache, key=lambda key: _cache[key][0])]
        _attempt[imdb_id] = now
        try:
            fresh = fetch({imdb_id})
        except (HTTPError, EOFError, UnicodeError) as exc:
            raise OSError("IMDb dataset incomplete") from exc
        if imdb_id not in fresh:
            raise ValueError("IMDb rating missing from dataset")
        _cache[imdb_id] = (time.monotonic(), fresh[imdb_id])
        return fresh[imdb_id]
