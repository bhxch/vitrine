#!/usr/bin/env python3
"""静态目录站点发布脚本。纯标准库;由同目录 publish.sh 经 uv run 调起。

配置读取顺序:shell env 优先,脚本同目录 .env 兜底(不覆盖已存在的 shell env)。
退出码:0 成功;1 业务失败(冲突 / slug 非法);2 配置错误(STATIC_SITE_ROOT 未配置)。
"""

import argparse
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

RESERVED = ("index", "vendor", "deploy", "docs", "assets")
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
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
    """解析脚本同目录 .env 写入 os.environ;不覆盖已存在的 shell env。

    容忍:空行、# 注释、可选 export 前缀、值两侧成对引号(剥离)。
    """
    env_file = script_dir() / ".env"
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
            "错误:STATIC_SITE_ROOT 未配置(shell env 或脚本同目录 .env 均未设置)",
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
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
