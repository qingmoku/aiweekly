# -*- coding: utf-8 -*-
"""打分与选榜。

- 榜 A 热度 = 0.45×HN + 0.35×英文媒体 + 0.20×PH（HN 用 points/comments 的 log 归一；
  时间衰减半衰期 2 天；整榜 min–max 到 0–100，1 位小数）
- 榜 B 热度 = 0.55×报道家数 + 0.20×热榜命中 + 0.15×来源多样度 + 0.10×时效衰减
- 重大档：LLM 按 rubric 打 1–5，只有 3/4/5 进榜
- 选榜：在 (heat, major) 平面取非支配前沿；前沿 >10 按复合分砍，<10 从次前沿补
"""
import math
from collections import Counter

from . import config as C

LOG2 = math.log(2.0)


def _log1p(x):
    return math.log1p(max(0.0, x or 0))


def decay(age_h):
    return 2.0 ** (-max(0.0, age_h) / C.DECAY_HALFLIFE_HOURS)


def _latest(members, pred, now):
    ts = [m["published_dt"] for m in members if pred(m)]
    if not ts:
        return now
    return max(ts)


def _minmax(vals):
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-12:
        return [1.0 if hi > 0 else 0.0 for _ in vals]
    return [(v - lo) / (hi - lo) for v in vals]


def _is_a(m):
    return m["stream"] == "A"


def _is_a_board(m):
    """榜 A 有效条目：A 流且不是纯讨论帖（Ask HN 无事件属性）。"""
    return (m["stream"] == "A"
            and not m["title"].strip().lower().startswith("ask hn"))


def _is_b(m):
    return m["stream"] in ("B", "hotlist")


# ---------------------------------------------------------------- 事件成员取舍

def _item_priority(m):
    sid = m["source_id"]
    if sid == "hn":
        return 3.0 + _log1p(m.get("points")) + _log1p(m.get("comments"))
    if sid in ("verge", "ars"):
        return 2.6
    if sid == "ph":
        return 2.4
    if sid in C.MEDIA_B:
        return 2.2
    if sid in ("baidu_hot", "toutiao_hot"):
        return 2.0
    return 1.5  # official 只做锚点，排名最低


def cap_members(members):
    """同一话题最多 3 条：按信号强度保留前 3。"""
    ranked = sorted(members, key=lambda m: (-_item_priority(m),
                                            -(m["published_dt"].timestamp()
                                              if m.get("published_dt") else 0)))
    return ranked[:C.TOPIC_ITEM_CAP], min(len(members), C.TOPIC_ITEM_CAP)


def event_type(members):
    counts = Counter(m["type"] for m in members if m.get("type"))
    if not counts:
        return "已发生"
    order = ["已发生", "传闻", "预测"]
    best = sorted(counts.items(), key=lambda kv: (-kv[1], order.index(kv[0])))
    return best[0][0]


def board_title(members, prefer):
    """按榜选代表标题：A 榜优先 A 流条目，B 榜优先 B/热榜条目。"""
    pool = [m for m in members if prefer(m)] or list(members)
    best = max(pool, key=lambda m: _item_priority(m))
    return best["title"]


def event_title(members):
    return board_title(members, lambda m: m["stream"] in ("A", "B", "hotlist"))


# ---------------------------------------------------------------- 热度
# 分量说明（页面可直接展示）：
#   A 榜 hn：log1p(points)+log1p(comments) 的榜内 min–max（相对值）
#   A 榜 media / ph：log1p(报道条数)/log1p(参考值)（绝对标度，避免坍缩）
#   B 榜 reports / diversity：同样用 log 绝对标度；hotlist 0/1；recency=衰减系数
# 各分量统一乘时间衰减（半衰期 2 天），加权后整榜 min–max 到 0–100。

_REF_A_MEDIA = 3.0   # 英文媒体条数参考值
_REF_A_PH = 2.0      # PH 条数参考值
_REF_B_MEDIA = 6.0   # 中文媒体家数参考值（6 家）
_REF_B_DIV = 8.0     # 来源多样度参考值（6 媒体 + 2 热榜）


def _abs_log(v, ref):
    if v <= 0:
        return 0.0
    return min(1.0, math.log1p(v) / math.log1p(ref))


