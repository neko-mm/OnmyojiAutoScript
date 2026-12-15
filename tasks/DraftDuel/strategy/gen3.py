"""Shared hero evaluation and decision features adapted from the gen3 manuals."""
import json
from functools import lru_cache
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def heroes():
    return json.loads((ROOT / 'hero_parameters.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def fielding():
    return json.loads((ROOT / 'fielding_matrix.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def drafting():
    return json.loads((ROOT / 'selection_matrix.json').read_text(encoding='utf-8'))['draft_weights']


def transcript_keys(transcript):
    rows = transcript.values() if isinstance(transcript, dict) else transcript or ()
    return {row['pick']: row.get('template_key') for row in rows
            if isinstance(row, dict) and row.get('pick')}


def hero_score(name, key=None):
    data = heroes()
    row = data['templates'].get(key)
    if row and row['name'] == name:
        return row['score']
    return data['heroes'].get(name, {}).get('score', 0.)


@lru_cache(maxsize=1)
def soul_offsets():
    data = heroes()
    # Starting priors in normalized role units, relative to the hero's local template pool.
    roles = {'fire': ('fire_supply',), 'core': ('dps_burst', 'dps_multihit_or_pen', 'damage_amp_team'),
             'protect': ('shield', 'sustain_mitigation', 'revive_cheat_death', 'cleanse_resist'),
             'tempo': ('control', 'push_pull')}
    taxonomy = data['soul_taxonomy']
    groups = {role: set().union(*(taxonomy[tag] for tag in tags)) for role, tags in roles.items()}
    by_name = {}
    for row in data['templates'].values():
        by_name.setdefault(row['name'], []).append(row['soul_id'])
    offsets = {}
    for name, souls in by_name.items():
        for role, ids in groups.items():
            average = sum(soul in ids for soul in souls) / len(souls)
            for soul in set(souls):
                offsets.setdefault((name, soul), {})[role] = .20 * ((soul in ids) - average)
    return offsets


@lru_cache(maxsize=8192)
def features(name, key=None):
    data = heroes()
    row = data['heroes'].get(name, {})
    def coverage(metric, reference):
        return min(1., max(0., row.get(metric, 0.) / reference))

    values = dict(fire=coverage('fire', 3.), core=coverage('damage', 55000.),
                protect=max(coverage('healing', 20000.), coverage('shield', 2.5)),
                tempo=coverage('control', 2.))
    template = data['templates'].get(key)
    if template and template['name'] == name:
        for role, offset in soul_offsets()[name, template['soul_id']].items():
            values[role] = min(1., max(0., values[role] + offset))
    return values


def lineup_features(names, keys=None):
    keys = keys or {}
    cards = {name: features(name, keys.get(name)) for name in names}
    if '孔雀明王' in cards:
        peacock = cards['孔雀明王']
        protection = sum(card['protect'] for card in cards.values())
        cards['孔雀明王'] = dict(peacock, core=peacock['core'] + 0.75 * protection)
    return cards


def adjustment(names, keys=None, *, closure_weight=1.):
    cards = lineup_features(names, keys).values()
    total = {role: sum(card[role] for card in cards)
             for role in ('fire', 'core', 'protect', 'tempo')}
    w = fielding()['composition_weights']
    core = total['core']
    # Linear interpolation through the existing zero-, one- and two-core scores.
    score = (max(0., 1-core) * (w['no_core']-w['single_core'])
             + min(1., max(0., 2-core)) * w['single_core'])
    for role, missing in [('fire', 'no_fire'), ('protect', 'no_protection'), ('tempo', 'no_tempo')]:
        score += max(0., 1-total[role]) * w[missing]
    score += max(0., total['fire']-2) * w['excess_fire']
    score += max(0., total['protect']-3) * w['excess_protection']
    learned = fielding().get('expected_pairs', {})
    interaction = sum(learned.get('|'.join(sorted(pair)), 0.) for pair in combinations(dict.fromkeys(names), 2))
    bonus = fielding().get('deployment_support_bonus', {})
    ids = {heroes()['heroes'].get(name, {}).get('id') for name in names}
    support = 0.
    if bonus and bonus['hero_id'] in ids and ids.intersection(bonus['ally_cleanse_ids']):
        support = bonus['joint_bonus']
    return closure_weight * score + interaction + support


def best_pool_score(pools, keys, scorer):
    # Each account retains ownership and can contribute at most three cards.
    groups = [list(combinations(pool, min(3, len(pool)))) for pool in pools]
    from itertools import product
    candidates = [tuple(name for side in choice for name in side)
                  for choice in product(*groups)]
    candidates = [names for names in candidates if len(set(names)) == len(names)]
    if not candidates:
        raise ValueError('协斗候选池无法组成不重复的阵容')
    return max(scorer(names, keys) for names in candidates)
