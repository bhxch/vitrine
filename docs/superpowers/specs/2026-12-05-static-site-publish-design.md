# 静态目录站点(static-site-publish)设计

日期:2026-12-05
状态:待用户批准

## 意图与动机

给 agent 一个可以长期发布静态页面的"目录站":agent 在站点目录里申请一个 path、写入页面文件、在注册表里登记元数据;人类用户打开站点首页就能看到当前托管的所有网页并可点击进入。

核心约束是**无后端**:除 nginx 纯静态托管外没有任何常驻进程。注册表是一个 SQLite 文件,它本身也是静态资源,首页在浏览器里用 WASM(sql.js)解析渲染。agent 注册走本机脚本(sqlite 文件操作),与 HTTP 服务完全解耦。

使用场景:本机(Hyper-V 内网 Linux)上多个 coding agent 会产出回答、报告等页面并发布;用户通过域名(动态反代 `https://<端口>.gohome.bhxch.moe`)浏览,agent 自己用 `127.0.0.1` 抓取。

## 目标

- 任意 agent 通过一个脚本命令完成 path 注册,多 agent 并发不冲突(事务 + UNIQUE)。
- 人类浏览器打开首页即列出所有托管页面:标题、path 链接、项目名、创建/修改时间。
- 页面 URL 形如 `http://127.0.0.1:3001/<path>`(agent 用)或 `https://3001.gohome.bhxch.moe/<path>`(用户用),由 agent 按配置自行拼接。
- 除 nginx 外零依赖;sql.js 等前端资产全部 vendor 进仓库(内网无 CDN)。
- 交付物含一个用户级 skill,任何 agent 装了就知道完整发布/更新/查询流程。

## 非目标

- 不做鉴权、多租户、在线编辑。
- 不做服务端搜索/过滤(首页最多前端简单过滤)。
- 不做 CI、构建流水线;页面就是 agent 手写的成品 HTML。
- 不支持一台机器多套站点实例(单 root)。
- 不做自动 git 提交:脚本与 skill 均不执行任何 git 操作,提交由使用者自行管理。

## 反目标(出现即失败)

- 任何 nginx 之外的常驻进程或监听端口。
- agent 绕过脚本直接用 sqlite3 CLI / 手写 SQL 操作 registry.db。
- 任何产物文件(页面、db、脚本)写入 skill 目录——skill 目录只有 SKILL.md 与 .env。

## 约束

- 本机已装:nginx 1.30.6、sqlite3 3.50.6(仅调试用,运行不依赖)、uv;Python 走 uv 管理。
- 内网环境:浏览器端不得依赖外部 CDN。
- 站点仓库(git)= webroot 本身,nginx root 直接指向仓库检出目录;单机部署。

## 方案取舍(已定)

| 决策点 | 选择 | 放弃的替代 | 理由 |
|---|---|---|---|
| 注册表格式 | SQLite 文件 | JSON manifest | 多 agent 并发申请 path 需要事务与 UNIQUE 约束,JSON 无并发保护 |
| 浏览器解析库 | sql.js(单 js + 单 wasm,vendor 入库) | 官方 @sqlite.org/sqlite-wasm | 后者需要 worker + COOP/COEP 响应头,单文件读取场景 sql.js 足够简单 |
| 缓存策略 | HTTP 缓存 + 首页"刷新数据"按钮(人肉刷新) | fetch no-store 每次强拉 | 用户明确要求:允许浏览器缓存,普通刷新不重拉 db,由看页的人自行决定何时更新 |
| 脚本归属 | 发布脚本随 skill 分发(skill 目录内带 bin/) | 脚本住在站点 root 内 | 产物(页面、db)一律发到 env 指定的 root,skill 目录放说明、配置与工具脚本;脚本与 SKILL.md 同源同仓库,不漂移 |
| 页面存放 | `<path>/index.html` 目录式 | `<path>.html` 扁平文件 | URL 干净无 nginx rewrite;每页可自带 css/js/图片资源 |

## 总体架构

```
用户浏览器 ──域名反代──┐
                      ├──> nginx :3001(纯静态)──> STATIC_SITE_ROOT/
agent 本机 ──127.0.0.1┘                                ├── index.html        (首页,sql.js 解析 db)
                                                       ├── registry.db       (SQLite,也是静态资源)
                                                       ├── <path>/index.html (各发布页)
                                                       ├── vendor/sqljs/
                                                       └── deploy/nginx.conf 等

skill 目录(工具,随 skill 分发):
  ~/.claude/skills/static-site-publish/
    ├── SKILL.md
    ├── .env                  (使用者手填,含 STATIC_SITE_ROOT 与两个 URL)
    └── bin/{publish.sh,publish.py}

agent ──调用──> <skill目录>/bin/publish.sh ──uv run python──> 读写 $STATIC_SITE_ROOT/registry.db
```

