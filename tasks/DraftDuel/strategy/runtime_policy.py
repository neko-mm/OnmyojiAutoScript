"""Live selection and fielding using independent trained model files."""
from collections import defaultdict
import json
import random
from functools import lru_cache
from itertools import combinations, product

import numpy as np

from module.logger import logger
from tasks.DraftDuel.config import DraftMatchMode
from tasks.DraftDuel.strategy import gen3
from tasks.DraftDuel.strategy.lineup import Pick, UNKNOWN_PICKS
from tasks.DraftDuel.strategy.panel_weights import ROOT, template_name

POLICY_VERSION = 'live-829-function-scores-v1'


def _read_model(filename, scope):
    with (ROOT / filename).open(encoding='utf-8') as source:
        model = json.load(source)
    if model['scope'] != scope:
        raise ValueError(f'DraftDuel 模型用途错误: {filename}')
    # Keep the trained matrix files usable by historical simulations. Resolve
    # replacement panels against those original rows before filtering the pool.
    strengths = gen3.heroes()
    original = {row['key']: row for row in model['templates']}
    rows = [row for row in model['templates'] if row['key'] in strengths['templates']]
    scalar = 'draft' if scope == 'draft_selection_only' else 'bias'
    for key, sources in strengths['decision_initialization_sources'].items():
        if key in original:
            continue
        parents = [original[source] for source in sources]
        panel = strengths['templates'][key]
        residual = np.mean([p[scalar] - p['hero_reference'] for p in parents])
        row = dict(key=key, name=panel['name'], soul=panel['soul'], hero_reference=panel['score'])
        row[scalar] = panel['score'] + residual
        if scope == 'fielding_only':
            row['vector'] = np.mean([p['vector'] for p in parents], axis=0).tolist()
        rows.append(row)
    model['templates'] = rows
    return model


def _means(rows, values):
    by_name = defaultdict(list)
    for row, value in zip(rows, values):
        by_name[template_name(row['name'])].append(value)
    return ({name: np.mean(group, axis=0) for name, group in by_name.items()},
            np.mean(values, axis=0))


@lru_cache(maxsize=1)
def _selection_parameters():
    rows = _read_model('selection_matrix.json', 'draft_selection_only')['templates']
    weights = np.array([gen3.hero_score(template_name(row['name']), row['key']) + row['draft'] - row.get('hero_reference', 0.)
                        for row in rows], dtype=float)
    if not np.isfinite(weights).all():
        raise ValueError('DraftDuel 选卡权重含非有限值')
    exact = {row['key']: (template_name(row['name']), weight)
             for row, weight in zip(rows, weights)}
    return exact, *_means(rows, weights)


@lru_cache(maxsize=1)
def _fielding_parameters():
    model = _read_model('fielding_matrix.json', 'fielding_only')
    rows = model['templates']
    values = np.array([[gen3.hero_score(template_name(row['name']), row['key']) + row['bias'] - row.get('hero_reference', 0.),
                        *row['vector']] for row in rows], dtype=float)
    matrix = np.asarray(model['matrix'], dtype=float)
    intercept = float(model['intercept'])
    if (matrix.shape != (16, 16) or values.shape[1] != 17 or
            not np.isfinite(values).all() or not np.isfinite(intercept) or
            not np.allclose(matrix, matrix.T, rtol=0, atol=1e-12)):
        raise ValueError('DraftDuel 上阵矩阵形状或数值错误')
    exact = {row['key']: (template_name(row['name']), value)
             for row, value in zip(rows, values)}
    return matrix, intercept, exact, *_means(rows, values)


def _parameter(name, key, exact, means, default):
    entry = exact.get(key) if isinstance(key, str) else None
    if entry is not None and entry[0] == name:
        return entry[1], key
    if name in means:
        return means[name], '同式神模板均值'
    return default, '模型全模板均值'


def _draft_pool_value(names, keys, closure_weight=1.):
    matrix, intercept, exact, means, default = _fielding_parameters()
    values = [_parameter(name, keys.get(name), exact, means, default)[0] for name in names]
    base = float(_scores([values], matrix, intercept)[0])
    return base + _item_score(names, {}, {}, template_keys=keys, closure_weight=closure_weight)


@lru_cache(maxsize=1)
def _floor_model():
    return json.loads((ROOT / 'selection_matrix.json').read_text(encoding='utf8')).get('floor_model')


