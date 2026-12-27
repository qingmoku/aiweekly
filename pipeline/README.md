# pipeline 使用说明

跑整轮：`python3 pipeline/run.py`。产出 `data/snapshot-<YYYY>-W<ww>.json`、`index.json`、`events.json`、`raw/<week>.json`。同周重跑复用 raw 缓存、结果确定；`--force` 重抓。

权重在 `config.py`：`WEIGHTS_A`（HN/英文媒体/PH）、`WEIGHTS_B`（报道家数/热榜/多样度/时效）、`DECAY_HALFLIFE_HOURS`。

步骤：①并行抓 23 源，单源失败记 `sources.failed` 不中断；②时间窗（上海 7 天）归一；③DeepSeek 过滤 AI 相关＋打类型；④标题归一＋重叠候选＋LLM 复核合并同事件，跨周复用 id，每话题≤3 条；⑤热度 min–max 到 0–100＋重大档（<3 不选）；⑥前沿选榜各 10 条；⑦对比上周出 delta/dropped；⑧LLM 写文案后落盘。

Key 取 `DEEPSEEK_API_KEY` 环境变量，缺省读 `/root/.dsh/.credentials.yaml`；不打印不落盘。
