# -*- coding: utf-8 -*-
"""抓取 23 个数据源并解析为归一化条目。

每个源独立 try + timeout，失败记入 failed，不中断整轮。
归一化条目：{source_id, source_name, stream, title, url, domain,
              published_at(ISO+08), points?, comments?}
"""
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urljoin, urlsplit
import xml.etree.ElementTree as ET

import requests

from . import config as C

SH = timezone(timedelta(hours=8), name="Asia/Shanghai")

# ---------------------------------------------------------------- 通用工具

def local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def clean_text(s) -> str:
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_time(s):
    if not s:
        return None
    s = s.strip()
    try:  # RFC822/2822
        t = parsedate_to_datetime(s)
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return t
    except Exception:
        pass
    try:  # ISO8601
        t = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return t
    except Exception:
        return None


def domain_of(url, fallback: str) -> str:
    if not url:
        return fallback
    try:
        net = urlsplit(url).netloc.lower()
        if net.startswith("www."):
            net = net[4:]
        return net or fallback
    except Exception:
        return fallback


def make_item(src, title, url, published_dt, points=None, comments=None):
    if not title:
        return None
    item = {
        "source_id": src["id"],
        "source_name": src["name"],
        "stream": src["stream"],
        "title": title,
        "url": url or None,
        "domain": domain_of(url, src["fallback_domain"]),
        "published_at": published_dt.astimezone(SH).isoformat(timespec="seconds"),
    }
    if points is not None:
        item["points"] = points
    if comments is not None:
        item["comments"] = comments
    return item


def http_get(session, url, timeout, **kw):
    r = session.get(url, timeout=timeout, **kw)
    r.raise_for_status()
    return r

# ---------------------------------------------------------------- RSS/Atom

_AMP_FIX = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)")


def _clean_xml(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = _AMP_FIX.sub("&amp;", text)
    return text


def _entry_fields(el):
    title = link = date = desc = None
    for c in el:
        ln = local_name(c.tag)
        if ln == "title":
            title = clean_text(c.text)
        elif ln == "link":
            href = c.get("href")
            link = href or clean_text(c.text)
        elif ln in ("guid", "id"):
            link = link or clean_text(c.text)
        elif ln in ("pubDate", "published", "updated", "date", "dc:date"):
            date = date or parse_time(c.text)
        elif ln in ("description", "summary", "content"):
            desc = desc or clean_text(c.text)
    if not title:
        return None
    return {"title": title, "url": link, "published_at": date, "desc": desc}


def _regex_feed(text):
    out = []
    for m in re.finditer(r"<(item|entry)[ >].*?</\1>", text, re.S):
        blk = m.group(0)
        t = re.search(r"<title[^>]*>(.*?)</title>", blk, re.S)
        if not t:
            continue
        l = re.search(r'<link[^>]*href="([^"]+)"', blk) or \
            re.search(r"<link[^>]*>(.*?)</link>", blk, re.S)
        d = re.search(r"<(pubDate|published|updated|date)[^>]*>(.*?)</\1>", blk, re.S)
        out.append({
            "title": clean_text(t.group(1)),
            "url": (l.group(1) if l else None),
            "published_at": parse_time(d.group(2)) if d else None,
            "desc": None,
        })
    return out


def parse_feed(raw: bytes):
    """解析 RSS/Atom，按 local-name 匹配，兼容坏 XML 回退到正则。"""
    text = _clean_xml(raw)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return _regex_feed(text)
    entries = []
    for el in root.iter():
        if local_name(el.tag) in ("item", "entry"):
            e = _entry_fields(el)
            if e:
                entries.append(e)
    return entries

# ---------------------------------------------------------------- 各源

def fetch_hn(session, src, window_from, fetched_at):
    ts = int(window_from.timestamp())
    r = http_get(session, src["url"], src["timeout"],
                 params={"tags": "story",
                         "numericFilters": f"created_at_i>{ts}",
                         "hitsPerPage": 200})
    items = []
    for h in r.json().get("hits", []):
        url = h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}"
        dt = datetime.fromtimestamp(int(h["created_at_i"]), tz=timezone.utc)
        items.append(make_item(src, clean_text(h.get("title")), url, dt,
                               points=int(h.get("points") or 0),
                               comments=int(h.get("num_comments") or 0)))
    return [i for i in items if i]


def fetch_feed(session, src, window_from, fetched_at):
    r = http_get(session, src["url"], src["timeout"])
    entries = parse_feed(r.content)
    if not entries:
        raise RuntimeError("返回内容非有效 Feed（可能被安全验证/风控拦截）")
    items = []
    for e in parse_feed(r.content):
        dt = e["published_at"] or fetched_at
        points = None
        if src["id"] == "ph" and e.get("desc"):
            m = re.search(r"(\d+)\s*(?:▲|upvotes|votes)", e["desc"])
            if m:
                points = int(m.group(1))
        items.append(make_item(src, e["title"], e["url"], dt, points=points))
    return [i for i in items if i]


