# -*- coding: utf-8 -*-
"""
野外推断引擎 v2 (2026-03-25 重构)
infer(user_inputs, index, contrast) -> 返回候选列表 + 置信度

评分维度: 体型/颜色(主次递减)/sighting_major/minor/action/feature/body_pattern/plumage/group/diagnostic
硬约束: 省份/体型乘法/跨维度排除(水鸟+芦苇放行)/水鸟降权/嘴型/昼夜/季节
先验: rarity乘法, 输出含/不含先验两组Top-3
"""

import json, os, math, collections
try:
    from .taxon_hint import member_groups
    from .r15_contract import adjacent_spoken_size_weight, load_ontology
except ImportError:
    from taxon_hint import member_groups
    from r15_contract import adjacent_spoken_size_weight, load_ontology

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# ─── 权重（按用户调整表 2026-03-25）──────────────────────────
WEIGHTS = {
    "size":             1.5,   # 体型
    "color_primary":    1.0,   # 主色
    "color_secondary":  0.6,   # 次色（递减）
    "color_tertiary":   0.3,   # 第三色（进一步递减）
    "sighting_major":   0.8,   # 目击大地点（无minor时升到1.0）
    "sighting_minor":   1.0,   # 目击微环境
    "action":           0.3,   # 典型动作（低权重）
    "feature":          1.5,   # 特殊外观（与体色体型近似）
    "body_pattern":     1.5,   # 局部体色（与体色体型近似）
    "plumage":          1.5,   # 羽色图案（与体色体型近似）
    "group":            0.8,   # 集群习性（提权，独行vs群居区分大）
    "diagnostic":       3.0,   # 诊断性特征（高权重）
}

# ─── 硬约束参数 ──────────────────────────────────────────────
SIZE_FILTER = {2: 0.02, 3: 0.005}       # 体型差N级 → 乘以（加强）
PROVINCE_ZERO_MULT = 0.05               # 省份无记录
SEASON_ZERO_MULT = 0.02                 # 季节双验证为0
DIURNAL_MISMATCH_MULT = 0.02            # 昼夜不匹配
COLOR_LAYER_FACTOR = {"dominant": 1.0, "primary": 0.35, "secondary": 0.15}
COLOR_DOMINANT_MISMATCH_MULT = 0.25

# ─── rarity 先验加分 ─────────────────────────────────────────
RARITY_BONUS = {
    '常见': 1.0,
    '少见': 0.5,
    '罕见': 0.0,
    '偶见': -0.5,
    '无记录': -1.0,
    '': 0.0,
}

REGION_RARITY_SCORE = {
    '常见': 75,
    '少见': 45,
    '罕见': 15,
    '偶见': 5,
    '无记录': 0,
    '': 0,
}

GLOBAL_RARITY_SCORE = {
    '常见': 60,
    '少见': 30,
    '罕见': 10,
    '偶见': 3,
    '无记录': 1,
    '': 5,
}


