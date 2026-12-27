# -*- coding: utf-8 -*-
"""全局配置：数据源、权重、提示词、常量。

改权重只动这里：
  WEIGHTS_A / WEIGHTS_B / DECAY_HALFLIFE_HOURS / COMPOSITE
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"

TZ_NAME = "Asia/Shanghai"
WINDOW_DAYS = 7
EXPIRES_DAYS = 14  # expires_at = window.to + 14 天

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
      "AppleWebKit/605.1.15")

# ---- LLM ----
LLM_MODEL = "deepseek-chat"
LLM_API = "https://api.deepseek.com/chat/completions"
LLM_TIMEOUT = 180
LLM_WORKERS = 6          # LLM 并发
FILTER_BATCH = 25        # 每批标题数
MAJOR_BATCH = 30         # 重大档每批事件数
CLUSTER_CHUNK = 40       # 聚类复核每批条目数
CRED_FILE = "/root/.dsh/.credentials.yaml"

# ---- 抓取 ----
FETCH_WORKERS = 8
DEFAULT_TIMEOUT = 30

# ---- 打分/选榜 ----
BOARD_SIZE = 10
TOPIC_ITEM_CAP = 3                       # 同一话题最多 3 条
WEIGHTS_A = {"hn": 0.45, "media": 0.35, "ph": 0.20}
WEIGHTS_B = {"reports": 0.55, "hotlist": 0.20, "diversity": 0.15, "recency": 0.10}
DECAY_HALFLIFE_HOURS = 48.0              # 时间衰减半衰期 2 天
COMPOSITE = (0.6, 0.4)                   # 复合分 = 0.6*heat + 0.4*归一(major)
MAJOR_GATE = 3                           # 只有 3/4/5 能进榜
MEDIA_B = {"qbitai", "36kr", "jiqizhixin", "ithome", "sspai", "chinanews"}

BOARD_A_BASIS = "本榜热度 = HN / Product Hunt / 英文科技媒体讨论度加权（0–100）。排序＝二维前沿，非单纯热度排序。"
BOARD_B_BASIS = "本榜热度 = 中文科技媒体报道家数（0–100 归一），不是阅读量。"

# ---- 数据源（stream: A | B | hotlist | official；official 只做事实锚点，不参与热度）----
SOURCES = [
    # 榜 A（从业者圈，英文为主）
    {"id": "hn", "name": "Hacker News", "stream": "A", "kind": "hn",
     "url": "https://hn.algolia.com/api/v1/search_by_date", "timeout": 40,
     "fallback_domain": "news.ycombinator.com"},
    {"id": "ph", "name": "Product Hunt", "stream": "A", "kind": "feed",
     "url": "https://www.producthunt.com/feed", "timeout": 30,
     "fallback_domain": "producthunt.com"},
    {"id": "verge", "name": "The Verge AI", "stream": "A", "kind": "feed",
     "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", "timeout": 30,
     "fallback_domain": "theverge.com"},
    {"id": "ars", "name": "Ars Technica AI", "stream": "A", "kind": "feed",
     "url": "https://arstechnica.com/ai/feed/", "timeout": 30,
     "fallback_domain": "arstechnica.com"},
    # 榜 B（中文互联网）
    {"id": "qbitai", "name": "量子位", "stream": "B", "kind": "feed",
     "url": "https://www.qbitai.com/feed", "timeout": 30,
     "fallback_domain": "qbitai.com"},
    {"id": "36kr", "name": "36氪", "stream": "B", "kind": "feed",
     "url": "https://36kr.com/feed", "timeout": 30,
     "fallback_domain": "36kr.com"},
    {"id": "jiqizhixin", "name": "机器之心", "stream": "B", "kind": "jiqizhixin",
     "url": "https://www.jiqizhixin.com/api/v4/search/articles?page=1", "timeout": 30,
     "fallback_domain": "jiqizhixin.com"},
    {"id": "ithome", "name": "IT之家", "stream": "B", "kind": "feed",
     "url": "https://www.ithome.com/rss/", "timeout": 30,
     "fallback_domain": "ithome.com"},
    {"id": "sspai", "name": "少数派", "stream": "B", "kind": "feed",
     "url": "https://sspai.com/feed", "timeout": 30,
     "fallback_domain": "sspai.com"},
    {"id": "chinanews", "name": "中新网", "stream": "B", "kind": "feed",
     "url": "https://www.chinanews.com.cn/rss/scroll-news.xml", "timeout": 30,
     "fallback_domain": "chinanews.com.cn"},
    # 热榜
    {"id": "baidu_hot", "name": "百度热搜", "stream": "hotlist", "kind": "baidu_hot",
     "url": "https://top.baidu.com/board?tab=realtime", "timeout": 30,
     "fallback_domain": "m.baidu.com"},
    {"id": "toutiao_hot", "name": "头条热榜", "stream": "hotlist", "kind": "toutiao_hot",
     "url": "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc", "timeout": 30,
     "fallback_domain": "toutiao.com"},
    # 官方权威源（role=official，只做事实锚点）
    {"id": "openai", "name": "OpenAI News", "stream": "official", "kind": "feed",
     "url": "https://openai.com/news/rss.xml", "timeout": 30,
     "fallback_domain": "openai.com"},
    {"id": "anthropic", "name": "Anthropic News", "stream": "official", "kind": "html",
     "url": "https://www.anthropic.com/news", "timeout": 45,
     "fallback_domain": "anthropic.com"},
    {"id": "deepmind", "name": "DeepMind Blog", "stream": "official", "kind": "feed",
     "url": "https://deepmind.google/blog/rss.xml", "timeout": 30,
     "fallback_domain": "deepmind.google"},
    {"id": "qwen", "name": "Qwen Blog", "stream": "official", "kind": "feed",
     "url": "https://qwenlm.github.io/blog/index.xml", "timeout": 30,
     "fallback_domain": "qwenlm.github.io"},
    {"id": "deepseek", "name": "DeepSeek News", "stream": "official", "kind": "deepseek_sitemap",
     "url": "https://api-docs.deepseek.com/sitemap.xml", "timeout": 30,
     "fallback_domain": "api-docs.deepseek.com"},
    {"id": "minimax", "name": "MiniMax News", "stream": "official", "kind": "html",
     "url": "https://www.minimax.io/news", "timeout": 30,
     "fallback_domain": "minimax.io"},
    {"id": "hunyuan", "name": "腾讯混元", "stream": "official", "kind": "html",
     "url": "https://hunyuan.tencent.com/", "timeout": 30,
     "fallback_domain": "hunyuan.tencent.com"},
    {"id": "kimi", "name": "Kimi", "stream": "official", "kind": "html",
     "url": "https://www.kimi.com/", "timeout": 30,
     "fallback_domain": "kimi.com"},
    {"id": "zhipuai", "name": "智谱", "stream": "official", "kind": "html",
     "url": "https://www.zhipuai.cn/", "timeout": 30,
     "fallback_domain": "zhipuai.cn"},
    {"id": "seed", "name": "字节 Seed", "stream": "official", "kind": "html",
     "url": "https://seed.bytedance.com/", "timeout": 30,
     "fallback_domain": "seed.bytedance.com"},
    {"id": "arxiv", "name": "arXiv cs.AI", "stream": "official", "kind": "arxiv",
     "url": "https://export.arxiv.org/api/query", "timeout": 45,
     "fallback_domain": "arxiv.org"},
]

SOURCE_BY_ID = {s["id"]: s for s in SOURCES}

# ---- 垃圾标题黑名单（HTML 导航锚点等，归一化时直接丢弃）----
JUNK_TITLE = re.compile(
    r"^(about us|about|home|news|blog|contact|contact us|learn more|read more|"
    r"view more|view all|menu|more|products|company|careers|pricing|sign up|"
    r"log in|login|get started|download|app|follow us|subscribe|all posts|"
    r"stories|features|research|team|partners|customers|press|media|events|jobs|"
    r"support|help|faq|terms|privacy|status|api|docs|overview|insights|resources|"
    r"solutions|use cases|success stories|see all|explore|discover|watch|listen|"
    r"shop|store|for business|for developers|developers|enterprise|startups|"
    r"investors|newsroom|security|trust|legal|accessibility|cookies|sitemap|"
    r"skip to|english|中文|中文（中国）|email|github|twitter|linkedin|youtube|"
    r"facebook|instagram|discord|weibo|微信|公众号|rss|search|x|"
    r"all blog|partnerships|safeguards|economics|alignment|situation report|"
    r"investor relations|api platform|"
    r"登录|注册|联系我们|关于我们|加入我们|使用条款|隐私政策|服务条款|备案|"
    r"首页|订阅|关注|搜索|返回|了解更多|查看详情|立即下载|立即了解|了解|更多|立即)$",
    re.I)

# ---- 提示词 ----
FILTER_SYS = """你是新闻分类器。给一批文章标题（中英文混杂），判断每条是否与人工智能相关（大模型/生成式AI/AI芯片/具身智能/自动驾驶/AI政策/AI公司动态/AI研究等），并标注事件类型。
类型定义：
- 已发生：有可核实的事实、发布、论文、文件或官方公告
- 传闻：有可靠媒体转述但尚未官方证实
- 预测：预告、时间表、路线图或表态
对每个编号都必须给出结果，只输出 JSON：{"items":[{"i":0,"is_ai":true,"type":"已发生"}]}"""

CLUSTER_SYS = """你是事件聚类复核员。给一批新闻条目与若干候选组（组内条目已高度相似），判断哪些候选组实际是同一事件/同一话题，需要合并。
需要合并的例子：
- "OpenAI launches GPT-5" 与 "OpenAI GPT-5 now available" 与 "OpenAI 正式发布 GPT-5" → 同一事件（同一发布的不同措辞/不同语言/不同媒体）
- "China to Speed Up Data Rules to Back AI Training" 与 "国家数据局：加快支持将合法获取的数据用于 AI 训练" → 同一事件（中英文报道）
- 不同媒体对同一发布、同一政策、同一论文、同一收购的转述标题 → 同一事件
不合并的例子：
- "GPT-5 发布" 与 "Gemini 3 发布" → 不同型号，不同事件
- 同一公司的不同产品、不同时间的两次发布 → 不同事件
只输出 JSON：{"merges":[[a,b]]}，a/b 是组编号 g 后面的数字；无合并输出 {"merges":[]}。"""

CROSS_SYS = """你是跨周事件匹配员。判断「本周新事件」与「历史事件」是否指同一事件或同一持续话题（后续进展、后续报道、持续诉讼、持续政策讨论都算同一事件）。
只输出 JSON：{"matches":[[新编号,旧编号]]}，无匹配输出 {"matches":[]}。"""

MAJOR_SYS = """你是 AI 周报编辑，按重要性给候选事件打档：
5 改变格局：重大发布/突破，会改变行业走向
4 结构性变化：重要产品/政策/合作/里程碑
3 值得知道：AI 从业者或关注者值得了解
2 小更新或未证实传闻
1 噪音
只输出 JSON：{"items":[{"i":0,"major":4,"reason":"不超过30字"}]}，reason 必须 ≤30 字。"""

COPY_SYS = """你是 AI 周报文案编辑。基于条目的标题与来源写文案：
- title_zh：英文标题翻译成一句通顺中文；中文标题可保留或精简
- why：≤40 字，解释这条为什么在本周值得关注（只依据标题与来源，不得编造细节）
只输出 JSON：{"items":[{"i":0,"title_zh":"...","why":"..."}]}"""
