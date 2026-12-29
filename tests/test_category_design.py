"""Keep all public categories styled and selectable in the Mini App."""
from html.parser import HTMLParser
from pathlib import Path
import re

from games.cultural_game.models import CATEGORIES


WEB = Path(__file__).resolve().parents[1] / "culture" / "web"


def test_public_category_cards_have_distinct_accents_and_exact_names():
    class Categories(HTMLParser):
        def __init__(self):
            super().__init__()
            self.selecting = False
            self.key = None
            self.labels = {}

        def handle_starttag(self, tag, attributes):
            values = dict(attributes)
            if tag == "select":
                self.selecting = values.get("id") == "category"
            elif self.selecting and tag == "option":
                self.key = values["value"]

        def handle_data(self, data):
            if self.selecting and self.key:
                self.labels[self.key] = self.labels.get(self.key, "") + data

        def handle_endtag(self, tag):
            if tag == "option":
                self.key = None
            elif tag == "select":
                self.selecting = False

    parser = Categories()
    parser.feed((WEB / "index.html").read_text())
    assert parser.labels == {"mixed": "🎲 Qarışıq rejim", **CATEGORIES}
    css = (WEB / "style.css").read_text()
    palettes = dict(re.findall(r'\[data-category="([^"]+)"\]\{--category-ink:([^;]+);--category-bg:[^}]+\}', css))
    assert set(palettes) == set(parser.labels)
    assert len(set(palettes.values())) == len(palettes)
    assert ".categoryGrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))" in css
