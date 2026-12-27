"""Release acceptance: exactly fifty new playable questions per category."""
import json
from collections import Counter, defaultdict

from config import ROOT
from culture.film_posters import MANIFEST, valid
from games.cultural_game.answer_validator import normalize
from games.cultural_game.models import primary
from games.cultural_game.questions import choice_options, load, _related_features


def test_new_questions_have_unique_usable_choices():
    bank = load(ROOT / 'data')['cultural_questions']
    reviewed = json.loads(MANIFEST.read_text())
    limits = {'film': 269, 'history': 91}
    original_ids = {q['_id'] for q in json.loads((ROOT / 'data' / 'cultural_questions.json').read_text())}
    new = [q for q in bank if q['_id'] in original_ids and not q['_id'].startswith('serial_') and q['_id'].rsplit('_', 1)[-1].isdigit()
           and int(q['_id'].rsplit('_', 1)[-1]) > limits.get(q['category'], 60)]
    assert Counter(q['category'] for q in new) == {q['category']: 50 for q in bank if q["_id"] in original_ids}
    by_category = defaultdict(list)
    for row in bank:
        if row['category'] == 'film':
            if row['_id'] not in reviewed:
                continue
        elif not row['enabled']:
            continue
        by_category[row['category']].append(row)
    for row in new:
        if row['category'] == 'film':
            assert valid(reviewed[row['_id']], row)
        else:
            assert row['enabled']
        options, idx = choice_options(row, by_category[row['category']])
        assert len(options) == len({normalize(x) for x in options}) == 4, row['_id']
        assert options[idx] == primary(row), row['_id']


def test_relevance_recognizes_sci_fi_and_same_director():
    bank = {q['_id']: q for q in load(ROOT / 'data')['cultural_questions']}
    _, tags, _, _, _ = _related_features(bank['film_282'])
    assert 'sci-fi' in tags['genre'] and 'fantasy' not in tags['genre']
    assert normalize('Ceyms Kemeron') in tags['creator']
    choices, _ = choice_options(bank['film_282'], list(bank.values()))
    assert 'Avatar' in choices
    assert 'Charlie and the Chocolate Factory' not in choices
