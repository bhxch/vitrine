#!/usr/bin/env python3
"""静态目录站点发布脚本。纯标准库;由同目录 publish.sh 经 uv run 调起。

配置读取顺序:shell env 优先,skill 根目录(bin 的上级).env 兜底(不覆盖已存在的 shell env)。
退出码:0 成功;1 业务失败(path 已存在、path 不存在、slug 非法、update 未给 --title/--project)
与数据库错误;2 配置错误(STATIC_SITE_ROOT 未配置)与命令行用法错误(argparse)。
"""

import argparse
import json
import os
import re
import sqlite3
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

RESERVED = ("index", "vendor", "deploy", "docs", "assets")
SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SLUG_MAX = 80
DB_NAME = "registry.db"
PATH_SUBCOMMANDS = ("register", "update", "unregister")


def pop_leading_path(argv: list[str]) -> tuple[list[str], str | None]:
    """path 类子命令的 path 值可能以单个 '-' 开头(如 -a),argparse 会误当短选项;
    仅摘出此类 token(长选项 --title 等、-h/--help 均不受影响),解析后回填。"""
    if (
        len(argv) >= 2
        and argv[0] in PATH_SUBCOMMANDS
        and argv[1].startswith("-")
        and not argv[1].startswith("--")
        and argv[1] != "-h"
    ):
        return [argv[0], *argv[2:]], argv[1]
    return argv, None


def script_dir() -> Path:
    return Path(__file__).resolve().parent


def load_env() -> None:
    """解析 skill 根目录(bin 的上级)的 .env 写入 os.environ;不覆盖已存在的 shell env。

    容忍:空行、# 注释、可选 export 前缀、值两侧成对引号(剥离)。
    """
    env_file = script_dir().parent / ".env"
    if not env_file.is_file():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def resolve_root() -> Path:
    root = os.environ.get("STATIC_SITE_ROOT")
    if not root:
        print(
            "错误:STATIC_SITE_ROOT 未配置(shell env 或 skill 根目录 .env 均未设置)",
            file=sys.stderr,
        )
        sys.exit(2)
    return Path(root)