nginx 与 agent 操作同一个目录;HTTP 读的是磁盘上那份 db,脚本写完即对浏览器可见(受缓存策略影响,见下)。

## 最终交付物

1. **站点本体**(STATIC_SITE_ROOT 内):`index.html`、`vendor/sqljs/`、`deploy/`;`registry.db` 首次 register 自动生成,无需预置。
2. **skill 包** `docs/skills/static-site-publish/`(SKILL.md + bin/ 脚本 + .env.example),整目录复制到 `~/.claude/skills/` 即完成安装。
3. **两套部署指导**(deploy/ 内,分步、逐条可照抄):
   - **系统 nginx 版**(需 root,给有 root 权限的 agent 执行):权限调整 → conf 替换占位符 → `nginx -t` → `systemctl enable --now nginx` → 验证 3001;
   - **podman 版**(无需 root,agent 可全程自主完成):rootless 容器挂载 webroot 只读 + 容器内 conf,`-p 3001:80`,含可选 quadlet 开机自启,末尾附同款验证步骤。

## 目录结构(STATIC_SITE_ROOT = 本仓库检出目录)

```
STATIC_SITE_ROOT/                 (= 本仓库检出目录,只放站点与产物)
├── index.html              # 首页
├── registry.db             # SQLite 注册表(静态资源)
├── vendor/sqljs/           # sql-wasm.js + sql-wasm.wasm(vendor,入库)
├── deploy/                 # nginx.conf + 两套部署指导(系统 nginx 版 / podman 版)
├── docs/
│   ├── superpowers/specs/  # 本设计文档
│   └── skills/static-site-publish/   # skill 源(唯一事实源,安装=整目录复制)
└── <path>/index.html       # agent 发布的页面(动态出现)

skill 源(随本仓库版本化):
docs/skills/static-site-publish/     →  安装后:~/.claude/skills/static-site-publish/
├── SKILL.md                         →  SKILL.md
├── bin/
│   ├── publish.sh                   →  bin/publish.sh   # sh 薄壳:uv run python bin/publish.py "$@"
│   └── publish.py                   →  bin/publish.py   # 实现,纯标准库(sqlite3/argparse 等)
└── .env.example                     →  .env             # 使用者复制填写(源里 .env 不入库)
```

git:skill 源里的 `.env` 不入库(提供 `.env.example`);`registry.db` 入库(它是站点数据的一部分,首页展示所需全部内容都在其中;由使用者随仓库提交,发布流程不做 git 操作)。

## 数据模型

```sql
CREATE TABLE IF NOT EXISTS pages (
  path       TEXT PRIMARY KEY,
  title      TEXT NOT NULL,
  project    TEXT NOT NULL,
  created_at TEXT NOT NULL,   -- ISO 8601 UTC,如 2026-12-05T07:40:00Z
  updated_at TEXT NOT NULL
);
```

- **并发正确性(硬要求)**:多个 agent 同时 `register` 同一 path 时,必须恰好一个成功、其余以明确的"冲突"退出码失败,不产生重复行、不损坏 db。为此:
  - 连接一律设 `busy_timeout`(默认 5000ms,够用;单次注册事务毫秒级);
  - 事务必须显式 `BEGIN IMMEDIATE`(python 侧 `isolation_level=None` 关闭隐式事务管理,手动 BEGIN IMMEDIATE)——先拿写锁再查重,后到者会在 busy_timeout 内排队,轮到时查到已存在行而失败;**禁止用延迟事务(BEGIN 后先 SELECT 再升级写锁)**,该路径存在锁升级死锁,busy_timeout 不生效;
  - `path TEXT PRIMARY KEY` 兜底唯一性,应用层错误信息优先于约束报错;
  - builder 必须交付并发测试:N 个进程并行 register 同一 path,断言恰好一成一败、其余退出码一致且输出冲突信息。
- **journal 模式保持默认(DELETE)**,禁止 WAL——静态下发的必须是单个自洽文件,WAL 未 checkpoint 时内容会丢。
- 时间由脚本生成(`datetime.now(timezone.utc)`),agent 不传时间。

## path 规则

- 语法:`^[a-z0-9]+(-[a-z0-9]+)*$`,长度 1–80。无 `/`、`.`、大写、下划线——天然免疫路径穿越。
- 保留字不可用(与站点自身文件冲突):`index`、`vendor`、`deploy`、`docs`、`assets`。
- 例子:`answer-about-agent`、`weekly-report-2026-w49`。

## 脚本 skill 内 bin/publish.sh + bin/publish.py

