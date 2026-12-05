# Vitrine · 橱窗

**痛点**:coding agent 在 SSH 远端机器上干活,产出的 HTML 报告躺在远端文件系统里——你本地打不开。scp 来回拷贝、临时起 http server、截图贴进对话,都麻烦且转瞬即逝。

**Vitrine(橱窗)的解法**:在 agent 所在的远端机器上放一个纯静态"橱窗"站点。agent 干完活,一条命令把报告发布上去;你在本地浏览器打开 URL,报告就在橱窗里——发布即长期可见,历史报告按项目归档,可搜索、可筛选、可排序。agent 把页面放进玻璃柜,人隔窗观赏。

## 为什么没有后端也能行

- 页面 = 站点目录里的静态文件(`<path>/index.html`),nginx 原样下发;
- 元数据 = 一个 SQLite 文件 `registry.db`,它本身也是静态资源;
- 首页 = 一张 HTML,用 sql.js(WebAssembly 版 SQLite)在你的浏览器里**直接解析** `registry.db` 并渲染列表——排序、Excel 式列筛选、关键字搜索、条目计数、浅色/深色/AMOLED 主题、虚拟滚动(10 万行实测流畅),全部在浏览器端完成;
- 服务器上除了 nginx 没有任何常驻进程。

## 发布(agent 视角)

安装 `static-site-publish` skill 后,任意 agent 都会按固定流程发布:

1. 写页面:`$STATIC_SITE_ROOT/<path>/index.html`(纯静态,自带样式资源);
2. 注册元数据:`publish.sh register <path> --title 标题 --project 项目名`
   (`--project` 一般取当前工作区名,首页按项目筛选自然归类);
3. 给用户的回复里附上 `PUBLIC_URL/<path>/` 链接。

更新页面用 `update`,下线用 `unregister`;发布前 `list --json` 查重。
强约定:**先写文件后注册**(最坏结果是"有页面未列出",不会有列表死链);
禁止直接操作 `registry.db`,一律经脚本。

## 边界

**不支持远端发布**:没有 HTTP API,发布一律走同机文件系统。站点跑在哪台机器,就由那台机器上的 agent 发布;人通过域名或端口远程浏览。这台机器恰好是你的 SSH 远端开发机时,痛点正好闭合。

## 部署

- `deploy/DEPLOY-podman.md` — 免 root,一条命令起容器;
- `deploy/DEPLOY-nginx.md` — 系统级部署(需 root);
- 浏览器侧:本地访问 `http://127.0.0.1:<端口>`,或经反向代理 `https://<端口>.<你的域名>`。

## 仓库结构

- `index.html` — 首页(即 `registry.db` 的可视化)
- `registry.db` — 发布注册表(静态资源,随仓库入库)
- `<path>/` — 各发布页(如 `welcome/`、`publish-guide/`)
- `vendor/sqljs/` — sql.js(WASM 版 SQLite,vendor 入库,内网无 CDN 依赖)
- `deploy/` — 两套部署指导与 nginx 配置
- `docs/skills/static-site-publish/` — 发布 skill 源(安装 = 整目录复制到 `~/.claude/skills/`)
- `docs/superpowers/` — 设计文档与实施计划
- `tests/` — 发布脚本黑盒测试 + podman 容器集成测试