def teammate_score(name, key, teammates, keys):
    data = gen3.heroes()
    row = data['templates'].get(key, {})
    if row.get('name') != name:
        row = data['heroes'].get(name, {})
    potential = row.get('high_win_potential', row.get('score', 0.))
    floor = _floor_model()
    if floor:
        cards = [*dict.fromkeys(teammates), name]
        single = sum(floor['templates'].get(keys.get(n), floor['heroes'].get(n, 0.)) for n in cards)
        pairs = list(combinations(cards, 2))
        interaction = sum(floor['pairs'].get('|'.join(sorted(pair)), 0.) for pair in pairs)
        return floor['base'] + single + interaction
    if not teammates:
        return potential
    size = len(teammates)
    joined = _draft_pool_value([*teammates, name], keys)
    marginal = (size + 1) * joined - size * _draft_pool_value(teammates, keys)
    return .5 * (potential + marginal)


def choose_round(offers, teams, template_keys, *, transcripts=None):
    if not (len(offers) == len(teams) == len(template_keys)) or not 1 <= len(teams) <= 2:
        raise ValueError('协斗双方候选与名单数量不一致')
    if len({len(team) for team in teams}) != 1 or not 0 <= len(teams[0]) < 5:
        raise ValueError('协斗双方选人轮次不一致')
    exact, means, default = _selection_parameters()
    selected = {name for team in teams for name in team}
    groups = [[(name, _parameter(name, (keys or {}).get(name), exact, means, default)[0])
               for name in dict.fromkeys(options) if name and name not in selected]
              for options, keys in zip(offers, template_keys)]
    if any(not group for group in groups):
        raise ValueError('协同对弈没有可选式神')
    keys = {}
    for transcript in transcripts or ():
        keys.update(gen3.transcript_keys(transcript))
    for mapping in template_keys:
        keys.update(mapping or {})
    turn = len(teams[0]) + 1
    teams = [[n for n in team if n not in UNKNOWN_PICKS] for team in teams]
    weights = gen3.drafting()
    turn_bonus = weights.get('turn_template_bonus', {}).get(str(turn), {})
    early = turn <= weights['early_rounds']
    chosen_team = [n for team in teams for n in team]
    if 'potential_fit' in gen3.heroes():
        groups = [[(n, teammate_score(n, keys.get(n), chosen_team, keys)) for n, _ in group]
                  for group in groups]
    candidates = []
    for choices in product(*groups):
        names = tuple(name for name, _ in choices)
        if len(set(names)) != len(names):
            continue
        pools = [tuple(team) + (name,) for team, name in zip(teams, names)]
        closure = weights['early_closure_weight'] if early else weights['late_closure_weight']
        pool_score = gen3.best_pool_score(
            pools, keys, lambda group, k: _draft_pool_value(group, k, closure))
        if turn == 5:
            score = weights['final_pool_weight'] * pool_score
        else:
            pool_weight = weights['early_pool_weight'] if early else weights['late_pool_weight']
            raw = sum(value for _, value in choices) / len(choices)
            score = (1 - pool_weight) * raw + pool_weight * pool_score
            if early:
                score += weights['early_role_bonus'] * sum(
                    sum(gen3.features(name, keys.get(name))[role]
                        for role in ('fire', 'core', 'protect', 'tempo')) for name in names)
        if _floor_model():
            # Evaluate simultaneous picks with both teammates' choices visible.
            first, *others = names
            score = teammate_score(first, keys.get(first), [*chosen_team, *others], keys)
            if len(chosen_team) + len(names) > 6:
                score = gen3.best_pool_score(pools, keys, lambda group, k:
                    teammate_score(group[0], k.get(group[0]), group[1:], k))
        if turn_bonus:
            score += sum(turn_bonus.get(keys.get(name), 0.) for name in names) / len(names)
        candidates.append((names, score, sum(value for _, value in choices)))
    if not candidates:
        raise ValueError('协斗双方没有不重复的选卡组合')
    best = max(candidates, key=lambda candidate: (candidate[1], candidate[2]))
    return best[0], best[1]


def choose_pick(owner, offers, team=(), *, template_keys=None):
    names, score = choose_round([offers], [team], [template_keys],
                               transcripts=[getattr(owner, '_draft_transcript', {})])
    return Pick(names[0], float(score), ('式神评估＋分轮选卡＋终局阵容估值',), ())


