#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一条命令跑完整轮：python3 pipeline/run.py [--force] [--week 2026-W52]

产出：data/snapshot-<YYYY>-W<ww>.json、data/index.json、data/events.json、data/raw/<week>.json
同周重跑默认复用 data/raw 缓存（含 LLM 响应缓存），结果确定；--force 强制重抓。
"""
import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

if __package__ in (None, ""):  # 兼容 python3 pipeline/run.py 直接执行
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from pipeline import cluster
    from pipeline import config as C
    from pipeline import fetch
    from pipeline import llm as llm_mod
    from pipeline import score
else:
    from . import cluster
    from . import config as C
    from . import fetch
    from . import llm as llm_mod
    from . import score

SH = timezone(timedelta(hours=8), name="Asia/Shanghai")

TYPE_SET = {"已发生", "传闻", "预测"}


def log(*a):
    print(*a, flush=True)


def iso_week(dt):
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def load_json(path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def _coerce_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "是")
    return False


def _is_a(m):
    return m["stream"] == "A"


def _is_b(m):
    return m["stream"] in ("B", "hotlist")


def _top_titles(members, cap):
    ranked = sorted(members, key=lambda m: (-score._item_priority(m),
                                            -(m["published_dt"].timestamp()
                                              if m.get("published_dt") else 0)))
    seen, out = set(), []
    for m in ranked:
        t = m["title"].strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
        if len(out) >= cap:
            break
    return out


def _merge_titles(old, new, cap=8):
    out = []
    for t in list(new) + list(old):
        t = (t or "").strip()
        if t and t not in out:
            out.append(t)
        if len(out) >= cap:
            break
    return out


def rep_title(e, letter):
    return score.board_title(e["members"],
                             score._is_a_board if letter == "A" else _is_b)


# ---------------------------------------------------------------- 主流程

def run(force=False, week_override=None):
    t0 = time.time()
    started = datetime.now(SH)
    week = week_override or iso_week(started)

    C.RAW_DIR.mkdir(parents=True, exist_ok=True)
    C.DATA_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = C.RAW_DIR / f"{week}.json"

    llm_client = llm_mod.LLM(llm_mod.load_api_key(), cache={})

    # ---- [1/8] 抓取（或复用缓存）----
    raw = None
    if raw_path.exists() and not force:
        cached = load_json(raw_path, None)
        if cached and cached.get("week") == week:
            raw = cached
            log(f"[1/8] 复用缓存 data/raw/{week}.json（--force 可强制重抓）")
    if raw is None:
        log("[1/8] 并行抓取 23 个源 …")
        fetched_at = started
        window_from = fetched_at - timedelta(days=C.WINDOW_DAYS)
        sources_data, failed = fetch.fetch_all(fetched_at, window_from)
        for sid in C.SOURCE_BY_ID:
            if sid in sources_data:
                log(f"      ✓ {sid:13s} {len(sources_data[sid]):4d} 条")
        for f in failed:
            log(f"      ✗ {f['id']:13s} {f['reason']}")
        raw = {
            "week": week,
            "fetched_at": fetched_at.isoformat(timespec="seconds"),
            "window": {"from": window_from.isoformat(timespec="seconds"),
                       "to": fetched_at.isoformat(timespec="seconds")},
            "sources": sources_data,
            "failed": failed,
            "llm_cache": {},
        }
        raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=1),
                            encoding="utf-8")
    llm_client.cache = raw.get("llm_cache") or {}
    fetched_at = datetime.fromisoformat(raw["fetched_at"])
    window_from = datetime.fromisoformat(raw["window"]["from"])
    window_to = datetime.fromisoformat(raw["window"]["to"])
    failed = raw.get("failed") or []
    log(f"      缓存 LLM 响应 {len(llm_client.cache)} 条")

    # ---- [2/8] 归一化 + 时间窗 ----
    all_items = []
    for sid in C.SOURCE_BY_ID:
        for it in raw["sources"].get(sid, []):
            try:
                dt = datetime.fromisoformat(it["published_at"])
            except Exception:
                dt = fetched_at
            if not (window_from <= dt <= window_to):
                continue
            if C.JUNK_TITLE.match(it["title"].strip()):
                continue  # 导航锚点等垃圾标题直接丢弃
            it2 = dict(it)
            it2["published_dt"] = dt
            all_items.append(it2)
    seen, uniq = set(), []
    for it in all_items:  # 同源同标题去重
        k = (it["source_id"], it["title"].strip().lower()[:80])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(it)
    all_items = uniq
    log(f"[2/8] 时间窗 {window_from:%m-%d %H:%M} ~ {window_to:%m-%d %H:%M}"
        f"：{len(all_items)} 条（已去重）")

    # ---- [3/8] LLM AI 相关性过滤 ----
    batches = [all_items[i:i + C.FILTER_BATCH]
               for i in range(0, len(all_items), C.FILTER_BATCH)]
    tasks = []
    for b in batches:
        user = "标题：\n" + "\n".join(
            f"{k}. [{it['source_name']}] {it['title']}" for k, it in enumerate(b))
        tasks.append((C.FILTER_SYS, user))
    log(f"[3/8] AI 相关性过滤：{len(batches)} 批 × {C.FILTER_BATCH} 条 …")
    objs = llm_client.parallel_json(tasks, max_tokens=2000)
    ai_items, fail_batches = [], 0
    for b, obj in zip(batches, objs):
        labels = {}
        if obj:
            for it in (obj.get("items") or []):
                try:
                    i = int(it["i"])
                    typ = str(it.get("type") or "已发生").strip()
                    labels[i] = (_coerce_bool(it.get("is_ai")),
                                 typ if typ in TYPE_SET else "已发生")
                except Exception:
                    continue
        else:
            fail_batches += 1
        for k, it in enumerate(b):
            if k not in labels:  # 解析失败兜底：保留并标已发生，宁可多不可丢
                labels[k] = (True, "已发生")
            is_ai, typ = labels[k]
            it["type"] = typ
            if is_ai:
                ai_items.append(it)
    if fail_batches:
        log(f"      ⚠ {fail_batches} 批解析失败，已按「保留+已发生」兜底")
    log(f"      保留 AI 相关 {len(ai_items)} / {len(all_items)} 条")

    # ---- [4/8] 聚类 ----
    groups = cluster.cluster_items(ai_items)
    log(f"[4/8] 聚类：候选 {len(groups)} 组"
        f"（≥2 条 {sum(1 for g in groups if len(g) > 1)} 组）")
    if len(groups) > 1:
        groups = cluster.llm_merge_review(llm_client, ai_items, groups)
        log(f"      LLM 复核合并后 {len(groups)} 组")

    # ---- 事件构建 + 跨周匹配 ----
    events_file = C.DATA_DIR / "events.json"
    events_json = load_json(events_file, {"schema_version": 1, "events": []})
    old_events = events_json.get("events") or []
    cutoff = iso_week(fetched_at - timedelta(days=28))
    recent_old = [e for e in old_events if e.get("last_seen", "") >= cutoff]

    shells = []
    for g in groups:
        members = [ai_items[i] for i in g]
        shells.append({
            "title": score.event_title(members),
            "titles": _top_titles(members, 6),
            "members": members,
        })
    matched = cluster.match_old_events(llm_client, shells, recent_old)
    if matched:
        log(f"      跨周复用 event_id：{len(matched)} 个")

    max_seq = defaultdict(int)
    for oe in old_events:
        m = re.match(r"ev-(\d{4})-(\d+)", oe.get("event_id", ""))
        if m:
            max_seq[int(m.group(1))] = max(max_seq[int(m.group(1))], int(m.group(2)))
    year = fetched_at.year
    seq = max_seq.get(year, 0)
    old_by_id = {e["event_id"]: e for e in old_events}

    events = []
    for si, shell in enumerate(shells):
        members = shell["members"]
        kept, cluster_size = score.cap_members(members)
        has_official = any(m["stream"] == "official" for m in members)
        eid = matched.get(si)  # matched 以 shells 下标为键
        first_seen = week
        titles = _top_titles(members, 6)
        if eid:
            old = old_by_id.get(eid, {})
            first_seen = old.get("first_seen", week)
            titles = _merge_titles(old.get("titles") or [], titles)
        else:
            seq += 1
            eid = f"ev-{year}-{seq:04d}"
        events.append({
            "event_id": eid,
            "title": score.event_title(members),
            "titles": titles,
            "type": score.event_type(members),
            "has_official": has_official,
            "members": kept,
            "cluster_size": cluster_size,
            "first_seen": first_seen,
            "last_seen": week,
            "published_at": max(m["published_dt"] for m in members),
        })

    # ---- [5/8] 打分（热度 + 重大档）----
    a_elig = score.heat_board_a(events, fetched_at)
    b_elig = score.heat_board_b(events, fetched_at)
    log(f"[5/8] 打分：榜 A 候选 {len(a_elig)} 个，榜 B 候选 {len(b_elig)} 个")
    seen_ids, cands = set(), []
    for e in a_elig + b_elig:
        if e["event_id"] not in seen_ids:
            seen_ids.add(e["event_id"])
            cands.append(e)
    cands.sort(key=lambda e: (-e["heat"], e["event_id"]))
    major_map = score.score_major(llm_client, cands)
    for e in cands:
        if e["event_id"] in major_map:
            e["major"], e["major_reason"] = major_map[e["event_id"]]
        else:
            e["major"], e["major_reason"] = 3, "评分调用失败，按可读档计入"
    kept_major = sum(1 for e in cands if e["major"] >= C.MAJOR_GATE)
    log(f"      重大档 ≥3 的事件 {kept_major} / {len(cands)}")

    # ---- [6/8] 前沿选榜 ----
    a_picked = score.select_board(a_elig)
    b_picked = score.select_board(b_elig)
    log(f"[6/8] 选榜：A {len(a_picked)} 条，B {len(b_picked)} 条")

    # ---- [7/8] 与上周对比 + 文案 ----
    prev = find_previous_snapshot(week)
    has_previous = prev is not None
    log(f"[7/8] 对比上周：{'有（' + (prev or {}).get('week', '?') + '）' if prev else '无，首周'}")

    picked_by = {"A": a_picked, "B": b_picked}
    for letter in ("A", "B"):
        plist = picked_by[letter]
        if not plist:
            continue
        lines = []
        for k, e in enumerate(plist):
            srcs = "、".join(sorted({m["source_name"] for m in e["members"]}))
            lines.append(f"{k}. [{srcs}] {rep_title(e, letter)}")
        obj = llm_client.json_obj(C.COPY_SYS, "条目：\n" + "\n".join(lines),
                                  max_tokens=2500)
        cmap = {}
        for it in (obj or {}).get("items") or []:
            try:
                cmap[int(it["i"])] = (str(it.get("title_zh") or "").strip(),
                                      str(it.get("why") or "").strip()[:40])
            except Exception:
                continue
        for k, e in enumerate(plist):
            tz, why = cmap.get(k, ("", ""))
            e["title_zh"] = tz or rep_title(e, letter)
            e["why"] = why or "本周多源关注"

    board_items = {}
    for letter in ("A", "B"):
        items = []
        for rank, e in enumerate(picked_by[letter], 1):
            src_counts = Counter(m["domain"] for m in e["members"])
            published = max(m["published_dt"] for m in e["members"])
            items.append({
                "rank": rank,
                "event_id": e["event_id"],
                "title": rep_title(e, letter),
                "title_zh": e["title_zh"],
                "why": e["why"],
                "type": e["type"],
                "heat": e["heat"],
                "major": e["major"],
                "major_reason": e["major_reason"],
                "heat_parts": e.get("heat_parts") or {},
                "cluster_size": e["cluster_size"],
                "other_board_rank": None,
                "delta": {"dir": "new", "prev_rank": None},
                "sources": [{"domain": d, "count": n}
                            for d, n in src_counts.most_common(3)],
                "has_official": e["has_official"],
                "published_at": published.astimezone(SH).isoformat(timespec="seconds"),
            })
        board_items[letter] = items
    for letter in ("A", "B"):
        other = board_items["B" if letter == "A" else "A"]
        rmap = {it["event_id"]: it["rank"] for it in other}
        for it in board_items[letter]:
            it["other_board_rank"] = rmap.get(it["event_id"])

    dropped = []
    if prev:
        for letter in ("A", "B"):
            prev_items = ((prev.get("boards") or {}).get(letter) or {}).get("items", [])
            prev_rank = {it["event_id"]: it["rank"] for it in prev_items}
            cur_ids = {it["event_id"] for it in board_items[letter]}
            for it in prev_items:
                if it["event_id"] not in cur_ids:
                    dropped.append({"event_id": it["event_id"],
                                    "title": it.get("title", ""),
                                    "board": letter, "prev_rank": it["rank"]})
            for it in board_items[letter]:
                pr = prev_rank.get(it["event_id"])
                if pr is None:
                    it["delta"] = {"dir": "new", "prev_rank": None}
                elif pr > it["rank"]:
                    it["delta"] = {"dir": "up", "prev_rank": pr}
                elif pr < it["rank"]:
                    it["delta"] = {"dir": "down", "prev_rank": pr}
                else:
                    it["delta"] = {"dir": "flat", "prev_rank": pr}

    # ---- [8/8] 落盘 ----
    snapshot = {
        "schema_version": 1,
        "week": week,
        "generated_at": datetime.now(SH).isoformat(timespec="seconds"),
        "window": {"from": window_from.strftime("%Y-%m-%d"),
                   "to": window_to.strftime("%Y-%m-%d")},
        "expires_at": (window_to + timedelta(days=C.EXPIRES_DAYS)).strftime("%Y-%m-%d"),
        "sources": {"total": len(C.SOURCES),
                    "ok": len(raw.get("sources") or {}),
                    "failed": failed},
        "has_previous": has_previous,
        "boards": {
            "A": {"name": "从业者圈", "basis": C.BOARD_A_BASIS,
                  "items": board_items["A"]},
            "B": {"name": "中文互联网", "basis": C.BOARD_B_BASIS,
                  "items": board_items["B"]},
        },
        "dropped": dropped,
    }
    out_path = C.DATA_DIR / f"snapshot-{week}.json"
    out_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    log(f"[8/8] 已写 {out_path}")

    # events.json
    updated = []
    for e in events:
        entry = {"event_id": e["event_id"], "title": e["title"],
                 "titles": e["titles"], "first_seen": e["first_seen"],
                 "last_seen": e["last_seen"], "type": e["type"],
                 "has_official": e["has_official"],
                 "updated_at": datetime.now(SH).isoformat(timespec="seconds")}
        updated.append(entry)
    new_ids = {e["event_id"] for e in updated}
    for old in old_events:
        # 同周重跑产生的过期版本直接替换；历史周事件保留
        if old["event_id"] not in new_ids and old.get("last_seen") != week:
            updated.append(old)
    events_file.write_text(json.dumps({"schema_version": 1, "events": updated},
                                      ensure_ascii=False, indent=2),
                           encoding="utf-8")
    log(f"      已更新 {events_file}（{len(updated)} 个事件）")

    # index.json
    idx = load_json(C.DATA_DIR / "index.json",
                    {"schema_version": 1, "latest": None, "snapshots": []})
    snaps = [s for s in idx.get("snapshots") or [] if s.get("week") != week]
    snaps.append({"week": week, "file": out_path.name,
                  "generated_at": snapshot["generated_at"]})
    snaps.sort(key=lambda s: s["week"])
    idx = {"schema_version": 1, "latest": week, "snapshots": snaps}
    (C.DATA_DIR / "index.json").write_text(
        json.dumps(idx, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"      已更新 {C.DATA_DIR / 'index.json'}")

    # raw（含 LLM 缓存）
    raw["llm_cache"] = llm_client.cache
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    log(f"      已写 {raw_path}（含 LLM 缓存）")

    print_tables(snapshot)
    self_check(snapshot)
    st = llm_client.stats
    log(f"\nLLM 用量：调用 {st['calls']} 次、缓存命中 {st['hits']} 次；"
        f"prompt {st['prompt_tokens']:,} tokens，completion {st['completion_tokens']:,} tokens")
    log(f"总耗时 {time.time() - t0:.1f}s")
    return snapshot


# ---------------------------------------------------------------- 输出

def print_tables(snapshot):
    for letter in ("A", "B"):
        b = snapshot["boards"][letter]
        log(f"\n===== 榜 {letter}（{b['name']}） =====")
        log("rk | title | heat | major | type | 来源域")
        for it in b["items"]:
            doms = ",".join(f"{s['domain']}:{s['count']}" for s in it["sources"])
            log(f"{it['rank']:>2} | {it['title'][:46]:<46} | "
                f"{it['heat']:>5} | {it['major']:>2} | {it['type']} | {doms}")


def self_check(snapshot):
    log("\n===== 自检 =====")
    required = ["rank", "event_id", "title", "title_zh", "why", "type", "heat",
                "major", "major_reason", "heat_parts", "cluster_size",
                "other_board_rank", "delta", "sources", "has_official",
                "published_at"]
    problems = []
    for letter in ("A", "B"):
        items = snapshot["boards"][letter]["items"]
        doms = Counter()
        for it in items:
            for s in it["sources"]:
                doms[s["domain"]] += s["count"]
        log(f"榜{letter}: {len(items)} 条；来源域 {len(doms)} 个 {dict(doms)}")
        if len(items) != C.BOARD_SIZE:
            problems.append(f"榜{letter} 不足 {C.BOARD_SIZE} 条")
        ids = [it["event_id"] for it in items]
        if len(ids) != len(set(ids)):
            problems.append(f"榜{letter} 存在重复 event_id")
        if items and doms.most_common(1)[0][1] > 0.7 * sum(doms.values()):
            problems.append(f"榜{letter} 单域占比过高")
        for it in items:
            miss = [f for f in required
                    if f not in it or (it[f] is None and f != "other_board_rank")]
            if miss:
                problems.append(f"榜{letter} rk{it['rank']} 缺字段 {miss}")
            if it["type"] not in TYPE_SET:
                problems.append(f"榜{letter} rk{it['rank']} 非法 type")
            if it["cluster_size"] > C.TOPIC_ITEM_CAP:
                problems.append(f"榜{letter} rk{it['rank']} 同话题超过 "
                                f"{C.TOPIC_ITEM_CAP} 条")
    log(f"非 AI 混入/事件语义需人工核对上方两表（type=传闻/预测 应无实底徽标）。")
    if problems:
        log("⚠ 发现问题：")
        for p in problems:
            log("   - " + p)
    else:
        log("✓ 自动检查全部通过")


def find_previous_snapshot(week):
    idx = load_json(C.DATA_DIR / "index.json", None)
    snaps = (idx or {}).get("snapshots") or []
    others = [s for s in snaps if s.get("week") and s.get("week") != week]
    if not others:
        return None
    others.sort(key=lambda s: s["week"])
    return load_json(C.DATA_DIR / others[-1]["file"], None)


def main(argv=None):
    ap = argparse.ArgumentParser(description="AI 周刊数据管道：一条命令跑完整轮")
    ap.add_argument("--force", action="store_true", help="强制重新抓取（忽略 raw 缓存）")
    ap.add_argument("--week", default=None, help="指定周标签，如 2026-W52（默认按当前时间）")
    args = ap.parse_args(argv)
    try:
        run(force=args.force, week_override=args.week)
    except Exception as e:
        log(f"\n✗ 运行失败: {type(e).__name__}: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
