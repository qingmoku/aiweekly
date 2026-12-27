#!/bin/sh
# AI 十件大事 · 每周一条命令：抓取 → 同步站点 → 归档 → git 提交 → 通知 → 总结
# 用法：sh weekly.sh            （重新抓取，约 1~2 分钟）
#       sh weekly.sh --no-fetch （复用 data/raw 缓存，约 7 秒）
set -u
cd "$(dirname "$0")" || exit 1

NOFETCH=0
if [ "${1:-}" = "--no-fetch" ]; then
  NOFETCH=1
  shift
fi

fail() { echo "错误：$1" >&2; exit 1; }
warn() { echo "警告：$1（不阻断）" >&2; }

t0=$(date +%s)

# [1/6] 数据管道
if [ "$NOFETCH" = "1" ]; then
  echo "[1/6] 复用 raw 缓存跑数据管道…"
  python3 pipeline/run.py || fail "pipeline/run.py 执行失败（--no-fetch 模式）"
else
  echo "[1/6] 重新抓取并跑数据管道（约 1~2 分钟）…"
  python3 pipeline/run.py --force || fail "pipeline/run.py --force 执行失败"
fi

WEEK=$(python3 -c "import json;print(json.load(open('data/index.json'))['latest'])" 2>/dev/null) \
  || fail "读取 data/index.json 失败"
SNAP="data/snapshot-${WEEK}.json"
[ -f "$SNAP" ] || fail "快照 $SNAP 不存在"

# [2/6] 同步 site/data
echo "[2/6] 同步 site/data …"
cp data/snapshot-*.json data/index.json site/data/ || fail "同步 site/data 失败"

# [3/6] 归档
echo "[3/6] 归档 archive/ …"
mkdir -p archive
cp "$SNAP" "archive/snapshot-${WEEK}.json" || fail "归档失败"

# [4/6] git 提交（有变化才提交）
echo "[4/6] git 提交 …"
[ -d .git ] || fail "尚未 git init，请先执行 git init（见 README）"
git add -A || fail "git add 失败"
if git diff --cached --quiet; then
  echo "      无变化，跳过提交"
else
  git -c user.name="${GIT_USER:-AI Weekly}" -c user.email="${GIT_EMAIL:-aiweekly@localhost}" \
    commit -m "周更 ${WEEK}：两榜快照与站点数据" || fail "git commit 失败"
fi

# [5/6] 通知（命令缺失/权限被拒只警告，不阻断）
echo "[5/6] 发送通知 …"
BODY=$(python3 - "$SNAP" <<'PYEOF'
import json, sys
s = json.load(open(sys.argv[1]))
def top(letter):
    it = s["boards"][letter]["items"][0]
    return (it.get("title_zh") or it["title"]).strip()[:42]
print("榜A 1. %s / 榜B 1. %s" % (top("A"), top("B")))
PYEOF
) || BODY=""
if command -v android-notification >/dev/null 2>&1; then
  NOTIF_OUT=$(android-notification send --title "AI 十件大事 · ${WEEK}" --body "$BODY" 2>&1) \
    && echo "      通知已发送：$BODY" \
    || warn "通知发送失败：$(printf '%s' "$NOTIF_OUT" | tr '\n' ' ' | head -c 160)"
else
  warn "未找到 android-notification 命令，跳过通知"
fi

# [6/6] 总结
t1=$(date +%s)
echo "[6/6] 总结"
python3 - "$SNAP" "$t0" "$t1" <<'PYEOF'
import json, sys
s = json.load(open(sys.argv[1]))
elapsed = int(sys.argv[3]) - int(sys.argv[2])
src = s["sources"]
def top(letter, n):
    out = []
    for it in s["boards"][letter]["items"][:n]:
        t = (it.get("title_zh") or it["title"]).strip()
        out.append("%s. %s" % (it["rank"], t[:28]))
    return "　".join(out)
print("周号 %s · 源可用 %s/%s · 耗时 %ss" % (s["week"], src["ok"], src["total"], elapsed))
print("榜A Top3：%s" % top("A", 3))
print("榜B Top3：%s" % top("B", 3))
print("站点：site/index.html（可 python3 -m http.server 8000 -d site 预览）")
PYEOF
