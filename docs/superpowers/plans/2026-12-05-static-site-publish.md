# 静态目录站点(static-site-publish)Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 无后端静态目录站:agent 经 `publish.sh` 脚本把页面注册进 SQLite(该 db 即静态资源),首页 sql.js 解析渲染列表;交付 skill 包与 nginx/podman 两套部署指导。

**Architecture:** 仓库即 webroot;发布脚本随 skill 源(`docs/skills/static-site-publish/bin/`)分发,经 `STATIC_SITE_ROOT` 定位站点目录直接操作 `registry.db`;nginx(podman 容器测试)纯静态托管,HTTP 缓存 + 首页手动刷新按钮。

**Tech Stack:** Python 3 标准库(sqlite3/argparse,uv run 直调)、sh、sql.js(WASM,vendor 入库)、原生 HTML/CSS/JS、podman + nginx:alpine(测试与部署)、nginx 1.30.6(root 部署路径)。

**Spec:** `docs/superpowers/specs/2026-12-05-static-site-publish-design.md`(实现时两份一起读)

## Global Constraints

- 发布脚本纯标准库,不引入任何第三方 python 包;sh 壳用 `uv run --no-project python` 调起同目录 `publish.py`。
- SQLite:`sqlite3.connect(db, timeout=5)` + `PRAGMA busy_timeout=5000` + `isolation_level=None`(手动事务);写事务一律 `BEGIN IMMEDIATE`(**禁止**延迟事务先 SELECT 后升级写锁);journal 模式保持默认,**禁止 WAL**。
- slug 规则:`^[a-z0-9]+(-[a-z0-9]+)*$`,长度 1–80;保留字:`index` `vendor` `deploy` `docs` `assets`。
- 时间:UTC ISO 8601,格式 `%Y-%m-%dT%H:%M:%SZ`,由脚本生成,agent 不传。
- 退出码:0 成功;1 业务失败(path 冲突/不存在/slug 非法);2 配置错误(STATIC_SITE_ROOT 未配置)。错误信息一律输出到 stderr。
- 配置解析:`STATIC_SITE_ROOT` / `STATIC_SITE_PUBLIC_URL` / `STATIC_SITE_AGENT_URL`;shell env 优先于脚本同目录 `.env`;.env 格式 `KEY=VALUE`,容忍 `#` 注释、空行、可选 `export ` 前缀、值两侧成对引号(剥离)。
- 脚本与 skill 不执行任何 git 操作;产物文件(页面、db)只写 STATIC_SITE_ROOT。
- 前端不引框架;sql.js vendor 在 `vendor/sqljs/`;不得依赖外部 CDN。
- HTTP 缓存:`/registry.db` → `Cache-Control: public, max-age=86400`;`*.wasm` → `public, max-age=604800, immutable`;dotfile(`/\.`)一律 403。
- 测试容器端口默认 13001(可用环境变量 `STATIC_HTTP_TEST_PORT` 覆盖),绝不占用 3001。
- skill 目录(安装后)不出现任何产物文件;页面、db 只进 root。

## Review Focus

1. **全新站点尚无 registry.db**:首页应显示"暂无托管页面",不能白屏或抛错 → Task 7 agent-browser 冒烟场景 C。
2. **N 个 agent 并发抢注同一 path**:恰好一成一败、其余冲突退出,db 无重复行 → Task 3 `test_register_concurrency_same_path`。
3. **slug 类穿越输入**(大写、`_`、`/`、`.`、首尾 `-`、保留字、81 字符):register 一律拒绝并输出含规则说明的错误 → Task 1 `test_register_invalid_slug`。
4. **shell env 与 .env 同时存在**:shell env 必须胜出;只有 .env 时也能工作 → Task 1 `test_config_precedence`。
5. **registry.db 被误删**:register 自动重建库继续可用,不需任何手工步骤 → Task 1 `test_register_recreates_missing_db`。
6. **浏览器缓存的 db 过期**:点"刷新数据"后列表更新且"数据拉取于"时间变化;解析失败时显示"数据解析失败,请点刷新重试"而非白屏 → Task 7 agent-browser 冒烟场景 B/D。

---

### Task 1: publish 脚本骨架 + register 命令

**Files:**
- Create: `docs/skills/static-site-publish/bin/publish.sh`
- Create: `docs/skills/static-site-publish/bin/publish.py`
- Test: `tests/test_publish.py`

