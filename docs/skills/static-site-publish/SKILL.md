---
name: static-site-publish
description: 发布、更新、下线静态页面到静态目录站点(nginx 纯静态 + SQLite 注册表),并查询站点已发布的页面列表。触发场景:用户要求发布/上线/挂出/更新/修改/下线(移除)一个静态 HTML 页面、把成果页发布到站点目录、查站点上有哪些已发布页面;publish/deploy/update/unregister static page、publish HTML page、list published pages 等中英文关键词均可触发。
---

# static-site-publish:静态目录站点发布

把成品 HTML 页面发布到静态目录站点:页面文件写在站点目录的 `<path>/index.html`,元数据经脚本登记进 `registry.db`(SQLite),站点首页(sql.js)自动列出全部已发布页面。本 skill 不做任何 git 操作,提交由使用者自行管理。

## 1. 读配置

三个变量,先查 shell env(如 `echo "$STATIC_SITE_ROOT"`);任一为空,则加载 skill 目录的 `.env`:

```bash
set -a; . ~/.claude/skills/static-site-publish/.env; set +a
```

| 变量 | 含义 |
|---|---|
| `STATIC_SITE_ROOT` | 站点目录:发布目标,页面与 registry.db 都在这里 |
| `STATIC_SITE_PUBLIC_URL` | 给人看的站点 base URL(回复用户时用它拼链接) |
| `STATIC_SITE_AGENT_URL` | agent 本机直连的 base URL(curl 验证页面可达性时用它) |

三变量缺一不可;`.env` 缺失或未填时,提示使用者参照 `.env.example` 填写后再用。shell env 同名变量优先于 `.env`——因此若 shell 已设置了**部分**变量,不要整文件 `source`(会把缺失变量也覆写成 `.env` 值,破坏优先级),改为只对缺失的变量单独赋值。

## 2. 定位

- 脚本:本 skill 目录的 `bin/publish.sh`,子命令 `register` / `update` / `unregister` / `list`。退出码:0 成功;1 业务失败(path 已存在、path 不存在、slug 非法、update 未给 --title/--project);2 配置错误(STATIC_SITE_ROOT 未配置)与命令行用法错误(argparse)。脚本自动建 root 目录、幂等建库建表,无需 init。
- 发布目标:`$STATIC_SITE_ROOT`。
- path 规则:`^[a-z0-9]+(-[a-z0-9]+)*$`,1–80 字符(小写字母、数字、中连字符,不以连字符开头或结尾);保留字不可用:`index`、`vendor`、`deploy`、`docs`、`assets`。

## 3. 发布

发布前先 `list --json` 查重,避免重复建设;顺序必须是**先写文件后注册**——注册成功即上首页列表,页面文件必须先就位。

```bash
PUBLISH="$HOME/.claude/skills/static-site-publish/bin/publish.sh"

# ① 查重
"$PUBLISH" list --json

# ② 写页面文件
mkdir -p "$STATIC_SITE_ROOT/<path>"    # <path> 为符合上述规则的新 slug
# 把成品 HTML 写入 "$STATIC_SITE_ROOT/<path>/index.html"(最小模板见文末)

# ③ 注册元数据
"$PUBLISH" register <path> --title "页面标题" --project "项目名"
```

- `--title`、`--project` 均必填;配置了两个 URL 时 register 成功会顺带打印拼好的完整链接。
- **`--project` 一般取 agent 当前工作的项目/工作区名**(如 git 仓库名、工作目录名),首页按项目筛选时自然归类;确无明确归属再用 `demo` 等通用名。
- register 报「path 已存在」冲突:**先删除刚写的目录**(`rm -rf "$STATIC_SITE_ROOT/<path>"`)再换一个 path 从 ② 重来。并发下同一 path 被其他 agent 抢注属预期情形。

## 4. 更新 / 下线

- 更新:直接改 `$STATIC_SITE_ROOT/<path>/` 下的文件;标题/项目变了再 `update`——`"$PUBLISH" update <path> --title "新标题"`(`--title` 与 `--project` 至少给一个;update 必刷新 updated_at,首页按更新时间倒序)。
- 下线:`"$PUBLISH" unregister <path>` 后 **`rm -rf "$STATIC_SITE_ROOT/<path>"`**——unregister 只删 db 行不删页面目录,目录须自行删除。

## 5. 查询

```bash
"$PUBLISH" list              # 人类可读表格(按更新时间倒序)
"$PUBLISH" list --json       # JSON 数组,agent 解析用
"$PUBLISH" list --project P  # 仅列某项目的页面
```

## 6. URL

- 给用户的回复:`$STATIC_SITE_PUBLIC_URL/<path>/`(结尾带 `/`)。
- agent 自抓(验证 200):`$STATIC_SITE_AGENT_URL/<path>/`。
- 两者是同一 nginx 入口的两个别名;不要向用户透露 AGENT_URL。

## 7. 红线

1. **不得直接 sqlite3 / 手写 SQL 操作 registry.db**,一律经 `bin/publish.sh`。
2. **产物文件(页面、db)只进 `$STATIC_SITE_ROOT`**,绝不写入 skill 目录(skill 目录只有 SKILL.md、`.env`、`bin/`)。
3. **脚本与 skill 不做任何 git 操作**。

## 最小页面模板

```html
<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>页面标题</title>
<style>
  body { max-width: 60rem; margin: 0 auto; padding: 1.5rem;
         font-family: system-ui, sans-serif; line-height: 1.6; }
</style>
</head>
<body>
<h1>页面标题</h1>
<p>一段说明文字,介绍本页内容。</p>
<p>生成时间:2026-12-05T00:00:00Z</p>
</body>
</html>
```

发布时把标题、说明、时间戳换成实际内容;复杂页面在此基础上扩展,仍为纯静态文件。
