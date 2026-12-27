# -*- coding: utf-8 -*-
"""DeepSeek LLM 客户端：调用 + 按 prompt 哈希缓存 + 稳健 JSON 解析。

key 读取顺序：环境变量 DEEPSEEK_API_KEY → CRED_FILE 的 refs.DEEPSEEK_API_KEY。
全程不打印、不落盘 key（缓存只存 prompt 内容与响应）。
"""
import hashlib
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import config as C


def load_api_key() -> str:
    k = os.environ.get("DEEPSEEK_API_KEY")
    if k:
        return k
    try:
        import yaml
        with open(C.CRED_FILE, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        k = ((data or {}).get("refs") or {}).get("DEEPSEEK_API_KEY")
        if k:
            return k
    except Exception as e:
        raise RuntimeError(f"读取 {C.CRED_FILE} 失败: {e}") from e
    raise RuntimeError("未找到 DEEPSEEK_API_KEY（环境变量或凭据文件）")


def extract_json(s):
    """从 LLM 输出中稳健提取 JSON（对象或数组）。"""
    s = (s or "").strip()
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", s)
    try:
        return json.loads(s)
    except Exception:
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        i = s.find(open_ch)
        while i != -1:
            depth = 0
            for j in range(i, len(s)):
                if s[j] == open_ch:
                    depth += 1
                elif s[j] == close_ch:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(s[i:j + 1])
                        except Exception:
                            break
            i = s.find(open_ch, i + 1)
    return None


class LLM:
    def __init__(self, key: str, cache: dict):
        self._key = key
        self.cache = cache            # {sig: {"resp": str, "usage": {...}}}
        self._lock = threading.Lock()
        self.stats = {"calls": 0, "hits": 0,
                      "prompt_tokens": 0, "completion_tokens": 0}

    def _sig(self, system, user, max_tokens):
        h = hashlib.sha1()
        for part in (C.LLM_MODEL, system, user, str(max_tokens)):
            h.update(part.encode("utf-8"))
        return h.hexdigest()

    def call(self, system, user, max_tokens=2048, cache_off=False):
        sig = self._sig(system, user, max_tokens)
        if not cache_off:
            with self._lock:
                if sig in self.cache:
                    self.stats["hits"] += 1
                    return self.cache[sig]["resp"]
        last = None
        for attempt in range(3):
            try:
                r = requests.post(
                    C.LLM_API,
                    headers={"Authorization": f"Bearer {self._key}",
                             "Content-Type": "application/json"},
                    json={"model": C.LLM_MODEL,
                          "messages": [{"role": "system", "content": system},
                                       {"role": "user", "content": user}],
                          "temperature": 0,
                          "max_tokens": max_tokens,
                          "response_format": {"type": "json_object"}},
                    timeout=C.LLM_TIMEOUT)
                r.raise_for_status()
                data = r.json()
                resp = (data["choices"][0]["message"].get("content") or "").strip()
                usage = data.get("usage") or {}
                with self._lock:
                    self.stats["calls"] += 1
                    self.stats["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
                    self.stats["completion_tokens"] += int(usage.get("completion_tokens") or 0)
                    self.cache[sig] = {"resp": resp, "usage": usage}
                return resp
            except Exception as e:
                last = e
                time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"LLM 调用失败: {type(last).__name__}: {last}")

    def json_obj(self, system, user, max_tokens=2048):
        """调用并解析 JSON 对象；解析失败（或非对象）再绕过缓存重试一次。"""
        resp = self.call(system, user, max_tokens=max_tokens)
        obj = extract_json(resp)
        if not isinstance(obj, dict):
            resp = self.call(system, user, max_tokens=max_tokens, cache_off=True)
            obj = extract_json(resp)
        return obj if isinstance(obj, dict) else None

    def parallel_json(self, tasks, max_tokens=2048):
        """tasks: [(system, user)] → 顺序返回解析后的对象（调用失败为 None）。"""
        def safe(t):
            try:
                return self.call(t[0], t[1], max_tokens)
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=C.LLM_WORKERS) as ex:
            resps = list(ex.map(safe, tasks))
        out = []
        for r in resps:
            if not r:
                out.append(None)
                continue
            obj = extract_json(r)
            out.append(obj if isinstance(obj, dict) else None)
        return out
