# -*- coding: utf-8 -*-
"""聚类：标题归一化 → 关键词/实体重叠候选 → union-find 成组 → LLM 复核合并。

同一事件（topic）最终只保留 ≤ TOPIC_ITEM_CAP 条成员条目。
跨周：与 data/events.json 已有事件比对，命中复用 event_id。
"""
import html
import re
from collections import defaultdict

from . import config as C

STOP = {
    "the", "a", "an", "and", "or", "of", "in", "on", "to", "for", "with", "is",
    "are", "was", "were", "be", "been", "it", "its", "this", "that", "these",
    "those", "as", "at", "by", "from", "up", "out", "but", "if", "not", "no",
    "we", "you", "they", "he", "she", "i", "can", "will", "would", "could",
    "should", "has", "have", "had", "do", "does", "did", "your", "our", "their",
    "his", "her", "my", "me", "us", "them", "what", "when", "where", "which",
    "who", "how", "why", "all", "any", "some", "more", "most", "new", "first",
    "just", "like", "than", "then", "there", "here", "also", "into", "over",
    "after", "before", "between", "about", "against", "during", "without",
    "within", "through", "under", "again", "further", "once", "such", "own",
    "same", "so", "too", "very", "only", "off", "via", "vs", "now", "get",
    "got", "go", "make", "made", "using", "used", "use", "ai", "artificial",
    "intelligence", "llm", "llms", "model", "models", "news", "says", "said",
    "reports", "report", "announces", "announce", "launch", "launches",
    "released", "release", "releases", "introducing", "introduces", "openai",
    "google", "meta", "microsoft", "apple", "amazon", "nvidia", "years", "year",
    "day", "days", "week", "weeks", "month", "today", "official", "just",
}

YEAR_RE = re.compile(r"^(19|20)\d{2}$")
_MODEL_RE = re.compile(r"^[a-z0-9.\-+]*$")
# 字母+数字但不是型号的通用词（防止 3d/s-1 这类词把无关标题并到一起）
_MODEL_BLOCK = {"2d", "3d", "4d", "2k", "4k", "8k", "5g", "6g", "7g", "8g",
                "s-1", "s1", "h1", "h2"}


def normalize(title):
    """返回 (words, cjk_runs, bigrams)。"""
    t = html.unescape(title or "")
    t = re.sub(r"https?://\S+", " ", t)
    low = t.lower()
    words = re.findall(r"[a-z0-9][a-z0-9\-+.]*", low)
    words = [w.strip(".-") for w in words]
    words = [w for w in words if len(w) >= 2 and w not in STOP and not YEAR_RE.match(w)]
    cjk = re.findall(r"[\u4e00-\u9fff]+", low)
    bigrams = set()
    for run in cjk:
        bigrams.update(run[i:i + 2] for i in range(len(run) - 1))
    return words, cjk, bigrams


def _model_tokens(words):
    """形如 gpt-5 / o3 / claude-4.5 的型号词（同时含字母与数字，排除通用词）。"""
    return {w for w in words
            if _MODEL_RE.match(w) and re.search(r"\d", w) and re.search(r"[a-z]", w)
            and w not in _MODEL_BLOCK}


def related(ta, tb):
    """两条归一化标题是否指向同一事件（保守阈值，宁可漏不可错）。"""
    wa, ca, ba = ta
    wb, cb, bb = tb
    if _model_tokens(wa) & _model_tokens(wb):
        return True
    if wa and wb:
        inter = set(wa) & set(wb)
        union = set(wa) | set(wb)
        if len(inter) >= 2 and len(inter) / len(union) >= 0.45:
            return True
    if ba and bb:
        inter = ba & bb
        if 2 * len(inter) / (len(ba) + len(bb)) >= 0.30:
            return True
    for r1 in ca:
        for r2 in cb:
            a, b = (r1, r2) if len(r1) >= len(r2) else (r2, r1)
            if len(b) >= 5 and b in a:
                return True
    return False