def _walk_words(obj, out):
    if isinstance(obj, dict):
        if isinstance(obj.get("word"), str):
            out.append(obj)
        for v in obj.values():
            _walk_words(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_words(v, out)


def fetch_baidu_hot(session, src, window_from, fetched_at):
    r = http_get(session, src["url"], src["timeout"])
    m = re.search(r"<!--s-data:(.*?)-->", r.text, re.S)
    if not m:
        raise RuntimeError("页面中未找到 s-data 数据块")
    data = json.loads(m.group(1))
    raw = []
    _walk_words(data, raw)
    items, seen = [], set()
    for w in raw[:80]:
        word = clean_text(w["word"])
        if not word or word in seen:
            continue
        seen.add(word)
        url = w.get("url") or f"https://m.baidu.com/s?word={quote(word)}"
        items.append(make_item(src, word, url, fetched_at))
    if not items:
        raise RuntimeError("未解析出热搜词")
    return items


def fetch_toutiao_hot(session, src, window_from, fetched_at):
    r = http_get(session, src["url"], src["timeout"])
    data = r.json()
    items = []
    for row in (data.get("data") or [])[:60]:
        title = clean_text(row.get("Title") or row.get("title") or "")
        url = row.get("Url") or row.get("url")
        hot = row.get("HotValue") or row.get("hot_value")
        points = int(hot) if str(hot).strip().isdigit() else None
        it = make_item(src, title, url, fetched_at, points=points)
        if it:
            items.append(it)
    if not items:
        raise RuntimeError("未解析出热榜条目")
    return items


def _jiqi_json_items(d, src, fetched_at):
    out = []
    def walk(o):
        if isinstance(o, dict):
            if isinstance(o.get("title"), str):
                out.append(o)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(d)
    return out


def fetch_jiqizhixin(session, src, window_from, fetched_at):
    errs = []
    # 1) 官方 JSON API
    try:
        r = http_get(session, src["url"], src["timeout"])
        if "json" in (r.headers.get("content-type") or ""):
            rows = _jiqi_json_items(r.json(), src, fetched_at)
            items = []
            for row in rows:
                dt = parse_time(row.get("publish_time") or row.get("published_at")
                                or row.get("create_time")) or fetched_at
                it = make_item(src, clean_text(row["title"]),
                               row.get("url") or row.get("link"), dt)
                if it:
                    items.append(it)
            if items:
                return items
    except Exception as e:
        errs.append(f"api:{e}")
    # 2) RSS 回退
    try:
        r = http_get(session, "https://www.jiqizhixin.com/rss", src["timeout"])
        if r.content.lstrip()[:1] == b"<":
            entries = parse_feed(r.content)
            if entries:
                items = []
                for e in entries:
                    it = make_item(src, e["title"], e["url"],
                                   e["published_at"] or fetched_at)
                    if it:
                        items.append(it)
                if items:
                    return items
    except Exception as e:
        errs.append(f"rss:{e}")
    # 3) 主页 HTML 回退
    try:
        r = http_get(session, "https://www.jiqizhixin.com/", src["timeout"])
        anchors = extract_anchors(r.text, r.url)
        if anchors:
            return [make_item(src, a["title"], a["url"], fetched_at) for a in anchors[:40]]
    except Exception as e:
        errs.append(f"home:{e}")
    raise RuntimeError("API/RSS/主页均返回数据服务落地页，无文章数据")

# ---------------------------------------------------------------- HTML 官方源

_ANCHOR_RE = re.compile(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_SOCIAL = re.compile(
    r"(twitter\.com|x\.com|linkedin\.com|youtube\.com|facebook\.com|instagram\.com|"
    r"github\.com|discord\.com|weibo\.com|t\.me|mp\.weixin|beian\.|mailto)")
_DATE_IN_TITLE = re.compile(r"(\d{4})[./年](\d{1,2})[./月](\d{1,2})[日号]?")


def extract_anchors(text, base_url, limit=60):
    """从 HTML 提取候选文章锚点：{title, url, published_at?}"""
    out, seen = [], set()
    for href, raw in _ANCHOR_RE.findall(text):
        href = href.strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        if _SOCIAL.search(href):
            continue
        txt = clean_text(raw)
        txt = re.sub(r"(了解更多|查看详情|查看全文|查看完整|Learn more|Read more|了解详情)[。\s]*$",
                     "", txt).strip()
        if len(txt) < 8 or C.JUNK_TITLE.match(txt):
            continue
        date = None
        dm = _DATE_IN_TITLE.search(txt)
        if dm:
            try:
                date = datetime(int(dm.group(1)), int(dm.group(2)), int(dm.group(3)),
                                tzinfo=SH)
            except ValueError:
                date = None
            txt = txt.replace(dm.group(0), " ").strip()
        if len(txt) < 6:
            continue
        key = txt
        if key in seen:
            continue
        seen.add(key)
        out.append({"title": txt, "url": urljoin(base_url, href), "published_at": date})
        if len(out) >= limit:
            break
    return out


def fetch_html(session, src, window_from, fetched_at):
    r = http_get(session, src["url"], src["timeout"])
    anchors = extract_anchors(r.text, r.url)
    if not anchors:
        raise RuntimeError("页面为 JS 渲染/无可解析新闻链接")
    items = []
    for a in anchors:
        it = make_item(src, a["title"], a["url"], a["published_at"] or fetched_at)
        if it:
            items.append(it)
    return items


def fetch_deepseek_sitemap(session, src, window_from, fetched_at):
    r = http_get(session, src["url"], src["timeout"])
    locs = re.findall(r"<loc>([^<]+)</loc>", r.text)
    news = []
    for u in locs:
        m = re.search(r"/news/news(\d{2})(\d{2})(\d{2})/", u)
        if not m:
            continue
        yy, mm, dd = m.groups()
        year = 2000 + int(yy) if int(yy) >= 50 else 2000 + int(yy)
        try:
            dt = datetime(year, int(mm), int(dd), tzinfo=SH)
        except ValueError:
            continue
        news.append({"loc": u, "dt": dt})
    news.sort(key=lambda x: x["dt"], reverse=True)
    items = []
    for n in news:
        title = None
        try:
            pr = session.get(n["loc"], timeout=15)
            if pr.status_code == 200:
                tm = re.search(r"<title[^>]*>(.*?)</title>", pr.text, re.S)
                if tm:
                    title = clean_text(tm.group(1)).split(" | ")[0].strip()
        except Exception:
            pass
        if not title:
            title = f"DeepSeek 公告 {n['dt']:%Y-%m-%d}"
        items.append(make_item(src, title, n["loc"], n["dt"]))
    return items


def fetch_arxiv(session, src, window_from, fetched_at):
    r = http_get(session, src["url"], src["timeout"],
                 params={"search_query": "cat:cs.AI",
                         "sortBy": "submittedDate",
                         "sortOrder": "descending",
                         "max_results": 60})
    root = ET.fromstring(r.content)
    items = []
    for el in root.iter():
        if local_name(el.tag) != "entry":
            continue
        fields = {}
        for c in el:
            fields[local_name(c.tag)] = (c.text or "").strip()
        title = fields.get("title", "")
        link = fields.get("id", "")
        dt = parse_time(fields.get("published") or fields.get("updated")) or fetched_at
        it = make_item(src, title, link, dt)
        if it:
            items.append(it)
    return items

# ---------------------------------------------------------------- 调度

def _fetch_one(sid, window_from, fetched_at):
    """返回 (sid, items_or_None, error_or_None)。"""
    src = C.SOURCE_BY_ID[sid]
    session = requests.Session()
    session.headers["User-Agent"] = C.UA
    kind = src["kind"]
    last = None
    for _attempt in range(2):
        try:
            if kind == "hn":
                items = fetch_hn(session, src, window_from, fetched_at)
            elif kind == "feed":
                items = fetch_feed(session, src, window_from, fetched_at)
            elif kind == "baidu_hot":
                items = fetch_baidu_hot(session, src, window_from, fetched_at)
            elif kind == "toutiao_hot":
                items = fetch_toutiao_hot(session, src, window_from, fetched_at)
            elif kind == "jiqizhixin":
                items = fetch_jiqizhixin(session, src, window_from, fetched_at)
            elif kind == "html":
                items = fetch_html(session, src, window_from, fetched_at)
            elif kind == "deepseek_sitemap":
                items = fetch_deepseek_sitemap(session, src, window_from, fetched_at)
            elif kind == "arxiv":
                items = fetch_arxiv(session, src, window_from, fetched_at)
            else:
                raise RuntimeError(f"未知 kind: {kind}")
            return sid, items, None
        except Exception as e:
            last = e
            time.sleep(2)
    return sid, None, last


def fetch_all(fetched_at, window_from):
    """并行抓取全部源。返回 (results: {id: [items]}, failed: [{id, reason}])。"""
    results, failed = {}, []
    with ThreadPoolExecutor(max_workers=C.FETCH_WORKERS) as ex:
        futures = {sid: ex.submit(_fetch_one, sid, window_from, fetched_at)
                   for sid in C.SOURCE_BY_ID}
        for sid, f in futures.items():
            try:
                _sid, items, err = f.result()
            except Exception as e:  # 线程内部未捕获异常
                err = e
                items = None
            if err is not None:
                failed.append({"id": sid, "reason": f"{type(err).__name__}: {str(err)[:100]}"})
            elif not items:
                failed.append({"id": sid, "reason": "抓到 0 条内容"})
            else:
                results[sid] = items
    return results, failed