@lru_cache(maxsize=1)
def _label_parameters():
    data = gen3.heroes()
    return {}, {name: data['hero_type_codes'][row['id']] for name, row in data['heroes'].items()}


def _hand_types(name_types, transcript):
    return name_types


def _item_score(names, points, name_types, *, template_keys=None, closure_weight=1.):
    return gen3.adjustment(names, template_keys, closure_weight=closure_weight)


def _fielding_rows(names, transcript, exact, means, default):
    if isinstance(transcript, dict):
        transcript = transcript.values()
    keys = {row.get('pick'): row.get('template_key') for row in transcript if isinstance(row, dict)}
    return {name: _parameter(name, keys.get(name), exact, means, default)[0] for name in names}


def _scores(groups, matrix, intercept):
    values = np.asarray(groups)
    vectors = values[:, :, 1:]
    n = vectors.shape[1]
    scores = intercept + values[:, :, 0].mean(axis=1)
    if n > 1:
        totals = vectors.sum(axis=1)
        pairs = ((totals @ matrix * totals).sum(axis=1)
                 - (vectors @ matrix * vectors).sum(axis=(1, 2)))
        scores += pairs / (n * (n - 1))
    return scores


def _lineups(names, locked, size):
    names = list(dict.fromkeys(names))
    known = [n for n in names if n not in UNKNOWN_PICKS]
    required = set(locked)
    if len(known) >= size:
        return [group for group in combinations(known, size) if required.issubset(group)]
    if len(names) < size or not required.issubset(names):
        return []
    fixed = known + [n for n in names if n in UNKNOWN_PICKS and n in required]
    if len(fixed) > size:
        return []
    remaining = [n for n in names if n not in fixed]
    return [tuple(fixed + random.sample(remaining, size - len(fixed)))]


def plan_lineup(owner, available, *, team_size=3, locked=()):
    matrix, intercept, exact, means, default = _fielding_parameters()
    groups = _lineups(available, locked, team_size)
    if not groups:
        raise ValueError('协同对弈单侧阵容无解')
    rows = _fielding_rows(available, getattr(owner, '_draft_transcript', {}), exact, means, default)
    scores = _scores([[rows[name] for name in group] for group in groups], matrix, intercept)
    points, name_types = _label_parameters()
    name_types = _hand_types(name_types, getattr(owner, '_draft_transcript', {}))
    keys = gen3.transcript_keys(getattr(owner, '_draft_transcript', {}))
    scores += [_item_score(group, points, name_types, template_keys=keys) for group in groups]
    index = int(np.argmax(scores))
    logger.info(f'DraftDuel fielding matrix+labels solo lineup: {groups[index]}, score={scores[index]:+.6f}')
    return groups[index]


def plan_duel_lineup(owner, own, mate, *, locked=(), mate_locked=()):
    matrix, intercept, exact, means, default = _fielding_parameters()
    local = getattr(owner, '_draft_transcript', {})
    peer = getattr(owner, '_draft_peer_transcript', ())
    config = getattr(getattr(getattr(owner, 'config', None), 'draft_duel', None), 'draft_duel_config', None)
    if getattr(config, 'match_mode', None) == DraftMatchMode.MEMBER:
        local, peer = peer, local
    choices = [(a, b) for a, b in product(_lineups(own, locked, 3), _lineups(mate, mate_locked, 3))
               if not (set(a) & set(b)).difference(UNKNOWN_PICKS)]
    if not choices:
        raise ValueError('协同对弈联合阵容无解')
    own_rows = _fielding_rows(own, local, exact, means, default)
    mate_rows = _fielding_rows(mate, peer, exact, means, default)
    scores = _scores([[own_rows[name] for name in a] + [mate_rows[name] for name in b]
                      for a, b in choices], matrix, intercept)
    points, name_types = _label_parameters()
    own_types = _hand_types(name_types, local)
    mate_types = _hand_types(name_types, peer)
    keys = {**gen3.transcript_keys(local), **gen3.transcript_keys(peer)}
    scores += [_item_score(a + b, points, {**own_types, **{n: mate_types.get(n, ()) for n in b}},
                           template_keys=keys)
               for a, b in choices]
    index = int(np.argmax(scores))
    logger.info(f'DraftDuel fielding matrix+labels joint lineup: {choices[index]}, score={scores[index]:+.6f}')
    return choices[index]