def cluster_items(items):
    """items: [{title, ...}, ...] → 组列表（每组为条目下标，按下标升序）。"""
    n = len(items)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    toks = [normalize(it["title"]) for it in items]
    for i in range(n):
        for j in range(i + 1, n):
            if related(toks[i], toks[j]):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    groups = defaultdict(list)
    for i in range(n):
        groups[find(i)].append(i)
    return [g for g in sorted(groups.values(), key=lambda g: g[0])]


def _loose(ta, tb):
    """比 related 更宽松的相似度：用于把潜在相关的组安排进同一 LLM 复核块。"""
    wa, ca, ba = ta
    wb, cb, bb = tb
    if _model_tokens(wa) & _model_tokens(wb):
        return True
    if wa and wb:
        inter = set(wa) & set(wb)
        if inter and len(inter) / len(set(wa) | set(wb)) >= 0.18:
            return True
    if ba and bb:
        inter = ba & bb
        if 2 * len(inter) / (len(ba) + len(bb)) >= 0.12:
            return True
    return False


def _chunk_groups(items, groups):
    """把组按代表标题的宽松相似度聚簇，再按 ≤CLUSTER_CHUNK 条切成 LLM 复核块，
    保证潜在相关的组（含措辞不同的报道）出现在同一块里。"""
    n = len(groups)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    reps = [normalize(items[g[0]]["title"]) for g in groups]
    for i in range(n):
        for j in range(i + 1, n):
            if _loose(reps[i], reps[j]):
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    clusters = defaultdict(list)
    for gid in range(n):
        clusters[find(gid)].append(gid)
    chunks, cur, cur_n = [], [], 0
    for gids in clusters.values():  # 簇内保持原顺序，簇间按首组顺序
        for gid in sorted(gids):
            g = groups[gid]
            if cur and cur_n + len(g) > C.CLUSTER_CHUNK:
                chunks.append(cur)
                cur, cur_n = [], 0
            cur.append((gid, g))
            cur_n += len(g)
    if cur:
        chunks.append(cur)
    return chunks


def _pairs_from_resp(resp):
    """从 LLM 原始响应提取编号对（容忍 [[g5,g9]]、[["g5","g9"]]、[26,27,28] 等变体，
    其中 g/n 前缀会被剥离）。"""
    if not resp:
        return []
    out = []
    for m in re.finditer(r"\[([^\[\]]*)\]", resp):
        ids = re.findall(r"[gGnN]?\d+", m.group(1))
        if len(ids) >= 2:
            out.append([int(x.lstrip("gGnN")) for x in ids])
    return out


def llm_merge_review(llm, items, groups):
    """给 LLM 候选组，返回合并后的组（组内条目下标列表）。"""
    n_groups = len(groups)
    parent = list(range(n_groups))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    def loose_group_pair(ga, gb):
        """安全网：两组代表标题必须真有重叠才允许合并（拦截 LLM 误配）。"""
        ta = [normalize(items[i]["title"]) for i in ga[:2]]
        tb = [normalize(items[i]["title"]) for i in gb[:2]]
        return any(_loose(a, b) for a in ta for b in tb)

    for chunk in _chunk_groups(items, groups):
        if len(chunk) < 2:
            continue
        involved = sorted({i for _gid, g in chunk for i in g})
        lines = "\n".join(f"{i}. [{items[i]['source_name']}] {items[i]['title']}"
                          for i in involved)
        gtxt = "\n".join(f"g{k}: [{', '.join(map(str, g))}]"
                         for k, (_gid, g) in enumerate(chunk))
        user = f"条目（全局编号）：\n{lines}\n候选组：\n{gtxt}"
        resp = llm.call(C.CLUSTER_SYS, user, max_tokens=1500)
        for ids in _pairs_from_resp(resp):
            for a, b in zip(ids, ids[1:]):
                if 0 <= a < len(chunk) and 0 <= b < len(chunk):
                    ga = chunk[a][1]
                    gb = chunk[b][1]
                    if loose_group_pair(ga, gb):
                        union(chunk[a][0], chunk[b][0])
    merged = defaultdict(list)
    for gid, g in enumerate(groups):
        merged[find(gid)].extend(g)
    return [sorted(g) for g in sorted(merged.values(), key=lambda g: g[0])]