def _log_commonness(value) -> int:
    """把记录数/频率压缩到 1-95 的连续常见度分，越高越常见。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0
    if v <= 0:
        return 0
    return min(95, max(1, int(20 + 15 * math.log10(max(v, 1)))))


def _region_commonness(bird: dict, province: str = "", *, country="", subregion="") -> dict:
    """地区常见度连续分。省份存在记录只是弱证据，频率/count 是强证据。"""
    raw = {
        "province": province,
        "source": "global" if not province else "none",
        "score": None,
        "label": "",
        "dongniao_freq": None,
        "province_count": None,
        "regional_rarity": "",
        "province_rarity": "",
        "birdreport_count": None,
        "birdreport_rarity": "",
        "birdreport_vagrant_like": False,
        "birdreport_province_count": None,
        "birdreport_record_total": None,
        "presence_only": False,
    }

    if not province:
        # The default client supplies a month only. A national occurrence count
        # is a Chinese sampling prior, never proof about the user's location.
        if str(country).strip().lower() in {"", "cn", "china", "中国", "中华人民共和国"} and not subregion:
            records = bird.get("birdreport_province_records")
            counts = []
            if isinstance(records, dict):
                for n in records.values():
                    if (type(n) is int and n >= 0) or (isinstance(n, str) and n.isascii() and n.isdecimal()):
                        counts.append(int(n))
            raw["source"] = "birdreport_cn_national" if counts else "national_coverage_unknown"
            # Missing coverage carries no positive occurrence evidence. Keep it
            # eligible with the ordinary unknown-prior floor, not the multiplier
            # of a frequently recorded bird; never emit a zero record count for it.
            raw["score"] = GLOBAL_RARITY_SCORE[""]
            if counts:
                total = sum(counts)
                raw.update(birdreport_record_total=total, birdreport_province_count=sum(n>0 for n in counts),
                           score=round(min(99, 17 * math.log10(1 + total)), 3))
            return raw
        rarity = bird.get("rarity", "")
        raw["score"] = GLOBAL_RARITY_SCORE.get(rarity, 5)
        raw["label"] = rarity
        return raw

    br_rarity = bird.get("birdreport_regional_rarity") or {}
    br_counts = bird.get("birdreport_province_records") or {}
    br_detail = bird.get("birdreport_regional_rarity_detail") or {}
    if bird.get("birdreport_cn_taxon_id") or br_rarity:
        detail = br_detail.get(province) if isinstance(br_detail, dict) else None
        if not isinstance(detail, dict):
            detail = {}
        label = (br_rarity.get(province) if isinstance(br_rarity, dict) else "") or "无记录"
        count = br_counts.get(province, 0) if isinstance(br_counts, dict) else 0
        raw["source"] = "birdreport_cn"
        raw["score"] = REGION_RARITY_SCORE.get(label, 0)
        raw["label"] = label
        raw["regional_rarity"] = label
        raw["birdreport_count"] = count if count else None
        raw["birdreport_rarity"] = label
        raw["birdreport_vagrant_like"] = bool(detail.get("vagrant_like"))
        raw["birdreport_province_count"] = detail.get("province_count")
        raw["birdreport_record_total"] = detail.get("record_total")
        return raw

    candidates = []

    prov_freq = (bird.get("dongniao_province_freq") or {}).get(province, 0)
    raw["dongniao_freq"] = prov_freq if prov_freq else None
    freq_score = _log_commonness(prov_freq)
    if freq_score:
        candidates.append(("dongniao_freq", freq_score, ""))

    pr = (bird.get("province_rarity") or {}).get(province, {})
    if isinstance(pr, dict):
        count = pr.get("count", 0)
        raw["province_count"] = count if count else None
        raw["province_rarity"] = pr.get("rarity", "")
        count_score = _log_commonness(count)
        if count_score:
            candidates.append(("province_count", count_score, pr.get("rarity", "")))

    rr = (bird.get("regional_rarity") or {}).get(province, "")
    raw["regional_rarity"] = rr
    if rr:
        candidates.append(("regional_rarity", REGION_RARITY_SCORE.get(rr, 0), rr))

    if province in (bird.get("provinces") or []):
        raw["presence_only"] = True
        candidates.append(("province_presence", 8, "有记录"))

    if not candidates:
        raw["score"] = 0
        raw["label"] = "无记录"
        return raw

    source, score, label = max(candidates, key=lambda item: item[1])
    raw["source"] = source
    raw["score"] = score
    raw["label"] = label or raw["regional_rarity"] or raw["province_rarity"] or "有记录"
    return raw


def _match_strength(base_score: float, matched_dim_count: int = 0, diagnostic_hit: bool = False) -> dict:
    """匹配强度决定低地区先验的最低保留倍率，避免稀有但强匹配候选被打死。"""
    if diagnostic_hit:
        return {"level": "diagnostic", "floor": 0.85}
    if base_score >= 7.0 or matched_dim_count >= 4:
        return {"level": "strong", "floor": 0.70}
    if base_score >= 3.5 or matched_dim_count >= 2:
        return {"level": "medium", "floor": 0.50}
    return {"level": "weak", "floor": 0.30}


def _region_prior_multiplier(region_score, match_floor: float = 0.30) -> float:
    """地区先验乘子：常见可小幅加权，低频按匹配强度设置下限。"""
    if region_score is None:
        return 1.0
    try:
        score = max(0.0, min(100.0, float(region_score)))
    except (TypeError, ValueError):
        score = 0.0
    return round(match_floor + (score / 100.0) * (1.18 - match_floor), 3)


# ─── 无标签底分（已废弃：覆盖率低的维度不应给无数据鸟加分）───

# 7档体型（Merlin 参考物体系）
# 1 ≤麻雀(≤16cm)  2 麻雀~乌鸫(16-25cm)  3 乌鸫大小(25-32cm)
# 4 乌鸫~乌鸦(32-43cm)  5 乌鸦大小(43-55cm)  6 乌鸦~雁(55-80cm)  7 ≥雁(≥80cm)
SIZE_ORDER = ["1", "2", "3", "4", "5", "6", "7"]



def _normalize_inputs(user_inputs: dict) -> dict:
    # sighting 字段的值本身含 '/'（如 "山林/郊区"），不能按 '/' 拆分
    SLASH_SPLIT_FIELDS = ["colors", "features", "body_pattern", "plumage",
                          "group", "diurnal", "action"]
    COMMA_ONLY_FIELDS = ["sighting_major", "sighting_minor"]
    ui = dict(user_inputs)
    for field in SLASH_SPLIT_FIELDS:
        val = ui.get(field)
        if isinstance(val, str):
            ui[field] = [v.strip() for v in val.replace('/', ',').split(',') if v.strip()] if val else []
        elif val is None:
            ui[field] = []
    for field in COMMA_ONLY_FIELDS:
        val = ui.get(field)
        if isinstance(val, str):
            ui[field] = [v.strip() for v in val.split(',') if v.strip()] if val else []
        elif val is None:
            ui[field] = []
    return ui


def _rarity_boost(matched: int, total: int) -> float:
    if matched <= 0:
        return 1.0
    return 1.0 + math.log(total / matched) * 0.7


def _rescue_body_pattern(user_inputs: dict, index: dict) -> dict:
    known_bp = set(index.get("body_pattern", {}).keys())
    feats = list(user_inputs.get("features") or [])
    bps   = list(user_inputs.get("body_pattern") or [])
    rescued = [f for f in feats if f in known_bp]
    if rescued:
        feats = [f for f in feats if f not in known_bp]
        bps   = list(dict.fromkeys(bps + rescued))
        user_inputs = dict(user_inputs)
        user_inputs["features"]     = feats
        user_inputs["body_pattern"] = bps
    return user_inputs


# ─── 主推断函数 ──────────────────────────────────────────────
def infer(user_inputs: dict, index: dict, contrast: dict,
          top_n: int = 20, include_debug: bool = False, *, spoken_hits=None,
          relatives=(), positive_month=()) -> list[dict]:

    user_inputs = _normalize_inputs(user_inputs)
    user_inputs = _rescue_body_pattern(user_inputs, index)

    birds   = index["birds"]
    all_ids = set(birds.keys())
    total   = len(all_ids)

    scores  = collections.defaultdict(float)
    reasons = collections.defaultdict(list)
    matched_dims = collections.defaultdict(int)  # bid → 命中的维度数
    total_user_dims = 0  # 用户提供了多少个维度
    rarity_boosts_sum = collections.defaultdict(float)  # 用于置信度因子3
    rarity_boosts_cnt = collections.defaultdict(int)
    score_dims = collections.defaultdict(lambda: collections.defaultdict(float))
    color_names = collections.defaultdict(dict)
    penalties = collections.defaultdict(list)
    region_multipliers = {}

    def add_score(bid, dim, amount):
        scores[bid] += amount
        if include_debug:
            score_dims[bid][dim] += amount

    def multiply_score(bid, multiplier, label):
        scores[bid] *= multiplier
        if include_debug:
            penalties[bid].append(label)

    # Fine-only requests have no coarse score. Seed just those requests before
    # applying the normal constraints. Never inflate an existing coarse score.
    if spoken_hits and not any(user_inputs.get(k) for k in
            ("colors","local_colors","size","sighting_major","sighting_minor","taxon_group")):
        for bid, count in spoken_hits.items():
            add_score(bid, "spoken_mark", count)
            reasons[bid].append("部位或形态特征匹配")

    taxon = user_inputs.get("taxon_group")
    if taxon:
        members = [bid for bid,bird in birds.items() if taxon in member_groups(bird)]
        if members:
            total_user_dims += 1
            bonus = WEIGHTS["diagnostic"] * min(2, _rarity_boost(len(members),total))
            for bid in members:
                add_score(bid, "taxon_group", bonus)
                matched_dims[bid] += 1

    # ── 体型加分 ──
    wanted_size = user_inputs.get("size", "")
    if wanted_size and wanted_size in SIZE_ORDER:
        total_user_dims += 1
        wanted_rank = SIZE_ORDER.index(wanted_size)
        matched = set(index["size"].get(wanted_size, []))
        for bid in matched:
            add_score(bid, "size", WEIGHTS["size"])
            reasons[bid].append(f"体型符合（{wanted_size}）")
            matched_dims[bid] += 1
        for adj in [-1, 1]:
            r = wanted_rank + adj
            if 0 <= r < len(SIZE_ORDER):
                for bid in index["size"].get(SIZE_ORDER[r], []):
                    if bid not in matched:
                        adjacent = 0.3
                        if user_inputs.get("size_is_approximate") is True:
                            adjacent = adjacent_spoken_size_weight(wanted_size, SIZE_ORDER[r], birds[bid].get("bodyLen"))
                        add_score(bid, "size", WEIGHTS["size"] * adjacent)

    # ── 颜色：用户颜色按顺序递减，候选颜色按主体/主要局部/次要局部分层 ──
    colors = user_inputs.get("colors") or []
    if colors:
        total_user_dims += 1
        color_weights = [WEIGHTS["color_primary"], WEIGHTS["color_secondary"], WEIGHTS["color_tertiary"]]
        layered_color_index = bool(index.get("color_dominant"))
        unordered = user_inputs.get("unordered_observed_colors") is True
        palette_support = collections.defaultdict(list)
        for ci, color in enumerate(colors[:3]):
            w = color_weights[ci] if ci < len(color_weights) else WEIGHTS["color_tertiary"]
            if not layered_color_index:
                layer_ids = [("dominant", set(index.get("color", {}).get(color, [])))]
            else:
                dominant_ids = set(index.get("color_dominant", {}).get(color, []))
                primary_ids = set(index.get("color_primary", {}).get(color, [])) - dominant_ids
                secondary_ids = (
                    set(index.get("color_secondary", {}).get(color, []))
                    - dominant_ids
                    - primary_ids
                )
                layer_ids = [
                    ("dominant", dominant_ids),
                    ("primary", primary_ids),
                    ("secondary", secondary_ids),
                ]
            for layer, matched_ids in layer_ids:
                rb = _rarity_boost(len(matched_ids), total)
                for bid in matched_ids:
                    strength = COLOR_LAYER_FACTOR[layer] * rb
                    if unordered:
                        palette_support[bid].append((strength, ci))
                    else:
                        add_score(bid, f"color{ci + 1}", w * strength)
                    if include_debug:
                        color_names[bid][ci + 1] = color
                    rarity_boosts_sum[bid] += rb
                    rarity_boosts_cnt[bid] += 1
                    if ci == 0 and not unordered:
                        if layer == "dominant":
                            reasons[bid].append(f"主体色：{color}")
                            matched_dims[bid] += 1
                        elif layer == "primary":
                            reasons[bid].append(f"主要局部色：{color}")
                        else:
                            reasons[bid].append(f"局部色：{color}")

        for bid, matches in palette_support.items():
            for weight, (support, ci) in zip((1.0, 0.8, 0.6), sorted(matches, reverse=True)):
                add_score(bid, f"color{ci + 1}", weight * support)
            if len(matches) == len(colors[:3]):
                matched_dims[bid] += 1

    # Local colours do not identify a bird's dominant plumage. All distinct
    # observed local colours may contribute, with no dominant-colour penalty.
    local_colors = set(user_inputs.get("local_colors") or []) - set(colors)
    if local_colors:
        total_user_dims += 1
        local_hits = collections.Counter()
        for color in sorted(local_colors):
            ids = set(index.get("color", {}).get(color, []))
            for layer in ("color_dominant", "color_primary", "color_secondary"):
                ids.update(index.get(layer, {}).get(color, []))
            amount = WEIGHTS["color_secondary"] * min(2, _rarity_boost(len(ids), total))
            for bid in ids:
                add_score(bid, "local_color", amount)
                local_hits[bid] += 1
        for bid, count in local_hits.items():
            if count == len(local_colors):
                matched_dims[bid] += 1

    # An indexed single-colour marking is more specific than the same colour
    # somewhere on the bird. Count at most one co-located match per colour.
    indexed_patterns = index.get("body_pattern", {})
    located_hits = collections.defaultdict(set)
    for pair in user_inputs.get("local_color_parts") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or not all(isinstance(s, str) for s in pair):
            continue
        part, color = pair
        for pattern, definition in load_ontology()["body_patterns"].items():
            if definition.get("colors") == [color] and part in definition.get("parts", ()):
                located_hits[color].update(indexed_patterns.get(pattern, ()))
    for birds_with_mark in located_hits.values():
        for bid in birds_with_mark:
            add_score(bid, "local_color", WEIGHTS["color_secondary"])

    # ── sighting_major ──
    s_majors = dict.fromkeys(user_inputs.get("sighting_major") or [])
    s_minors = dict.fromkeys(user_inputs.get("sighting_minor") or [])
    # 无 minor 时 major 升权
    major_w = WEIGHTS["sighting_major"] if s_minors else 1.0
    if s_majors:
        total_user_dims += 1
        # 同一维度保留所有命中理由，每个物种只计一次分和覆盖率。
        major_hits = {}
        for sm in s_majors:
            for bid in index.get("sighting_major", {}).get(sm, []):
                reasons[bid].append(f"地点：{sm}")
                major_hits[bid] = None
        for bid in major_hits:
            add_score(bid, "major", major_w)
            matched_dims[bid] += 1

    # ── sighting_minor（区分度加权：系数0.3，上限3.0）──
    if s_minors:
        total_user_dims += 1
        best_minor = {}
        for sm in s_minors:
            sm_ids = index.get("sighting_minor", {}).get(sm, [])
            sm_boost = min(3.0, 1.0 + math.log(max(total / max(len(sm_ids), 1), 1)) * 0.3)
            sm_w = WEIGHTS["sighting_minor"] * sm_boost
            for bid in sm_ids:
                reasons[bid].append(f"位置：{sm}")
                best_minor[bid] = max(best_minor.get(bid, 0), sm_w)
        for bid, weight in best_minor.items():
            add_score(bid, "minor", weight)
            matched_dims[bid] += 1

    # ── action（低权重）──
    for act in (user_inputs.get("action") or []):
        matched_ids = index.get("action", {}).get(act, [])
        for bid in matched_ids:
            add_score(bid, "action", WEIGHTS["action"])
            reasons[bid].append(f"动作：{act}")

    # ── feature（与体色体型近似，rarity_boost）──
    has_feature_data = set()
    for feat_label, feat_ids in index.get("feature", {}).items():
        has_feature_data.update(feat_ids)
    for feat in (user_inputs.get("features") or []):
        total_user_dims += 1
        matched_ids = index.get("feature", {}).get(feat, [])
        rb = _rarity_boost(len(matched_ids), total)
        for bid in matched_ids:
            add_score(bid, "feature", WEIGHTS["feature"] * rb)
            reasons[bid].append(feat)
            matched_dims[bid] += 1
            rarity_boosts_sum[bid] += rb
            rarity_boosts_cnt[bid] += 1

    # ── body_pattern（与体色体型近似，rarity_boost）──
    has_bp_data = set()
    for bp_label, bp_ids in index.get("body_pattern", {}).items():
        has_bp_data.update(bp_ids)
    for bp in (user_inputs.get("body_pattern") or []):
        total_user_dims += 1
        matched_ids = index.get("body_pattern", {}).get(bp, [])
        rb = _rarity_boost(len(matched_ids), total)
        for bid in matched_ids:
            add_score(bid, "body_pattern", WEIGHTS["body_pattern"] * rb)
            reasons[bid].append(f"体色：{bp}")
            matched_dims[bid] += 1
            rarity_boosts_sum[bid] += rb
            rarity_boosts_cnt[bid] += 1

    # ── plumage ──
    has_plumage_data = set()
    for pl_label, pl_ids in index.get("plumage", {}).items():
        has_plumage_data.update(pl_ids)
    for pl in (user_inputs.get("plumage") or []):
        total_user_dims += 1
        matched_ids = index.get("plumage", {}).get(pl, [])
        for bid in matched_ids:
            add_score(bid, "plumage", WEIGHTS["plumage"])
            reasons[bid].append(f"羽色：{pl}")
            matched_dims[bid] += 1

    # ── group ──
    for grp in (user_inputs.get("group") or []):
        matched_ids = index.get("group", {}).get(grp, [])
        for bid in matched_ids:
            add_score(bid, "group", WEIGHTS["group"])
            reasons[bid].append(f"习性：{grp}")

    # ── diagnostic（高权重）──
    # 双向匹配：鸟的诊断特征 ↔ 用户描述（含 diagnostic_clue + verbatim_facts）
    user_desc_parts = (
        user_inputs.get("features", [])
        + user_inputs.get("body_pattern", [])
        + user_inputs.get("action", [])
    )
    # 加入 diagnostic_clue 和 verbatim_facts
    raw_clues = user_inputs.get("raw_clues", {})
    diag_clues = raw_clues.get("diagnostic_clues", [])
    if isinstance(diag_clues, str):
        diag_clues = [diag_clues] if diag_clues else []
    user_desc_parts += diag_clues
    user_desc_parts += user_inputs.get("verbatim_facts", [])
    user_desc = ' '.join(user_desc_parts)

    if user_desc.strip():
        for bid, bird in birds.items():
            diag = bird.get("诊断性鉴定特征", "")
            if not diag:
                continue
            # 方向1: 鸟的诊断关键词出现在用户描述中
            bird_kws = [kw.strip() for kw in diag.replace('|', '；').split('；') if kw.strip()]
            hit1 = any(kw in user_desc for kw in bird_kws)
            # 方向2: 用户的 diagnostic_clue 出现在鸟的诊断特征中
            hit2 = any(dc in diag for dc in diag_clues if dc)
            if hit1 or hit2:
                add_score(bid, "diagnostic", WEIGHTS["diagnostic"])
                reasons[bid].append(f"诊断特征命中")
                matched_dims[bid] += 1

    # ── 无标签底分已废弃（低覆盖维度：有匹配才加分，无数据不加不减）──

    # A missing coarse colour/size entry must not make a typed match
    # unreachable. Seed before filtering, never after a multiplicative penalty.
    if spoken_hits:
        for bid in spoken_hits:
            if bid not in scores:
                add_score(bid, "spoken_mark", WEIGHTS["color_secondary"])
                reasons[bid].append("部位或形态特征匹配")

    # Give otherwise unreachable relatives a small seed before all penalties.
    for bid in relatives:
        if bid not in scores:
            add_score(bid, "relative", WEIGHTS["color_secondary"])
            reasons[bid].append("与参照鸟同属")

    # 用户选择的是整体颜色；只有局部色命中且主体色冲突时必须明显降权。
    if colors and index.get("color_dominant"):
        wanted_colors = set(colors)
        neutral_colors = {"黑色", "白色", "灰色"}
        for bid in list(scores.keys()):
            dominant_colors = set(birds[bid].get("dominant_colors") or [])
            primary_colors = set(birds[bid].get("colors_primary") or [])
            dominant_mismatch = dominant_colors and dominant_colors.isdisjoint(wanted_colors)
            primary_hit = not primary_colors.isdisjoint(wanted_colors)
            dominant_data_conflict = dominant_colors.isdisjoint(primary_colors)
            neutral_pied = bool(dominant_colors & neutral_colors and wanted_colors & neutral_colors)
            waive_mismatch = primary_hit and (dominant_data_conflict or neutral_pied or dominant_colors & local_colors)
            if dominant_mismatch and not waive_mismatch:
                multiply_score(bid, COLOR_DOMINANT_MISMATCH_MULT, "主体色与描述冲突×0.25")
                reasons[bid].append("主体色与描述冲突")

    # ════════════════════════════════════════════════════════════
    # 硬约束（乘法）
    # ════════════════════════════════════════════════════════════

    # Geographic and strong size mismatches still compete on their normal
    # penalized scores, but cannot take a protected recall slot.
    incompatible = set()
    # ── 省份过滤 ──
    province = user_inputs.get("province", "")
    if province:
        prov_ids = set(index.get("province", {}).get(province, []))
        for bid in list(scores.keys()):
            if bid not in prov_ids:
                incompatible.add(bid)
                multiply_score(bid, PROVINCE_ZERO_MULT, f"省外×{PROVINCE_ZERO_MULT}")

    # ── 国家过滤（与省份互补：中国鸟走 province，国际鸟走 country）──
    country = user_inputs.get("country", "")
    if country and not province:
        country_ids = set(index.get("country", {}).get(country, []))
        if country_ids:
            for bid in list(scores.keys()):
                if bid not in country_ids:
                    incompatible.add(bid)
                    multiply_score(bid, PROVINCE_ZERO_MULT, f"国外({country})×{PROVINCE_ZERO_MULT}")

    # ── 子区域过滤（国家下的州/省，如 "United States/California"）──
    subregion = user_inputs.get("subregion", "")
    if subregion:
        sub_ids = set(index.get("subregion", {}).get(subregion, []))
        if sub_ids:
            for bid in list(scores.keys()):
                if bid not in sub_ids:
                    incompatible.add(bid)
                    multiply_score(bid, PROVINCE_ZERO_MULT, f"区域外({subregion})×{PROVINCE_ZERO_MULT}")

    # ── 体型乘法 ──
    if wanted_size and wanted_size in SIZE_ORDER:
        wanted_rank = SIZE_ORDER.index(wanted_size)
        bid_size = {}
        for sz, ids in index["size"].items():
            if sz in SIZE_ORDER:
                for bid in ids:
                    bid_size[bid] = SIZE_ORDER.index(sz)
        for bid in list(scores.keys()):
            if bid not in bid_size:
                # 无体长数据的鸟：体型得0分（不做推测）
                multiply_score(bid, 0.5, "无size×0.5")
                continue
            if bid in bid_size:
                diff = abs(wanted_rank - bid_size[bid])
                if diff >= 2:
                    incompatible.add(bid)
                if diff in SIZE_FILTER:
                    multiply_score(bid, SIZE_FILTER[diff], f"size差{diff}级×{SIZE_FILTER[diff]}")
                elif diff > 3:
                    multiply_score(bid, 0.01, f"size差{diff}级×0.01")

    # ── 跨维度排除 ──
    s_minor_set = set(s_minors)
    # 芦苇栖鸟放行集（habitat/芦苇丛 中的鸟不应被非水鸟惩罚）
    reed_ids = set(index.get("habitat", {}).get("芦苇丛", []))
    for bid in list(scores.keys()):
        fam = birds[bid].get('familyZh', '')
        # 近水湿地/芦苇 → 放行水鸟科 + 芦苇栖鸟
        if s_minor_set & {'近水湿地/芦苇等'}:
            water_fams = {'鸭科','䴙䴘科','鸬鹚科','鸥科','鹭科','秧鸡科','鹈鹕科','鹳科','鹤科','翠鸟科','鹬科','鸻科','反嘴鹬科','鹗科','鹡鸰科','鸫科','鹀科','莺科',
                          'Anatidae','Podicipedidae','Phalacrocoracidae','Laridae','Ardeidae','Rallidae','Pelecanidae','Ciconiidae','Gruidae','Alcedinidae','Scolopacidae','Charadriidae','Recurvirostridae','Pandionidae','Motacillidae','Emberizidae'}
            if fam not in water_fams and bid not in reed_ids:
                multiply_score(bid, 0.1, "非水鸟/芦苇×0.1")
        # 高空盘旋 + 大型 → 猛禽/大飞鸟
        if '高空盘旋' in s_minor_set and wanted_size in ('4', '5', '6', '7'):
            sky_fams = {'鹰科','隼科','鹗科','鸭科','鹤科','鹈鹕科','鹳科','鸥科','鸬鹚科','鹭科','鸦科',
                        'Accipitridae','Falconidae','Pandionidae','Anatidae','Gruidae','Pelecanidae','Ciconiidae','Laridae','Phalacrocoracidae','Ardeidae','Corvidae'}
            if fam not in sky_fams:
                multiply_score(bid, 0.1, "非空中大鸟×0.1")

    # ── 水鸟降权（三层：强水依赖/近水活动/边缘涉水）──
    _W_STRONG = {'鸭科','䴙䴘科','鸬鹚科','鹈鹕科','叫鸭科','鹊雁科',
                 'Anatidae','Podicipedidae','Phalacrocoracidae','Pelecanidae'}
    _W_MEDIUM = {'鸥科','鹬科','鸻科','反嘴鹬科','鹭科','丘鹬科','蛎鹬科',
                 'Laridae','Scolopacidae','Charadriidae','Recurvirostridae','Ardeidae'}
    _W_EDGE   = {'翠鸟科','鹮科','秧鸡科','侏秧鸡科','鹗科','鹳科','水雉科',
                 'Alcedinidae','Threskiornithidae','Rallidae','Pandionidae','Ciconiidae','Jacanidae'}
    WATER_MINORS = {'近水湿地/芦苇等', '水面低空飞行', '水面'}
    LAND_MINORS = {'树木/灌丛中', '林间地上/草地', '树木中上层', '建筑物/电线/栅栏上'}
    WATER_MAJORS = {'湿地/保护区'}
    LAND_MAJORS = {'城市公园', '小区/学校', '山林/郊区', '农田/村庄'}
    s_major_set = set(s_majors)
    water_context = bool(s_minor_set & WATER_MINORS or s_major_set & WATER_MAJORS)
    land_context = bool(s_minor_set & LAND_MINORS or s_major_set & LAND_MAJORS)
    duck_like_context = wanted_size == '6' or any(token in user_desc for token in ('鸭子大小', '像鸭子', '鸭嘴', '扁嘴', '嘴扁', '蹼'))
    if (s_minors or s_majors) and not water_context:
        for bid in list(scores.keys()):
            fam = birds[bid].get('familyZh', '')
            if fam in _W_STRONG:
                if not duck_like_context:
                    multiplier = 0.35 if land_context else 0.55
                    multiply_score(bid, multiplier, f"强水依赖种非水环境×{multiplier}")
            elif fam in _W_MEDIUM:
                multiplier = 0.55 if land_context else 0.7
                multiply_score(bid, multiplier, f"近水活动种非水环境×{multiplier}")
            elif fam in _W_EDGE:
                multiplier = 0.75 if land_context else 0.85
                multiply_score(bid, multiplier, f"边缘涉水种非水环境×{multiplier}")

    # ── 嘴型过滤（NL解析出的 bill_type → 科级排除）──
    bill_type = user_inputs.get('bill_type', '')
    if bill_type:
        BILL_EXCLUDE = {
            '粗短': {'Scolopacidae','Recurvirostridae','Charadriidae','Ardeidae'},  # 排除长嘴鸟
            '细长': {'Fringillidae','Emberizidae','Corvidae','Paridae'},  # 排除粗嘴鸟
            '扁平': set(),  # 鸭嘴类，不排除只加分
            '弯钩': set(),  # 猛禽类，不排除只加分
        }
        BILL_BOOST = {
            '扁平': {'Anatidae','Pelecanidae'},
            '弯钩': {'Accipitridae','Falconidae','Pandionidae'},
        }
        exclude_fams = BILL_EXCLUDE.get(bill_type, set())
        boost_fams = BILL_BOOST.get(bill_type, set())
        for bid in list(scores.keys()):
            fam = birds[bid].get('familyZh', '')
            if fam in exclude_fams:
                multiply_score(bid, 0.2, f"嘴型{bill_type}冲突×0.2")
            if fam in boost_fams:
                multiply_score(bid, 1.5, f"嘴型{bill_type}匹配×1.5")

    # ── diurnal 硬过滤 ──
    user_diurnal = user_inputs.get("diurnal", [])
    if user_diurnal:
        is_daytime = '昼行' in user_diurnal
        is_nighttime = '夜行' in user_diurnal
        night_ids = set(index.get("diurnal", {}).get("夜行", []))
        day_ids = set(index.get("diurnal", {}).get("昼行", []))
        for bid in list(scores.keys()):
            if is_daytime and bid in night_ids:
                multiply_score(bid, DIURNAL_MISMATCH_MULT, f"昼夜冲突×{DIURNAL_MISMATCH_MULT}")
            if is_nighttime and bid in day_ids:
                multiply_score(bid, DIURNAL_MISMATCH_MULT, f"昼夜冲突×{DIURNAL_MISMATCH_MULT}")

    # ── 季节过滤（对齐 server: 留鸟不过滤，候鸟用月度频率降权）──
    season = user_inputs.get("season")  # 月份 1-12
    # 注意：季节过滤在 rarity 先验之后应用（对 scores_with_prior），此处先记录，后面应用

    # ════════════════════════════════════════════════════════════
    # rarity 先验（加分）+ 季节过滤（对齐 server 逻辑）
    # ════════════════════════════════════════════════════════════
    valid_ids = [bid for bid in all_ids if scores.get(bid, 0) > 0]

    scores_with_prior = dict(scores)
    for bid in valid_ids:
        bird = birds[bid]
        region = _region_commonness(bird, province, country=country, subregion=subregion)
        diagnostic_hit = any("诊断特征命中" in reason for reason in reasons.get(bid, []))
        strength = _match_strength(scores[bid], matched_dims.get(bid, 0), diagnostic_hit)
        no_record_or_vagrant = region.get("source") == "birdreport_cn" and (
            region.get("label") == "无记录" or region.get("birdreport_vagrant_like")
        )
        if no_record_or_vagrant and not diagnostic_hit:
            mult = PROVINCE_ZERO_MULT
        else:
            mult = _region_prior_multiplier(region.get("score"), strength["floor"])
        region_multipliers[bid] = mult
        scores_with_prior[bid] = scores[bid] * mult
        if include_debug and mult < 1:
            penalties[bid].append(f"地区先验×{mult}")

        # ── 季节过滤（对齐 server：留鸟不过滤，候鸟用月度频率降权）──
        if season:
            migration = bird.get("migration_type", "")
            month = int(season)
            if migration == '留鸟':
                pass  # 留鸟全年都在，不做季节降权
            elif migration == '候鸟' and province:
                monthly = bird.get("dongniao_monthly_freq", {}).get(province, [])
                if monthly and len(monthly) >= 12:
                    m_idx = month - 1
                    # A verified occurrence in this province and month contradicts
                    # the zero. Unknown coverage is not positive evidence.
                    if 0 <= m_idx < 12 and monthly[m_idx] == 0 and bid not in positive_month:
                        gbif_m = bird.get("gbif_monthly", {}).get(str(month), -1)
                        if gbif_m == 0:
                            scores_with_prior[bid] *= 0.05  # 双源确认不在
                            if include_debug:
                                penalties[bid].append(f"候鸟季节不符({province}{month}月)×0.05")
                        else:
                            scores_with_prior[bid] *= 0.3   # 单源确认
                            if include_debug:
                                penalties[bid].append(f"候鸟频率低({province}{month}月)×0.3")
            # 迁徙模式未知：不做季节过滤（保守策略）

    # ════════════════════════════════════════════════════════════
    # 排名（对齐 server：变体和原种统一排序，同种只占1位）
    # ════════════════════════════════════════════════════════════
    ranked_raw = sorted(
        scores_with_prior.keys(),
        key=lambda bid: (
            -scores_with_prior[bid],
            birds[bid].get("nameZh", "").split('（')[0].split('(')[0],
            str(bid),
        ),
    )
    ranked_raw = [bid for bid in ranked_raw if scores_with_prior[bid] > 0]

    # Reserve at most a quarter of the pool for specific field marks.
    # Select by species name so a weaker canonical row never replaces a
    # better matching morph. Retain the original score order and penalties.
    reserved = set()
    diff_max = user_inputs.get("difficulty_max", 5)
    budget = top_n // 4
    if relatives and budget:
        for bid in ranked_raw:
            if bid in relatives and bid not in incompatible and birds[bid].get("difficulty", 3) <= diff_max:
                reserved.add(birds[bid]["nameZh"])
                if len(reserved) >= min(12, budget):
                    break
    if spoken_hits and len(reserved) < budget:
        eligible = [bid for bid in ranked_raw if bid in spoken_hits
                    and birds[bid].get("difficulty", 3) <= diff_max
                    and bid not in incompatible]
        # Multiple independent marks should outrank one generic colour.
        # Apply the same body-size and habitat penalties as coarse recall.
        eligible.sort(key=lambda bid: -(spoken_hits[bid] ** 2 * scores[bid]))
        for bid in eligible:
            reserved.add(birds[bid]["nameZh"])
            if len(reserved) >= budget:
                break

    # 过滤难度

    ranked = []
    species_seen = {}  # base_name → best_bid
    species_count = 0
    for bid in ranked_raw:
        if birds[bid].get("difficulty", 3) > diff_max:
            continue
        base = birds[bid]['nameZh'].split('（')[0].split('(')[0]
        if base not in species_seen:
            if reserved and base not in reserved and species_count >= top_n - len(reserved):
                continue
            reserved.discard(base)
            species_seen[base] = bid
            ranked.append(bid)
            species_count += 1
            if species_count >= top_n:
                break
        # 同种变体不进入 R1 候选列表；候选层按物种合并，变体留给详情/解释层。

    if not ranked:
        return []

    # ════════════════════════════════════════════════════════════
    # 置信度计算
    # ════════════════════════════════════════════════════════════
    max_prior_score = scores_with_prior[ranked[0]] if ranked else 1

    def _calc_confidence(bid):
        sc = scores_with_prior.get(bid, 0)
        # f1: 维度覆盖率
        f1 = min(1.0, matched_dims.get(bid, 0) / max(total_user_dims, 1))
        # f2: 领先度
        idx_pos = ranked.index(bid) if bid in ranked else len(ranked)
        if idx_pos == 0 and len(ranked) > 1:
            sc2 = scores_with_prior.get(ranked[1], 0)
            gap = (sc - sc2) / max(sc, 0.01)
        else:
            gap = 0
        f2 = 1 / (1 + math.exp(-10 * (gap - 0.2)))
        # f3: 匹配质量
        avg_rb = rarity_boosts_sum.get(bid, 0) / max(rarity_boosts_cnt.get(bid, 0), 1)
        f3 = min(1.0, max(0, (avg_rb - 1.0) / 1.5))
        raw = f1 * 0.3 + f2 * 0.5 + f3 * 0.2
        return min(99, max(1, int(raw * 100)))

    # ════════════════════════════════════════════════════════════
    # 组装结果（对齐 server：变体和原种在同一列表，变体标记 is_morph）
    # ════════════════════════════════════════════════════════════
    def _is_morph(bid):
        name = birds.get(bid, {}).get("nameZh", "")
        return '_' in bid and ('（' in name or '(' in name)

    canonical_by_base = {}
    for known_bid, known_bird in birds.items():
        known_name = known_bird.get("nameZh", "")
        known_base = known_name.split('（')[0].split('(')[0]
        if known_name == known_base and known_base not in canonical_by_base:
            canonical_by_base[known_base] = known_bid

    results = []
    for bid in ranked:
        bird = birds[bid]
        base = bird["nameZh"].split('（')[0].split('(')[0]
        display_bid = canonical_by_base.get(base, bid)
        display_bird = birds.get(display_bid, bird)
        is_morph = False
        conf = _calc_confidence(bid)
        result = {
            "nameZh":    display_bird["nameZh"],
            "nameEn":    display_bird.get("nameEn", ""),
            "sciName":   display_bird.get("sciName", ""),
            "familyZh":  display_bird.get("familyZh", ""),
            "image":     display_bird.get("image", ""),
            "difficulty": display_bird.get("difficulty", 3),
            "score":     round(scores_with_prior.get(bid, 0), 2),
            "score_no_prior": round(scores.get(bid, 0), 2),
            "region_prior": _region_commonness(bird, province, country=country, subregion=subregion),
            "confidence": conf,
            "matched_reasons": reasons.get(bid, []),
            "key_marks": _get_key_marks(display_bird),
            "confirmation_checklist": _build_checklist(bid, [b for b in ranked if not _is_morph(b)][:6], birds, index, contrast) if not is_morph else [],
            "slot": "prior",
            "is_morph": is_morph,
        }
        if include_debug:
            dims = score_dims.get(bid, {})
            result.update({
                "bid": display_bid,
                "matched_bid": bid,
                "score_breakdown": {
                    "size": round(dims.get("size", 0), 3),
                    "color1": round(dims.get("color1", 0), 3),
                    "color1_name": color_names.get(bid, {}).get(1, ""),
                    "color2": round(dims.get("color2", 0), 3),
                    "color2_name": color_names.get(bid, {}).get(2, ""),
                    "color3": round(dims.get("color3", 0), 3),
                    "color3_name": color_names.get(bid, {}).get(3, ""),
                    "local_color": round(dims.get("local_color", 0), 3),
                    "major": round(dims.get("major", 0), 3),
                    "minor": round(dims.get("minor", 0), 3),
                    "feature": round(dims.get("feature", 0), 3),
                    "body_pattern": round(dims.get("body_pattern", 0), 3),
                    "plumage": round(dims.get("plumage", 0), 3),
                    "group": round(dims.get("group", 0), 3),
                    "action": round(dims.get("action", 0), 3),
                    "diagnostic": round(dims.get("diagnostic", 0), 3),
                    **({"relative": dims["relative"]} if "relative" in dims else {}),
                    **({"spoken_mark": dims["spoken_mark"]} if "spoken_mark" in dims else {}),
                },
                "penalties": list(penalties.get(bid, [])),
                "region_prior_multiplier": region_multipliers.get(bid, 1),
                "match_strength": _match_strength(
                    scores.get(bid, 0),
                    matched_dims.get(bid, 0),
                    any("诊断特征命中" in reason for reason in reasons.get(bid, [])),
                ).get("level", ""),
            })
        results.append(result)

    return results


# ─── 辅助函数 ────────────────────────────────────────────────

def _build_checklist(bid, top_ids, birds, index, contrast):
    checklist = []
    bird = birds[bid]
    key_marks = (bird.get("特征") or {}).get("识别要点") or []
    for m in key_marks[:2]:
        checklist.append(f"✦ {m}")
    for other_id in top_ids:
        if other_id == bid:
            continue
        for pair_key in [f"{bid}|{other_id}", f"{other_id}|{bid}"]:
            if pair_key in contrast:
                diff = contrast[pair_key]
                key = diff.get("key_diff", "")
                if key:
                    checklist.append(f"vs {birds[other_id]['nameZh']}：{key}")
                break
    return checklist[:4]


def _get_key_marks(bird):
    return (bird.get("特征") or {}).get("识别要点") or []


# ─── 加载索引 ────────────────────────────────────────────────
def load_index(index_dir):
    with open(os.path.join(index_dir, "bird_index.json")) as f:
        index = json.load(f)
    with open(os.path.join(index_dir, "contrast_index.json")) as f:
        contrast = json.load(f)
    return index, contrast


# ─── 格式化输出 ──────────────────────────────────────────────
def print_results(results):
    if not results:
        print("未找到匹配候选。")
        return
    print(f"\n找到 {len(results)} 个候选：\n")
    for i, r in enumerate(results, 1):
        stars = "★" * min(5, max(1, r["confidence"] // 20))
        slot_tag = "[推荐]" if r["slot"] == "prior" else "[特征]"
        print(f"#{i} {slot_tag} {r['nameZh']} ({r['nameEn']})  {stars}")
        print(f"    科：{r['familyZh']}  置信度：{r['confidence']}%  得分：{r['score']}(含先验) / {r['score_no_prior']}(纯特征)")
        if r["matched_reasons"]:
            print(f"    符合：{' / '.join(r['matched_reasons'][:5])}")
        print()


if __name__ == "__main__":
    idx_dir = os.path.join(SCRIPT_DIR, "index_data")
    index, contrast = load_index(idx_dir)
    test = {"size": "S", "colors": ["黑色", "白色", "黄色"], "sighting_major": ["城市公园"], "province": "北京"}
    print("输入：", test)
    results = infer(test, index, contrast)
    print_results(results)