- `publish.sh` 是 sh 薄壳,内部 `uv run` 调起同目录 `bin/publish.py`;不装任何第三方包(纯标准库,无需 pyproject 依赖声明)。
- **脚本以 `STATIC_SITE_ROOT` 定位站点**(shell env → 脚本同目录 `.env` → 均未设置则报错退出并提示配置方法)。脚本自动加载自身目录的 `.env`(KEY=VALUE 逐行解析,shell env 同名变量优先)。
- 子命令:

| 命令 | 行为 | 失败时 |
|---|---|---|
| `publish.sh register <path> --title T --project P` | 自动补齐前置条件(STATIC_SITE_ROOT 缺失则报错;root 目录不存在则 mkdir -p;db 不存在则幂等建库建表)→ 校验 slug 与保留字 → `BEGIN IMMEDIATE` → SELECT 查重 → INSERT → COMMIT;自动填 created_at=updated_at。无需独立 init,新机器首次 register 即可用 | STATIC_SITE_ROOT 未配置;path 已存在:退出码非 0,输出冲突提示(换 path 重来);slug 非法:退出码非 0 并说明规则 |
| `publish.sh update <path> [--title T] [--project P]` | 更新元数据(至少给一项),必刷新 updated_at=now | path 不存在:退出码非 0;两项均未给:退出码非 0 并提示 |
| `publish.sh unregister <path>` | 删除 db 行(下线);页面目录由 agent 按 skill 指引自行删除 | path 不存在:退出码非 0 |
| `publish.sh list [--project P] [--json]` | 列出条目(默认人类可读表格,--json 给 agent) | — |

- 若配置(同源解析出的 env)中存在 `STATIC_SITE_PUBLIC_URL` / `STATIC_SITE_AGENT_URL`,register 成功后顺带打印拼好的两个完整 URL(纯提示,不作为依赖——URL 拼接的权威逻辑在 skill 文档里)。
- 脚本对路径冲突、非法 slug、root 未配置、db 损坏等都要有清晰错误输出与明确退出码(agent 依据退出码决策)。

## 缓存与首页行为

nginx(`deploy/nginx.conf`):

```nginx
server {
    listen 3001;
    root __WEBROOT__;                     # 占位符:部署说明与容器测试均用替换后的副本,原文件不含机器特定路径
    index index.html;
    location = /registry.db { add_header Cache-Control "public, max-age=86400"; }
    location ~* \.wasm$     { add_header Cache-Control "public, max-age=604800, immutable"; }
    location / { try_files $uri $uri/ =404; }
}
```

- db 走 HTTP 缓存(max-age=86400 + nginx 自带 ETag/Last-Modified):日常访问直接命中缓存;浏览器普通刷新(F5)只发条件请求,收到 304,**不重新下载文件体**——满足"浏览器刷新也不重拉 sqlite"。
- 首页初始加载:`fetch('registry.db')`(默认缓存模式,吃 HTTP 缓存),sql.js 解析后渲染列表(按 updated_at 倒序):标题(链接到 `/<path>`)、path、项目名、创建/修改时间。
- "刷新数据"按钮:`fetch('registry.db?t=' + Date.now())` 绕过缓存强拉最新;成功后写 `localStorage['registryFetchedAt'] = <ISO 时间>`。
- 已知小概率竞态:浏览器 fetch 恰逢脚本 COMMIT 瞬间,可能拿到中间态字节导致 sql.js 解析失败(回滚日志模式下写入窗口极短)。前端必须优雅降级:解析失败时显示"数据解析失败,请点刷新重试",不得白屏。此风险接受,不做服务端方案。
- 页面页脚显示"数据拉取于 ××"(读 localStorage);无记录时显示"浏览器缓存(未知拉取时间)"。由看页的人自行决定是否点刷新。
- sql.js 的 `locateFile` 指向 `vendor/sqljs/`。

## 配置(skill 侧)

三个配置项,由**使用者**填写:

| 变量 | 含义 | 本机预期值 |
|---|---|---|
| `STATIC_SITE_ROOT` | 站点目录(脚本、db、页面都在这) | `/share/rw/repo/server/static` |
| `STATIC_SITE_PUBLIC_URL` | 给用户看的 base URL | `https://3001.gohome.bhxch.moe` |
| `STATIC_SITE_AGENT_URL` | agent 自用 base URL | `http://127.0.0.1:3001` |

- 放置:skill 目录下 `.env`(`~/.claude/skills/static-site-publish/.env`),使用者手填;**shell env 优先于 .env**(agent 读取时先查 shell env)。
- 读取顺序(SKILL.md 内写成固定步骤):`shell env` → `set -a; . <skill目录>/.env; set +a`。
- 职责边界:`STATIC_SITE_ROOT` 供脚本定位站点目录(发布位置);两个 URL 供 agent 拼链接;nginx 不感知两个 URL 的区别——一个 server 监听 3001,127.0.0.1 直连与域名反代是同一入口。