def validate_slug(path: str) -> str | None:
    """合法返回 None;非法返回中文错误串(含规则说明与保留字列表)。"""
    if path in RESERVED:
        reason = f"path「{path}」为保留字"
    elif not path or len(path) > SLUG_MAX or not SLUG_RE.fullmatch(path):
        reason = f"path「{path}」格式不合法(长度须为 1–{SLUG_MAX})"
    else:
        return None
    return (
        f"错误:{reason}:path 只能包含小写字母、数字和中连字符"
        f"(且不以连字符开头或结尾),不可使用保留字:{', '.join(RESERVED)}"
    )


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect_db(root: Path) -> sqlite3.Connection:
    """mkdir -p root 后连接 registry.db(缺失则幂等建库建表)。手动事务。"""
    root.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(root / DB_NAME, timeout=5, isolation_level=None)
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS pages("
        "path TEXT PRIMARY KEY, title TEXT NOT NULL, project TEXT NOT NULL, "
        "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    return conn


def cmd_register(args: argparse.Namespace) -> int:
    error = validate_slug(args.path)
    if error:
        print(error, file=sys.stderr)
        return 1
    root = resolve_root()
    conn = connect_db(root)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT 1 FROM pages WHERE path=?", (args.path,)).fetchone()
        if row:
            conn.execute("ROLLBACK")
            print(f"错误:path「{args.path}」已存在,请换一个 path", file=sys.stderr)
            return 1
        ts = now_iso()
        conn.execute(
            "INSERT INTO pages(path, title, project, created_at, updated_at)"
            " VALUES(?, ?, ?, ?, ?)",
            (args.path, args.title, args.project, ts, ts),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
    print(f"已注册: {args.path}")
    public = os.environ.get("STATIC_SITE_PUBLIC_URL")
    agent = os.environ.get("STATIC_SITE_AGENT_URL")
    if public and agent:
        print(f"PUBLIC: {public}/{args.path}/")
        print(f"AGENT: {agent}/{args.path}/")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    if args.title is None and args.project is None:
        print("错误:update 至少指定 --title 与 --project 之一", file=sys.stderr)
        return 1
    root = resolve_root()
    conn = connect_db(root)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT 1 FROM pages WHERE path=?", (args.path,)).fetchone()
        if not row:
            conn.execute("ROLLBACK")
            print(f"错误:path「{args.path}」不存在,无法更新", file=sys.stderr)
            return 1
        sets: list[str] = []
        params: list[str] = []
        if args.title is not None:
            sets.append("title=?")
            params.append(args.title)
        if args.project is not None:
            sets.append("project=?")
            params.append(args.project)
        params.append(now_iso())
        params.append(args.path)
        conn.execute(
            f"UPDATE pages SET {', '.join(sets)}, updated_at=? WHERE path=?", params
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
    print(f"已更新: {args.path}")
    return 0


def cmd_unregister(args: argparse.Namespace) -> int:
    root = resolve_root()
    conn = connect_db(root)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT 1 FROM pages WHERE path=?", (args.path,)).fetchone()
        if not row:
            conn.execute("ROLLBACK")
            print(f"错误:path「{args.path}」不存在,无法注销", file=sys.stderr)
            return 1
        conn.execute("DELETE FROM pages WHERE path=?", (args.path,))
        conn.execute("COMMIT")
    finally:
        conn.close()
    print(f"已注销: {args.path}")
    print(f"页面目录需自行删除: {root / args.path}")
    return 0


def _display_width(text: str) -> int:
    """终端显示宽度:CJK 全角字符计 2,其余计 1。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def cmd_list(args: argparse.Namespace) -> int:
    root = resolve_root()
    rows: list[tuple] = []
    db_file = root / DB_NAME
    if db_file.is_file():  # 裁决:list 不得自动创建 db,仅读已存在的库文件
        conn = sqlite3.connect(db_file, timeout=5, isolation_level=None)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            has_pages = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='pages'"
            ).fetchone()
            if has_pages:  # 库文件存在但尚无表(如 0 字节)同样按空处理
                sql = "SELECT path, title, project, created_at, updated_at FROM pages"
                params: tuple = ()
                if args.project is not None:
                    sql += " WHERE project=?"
                    params = (args.project,)
                rows = conn.execute(
                    sql + " ORDER BY updated_at DESC, path ASC", params
                ).fetchall()
        finally:
            conn.close()
    if args.json:
        keys = ("path", "title", "project", "created_at", "updated_at")
        print(json.dumps([dict(zip(keys, row)) for row in rows], ensure_ascii=False))
        return 0
    if not rows:
        print("无记录")
        return 0
    headers = ("路径", "标题", "项目", "创建时间", "更新时间")
    grid = [headers, *(tuple(str(cell) for cell in row) for row in rows)]
    widths = [max(_display_width(row[i]) for row in grid) for i in range(len(headers))]
    for idx, row in enumerate(grid):
        print("  ".join(_pad(row[i], widths[i]) for i in range(len(headers))).rstrip())
        if idx == 0:
            print("  ".join("-" * w for w in widths))
    return 0


def main(argv: list[str] | None = None) -> int:
    load_env()
    rest, forced_path = pop_leading_path(
        list(sys.argv[1:] if argv is None else argv)
    )
    parser = argparse.ArgumentParser(
        prog="publish", description="静态目录站点发布脚本"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_register = sub.add_parser("register", help="注册一个新页面 path")
    p_register.add_argument(
        "path", nargs="?", default=None, help="页面 path(小写字母/数字/中连字符)"
    )
    p_register.add_argument("--title", required=True, help="页面标题")
    p_register.add_argument("--project", required=True, help="所属项目名")
    p_register.set_defaults(func=cmd_register)

    p_update = sub.add_parser("update", help="更新已注册页面的标题或项目")
    p_update.add_argument("path", nargs="?", default=None, help="已注册的页面 path")
    p_update.add_argument(
        "--title", default=None, help="新标题(与 --project 至少指定一个)"
    )
    p_update.add_argument(
        "--project", default=None, help="新项目名(与 --title 至少指定一个)"
    )
    p_update.set_defaults(func=cmd_update)

    p_unregister = sub.add_parser("unregister", help="注销已注册页面(不删页面目录)")
    p_unregister.add_argument("path", nargs="?", default=None, help="已注册的页面 path")
    p_unregister.set_defaults(func=cmd_unregister)

    p_list = sub.add_parser("list", help="列出已注册页面(按更新时间倒序)")
    p_list.add_argument("--project", default=None, help="仅列出该项目的页面")
    p_list.add_argument("--json", action="store_true", help="输出 JSON 数组")
    p_list.set_defaults(func=cmd_list)

    args = parser.parse_args(rest)
    if "path" in vars(args):
        if args.path is None:
            if forced_path is not None:
                args.path = forced_path
            else:
                parser.error(f"{args.command} 缺少必填参数 <path>")
        elif forced_path is not None:
            parser.error(
                f"参数冲突:{forced_path} 与位置参数 path={args.path} 同时出现,请只给一个 path"
            )
    try:
        return args.func(args)
    except sqlite3.Error as exc:
        print(f"错误:数据库操作失败:{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
