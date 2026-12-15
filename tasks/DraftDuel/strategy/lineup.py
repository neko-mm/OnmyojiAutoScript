"""协斗 OCR 名称归一化、选卡记录和模拟器标签。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


CATALOG_PATH = Path(__file__).resolve().parents[1] / 'catalog.json'
ENCYCLOPEDIA_PATH = Path(__file__).resolve().parents[1] / 'encyclopedia.json'
OCR_NAME_ALIASES = {
    # 2026-10-31 MUMU1 选人实测：首字误读且末尾“刃”漏识别。
    '天刀姬绯夜猎': '妖刀姬·绯夜猎刃',
    '久次食良': '久次良',
    '书羽': '书翁',
    '其佣': '兵俑',
    '夜又': '夜叉',
    '孟婴': '孟婆',
    '巷风一百连': '苍风一目连',
    '一百连': '一目连',
    '曰藏王': '白藏主',
    '梦山曰藏王': '梦山白藏主',
    '炼狱茨术量子': '炼狱茨木童子',
    '神心会外镜': '禅心云外镜',
    '蛋草': '莹草',
    '酒谷量子': '酒吞童子',
    '饭司': '饭笥',
    '饭筒': '饭笥',
    '鲸沙干姬': '鲸汐千姬',
    '鸠': '鸩',
    '李': '李小狼',
    '权图': '椒图',
    '泥夜文姬': '泷夜叉姬',
    # 2026-10-29 选人页实测
    '神塑八岐天蛇': '神堕八岐大蛇',
    '神塑八岐大蛇': '神堕八岐大蛇',
    '大夜摩大阎魔': '大夜摩天阎魔',
    '柄洋种': '祸津神',
    '鲸炒干姬': '鲸汐千姬',
    '披岸化': '彼岸花',
    # 用户确认：心发天神 = 心友犬神
    '心发天神': '心友犬神',
}
# 描边字体下 OCR 的常见近形误认; 仅在纠正后能命中图鉴时才采用
OCR_CHAR_FIX = {
    '乌': '鸟', '蛛': '蝶', '巻': '卷', '稱': '祢', '煉': '炼',
    '姫': '姬', '鈴': '铃', '鳥': '鸟', '龍': '龙', '鳳': '凤',
    '剣': '剑', '歩': '步', '壱': '壹', '畫': '画', '黃': '黄',
    '黒': '黑', '澤': '泽', '実': '实', '涼': '凉', '鍊': '炼',
    # 实测 2026-10-28: 弈→升, 帝释天→带释天
    '升': '弈', '带': '帝',
    # 实测 2026-10-28 20:31 选人: 茨木童子→次木量子, 待宵姑获鸟→待肖姑获马
    '次': '茨', '量': '童', '术': '木', '肖': '宵', '马': '鸟',
}
_OCR_FIX_TABLE = str.maketrans(OCR_CHAR_FIX)
@dataclass(frozen=True)
class Entry:
    name: str
    rarity: str
    role: str
    strength: str
    weakness: str
    notes: str
    souls: str
    tier: str
    source_row: int


@dataclass(frozen=True)
class Pick:
    name: str
    score: float
    reasons: tuple[str, ...]
    suggested_souls: tuple[str, ...]


def load_catalog(path: Path = CATALOG_PATH) -> dict[str, Entry]:
    data = json.loads(path.read_text(encoding='utf-8'))
    return {row['name']: Entry(**row) for row in data['entries']}


CATALOG = load_catalog()
UNKNOWN_PICKS = tuple(f'未知{i}' for i in range(1, 6))


def valid_deployment(plan, hand):
    known = set(hand).difference(UNKNOWN_PICKS)
    count = min(3, len(known))
    return (len(plan) == len(set(plan)) == 3 and set(plan).issubset(hand)
            and all(n in known for n in plan[:count]))


def _name_text(name: str) -> str:
    # 间隔点是名字内部标点，只在比较时忽略，绝不据此拆分式神。
    return re.sub(r'[\s·•・&＆:：【】\[\]（）()]', '', name or '')


NAME_ALIASES = {
    _name_text(row['name']): row['canonical_name']
    for row in json.loads(ENCYCLOPEDIA_PATH.read_text(encoding='utf-8'))['entries']
} if ENCYCLOPEDIA_PATH.exists() else {}

# The panel catalog can gain playable heroes before the OCR encyclopedia does.
PANEL_NAMES = {
    _name_text(row['name']): row['name']
    for row in json.loads((CATALOG_PATH.parent / 'panel_templates.json').read_text('utf-8'))['templates']
}


def _levenshtein_distance(left: str, right: str) -> int:
    previous = list(range(len(right) + 1))
    for i, char in enumerate(left, 1):
        current = [i]
        for j, other in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (char != other)))
        previous = current
    return previous[-1]


def normalize_name(name: str, catalog: Mapping[str, Entry] = CATALOG) -> str | None:
    """短名只接受精确匹配；长名使用唯一的莱文斯坦近似结果。"""
    if '?' in (name or '') or '？' in (name or ''):
        return None
    value = _name_text(name)
    value = re.sub(r'^(?:SSR|SP|SR|UR|R|联动)', '', value, flags=re.I)
    canonical = {_name_text(candidate): candidate for candidate in catalog}
    if value in canonical:
        return canonical[value]
    if catalog is CATALOG and value in PANEL_NAMES and value not in NAME_ALIASES:
        return PANEL_NAMES[value]
    if len(value) < 3:
        return None
    value = value.replace('灶门称豆子', '灶门祢豆子')
    for aliases in (NAME_ALIASES, OCR_NAME_ALIASES):
        target = aliases.get(value)
        if target in catalog and len(_name_text(target)) >= 3:
            return target
    fixed = value.translate(_OCR_FIX_TABLE)
    if fixed in canonical and len(fixed) >= 3:
        return canonical[fixed]
    # 三至五字允许一个编辑，六字及以上最多两个；插入、删除、替换都计一次。
    ranked = []
    for text, candidate in canonical.items():
        if len(text) < 3:
            continue
        limit = 1 if min(len(value), len(text)) < 6 else 2
        if abs(len(text) - len(value)) > limit:
            continue
        distance = _levenshtein_distance(value, text)
        ratio = 1 - distance / max(len(value), len(text))
        if distance <= limit and ratio >= 2 / 3 - 1e-9:
            ranked.append((ratio, candidate))
    if ranked:
        ranked.sort(reverse=True)
        if len(ranked) > 1 and abs(ranked[0][0] - ranked[1][0]) < 1e-9:
            return None
        return ranked[0][1]
    # 带间隔点的整名不能因近似失败而退回到点前的基础式神。
    if any(mark in (name or '') for mark in ('·', '•', '・')):
        return None
    # 仅保留完整长名被少量属性文字包围的情况；短名不通过子串猜测。
    matches = [candidate for text, candidate in canonical.items()
               if len(text) >= 3 and text in value]
    if not matches:
        return None
    length = max(len(_name_text(candidate)) for candidate in matches)
    longest = [candidate for candidate in matches if len(_name_text(candidate)) == length]
    return longest[0] if len(longest) == 1 else None


HERO_TYPE_TARGETS = {1: 2, 3: 2, 2: 1, 4: 1, 5: 1}