def heat_board_a(events, now):
    """events 中每个含有效 A 流成员的事件计算 heat_parts + heat。"""
    elig = [e for e in events if any(_is_a_board(m) for m in e["members"])]
    raws = []
    for e in elig:
        hn = 0.0
        for m in e["members"]:
            if m["source_id"] == "hn":
                hn = max(hn, _log1p(m.get("points")) + _log1p(m.get("comments")))
        media = sum(1 for m in e["members"] if m["source_id"] in ("verge", "ars"))
        ph = sum(1 for m in e["members"] if m["source_id"] == "ph")
        lt = _latest(e["members"], _is_a_board, now)
        age_h = max(0.0, (now - lt).total_seconds()) / 3600.0
        raws.append((hn, float(media), float(ph), age_h))
    if not elig:
        return []
    hn_n = _minmax([r[0] for r in raws])
    for e, r, hn in zip(elig, raws, hn_n):
        d = decay(r[3])
        parts = {"hn": round(hn * d, 3),
                 "media": round(_abs_log(r[1], _REF_A_MEDIA) * d, 3),
                 "ph": round(_abs_log(r[2], _REF_A_PH) * d, 3)}
        e["heat_parts"] = parts
        e["heat"] = (C.WEIGHTS_A["hn"] * parts["hn"]
                     + C.WEIGHTS_A["media"] * parts["media"]
                     + C.WEIGHTS_A["ph"] * parts["ph"])
    comps = _minmax([e["heat"] for e in elig])
    for e, c in zip(elig, comps):
        e["heat"] = round(c * 100.0, 1)
    return elig


def heat_board_b(events, now):
    elig = [e for e in events if any(_is_b(m) for m in e["members"])]
    raws = []
    for e in elig:
        media_domains = {m["domain"] for m in e["members"]
                         if m["source_id"] in C.MEDIA_B}
        hot = 1.0 if any(m["stream"] == "hotlist" for m in e["members"]) else 0.0
        all_domains = {m["domain"] for m in e["members"] if _is_b(m)}
        lt = _latest(e["members"], _is_b, now)
        age_h = max(0.0, (now - lt).total_seconds()) / 3600.0
        raws.append((float(len(media_domains)), hot, float(len(all_domains)), age_h))
    if not elig:
        return []
    for e, r in zip(elig, raws):
        d = decay(r[3])
        parts = {"reports": round(_abs_log(r[0], _REF_B_MEDIA) * d, 3),
                 "hotlist": r[1],
                 "diversity": round(_abs_log(r[2], _REF_B_DIV) * d, 3),
                 "recency": round(d, 3)}
        e["heat_parts"] = parts
        e["heat"] = (C.WEIGHTS_B["reports"] * parts["reports"]
                     + C.WEIGHTS_B["hotlist"] * parts["hotlist"]
                     + C.WEIGHTS_B["diversity"] * parts["diversity"]
                     + C.WEIGHTS_B["recency"] * parts["recency"])
    comps = _minmax([e["heat"] for e in elig])
    for e, c in zip(elig, comps):
        e["heat"] = round(c * 100.0, 1)
    return elig


# ---------------------------------------------------------------- 重大档

def score_major(llm, events):
    """LLM 按 rubric 打 1–5，返回 {event_id: (major, reason)}。"""
    if not events:
        return {}
    out = {}
    for start in range(0, len(events), C.MAJOR_BATCH):
        batch = events[start:start + C.MAJOR_BATCH]
        lines = []
        for k, e in enumerate(batch):
            srcs = Counter(m["source_name"] for m in e["members"])
            topsrc = "、".join(s for s, _n in srcs.most_common(2))
            off = "有" if e.get("has_official") else "无"
            lines.append(f"{k}. [{e['type']}] {e['title']}"
                         f"（来源：{topsrc}，共{len(e['members'])}条，官方确认：{off}）")
        user = "候选事件：\n" + "\n".join(lines)
        obj = llm.json_obj(C.MAJOR_SYS, user, max_tokens=1500)
        for it in (obj or {}).get("items") or []:
            try:
                i = int(it["i"])
                major = int(it["major"])
                reason = str(it.get("reason") or "")[:30]
                if 0 <= i < len(batch) and 1 <= major <= 5:
                    out[batch[i]["event_id"]] = (major, reason)
            except Exception:
                continue
    return out


# ---------------------------------------------------------------- 选榜

def _composite(e):
    return (C.COMPOSITE[0] * e["heat"]
            + C.COMPOSITE[1] * ((e["major"] - 3) / 2.0) * 100.0)


def select_board(events):
    """在 (heat, major) 平面取非支配前沿，产出 ≤BOARD_SIZE 条（按复合分排序）。"""
    cands = [e for e in events if e.get("major", 0) >= C.MAJOR_GATE]
    if not cands:
        return []
    front, rest = [], []
    for c in cands:
        dominated = any(o is not c and o["heat"] >= c["heat"] and o["major"] >= c["major"]
                        and (o["heat"] > c["heat"] or o["major"] > c["major"])
                        for o in cands)
        (rest if dominated else front).append(c)
    front.sort(key=lambda e: (-_composite(e), -e["heat"]))
    rest.sort(key=lambda e: (-_composite(e), -e["heat"]))
    pool = front + rest
    chosen = []
    for e in pool:
        if len(chosen) >= C.BOARD_SIZE:
            break
        # 同话题防重：与已选条目的标题高度重叠则跳过（事件级聚类的兜底）
        if any(_title_near(e["title"], x["title"]) for x in chosen):
            continue
        chosen.append(e)
    return chosen


def _title_near(a, b):
    from .cluster import normalize, related
    return related(normalize(a), normalize(b))