def _overlap_score(ta, tb):
    """标题重叠得分：型号词 + 单词 Jaccard + 中文 bigram Dice 之和（0~3）。
    单词 Jaccard 要求交集 ≥2 词，避免「只共享 anthropic 一个词」的误配。"""
    wa, ca, ba = ta
    wb, cb, bb = tb
    s = 0.0
    if _model_tokens(wa) & _model_tokens(wb):
        s += 1.0
    if wa and wb:
        inter = set(wa) & set(wb)
        if len(inter) >= 2:
            s += len(inter) / max(1, len(set(wa) | set(wb)))
    if ba and bb:
        inter = ba & bb
        s += 2 * len(inter) / max(1, len(ba) + len(bb))
    return s


def _title_eq(a, b):
    return re.sub(r"\s+", "", a or "").lower() == re.sub(r"\s+", "", b or "").lower()


def match_old_events(llm, new_events, old_events):
    """跨周匹配。new_events: [{'title','titles':[]}]，old_events 含 event_id。
    先确定性匹配（标题强重叠，保证同周重跑 id 稳定），模糊候选再交 LLM 复核。
    返回 {new_idx: old_event_id}。"""
    if not new_events or not old_events:
        return {}
    out = {}
    # 1) 确定性匹配：标题强重叠且无歧义 → 直接复用 event_id
    scores = []  # (score, ni, oi)
    for ni, ne in enumerate(new_events):
        nt = [ne["title"]] + (ne.get("titles") or [])[:3]
        for oi, oe in enumerate(old_events):
            ot = [oe["title"]] + (oe.get("titles") or [])[:5]
            best = 0.0
            for a in nt:
                for b in ot:
                    if _title_eq(a, b):
                        best = 3.0
                    else:
                        s = _overlap_score(normalize(a), normalize(b))
                        if s > best:
                            best = s
            if best > 0:
                scores.append((best, ni, oi))
    scores.sort(reverse=True)
    best_for_new = {}  # ni -> (score, oi)
    best_for_old = {}  # oi -> (score, ni)
    for s, ni, oi in scores:
        if s > best_for_new.get(ni, (0.0, None))[0]:
            best_for_new[ni] = (s, oi)
        if s > best_for_old.get(oi, (0.0, None))[0]:
            best_for_old[oi] = (s, ni)
    used_new, used_old = set(), set()
    for s, ni, oi in scores:
        if ni in used_new or oi in used_old:
            continue
        bn = best_for_new.get(ni)
        bo = best_for_old.get(oi)
        # 互为最优且分数足够高 → 确定性复用（保证同周重跑 id 稳定）
        if bn and bo and bn[1] == oi and bo[1] == ni and s >= 0.7:
            out[ni] = old_events[oi]["event_id"]
            used_new.add(ni)
            used_old.add(oi)
    # 2) 剩余候选交 LLM
    cands = [(ni, oi) for _s, ni, oi in scores
             if ni not in used_new and oi not in used_old]
    if not cands:
        return out
    new_ids = sorted({ni for ni, _oi in cands})
    old_ids = sorted({oi for _ni, oi in cands})
    n_lines = "\n".join(f"n{ni}. {new_events[ni]['title']}" for ni in new_ids)
    o_lines = "\n".join(f"o{oi}. {old_events[oi]['title']}" for oi in old_ids)
    user = f"本周新事件：\n{n_lines}\n历史事件：\n{o_lines}"
    resp = llm.call(C.CROSS_SYS, user, max_tokens=1000)
    for ids in _pairs_from_resp(resp):
        if len(ids) < 2:
            continue
        ni, oi = ids[0], ids[1]
        if not (ni in new_ids and oi in old_ids) or ni in out:
            continue
        # 安全网：配对的新旧事件必须真有重叠
        nt = [new_events[ni]["title"]] + (new_events[ni].get("titles") or [])[:3]
        ot = [old_events[oi]["title"]] + (old_events[oi].get("titles") or [])[:5]
        if any(related(normalize(a), normalize(b)) for a in nt for b in ot):
            out[ni] = old_events[oi]["event_id"]
    return out
