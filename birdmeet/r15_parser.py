"""Deterministic free-description to ObservationFactSet parser for R1.5."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Iterable

try:  # package import
    from .taxon_hint import noun_phrases
    from .r15_contract import (
        OBSERVATION_SCHEMA_VERSION,
        RULES_VERSION,
        load_ontology,
        ontology_version,
    )
except ImportError:  # direct script/module import used by legacy engine tooling
    from taxon_hint import noun_phrases
    from r15_contract import (
        OBSERVATION_SCHEMA_VERSION,
        RULES_VERSION,
        load_ontology,
        ontology_version,
    )


CLAUSE_BOUNDARY_RE = re.compile(r"[，,。；;！？!?\n]")
IGNORABLE_UNMATCHED_RE = re.compile(r"^[\s，,。；;！？!?、的了是在有和但又还先后来其实]+$")


@dataclass(frozen=True)
class AliasMatch:
    canonical: str
    alias: str
    start: int
    end: int


def _alias_entries(mapping: dict[str, Any]) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for canonical, raw in mapping.items():
        aliases = raw.get("aliases") if isinstance(raw, dict) else raw
        for alias in aliases or []:
            alias_text = str(alias).strip()
            if alias_text:
                entries.append((alias_text, str(canonical)))
    return sorted(entries, key=lambda item: (-len(item[0]), item[0], item[1]))


def _find_matches(text: str, mapping: dict[str, Any]) -> list[AliasMatch]:
    occupied = [False] * len(text)
    matches: list[AliasMatch] = []
    for alias, canonical in _alias_entries(mapping):
        if alias not in text:
            continue
        for found in re.finditer(re.escape(alias), text):
            start, end = found.span()
            if any(occupied[start:end]):
                continue
            matches.append(AliasMatch(canonical, alias, start, end))
            for index in range(start, end):
                occupied[index] = True
    return sorted(matches, key=lambda item: (item.start, item.end, item.canonical))


# Keep these terms in the spoken channel, separate from the guided card vocabulary.
SPOKEN_PARTS = {
    "breast": ["胸喉", "喉胸"], "belly": ["喉腹"],
    "face": ["脸上", "脸部", "面颊"], "eye": ["虹膜"], "eye_ring": ["眼睛周围"],
    "eye_front": ["眼前"], "chin": ["下巴", "颏部"], "neck": ["头颈"],
    "wing": ["翼下", "翅膀下面", "翅膀下方"], "back": ["背羽"],
    "upperparts": ["上身", "上体"], "underparts": ["下身"],
}
SPOKEN_MARKS = (
    ("tail_type", "楔形尾", r"楔形尾|尾(?:巴|羽|部)?(?:呈|为|是|像)?楔形"),
    ("tail_type", "尾流苏", r"尾(?:巴|羽|部)?(?:末端)?(?:拖着|带有|带|有)?(?:很长的|细长的|长)?流苏"),
    ("bill_type", "尖细", r"(?:嘴|喙)(?:又尖又细|尖细|细尖)|尖细(?:的)?(?:嘴|喙)"),
    ("feature", "耳羽簇", r"耳羽簇|耳状羽簇|簇状耳羽"),
    ("feature", "眼镜纹", r"眼镜状(?:的)?(?:面部)?(?:纹|斑)|(?:花纹|面纹|眼圈)像(?:一副)?眼镜"),
    ("feature", "金属光泽", r"金属(?:般的|样的)?光泽|金属光"),
    ("feature", "面部裸皮", r"(?:脸上|脸部|面部)[^，。；、！？,;没无不]{0,8}(?:裸皮|裸露皮肤)|(?:脸上|脸部|面部)皮肤|脸上露出[^，。；]{0,4}皮肤"),
    ("plumage", "斑驳", r"斑驳|杂斑状"),
    ("action", "潜水", r"潜水|潜入水中|潜到水下|深潜"),
)

def _spoken_marks(text, facts, ontology):
    for field, value, pattern in SPOKEN_MARKS:
        for m in re.finditer(pattern, text):
            facts.append(_new_fact(text, field=field, value=value, start=m.start(), end=m.end(),
                status=_status_for_match(text, m.start(), m.end(), ontology), rule_id="spoken_shape_v1"))


def _shared_color_parts(text, part, color):
    # Share a predicate only across a directly coordinated list. Never carry
    # a colour across a clause or past another colour or a negation.
    if part.alias in ("胸喉", "喉胸", "喉腹"):
        return [("throat", min(part.start, color.start))]
    if part.end > color.start:
        return []
    prefix = text[:part.start]
    other = re.search(r"(喉部|喉咙|胸部|胸口|腹部|头部|腿|脚|翅膀|尾巴)(?:和|与|及|、)$", prefix)
    if not other:
        return []
    for key, aliases in load_ontology()["body_parts"].items():
        if other[1] in aliases and key != part.canonical:
            return [(key, other.start())]
    return []


PART_COLOR_LINKERS = {"短而", "长而", "粗短发", "都是", "明显是", "有明显的", "有明显", "很", "也", "短且", "长且", "", "是", "为", "呈", "偏", "带", "有", "的", "呈现", "主要为", "尖", "长", "短", "全"}
PART_COLOR_BRIDGE = re.compile(r"(?:色|和|与|或|及|是|为|的|有|带|呈|偏|显|发|泛|浅|深|鲜|亮|淡|很|略|较|"
                               r"明显|露出|都是|而|且|粗|也|下面|下方|主要|一圈|一块|一条|两侧|前端|后面|中间|中央|周围|上面|附近|斑|条纹|全|尖|长|短)*")
TAIL_MOTION = re.compile(r"(?:尾巴|尾羽|尾部|长尾|尾)[常会在总是一直不停地上下左右来回反复有轻微]*"
                         r"(?:摆动|摇摆|摆荡|晃动|抖动)")
SINGLE_PART_LEFT_CONTEXT = set("，,。；;！？!?\n 、的其鸟上下前后内外侧和与及")


def _find_body_part_matches(
    text: str,
    mapping: dict[str, Any],
    color_matches: list[AliasMatch],
) -> list[AliasMatch]:
    matches = _find_matches(text, mapping)
    filtered: list[AliasMatch] = []
    for match in matches:
        if len(match.alias) > 1:
            filtered.append(match)
            continue
        linked = any(
            (
                match.end <= color.start
                and text[match.end : color.start] in PART_COLOR_LINKERS
                and (match.start == 0 or text[match.start - 1] in SINGLE_PART_LEFT_CONTEXT
                     or text[:match.start].endswith(("没看清", "没看到", "没有", "可能", "不是")))
            )
            or (
                color.end <= match.start
                and text[color.end : match.start] in PART_COLOR_LINKERS
            )
            for color in color_matches
        )
        if linked:
            filtered.append(match)
    return filtered


def _clause_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    left = 0
    for match in CLAUSE_BOUNDARY_RE.finditer(text, 0, start):
        left = match.end()
    right_match = CLAUSE_BOUNDARY_RE.search(text, end)
    right = right_match.start() if right_match else len(text)
    return left, right


def _last_cue_position(text: str, cues: Iterable[str]) -> int:
    return max((text.rfind(cue) for cue in cues), default=-1)


def _status_for_match(text: str, start: int, end: int, ontology: dict[str, Any]) -> str:
    left_bound, right_bound = _clause_bounds(text, start, end)
    left = text[left_bound:start]
    right = text[end:right_bound]
    cues = ontology["scope_cues"]
    correction_pos = _last_cue_position(left, cues["correction"])
    not_observed_pos = _last_cue_position(left, cues["not_observed"])
    absent_pos = _last_cue_position(left, cues["absent"])
    uncertain_pos = _last_cue_position(left, list(cues["uncertain"]) + ["以为", "像是"])

    # A correction connector immediately before the value starts a positive
    # replacement even if an earlier value in the clause was negated.
    if correction_pos >= 0 and correction_pos > max(not_observed_pos, absent_pos, uncertain_pos):
        return "present"
    not_observed_tail = left[not_observed_pos:] if not_observed_pos >= 0 else ""
    absent_tail = left[absent_pos:] if absent_pos >= 0 else ""
    uncertain_tail = left[uncertain_pos:] if uncertain_pos >= 0 else ""
    if not_observed_pos >= 0 and re.search(
        r"(?:没看清|没有看清|看不清|没看到|没有看到|未见)(?:楚|明显的?|有)?$",
        not_observed_tail,
    ):
        return "not_observed"
    if absent_pos >= 0 and re.search(
        r"(?:并非|不是|没有|无)(?:明显的?|看到|有)?$",
        absent_tail,
    ):
        return "absent"
    if uncertain_pos >= 0 and re.search(
        r"(?:好像|似乎|可能|大概|看着像|不确定|以为|像是)(?:是|有)?$",
        uncertain_tail,
    ):
        return "uncertain"
    # Spoken corrections often put the negation after the value: 红嘴不是。
    if any(right.startswith(cue) for cue in ("不是", "没有", "并非")):
        return "absent"
    return "present"


def _source_span(text: str, start: int, end: int) -> dict[str, Any]:
    return {"text": text[start:end], "start": start, "end": end}


def _new_fact(
    text: str,
    *,
    field: str,
    value: str,
    start: int,
    end: int,
    status: str,
    rule_id: str,
    body_part: str | None = None,
) -> dict[str, Any]:
    fact: dict[str, Any] = {
        "fact_id": "",
        "field": field,
        "value": value,
        "observation_status": status,
        "source_span": _source_span(text, start, end),
        "rule_id": rule_id,
    }
    if body_part:
        fact["body_part"] = body_part
    return fact


def _nearest_part(
    text: str,
    match: AliasMatch,
    part_matches: list[AliasMatch],
    assigned_parts: set[tuple[str, int, int]] | None = None,
) -> AliasMatch | None:
    left_bound, right_bound = _clause_bounds(text, match.start, match.end)
    candidates = [
        part
        for part in part_matches
        if part.start >= left_bound and part.end <= right_bound
    ]
    # A size comparison, a motion clause or an enumeration separator ends
    # a colour attachment. Adjacent mixed colours can describe the same part.
    def attached(part):
        gap = text[part.end:match.start] if part.end <= match.start else text[match.end:part.start]
        if len(gap) > 8:
            return False
        if gap and not PART_COLOR_BRIDGE.fullmatch(gap):
            for aliases in load_ontology()["colors"].values():
                for alias in aliases:
                    gap = gap.replace(alias, "")
        return PART_COLOR_BRIDGE.fullmatch(gap) is not None
    candidates = [part for part in candidates if attached(part)]
    if not candidates:
        return None

    # Compact descriptions commonly put the colour immediately before the
    # part (白胸、黑翅) or the part immediately before the colour (胸白、翅黑).
    # Prefer those grammatical attachments before a raw distance comparison;
    # otherwise "白头白胸黑翅膀" can bind 黑 to the preceding 胸.
    following = [part for part in candidates if part.start == match.end]
    preceding = [part for part in candidates if part.end == match.start]
    if following and preceding:
        previous = min(preceding, key=lambda part: (-len(part.alias), part.canonical))
        previous_key = (previous.canonical, previous.start, previous.end)
        if previous_key not in (assigned_parts or set()):
            return previous
        return min(following, key=lambda part: (-len(part.alias), part.canonical))
    if preceding:
        return min(preceding, key=lambda part: (-len(part.alias), part.canonical))
    if following:
        return min(following, key=lambda part: (-len(part.alias), part.canonical))
    return min(
        candidates,
        key=lambda part: min(abs(part.end - match.start), abs(match.end - part.start)),
    )


def _fact_range(fact: dict[str, Any]) -> tuple[int, int]:
    span = fact["source_span"]
    return int(span["start"]), int(span["end"])


def _overlaps(start: int, end: int, ranges: list[tuple[int, int]]) -> bool:
    return any(start < other_end and end > other_start for other_start, other_end in ranges)


# 由全球及中国索引中与生境、位置别名重叠的中文鸟名生成。
# 只屏蔽鸟名内部的地点词，保留原文偏移和同句中独立的地点。
_LOCATION_BIRD_NAMES = (
    '山林双领花蜜鸟', '北美沼泽鹪鹩', '奇瓦瓦草地鹨', '小红胸草地鹨', '山地姬旋木鹎',
    '白头沼泽霸鹟', '短嘴沼泽鹪鹩', '西亚高山林莺', '长嘴沼泽鹪鹩', '阿氏沼泽鹪鹩',
    '马岛沼泽苇莺', '亚高山林莺', '大沼泽苇莺', '小草原松鸡', '山地伊拉鹟',
    '山地锯翅燕', '山林吸蜜鸟', '彭巴草地鹨', '普纳草原鹨', '沼泽噪刺莺',
    '沼泽大尾莺', '沼泽山鹪鹛', '沼泽巧织雀', '沼泽短翅莺', '沼泽食籽雀',
    '白眉草地鹨', '红树林树雀', '红树林秧鸡', '红树林翡翠', '红树林蜂鸟',
    '红胸草地鹨', '草原扑翅䴕', '草原掘穴雀', '草原灰伯劳', '草原绿林莺',
    '草原黄雀鹀', '褐黄沼泽雀', '长尾草地鹨', '高山地霸鹟', '黄腰沼泽雀',
    '东草地鹨', '山地巨隼', '山地黑鵙', '沼泽山雀', '沼泽带鹀',
    '沼泽幽鹛', '沼泽耳鸮', '沼泽鹧鸪', '沼泽鹪鹩', '湿地窜鸟',
    '湿地苇莺', '稻田苇莺', '草原拟鹂', '草原松鸡', '草原百灵',
    '草原石䳭', '草原鸡鵟', '草地蝇鹀', '西草地鹨', '山地鹨',
    '沼泽鹎', '沼泽鹞', '芦苇莺', '草原隼', '草原雕',
    '草原鹞', '草地鹨',
)
_LOCATION_BIRD_RE = re.compile("|".join(map(re.escape, _LOCATION_BIRD_NAMES)))


# 以图鉴体长档为中心。单说“像某鸟”只表示相似，不能作为体型证据。
_REFERENCE_SIZE = {
    "绣眼": "1", "麻雀": "1", "乌鸫": "3", "斑鸠": "3", "鸽子": "4",
    "鸽": "4", "乌鸦": "5", "喜鹊": "5", "野鸭": "6", "鸭子": "6",
    "大雁": "7", "天鹅": "7", "大鹭": "7", "鹤": "7",
}
_SIZE_REFERENCE = re.compile(
    r"(?P<prefix>大概|大约|差不多|接近|跟|和|(?<![好不])像|与)?"
    r"(?P<bird>" + "|".join(_REFERENCE_SIZE) + r")"
    r"(?P<suffix>差不多大小|差不多大|一样大|一般大|那么大|这么大|大小|般大|差不多|大(?=$|[的，。！？、,!.?\s]))"
)
_SIZE_ESTIMATES = {
    "1": r"比麻雀(?:略小|稍小|稍微小|小)(?:一[点些圈]|些|点)?|小小的一只(?:鸟)?",
    "2": r"比麻雀(?:(?:略|稍|稍微)大(?:一[点些圈]|些|点)?|大(?:一[点些圈]|些|点))|中等偏小",
    "4": r"中等(?:偏大)?(?:的)?体型|比鸽子(?:略大|稍大|大)(?:一[点些]|些|点)",
    "5": r"(?:个头|体型)(?:很|挺|较)大",
    "7": r"(?:非常|特别)大的一只鸟|(?:个头|体型)(?:非常|特别)高大",
}


_PART_SIZE = re.compile(
    r"(?:嘴巴?|喙|(?<!个)头部?|尾巴?|尾羽|翅膀?|脚|爪|眼睛?|斑块|鸟蛋|鸟巢)(?:的大小|看着|看起来)?$"
)
_PART_AFTER_SIZE = re.compile(
    r"(?:的|尖锐|[灰黄黑白红橙褐绿蓝色]){0,6}(?:斑块|[翼臀胸]斑|条纹|斑点|嘴|喙|脚|爪|眼睛)"
)
_GENERIC_SIZES = {"小鸟", "较大", "很大", "很小", "大型", "中型", "小型", "极大", "极小"}


def _whole_bird_size(text: str, match: AliasMatch) -> bool:
    left = text[:match.start]
    if _PART_SIZE.search(left.rstrip("灰黄黑白红橙褐绿蓝色")) or _PART_AFTER_SIZE.match(text, match.end):
        return False
    # In a quoted comparison, the second description belongs to the reference.
    if re.search(r"[」”][，,、]\s*[^，,「」“”]{1,15}(?:为|是)[「“][^」”]*$", left):
        return False
    return True


def _spoken_sizes(text: str, aliases: list[AliasMatch]) -> list[AliasMatch]:
    matches = []
    for m in _SIZE_REFERENCE.finditer(text):
        left = text[max(0, m.start() - 12):m.start()]
        if left.endswith(("比", "不如", "不到", "不及", "超过", "不像")):
            continue
        if m["suffix"] == "差不多":
            if m["prefix"] not in ("和", "跟", "与") or re.search(r"颜色|叫声|声音|花纹|长相|长得", left):
                continue
            if re.match(r"[长短高宽粗细像]|一样", text[m.end():]):
                continue
        matches.append(AliasMatch(_REFERENCE_SIZE[m["bird"]], m[0], *m.span()))
    for size, pattern in _SIZE_ESTIMATES.items():
        for m in re.finditer(pattern, text):
            matches.append(AliasMatch(size, m[0], *m.span()))

    spans = [(m.start, m.end) for m in matches]
    for m in aliases:
        if _overlaps(m.start, m.end, spans) or m.alias.startswith("像"):
            continue
        if m.alias == "麻雀大" or text[:m.start].endswith(("不到", "不如", "不及", "超过", "不像", "比")):
            continue
        matches.append(m)

    matches = [m for m in matches if _whole_bird_size(text, m)]
    # “很小的小鸟”是一个体型描述。跨短语的不同估计留给冲突处理。
    matches = [
        m for m in matches if m.alias != "小鸟" or not any(
            x.end <= m.start and text[x.end:m.start] in ("", "的", "的一只")
            for x in matches if x.alias != "小鸟"
        )
    ]
    # Prefer a stated comparison to a generic adjective. Preserve contradictory
    # references and corrections for the normal conflict resolver.
    specific = [m for m in matches if any(ref in m.alias for ref in _REFERENCE_SIZE)]
    if specific and not re.search(r"不是|并非|而是|更正|看错", text):
        matches = [m for m in matches if m.alias not in _GENERIC_SIZES
                   and not m.alias.startswith(("中等", "小小", "体型", "个头", "非常大", "特别大"))]
    return sorted((m for m in matches if not any(
        x.alias.startswith("接近") and 0 <= x.start - m.end <= 2 for x in specific
    )), key=lambda m: m.start)


def _add_mapping_facts(
    facts: list[dict[str, Any]],
    text: str,
    ontology: dict[str, Any],
    *,
    section: str,
    field: str,
    rule_id: str,
) -> list[AliasMatch]:
    matches = _find_matches(text, ontology.get(section) or {})
    if field == "size":
        matches = _spoken_sizes(text, matches)
    if matches and field in {"habitat", "position"}:
        spans = [name.span() for name in _LOCATION_BIRD_RE.finditer(text)]
        matches = [m for m in matches if not any(start <= m.start and m.end <= end
                                                 for start, end in spans)]
    for match in matches:
        facts.append(
            _new_fact(
                text,
                field=field,
                value=match.canonical,
                start=match.start,
                end=match.end,
                status=_status_for_match(text, match.start, match.end, ontology),
                rule_id=rule_id,
            )
        )
    return matches


def _dedupe_and_resolve_corrections(
    facts: list[dict[str, Any]], text: str, ontology: dict[str, Any]
) -> list[dict[str, Any]]:
    facts.sort(key=lambda fact: (*_fact_range(fact), str(fact["field"]), str(fact["value"])))
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for fact in facts:
        start, end = _fact_range(fact)
        key = (
            fact.get("field"),
            fact.get("value"),
            fact.get("body_part"),
            fact.get("observation_status"),
            start,
            end,
        )
        if key not in seen:
            seen.add(key)
            deduped.append(fact)

    for index, fact in enumerate(deduped, start=1):
        fact["fact_id"] = f"f{index:03d}"

    correction_cues = list(ontology["scope_cues"]["correction"])
    for index, newer in enumerate(deduped):
        if newer["observation_status"] != "present":
            continue
        newer_start, _ = _fact_range(newer)
        for older in reversed(deduped[:index]):
            _, older_end = _fact_range(older)
            if older.get("field") != newer.get("field"):
                continue
            if older.get("body_part") != newer.get("body_part"):
                continue
            if older.get("value") == newer.get("value"):
                continue
            connector = text[older_end:newer_start]
            if any(cue in connector for cue in correction_cues):
                if older["observation_status"] in {"present", "uncertain"}:
                    older["observation_status"] = "corrected"
                    newer["supersedes_fact_id"] = older["fact_id"]
                break
    return deduped


def _unmatched_spans(text: str, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    covered = [False] * len(text)
    for fact in facts:
        start, end = _fact_range(fact)
        for index in range(start, end):
            covered[index] = True
    spans: list[dict[str, Any]] = []
    start: int | None = None
    for index, is_covered in enumerate(covered + [True]):
        if not is_covered and start is None:
            start = index
        elif is_covered and start is not None:
            raw = text[start:index]
            if raw.strip() and not IGNORABLE_UNMATCHED_RE.match(raw):
                spans.append(_source_span(text, start, index))
            start = None
    return spans


# Restrict exclusions to an explicitly repeated comparison subject. A
# resemblance alone (e.g. "像麻雀一样大") is still a valid observation.
REFERENCE_QUOTE = re.compile(
    r"(?:像|类似|很似)(?P<ref>[一-鿿䀀-䶿]{2,12}?)(?=的鸟|一样|[，,。；;])"
    r"[^。！？!?]{0,180}?[，,；;](?:而|但)?(?P<quoted>(?P=ref)(?:则|通常)?(?:为|是|有)"
    r"(?:「[^」]{1,200}」|“[^”]{1,200}”))"
)


def _without_reference_facts(text, facts):
    if "「" not in text and "“" not in text:
        return facts
    ranges = [m.span(key) for m in REFERENCE_QUOTE.finditer(text) for key in ("ref", "quoted")]
    return [f for f in facts if not _overlaps(*_fact_range(f), ranges)] if ranges else facts


def parse_observation(
    text: str,
    *,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    text = str(text or "")
    ontology = load_ontology()
    facts: list[dict[str, Any]] = []
    warnings: list[str] = []

    color_matches = _find_matches(text, ontology["colors"])
    parts = dict(ontology["body_parts"])
    for key, aliases in SPOKEN_PARTS.items():
        parts[key] = parts.get(key, []) + aliases
    part_matches = _find_body_part_matches(text, parts, color_matches)
    _spoken_marks(text, facts, ontology)
    pattern_matches = _find_matches(text, ontology["body_patterns"])
    pattern_ranges: list[tuple[int, int]] = []
    for match in pattern_matches:
        metadata = ontology["body_patterns"][match.canonical]
        body_part = (metadata.get("parts") or [None])[0]
        facts.append(
            _new_fact(
                text,
                field="body_pattern",
                value=match.canonical,
                start=match.start,
                end=match.end,
                status=_status_for_match(text, match.start, match.end, ontology),
                rule_id="body_pattern_alias_v1",
                body_part=body_part,
            )
        )
        pattern_ranges.append((match.start, match.end))

    feature_matches = _add_mapping_facts(
        facts, text, ontology, section="features", field="feature", rule_id="feature_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="sizes", field="size", rule_id="size_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="bill_types", field="bill_type", rule_id="bill_type_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="tail_types", field="tail_type", rule_id="tail_type_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="actions", field="action", rule_id="action_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="habitats", field="habitat", rule_id="habitat_alias_v1"
    )
    habitats = [f for f in facts if f["field"] == "habitat"]
    for location in habitats:
        span = location["source_span"]
        if span["text"] == "郊区" and any(
            f["value"] != location["value"] and 0 <= f["source_span"]["start"] - span["end"] <= 1
            for f in habitats):
            facts.remove(location)
    for group, start, end in noun_phrases(text):
        facts.append(_new_fact(text, field="taxon_group", value=group, start=start,end=end,
                               status=_status_for_match(text,start,end,ontology),rule_id="explicit_taxon_noun"))
    _add_mapping_facts(
        facts, text, ontology, section="positions", field="position", rule_id="position_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="groups", field="group", rule_id="group_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="plumage", field="plumage", rule_id="plumage_alias_v1"
    )
    _add_mapping_facts(
        facts, text, ontology, section="diurnal", field="diurnal", rule_id="diurnal_alias_v1"
    )
    for motion in TAIL_MOTION.finditer(text):
        facts.append(_new_fact(text, field="action", value="摆尾", start=motion.start(), end=motion.end(),
                               status=_status_for_match(text, motion.start(), motion.end(), ontology),
                               rule_id="tail_motion_composition"))

    # General color extraction runs after local-pattern matching. A color close
    # to a named body part is local evidence and must never become body color.
    assigned_parts: set[tuple[str, int, int]] = set()
    for match in color_matches:
        if _overlaps(match.start, match.end, pattern_ranges):
            continue
        part = _nearest_part(text, match, part_matches, assigned_parts)
        if part and part.canonical != "whole_body":
            left_bound, right_bound = _clause_bounds(text, match.start, match.end)
            local_distance = min(abs(part.end - match.start), abs(match.end - part.start))
            if local_distance <= 8:
                shared = _shared_color_parts(text, part, match)
                start = min(part.start, match.start, *(pos for _, pos in shared))
                status = _status_for_match(text, match.start, match.end, ontology)
                if status == "present":
                    status = _status_for_match(text, start, max(part.end, match.end), ontology)
                if part.canonical == "wing" and any(
                    marker in text[left_bound:right_bound] for marker in ("斑", "色块", "翼镜")
                ):
                    if not any(
                        fact.get("field") == "feature"
                        and fact.get("value") == "有翅斑"
                        and _overlaps(*_fact_range(fact), [(left_bound, right_bound)])
                        for fact in facts
                    ):
                        facts.append(
                            _new_fact(
                                text,
                                field="feature",
                                value="有翅斑",
                                start=left_bound,
                                end=right_bound,
                                status=status,
                                rule_id="wing_patch_composition_v1",
                                body_part="wing",
                            )
                        )
                facts.append(
                    _new_fact(
                        text,
                        field="body_pattern",
                        value=f"part_color:{part.canonical}:{match.canonical}",
                        start=min(part.start, match.start),
                        end=max(part.end, match.end),
                        status=status,
                        rule_id="part_color_composition_v1",
                        body_part=part.canonical,
                    )
                )
                for key, start in shared:
                    facts.append(_new_fact(text, field="body_pattern", value=f"part_color:{key}:{match.canonical}",
                        start=start, end=max(match.end, part.end), status=status, rule_id="shared_part_color_v1", body_part=key))
                assigned_parts.add((part.canonical, part.start, part.end))
                continue
        facts.append(
            _new_fact(
                text,
                field="color",
                value=match.canonical,
                start=match.start,
                end=match.end,
                status=_status_for_match(text, match.start, match.end, ontology),
                rule_id="overall_color_alias_v1",
            )
        )

    # Preserve a no-observation statement even when it contains no normalized
    # value, e.g. 没看清嘴. The matcher treats these facts as neutral.
    # The no-observation cue itself provides a strict local boundary, so use
    # the complete part vocabulary here. The color-binding path above keeps
    # its single-character safety filter, while phrases such as 没看清嘴 can
    # still reserve a neutral slot.
    for part in _find_matches(text, ontology["body_parts"]):
        status = _status_for_match(text, part.start, part.end, ontology)
        if status != "not_observed":
            continue
        field = {
            "bill": "bill_type",
            "tail": "tail_type",
            "wing": "body_pattern",
            "whole_body": "color",
        }.get(part.canonical, "body_pattern")
        if not any(
            fact.get("observation_status") == "not_observed"
            and fact.get("body_part") == part.canonical
            for fact in facts
        ):
            facts.append(
                _new_fact(
                    text,
                    field=field,
                    value="unknown",
                    start=part.start,
                    end=part.end,
                    status="not_observed",
                    rule_id="not_observed_part_v1",
                    body_part=part.canonical,
                )
            )

    facts = _without_reference_facts(text, facts)
    facts = _dedupe_and_resolve_corrections(facts, text, ontology)
    if re.search(r"另(?:外)?一(?:只|群)|一只.{1,40}[，,和与及又]\s*一只|前者.{0,30}后者", text):
        warnings.append("multiple_observation_targets")
    if not facts and text.strip():
        warnings.append("no_supported_fact")
    result = {
        "schema_version": OBSERVATION_SCHEMA_VERSION,
        "rules_version": RULES_VERSION,
        "ontology_version": ontology_version(),
        "input_text": text,
        "context": {
            key: value
            for key, value in (context or {}).items()
            if key
            in {
                "country",
                "province",
                "subregion",
                "month",
                "data_snapshot_version",
                "occurrence_snapshot_version",
            }
            and value not in (None, "")
        },
        "facts": facts,
        "unmatched_spans": _unmatched_spans(text, facts),
        "parse_warnings": warnings,
        "latency_ms": round((time.perf_counter() - started) * 1000, 4),
    }
    return result


__all__ = ["parse_observation"]