**Interfaces:**
- Consumes: 无(首任务)
- Produces(后续任务依赖的精确接口):
  - `publish.sh <子命令> [参数]` — sh 薄壳,`exec uv run --no-project python "$DIR/publish.py" "$@"`,`$DIR` 取 `$0` 所在目录;从任意 cwd 可调用。
  - `publish.py` 内函数(`tests` 与 Task 2/3 经 CLI 黑盒消费,不经 import):
    - `load_env()` — 解析脚本同目录 `.env`,写入 `os.environ`,**不覆盖已存在的** shell env。
    - `resolve_root() -> Path` — 读 `STATIC_SITE_ROOT`;缺失时 stderr 输出含 `STATIC_SITE_ROOT 未配置` 并以退出码 2 结束。
    - `validate_slug(path) -> str|None` — 合法返回 None,非法返回中文错误串(含"只能包含小写字母、数字和中连字符"及保留字列表)。
    - `connect_db(root: Path)` — mkdir -p root;connect(timeout=5)+ busy_timeout + isolation_level=None;`CREATE TABLE IF NOT EXISTS pages(path TEXT PRIMARY KEY, title TEXT NOT NULL, project TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)`(自动重建缺失的 db)。
    - `now_iso() -> str` — `%Y-%m-%dT%H:%M:%SZ`。
    - 事务序列(register):`BEGIN IMMEDIATE` → `SELECT 1 FROM pages WHERE path=?` → 命中则 `ROLLBACK` + stderr 含 `已存在` + 退出码 1;未命中则 INSERT → COMMIT → 退出码 0。
  - register 成功输出(stdout):含 `已注册: <path>`;若 env 里同时有 `STATIC_SITE_PUBLIC_URL` 与 `STATIC_SITE_AGENT_URL`,另输出含 `{URL}/{path}/` 的两行提示(PUBLIC/AGENT)。
- CLI:`publish.sh register <path> --title T --project P`(title/project 必填,argparse 校验)。

- [ ] **Step 1: 写失败测试 `tests/test_publish.py`(register 部分)**

纯标准库测试脚本,`uv run --no-project python tests/test_publish.py` 直接运行,断言用 `assert`,失败打印场景名后 `sys.exit(1)`;内置 helper:

```python
def fresh_bin(tmp: Path) -> Path:
    """把 docs/skills/static-site-publish/bin 拷到 tmp/bin,返回 tmp/bin/publish.sh。
    所有配置相关测试都用副本,避免读到源仓库的同目录 .env。"""
def run(publish: Path, args: list[str], *, root=None, env_extra=None) -> subprocess.CompletedProcess:
    """env 继承当前环境但剔除所有 STATIC_SITE_*;root → STATIC_SITE_ROOT=str(root)。"""
```

测试用例(每个用独立 `tempfile.TemporaryDirectory`):
- `test_register_ok`:register `answer-about-agent`(中文 title、project `demo`)→ rc 0;直接 `sqlite3` 读 db:一行、五字段齐全、`created_at == updated_at`、两者匹配 `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$`。
- `test_register_conflict`:同 path 二次 register → rc 1,stderr 含 `已存在`;db 仍只有一行。
- `test_register_invalid_slug`:`Foo`、`a_b`、`a/b`、`-a`、`a-`、`index`、`docs`、81 个 `a` → 各 rc 1,stderr 含 `中连字符`;合法基线 `a1`、`answer-about-agent-2` 通过。
- `test_register_missing_root`:fresh_bin 副本、env 无任何 STATIC_SITE_*、bin 目录无 .env → rc 2,stderr 含 `STATIC_SITE_ROOT 未配置`。
- `test_config_precedence`:fresh_bin;写 `<bin>/.env`(内容 `STATIC_SITE_ROOT=<tmpA>`,含一行 `# 注释` 和一个带双引号的假值行);run(register) 且 env `STATIC_SITE_ROOT=<tmpB>` → db 落在 tmpB、tmpA 无 db;随后**不带** env 再 register 另一 path → db 落在 tmpA(.env 生效);finally 删除该 .env。
- `test_register_recreates_missing_db`:register → 手删 registry.db → register 另一 path → rc 0,两行都在新库里。
- `test_register_url_hint`:env_extra 给 `STATIC_SITE_PUBLIC_URL=https://3001.gohome.bhxch.moe`、`STATIC_SITE_AGENT_URL=http://127.0.0.1:3001` → stdout 含 `https://3001.gohome.bhxch.moe/<path>/` 与 `http://127.0.0.1:3001/<path>/`。

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --no-project python tests/test_publish.py`
Expected: FAIL(找不到 publish.sh / 参数错误等,非断言通过)

- [ ] **Step 3: 实现 `bin/publish.sh` 与 `bin/publish.py`**

`publish.sh`(约 6 行,前述接口);`publish.py` 按Interfaces 的函数签名实现,argparse 子命令先只挂 `register`。错误信息文案以 Interfaces 中反引号内子串为准。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --no-project python tests/test_publish.py`
Expected: PASS,输出全绿

