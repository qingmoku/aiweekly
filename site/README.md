# site 使用说明

本地预览：进 `site/` 跑 `python3 -m http.server 8000`，浏览器开 `http://localhost:8000`（SW 需 localhost 或 HTTPS）。关闭即停。

换周/加数据：把 `pipeline` 产出的 `snapshot-*.json`、`index.json` 复制进 `site/data/` 即可；历史周用 `?week=YYYY-Www` 直达，`?board=A|B`、`?open=事件id` 可分享链接。改了 `app.js` 等文件记得把 `sw.js` 里的 `VERSION` +1。

发布：整目录丢到任意静态托管（GitHub Pages / Netlify / Nginx），需 HTTPS；首次访问后离线也能看上次缓存。