## skill:static-site-publish

- skill 包(SKILL.md + bin/ 两个脚本 + .env.example)以仓库 `docs/skills/static-site-publish/` 为唯一事实源,安装方式 = **整目录复制**到 `~/.claude/skills/static-site-publish/`;使用者把 `.env.example` 填成 `.env`。
- SKILL.md 内容:
  1. 配置读取步骤(上节)与三变量含义;
  2. 定位:脚本在本 skill 目录 `bin/publish.sh`;发布目标 root 读 `STATIC_SITE_ROOT`;
  3. 发布流程:**先写文件后注册**——`mkdir -p $STATIC_SITE_ROOT/<path>` + 写 `index.html`(附最小 HTML 模板:charset、viewport、`<title>`、基本排版)→ `register`;register 报冲突则**先删除刚写的目录**再换 path 重来(并发下同一 path 被别的 agent 抢注属预期情形);
  4. 更新/下线:改文件 → `update`(必刷新 updated_at,可同步改标题/项目名);下线 → `unregister` + 删除页面目录;
  5. 查询:`list --json`,发布前先查避免重复建设;
  6. URL 拼接:给用户的回复给 PUBLIC_URL 链接;agent 自抓用 AGENT_URL;
  7. 红线:不得直接 sqlite3 操作 db;**产物文件(页面、db)一律写 root,不得写入 skill 目录**。

## 发布/部署步骤(builder 实现)

1. 仓库内完成站点文件与 skill 源文件;registry.db 无需预置,首次 `register` 自动建库(提交由使用者管理)。
2. 获取 sql.js dist(一次性的外部下载,如 npm registry / jsdelivr),`sql-wasm.js` + `sql-wasm.wasm` 放 `vendor/sqljs/` 并 commit。
3. `deploy/` 内完成**两套分步部署指导**(逐条可照抄,内容要点):
   - **权限(两套通用)**:webroot 现为 `iflow:nobody` 且 other 无任何权限,服务进程读不了——统一改为 **other 可读**:`chmod -R o+rX <root>` 加 default ACL(`setfacl -d -m o::rX <root>`)让之后每个新发布的页面自动继承,否则后续发布逐页 403。不用"给 nginx 用户单独开 ACL"的方案:rootless podman 下容器内 nginx worker 的宿主身份是 subuid,`setfacl u:nginx` 覆盖不到;other 可读对系统 nginx 与容器一箭双雕。内网单人机器,页面本就是要公开服务的内容,风险可接受。
   - **系统 nginx 版**(root):本机 nginx 1.30.6 已装未运行,`cp deploy/nginx.conf /etc/nginx/conf.d/static-site.conf`(将 `__WEBROOT__` 替换为实际路径)→ `nginx -t` → `systemctl enable --now nginx`;末尾附对真实 3001 的验证步骤(curl + 首页检查)。
   - **podman 版**(无需 root):rootless 绑 3001 无需特权;挂载 webroot 只读(`:ro`)、conf 挂为 `/etc/nginx/conf.d/default.conf`(占位符替换为容器内路径),`-p 3001:80`;附可选 quadlet(用户级 systemd)开机自启配置;末尾附同款验证步骤。
   - **开发与测试不依赖任一部署**:HTTP 层测试一律用 podman 起一次性 nginx 容器(挂载 webroot 与替换占位符后的 conf,映射到测试端口),用完即弃;真实部署只属于交付的部署指导。
4. skill 安装:复制整目录到 `~/.claude/skills/static-site-publish/`;使用者自填 `.env`(由 `.env.example`)。
5. 验证(开发期,容器内):podman 起 nginx 容器 → `register` 一个测试页 → `curl http://127.0.0.1:<测试端口>/<path>/` 200 → agent-browser 截图确认首页渲染与刷新按钮。对真实 3001 的同款验证写在 deploy 说明末尾,由有 root 权限的 agent 部署后执行;3001 当前空闲,域名反代按本机动态反代机制(`https://<端口>.gohome.bhxch.moe`)自动覆盖,部署时实测确认。

## 留给 builder 决定

- sql.js 的具体版本与获取渠道(npm tarball 或 jsdelivr),以当时可得为准。
- 首页视觉:简洁表格或卡片列表均可,不引前端框架;深浅色不做要求。
- publish.py 内部结构与参数解析细节。
- 测试方式:脚本层用 bash/python 直接断言(register 冲突、update、unregister、list、slug 校验);**并发测试必须做**(见数据模型一节);HTTP 层用 **podman 一次性 nginx 容器**(不用系统 nginx,见部署步骤第 3 条);首页渲染用 agent-browser 冒烟(打容器端口)。