- [ ] **Step 5: Commit**

```bash
git add docs/skills/static-site-publish/bin/ tests/test_publish.py
git commit -m "feat: publish 脚本 register 子命令(env 解析/slug 校验/IMMEDIATE 事务)"
```

---

### Task 2: update / unregister / list 子命令

**Files:**
- Modify: `docs/skills/static-site-publish/bin/publish.py`
- Test: `tests/test_publish.py`(追加)

**Interfaces:**
- Consumes: Task 1 的 `connect_db` / `now_iso` / `resolve_root` / 错误处理约定。
- Produces:
  - `publish.sh update <path> [--title T] [--project P]` — 至少给一项,否则 rc 1 且 stderr 含 `至少指定`;成功必刷 `updated_at=now`;path 不存在 rc 1 stderr 含 `不存在`。
  - `publish.sh unregister <path>` — 删行;成功 stdout 含提示"页面目录需自行删除"(含 root 下的目录路径);path 不存在 rc 1。
  - `publish.sh list [--project P] [--json]` — 按 `updated_at DESC`;`--json` 输出 JSON 数组,元素键恰为 `path,title,project,created_at,updated_at`;默认人类可读表格;**db 不存在时视为空列表 rc 0**。

- [ ] **Step 1: 追加失败测试**

- `test_update_ok`:register 后 update `--title 新标题` → rc 0;db 中 title 变、project 不变、updated_at >= created_at(字符串比较即可,UTC 同构);只给 `--project` 同理。
- `test_update_requires_field`:两项都不给 → rc 1,stderr 含 `至少指定`。
- `test_update_missing_path` → rc 1,stderr 含 `不存在`。
- `test_unregister_ok`:unregister → rc 0,行消失;再 unregister → rc 1。
- `test_list_json_and_filter`:注册 a、b、c(project 混合);直接 sqlite3 改三者 updated_at 为互不相同定值 → `list --json` 解析为数组,顺序正确、键名精确匹配;`list --project demo` 只剩 demo 的;`list`(无 db 的新 root)→ rc 0 且 `--json` 输出 `[]`。

- [ ] **Step 2: 运行确认失败** — Run 同 Task 1,Expected: FAIL
- [ ] **Step 3: 实现** — publish.py 追加三个子命令与 list 渲染
- [ ] **Step 4: 运行确认通过** — Expected: PASS
- [ ] **Step 5: Commit**

```bash
git add docs/skills/static-site-publish/bin/publish.py tests/test_publish.py
git commit -m "feat: publish 增加 update/unregister/list 子命令"
```

---

### Task 3: 并发测试

**Files:**
- Test: `tests/test_publish.py`(追加)

**Interfaces:**
- Consumes: Task 1/2 完成的 `publish.sh register`。
- Produces: 无(验收性测试)

- [ ] **Step 1: 追加失败(先行断言现状)测试**

- `test_register_concurrency_same_path`:8 个 `subprocess.Popen` 同时 register 同一 path(先各自 `time.sleep` 齐步再放行由 Popen 并发天然形成)→ 恰好 1 个 rc 0,其余 7 个 rc 1 且 stderr 含 `已存在`;直接查 db 恰一行。
- `test_register_concurrency_different_paths`:8 进程各注册不同 path → **8 个全部 rc 0**(防过度串行/busy 失败);db 8 行。

- [ ] **Step 2: 运行确认结果** — Run 同前。Expected: 两用例 PASS(BEGIN IMMEDIATE 已在 Task 1 落实;若 FAIL 则回到 Task 1 修事务实现,不许在测试里放水)
- [ ] **Step 3: Commit**

```bash
git add tests/test_publish.py
git commit -m "test: register 并发抢注与异名并发覆盖"
```

---

### Task 4: vendor sql.js

**Files:**
- Create: `vendor/sqljs/sql-wasm.js`、`vendor/sqljs/sql-wasm.wasm`

**Interfaces:**
- Consumes: 无
- Produces: `vendor/sqljs/sql-wasm.js`(全局 `initSqlJs`)+ `sql-wasm.wasm`;Task 6 首页经 `locateFile: f => 'vendor/sqljs/' + f` 加载。

