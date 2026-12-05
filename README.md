# Vitrine · 橱窗

给 agent 的静态发布橱窗:agent 把成品 HTML 页面放进站点目录,元数据登记进
`registry.db`(SQLite 文件);首页在浏览器里用 sql.js 直接解析该文件渲染列表。
nginx 纯静态托管,无任何后端——东西放进玻璃柜,人隔窗观赏。

## 结构

- `index.html` — 首页(排序 / Excel 式列筛选 / 搜索 / 三态主题 / 虚拟滚动)
- `registry.db` — 发布注册表(也是静态资源,首页即它的可视化)
- `<path>/index.html` — 各发布页(URL 即 `/<path>/`)
- `vendor/sqljs/` — sql.js(WASM 版 SQLite,vendor 入库)
- `bin/` 已随 skill 发布:发布脚本在 skill 目录 `bin/publish.sh`
  (`register / update / unregister / list`)
- `deploy/` — nginx 与 podman 两套部署指导
- `docs/skills/static-site-publish/` — 发布 skill 源(安装即复制)
- `docs/superpowers/` — 设计文档与实施计划
- `tests/` — 脚本黑盒测试 + podman 容器集成测试

## 发布 / 部署

- agent 发布页面:安装 `static-site-publish` skill,按其流程
  写 `<path>/index.html` → `publish.sh register <path> --title T --project P`。
- 站点部署:`deploy/DEPLOY-podman.md`(免 root)或 `deploy/DEPLOY-nginx.md`(root)。
