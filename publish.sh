#!/bin/sh
# 把 site/ 发布到 GitHub Pages（gh-pages 分支方案）
# 用法：GITHUB_TOKEN=xxx GITHUB_REPO=owner/name sh publish.sh
set -u
cd "$(dirname "$0")" || exit 1

if [ -z "${GITHUB_TOKEN:-}" ] || [ -z "${GITHUB_REPO:-}" ]; then
  echo "错误：发布需要环境变量 GITHUB_TOKEN 与 GITHUB_REPO（格式 owner/name）" >&2
  echo "例如：GITHUB_TOKEN=ghp_xxx GITHUB_REPO=me/aiweekly sh publish.sh" >&2
  exit 1
fi
case "$GITHUB_REPO" in
  */*) ;;
  *) echo "错误：GITHUB_REPO 必须是 owner/name 格式，当前：$GITHUB_REPO" >&2
     exit 1 ;;
esac

command -v git >/dev/null 2>&1 || { echo "错误：未找到 git" >&2; exit 1; }
[ -f site/index.html ] || { echo "错误：site/index.html 不存在" >&2; exit 1; }

TMP="$(mktemp -d)" || { echo "错误：无法创建临时目录" >&2; exit 1; }
trap 'rm -rf "$TMP"' EXIT

echo "[1/3] 复制 site/ 到临时目录…"
cp -R site/. "$TMP"/ || { echo "错误：复制 site/ 失败" >&2; exit 1; }

echo "[2/3] 生成 gh-pages 提交…"
(
  cd "$TMP" || exit 1
  git init -q
  git -c user.name="AI Weekly" -c user.email="aiweekly@localhost" add -A
  git -c user.name="AI Weekly" -c user.email="aiweekly@localhost" \
    commit -q -m "publish $(date '+%Y-%m-%d %H:%M:%S')" \
    || { echo "错误：gh-pages 提交失败" >&2; exit 1; }
)

echo "[3/3] 推送到 gh-pages 分支…"
(
  cd "$TMP" || exit 1
  git -c http.extraHeader="Authorization: Bearer ${GITHUB_TOKEN}" \
    push -f "https://github.com/${GITHUB_REPO}.git" HEAD:refs/heads/gh-pages \
    || { echo "错误：推送失败（检查 TOKEN 权限与仓库是否存在）" >&2; exit 1; }
)

OWNER=${GITHUB_REPO%/*}
echo "完成：https://${OWNER}.github.io/$(basename "$GITHUB_REPO")/"
echo "提示：首次发布需在仓库 Settings → Pages 里选择 gh-pages 分支；改了 app.js 等记得 bump site/sw.js 的 VERSION"
