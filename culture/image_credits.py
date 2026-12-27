"""Keep visual attributions available without extending each quiz result."""
from functools import lru_cache
from html import escape
from urllib.parse import quote, urljoin

from config import mini_app_url


def credit_path(qid):
    return "/app/image-credits#" + quote(qid, safe="")


def credit_url(qid):
    return urljoin(mini_app_url() or "https://ozan-culture-bot.onrender.com/", credit_path(qid))


@lru_cache(maxsize=1)
def credit_page():
    from games.cultural_game.questions import question_bank

    entries = []
    for q in question_bank():
        media = q.get("media")
        if not media:
            continue
        details = " · ".join(escape(str(media[k])) for k in ("attribution", "license"))
        source = f'<a href="{escape(media["source"])}">Orijinal şəkil</a>'
        if media.get("license_url"):
            source += f' · <a href="{escape(media["license_url"])}">Lisenziya</a>'
        entries.append(f'<section id="{escape(q["_id"])}"><h2>{escape(media["title"])}</h2>'
                       f'<p>{details} · ölçü dəyişdirilib</p><p>{source}</p></section>')
    return ('<!doctype html><html lang="az"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>OzanCulture · Şəkil müəllifləri</title></head><body>'
            '<h1>Şəkil müəllifləri və lisenziyalar</h1>' + "".join(entries)
            + "</body></html>").encode("utf-8")