- [ ] **Step 1: 下载入库**

```bash
VER=$(npm -s view sql.js version)
mkdir -p vendor/sqljs
curl -fsSL -o vendor/sqljs/sql-wasm.js "https://cdn.jsdelivr.net/npm/sql.js@$VER/dist/sql-wasm.js"
curl -fsSL -o vendor/sqljs/sql-wasm.wasm "https://cdn.jsdelivr.net/npm/sql.js@$VER/dist/sql-wasm.wasm"
echo "sql.js @$VER" > vendor/sqljs/VERSION
```

- [ ] **Step 2: 验证产物** — `head -c4 vendor/sqljs/sql-wasm.wasm | od -An -tx1` 输出 `00 61 73 6d`;`grep -c initSqlJs vendor/sqljs/sql-wasm.js` ≥ 1;两文件均 > 100KB。
- [ ] **Step 3: Commit**

```bash
git add vendor/sqljs/
git commit -m "feat: vendor sql.js@$VER(wasm 解析 registry.db 用)"
```

---

### Task 5: deploy/nginx.conf

**Files:**
- Create: `deploy/nginx.conf`

**Interfaces:**
- Consumes: 无
- Produces: 带 `__WEBROOT__` 占位符的 conf.d 级 server 块(监听 3001),Task 6 测试与两套部署指导都以替换后的副本使用。内容逐字如下:

```nginx
server {
    listen 3001;
    root __WEBROOT__;
    index index.html;

    location ~ /\. { deny all; }

    location = /registry.db {
        add_header Cache-Control "public, max-age=86400";
    }

    location ~* \.wasm$ {
        add_header Cache-Control "public, max-age=604800, immutable";
    }

    location / {
        try_files $uri $uri/ =404;
    }
}
```

- [ ] **Step 1: 写入文件**(内容即上块)
- [ ] **Step 2: 语法验证(容器内,不起服务)**

```bash
TMP=$(mktemp -d) && sed "s|__WEBROOT__|/usr/share/nginx/html|g" deploy/nginx.conf > "$TMP/default.conf"
podman run --rm -v "$TMP/default.conf:/etc/nginx/conf.d/default.conf:ro" \
  docker.io/library/nginx:alpine nginx -t && rm -rf "$TMP"
```

Expected: `syntax is ok` / `test is successful`

- [ ] **Step 3: Commit**

```bash
git add deploy/nginx.conf
git commit -m "feat: nginx 站点配置(db 缓存头/wasm immutable/dotfile 拒绝)"
```

---

### Task 6: 首页 index.html + HTTP 集成测试

**Files:**
- Create: `index.html`
- Test: `tests/test_http.sh`

**Interfaces:**
- Consumes: Task 4 vendor、Task 5 conf、Task 1 `publish.sh register`。
- Produces: 首页行为(Task 7 冒烟按此验收):
  1. `fetch('registry.db')` 默认缓存模式;非 200 响应或 sql.js 解析异常 → 列表区显示 `暂无托管页面`(404 时)或 `数据解析失败,请点刷新重试`(解析失败时),不白屏;`<noscript>` 提示需启用 JS。
  2. 渲染列表按 `updated_at` 倒序,每行:标题(链接 `/<path>/`)、path、项目名、创建、修改时间。
  3. "刷新数据"按钮:`fetch('registry.db?t=' + Date.now())` 强拉;成功重渲染并 `localStorage['registryFetchedAt'] = new Date().toISOString()`。
  4. 页脚固定显示:`数据拉取于 <localStorage 值>`;无记录时 `浏览器缓存(未知拉取时间)`。
  5. sql.js 初始化:`initSqlJs({ locateFile: f => 'vendor/sqljs/' + f })`;纯 HTML/CSS/JS 单文件,无框架无 CDN。

- [ ] **Step 1: 写失败测试 `tests/test_http.sh`**(bash,`set -euo pipefail`,trap 清理容器与临时目录)

流程:`mktemp -d` 建临时站点目录 → 拷 `index.html vendor/` → sed 替换 conf 到临时文件 → `STATIC_SITE_ROOT=<临时目录>` 经 publish.sh 注册 `smoke-test`(标题含"冒烟") → `podman run -d --name static-site-test -p ${STATIC_HTTP_TEST_PORT:-13001}:80 -v <临时目录>:/usr/share/nginx/html:ro -v <conf>:/etc/nginx/conf.d/default.conf:ro docker.io/library/nginx:alpine` → 轮询就绪后逐项断言(curl `-s -o /dev/null -w '%{http_code}'`):

