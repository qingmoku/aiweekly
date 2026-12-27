# AI 圈每周十件大事

每周一条命令，把「从业者圈」（HN/PH/英文媒体）与「中文互联网」的最新 AI 大事汇成一份双榜 PWA 周报。

## 目录
- `pipeline/` 数据管道（Python 3.12 + requests + PyYAML，详见其 README）
- `data/` 快照与事件库；`data/raw/` 抓取缓存不入库（每周约 1MB）
- `site/` 纯静态 PWA（读 site/data 渲染，支持 ?week/?board/?open）

## 每周怎么跑
`sh weekly.sh`（重新抓取，约 1~2 分钟）；`sh weekly.sh --no-fetch`（复用缓存，约 7 秒）。依次：跑管道 → 同步 site/data → 归档 → git 提交 → 安卓通知 → 打印耗时/源可用/两榜 Top3。任一步失败非零退出；通知失败只警告。

## 权重在哪改
`pipeline/config.py`：`WEIGHTS_A`（HN/英文媒体/PH）、`WEIGHTS_B`（报道家数/热榜/多样度/时效）、`DECAY_HALFLIFE_HOURS`（48h）、`COMPOSITE`（前沿砍榜复合分）、`TOPIC_ITEM_CAP`。

## 发布
`GITHUB_TOKEN=xxx GITHUB_REPO=owner/name sh publish.sh`：把 site/ 推到 gh-pages 分支，仓库 Settings→Pages 选 gh-pages 即可。改过 app.js/style.css 后记得 bump `site/sw.js` 的 VERSION。