| 断言 | 期望 |
|---|---|
| `GET /` | 200,且 body 含 `registry.db` |
| `GET /registry.db` 响应头 | `cache-control: public, max-age=86400` |
| `GET /smoke-test/` | 200,body 含 `冒烟` |
| `GET /.git/config` | 403 |
| `GET /no-such-path` | 404 |

另起第二个容器(不同端口,如 13002,root 只含 index.html+vendor、**无 db**)断言 `GET /` 仍 200(无 db 时站点本身可服务,JS 降级由 Task 7 冒烟覆盖)。

- [ ] **Step 2: 运行确认失败**(index.html 不存在) — Run: `bash tests/test_http.sh`
- [ ] **Step 3: 实现 `index.html`**(行为按 Interfaces 1–5;布局:顶部标题 + 刷新按钮、列表表格、页脚时间;内联 CSS,深浅色随系统 `prefers-color-scheme` 一档即可)
- [ ] **Step 4: 运行确认通过** — Run: `bash tests/test_http.sh` Expected: 全部断言通过,容器已清理
- [ ] **Step 5: Commit**

```bash
git add index.html tests/test_http.sh
git commit -m "feat: 首页 sql.js 渲染+手动刷新;HTTP 集成测试(podman 容器)"
```

---

### Task 7: skill 包 + 安装 + 端到端冒烟

**Files:**
- Create: `docs/skills/static-site-publish/SKILL.md`
- Create: `docs/skills/static-site-publish/.env.example`
- Create: `~/.claude/skills/static-site-publish/`(安装,不入库)

**Interfaces:**
- Consumes: Task 1–6 全部产物。
- Produces: 可用 skill(安装于 `~/.claude/skills/static-site-publish/`,含使用者 `.env`)。

- [ ] **Step 1: 写 SKILL.md**,内容要点逐字落实(YAML frontmatter:`name: static-site-publish`;description 覆盖触发场景:发布/更新/下线静态页面到静态目录站点、查询站点已发布页面):

正文七节(设计文档 skill 一节):
1. **读配置**:先查 shell env;无则 `set -a; . ~/.claude/skills/static-site-publish/.env; set +a`;三变量含义(`STATIC_SITE_ROOT`/`STATIC_SITE_PUBLIC_URL`/`STATIC_SITE_AGENT_URL`)。
2. **定位**:脚本 = 本 skill 目录 `bin/publish.sh`;发布目标 = `$STATIC_SITE_ROOT`。
3. **发布**:① `mkdir -p $STATIC_SITE_ROOT/<path>` 并写 `index.html`(附最小模板:charset、viewport、`<title>`、基本排版)→ ② `bin/publish.sh register <path> --title T --project P` → 冲突则**先删刚写的目录**再换 path;发布前先 `list --json` 查重避免重复建设。
4. **更新/下线**:改文件后 `update`(必刷 updated_at,可同步标题/项目);下线 `unregister` + `rm -rf` 页面目录。
5. **查询**:`list [--project P] [--json]`。
6. **URL**:给人 `STATIC_SITE_PUBLIC_URL/<path>/`,agent 自抓 `STATIC_SITE_AGENT_URL/<path>/`。
7. **红线**:不得直接 sqlite3/SQL 操作 registry.db;产物文件只进 `$STATIC_SITE_ROOT`,绝不写入 skill 目录;脚本与 skill 不做 git 操作。

附最小页面模板(H1 标题、一段说明、生成时间戳;纯 HTML)。

- [ ] **Step 2: 写 `.env.example`**(三行 KEY=VALUE + 注释说明各变量用途)
- [ ] **Step 3: 安装**

```bash
rm -rf ~/.claude/skills/static-site-publish
cp -r docs/skills/static-site-publish ~/.claude/skills/
cp ~/.claude/skills/static-site-publish/.env.example ~/.claude/skills/static-site-publish/.env
```

然后按设计文档"配置"一节的**本机预期值**填入 `.env`(`STATIC_SITE_ROOT=/share/rw/repo/server/static`、`STATIC_SITE_PUBLIC_URL=https://3001.gohome.bhxch.moe`、`STATIC_SITE_AGENT_URL=http://127.0.0.1:3001`;预填后明确告知使用者可改)。
- [ ] **Step 4: agent-browser 冒烟**(经 Task 6 同款临时容器,场景:)
  - A:有 db 的站点 → 首页列出 smoke-test 行,标题链接指向 `/smoke-test/`;
  - B:点"刷新数据" → 列表仍在,页脚出现/更新"数据拉取于";再次点击时间变化;
  - C:无 db 站点(Task 6 第二容器的 root)→ 显示"暂无托管页面";
  - D(解析失败降级):把临时 root 的 registry.db 换成垃圾字节 → 点刷新 → 显示"数据解析失败,请点刷新重试",不白屏。
  - 截图留存,退出浏览器。
- [ ] **Step 5: 全量回归** — Run: `uv run --no-project python tests/test_publish.py && bash tests/test_http.sh` Expected: 全 PASS
- [ ] **Step 6: Commit**

```bash
git add docs/skills/static-site-publish/
git commit -m "feat: static-site-publish skill(SKILL.md/.env.example)"
```

---

### Task 8: 两套部署指导

**Files:**
- Create: `deploy/DEPLOY-nginx.md`
- Create: `deploy/DEPLOY-podman.md`

**Interfaces:**
- Consumes: Task 5 `deploy/nginx.conf`(`__WEBROOT__` 占位符)。
- Produces: 面向部署执行者(root agent / 本机使用者)的分步指导,逐条可照抄;真实部署与验证由执行者按指导完成,不在本计划内。

- [ ] **Step 1: 写 `deploy/DEPLOY-nginx.md`**,正文逐字:

```markdown
# 系统 nginx 部署(需 root,可交给有 root 权限的 agent 逐条执行)

ROOT=/share/rw/repo/server/static   # 站点目录;若迁移请替换

1. 权限(一次配置,新发布页面自动可读):
   chmod -R o+rX "$ROOT"
   setfacl -d -m o::rX "$ROOT"

2. 安装 conf(__WEBROOT__ 替换为实际路径):
   sed "s|__WEBROOT__|$ROOT|g" "$ROOT/deploy/nginx.conf" > /etc/nginx/conf.d/static-site.conf
   (标准 nginx 安装的主配置已含 include /etc/nginx/conf.d/*.conf;)

3. 语法检查并启动(本机 nginx 已装未运行):
   nginx -t && systemctl enable --now nginx

4. 验证:
   curl -sI http://127.0.0.1:3001/registry.db | grep -i cache-control    # 期望 public, max-age=86400
   curl -s http://127.0.0.1:3001/ | grep -o registry.db                   # 期望命中(首页 HTML)
   curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3001/.git/config   # 期望 403
```

- [ ] **Step 2: 写 `deploy/DEPLOY-podman.md`**,正文逐字:

```markdown
# podman 部署(无需 root)

ROOT=/share/rw/repo/server/static

1. 生成容器内 conf(__WEBROOT__ 替换为容器内固定路径):
   mkdir -p "$HOME/.config/static-site-podman"
   sed "s|__WEBROOT__|/usr/share/nginx/html|g" "$ROOT/deploy/nginx.conf" \
     > "$HOME/.config/static-site-podman/default.conf"

2. 启动(rootless 绑 3001 无需特权):
   podman run -d --name static-site --replace -p 3001:80 \
     -v "$ROOT:/usr/share/nginx/html:ro" \
     -v "$HOME/.config/static-site-podman/default.conf:/etc/nginx/conf.d/default.conf:ro" \
     docker.io/library/nginx:alpine

3. 验证(与系统 nginx 版相同的四条 curl,http://127.0.0.1:3001/...)。

4. 开机自启(可选,quadlet 用户级 systemd):写入 ~/.config/containers/systemd/static-site.container
   [Container]
   Image=docker.io/library/nginx:alpine
   PublishPort=3001:80
   Volume=/share/rw/repo/server/static:/usr/share/nginx/html:ro
   Volume=%h/.config/static-site-podman/default.conf:/etc/nginx/conf.d/default.conf:ro

   [Service]
   Restart=on-failure

   [Install]
   WantedBy=default.target

   systemctl --user daemon-reload && systemctl --user start static-site
   开机即起(免登录)需:loginctl enable-linger $USER

注意:系统 nginx 与本容器二选一占用 3001;用 quadlet 后不要再 podman run 手动起同名容器。
```

- [ ] **Step 3: 一致性核对** — 两份指导中的容器参数/端口/验证命令与 `tests/test_http.sh`(Task 6)、`deploy/nginx.conf` 完全一致(占位符、挂载路径、`-p 3001:80`、四条验证)。
- [ ] **Step 4: Commit**

```bash
git add deploy/
git commit -m "docs: 系统nginx与podman两套部署指导"
```
