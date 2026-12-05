#!/usr/bin/env python3
"""publish 脚本测试(register 部分,Task 1)。

纯标准库,直接运行:uv run --no-project python tests/test_publish.py
断言用 assert;失败打印场景名,存在失败则最终 sys.exit(1)。
所有调用均为 CLI 黑盒(subprocess 跑 publish.sh),不经 import。
"""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC_BIN = REPO / "docs" / "skills" / "static-site-publish" / "bin"
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def fresh_bin(tmp: Path) -> Path:
    """把 docs/skills/static-site-publish/bin 拷到 tmp/bin,返回 tmp/bin/publish.sh。
    所有配置相关测试都用副本,避免读到源仓库的同目录 .env。"""
    dst = tmp / "bin"
    shutil.copytree(SRC_BIN, dst)
    publish = dst / "publish.sh"
    publish.chmod(0o755)
    return publish


def run(publish: Path, args: list[str], *, root=None, env_extra=None) -> subprocess.CompletedProcess:
    """env 继承当前环境但剔除所有 STATIC_SITE_*;root → STATIC_SITE_ROOT=str(root)。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("STATIC_SITE_")}
    if root is not None:
        env["STATIC_SITE_ROOT"] = str(root)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [str(publish), *args], capture_output=True, text=True, env=env
    )


def register_args(path: str) -> list[str]:
    return ["register", path, "--title", "测试标题", "--project", "demo"]


def db_paths(db: Path) -> list[str]:
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT path FROM pages ORDER BY created_at, path").fetchall()
    finally:
        conn.close()
    return [r[0] for r in rows]


def test_register_ok():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        r = run(publish, register_args("answer-about-agent"), root=root)
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        assert "已注册: answer-about-agent" in r.stdout, f"stdout={r.stdout!r}"
        db = root / "registry.db"
        assert db.is_file(), "registry.db 未生成"
        conn = sqlite3.connect(db)
        try:
            rows = conn.execute(
                "SELECT path, title, project, created_at, updated_at FROM pages"
            ).fetchall()
        finally:
            conn.close()
        assert len(rows) == 1, f"期望一行,实得 {len(rows)}"
        path, title, project, created_at, updated_at = rows[0]
        assert path == "answer-about-agent"
        assert title == "测试标题"
        assert project == "demo"
        assert created_at == updated_at, f"created_at={created_at} != updated_at={updated_at}"
        assert TS_RE.fullmatch(created_at), f"created_at 格式不对: {created_at}"
        assert TS_RE.fullmatch(updated_at), f"updated_at 格式不对: {updated_at}"


def test_register_conflict():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        args = register_args("dup-page")
        r1 = run(publish, args, root=root)
        assert r1.returncode == 0, f"首次注册失败: {r1.stderr}"
        r2 = run(publish, args, root=root)
        assert r2.returncode == 1, f"二次注册 rc={r2.returncode} stderr={r2.stderr}"
        assert "已存在" in r2.stderr, f"stderr={r2.stderr!r}"
        assert db_paths(root / "registry.db") == ["dup-page"], "db 行数异常"


def test_register_invalid_slug():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        for ok_path in ("a1", "answer-about-agent-2"):
            r = run(publish, register_args(ok_path), root=root)
            assert r.returncode == 0, f"合法 path {ok_path} 被拒: {r.stderr}"
        for bad in ("Foo", "a_b", "a/b", "-a", "a-", "index", "docs", "a" * 81):
            r = run(publish, register_args(bad), root=root)
            assert r.returncode == 1, f"path {bad!r} rc={r.returncode} stderr={r.stderr}"
            assert "中连字符" in r.stderr, f"path {bad!r} stderr={r.stderr!r}"


def test_register_missing_root():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)  # 副本 bin 目录无 .env
        r = run(publish, register_args("some-page"))  # env 亦无任何 STATIC_SITE_*
        assert r.returncode == 2, f"rc={r.returncode} stderr={r.stderr}"
        assert "STATIC_SITE_ROOT 未配置" in r.stderr, f"stderr={r.stderr!r}"


def test_config_precedence():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        tmp_a = tmp / "from-env-file"
        tmp_b = tmp / "from-shell"
        env_file = publish.parent / ".env"
        env_file.write_text(
            "# 注释行\n"
            f"STATIC_SITE_ROOT={tmp_a}\n"
            'STATIC_SITE_FAKE="quoted fake value"\n',
            encoding="utf-8",
        )
        try:
            # shell env 优先:db 落 tmpB,tmpA 不产生 db
            r = run(publish, register_args("shell-wins"), root=tmp_b)
            assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
            assert (tmp_b / "registry.db").is_file(), "db 未落在 shell env 指定的目录"
            assert not (tmp_a / "registry.db").exists(), "shell env 未胜出,db 落到了 .env 目录"
            # 不带 shell env:.env 兜底生效,db 落 tmpA
            r2 = run(publish, register_args("env-fallback"))
            assert r2.returncode == 0, f"rc={r.returncode} stderr={r2.stderr}"
            assert db_paths(tmp_a / "registry.db") == ["env-fallback"], ".env 未生效"
        finally:
            env_file.unlink(missing_ok=True)


def test_register_recreates_missing_db():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        r1 = run(publish, register_args("first-page"), root=root)
        assert r1.returncode == 0, r1.stderr
        (root / "registry.db").unlink()
        r2 = run(publish, register_args("second-page"), root=root)
        assert r2.returncode == 0, f"重建库后注册失败: {r2.stderr}"
        # 裁决(方案 A):删库即失数据,断言"重建后继续可用"——新库恰含这一新行
        db = root / "registry.db"
        assert db.is_file(), "registry.db 未重建"
        assert db_paths(db) == ["second-page"], "新库应恰含新注册的一行"
        conn = sqlite3.connect(db)
        try:
            rows = conn.execute(
                "SELECT path, title, project, created_at, updated_at FROM pages"
            ).fetchall()
        finally:
            conn.close()
        assert len(rows) == 1
        path, title, project, created_at, updated_at = rows[0]
        assert (path, title, project) == ("second-page", "测试标题", "demo")
        assert created_at == updated_at
        assert TS_RE.fullmatch(created_at), f"created_at 格式不对: {created_at}"


def test_register_url_hint():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        r = run(
            publish,
            register_args("hinted-page"),
            root=root,
            env_extra={
                "STATIC_SITE_PUBLIC_URL": "https://3001.gohome.bhxch.moe",
                "STATIC_SITE_AGENT_URL": "http://127.0.0.1:3001",
            },
        )
        assert r.returncode == 0, r.stderr
        assert "https://3001.gohome.bhxch.moe/hinted-page/" in r.stdout, f"stdout={r.stdout!r}"
        assert "http://127.0.0.1:3001/hinted-page/" in r.stdout, f"stdout={r.stdout!r}"


def test_register_option_first_order():
    """选项前置的正常调用序:--title/--project 可出现在 path 之前,不受 path 摘取影响。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        r = run(
            publish,
            ["register", "--title", "测试标题", "answer", "--project", "demo"],
            root=root,
        )
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        assert db_paths(root / "registry.db") == ["answer"], f"注册行错误: stdout={r.stdout!r}"


def test_register_dash_path_conflict_rejected():
    """摘出的 path 与 argparse 已解析的位置参数撞车必须报错拒绝,不得静默改写。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        r = run(
            publish,
            ["register", "-a", "extra", "--title", "t", "--project", "p"],
            root=root,
        )
        assert r.returncode != 0, f"撞车未拒绝: rc=0 stdout={r.stdout!r}"
        assert (
            not (root / "registry.db").is_file()
            or db_paths(root / "registry.db") == []
        ), "撞车时不得注册任何行"


TESTS = [
    test_register_ok,
    test_register_conflict,
    test_register_invalid_slug,
    test_register_missing_root,
    test_config_precedence,
    test_register_recreates_missing_db,
    test_register_url_hint,
    test_register_option_first_order,
    test_register_dash_path_conflict_rejected,
]


def main() -> int:
    failed = []
    for fn in TESTS:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as exc:
            print(f"FAIL {fn.__name__}: {exc}")
            failed.append(fn.__name__)
        except Exception as exc:  # 环境/意外错误同样计为该场景失败
            print(f"FAIL {fn.__name__} (异常 {type(exc).__name__}): {exc}")
            failed.append(fn.__name__)
    if failed:
        print(f"\n{len(failed)}/{len(TESTS)} 场景失败: {', '.join(failed)}", file=sys.stderr)
        return 1
    print(f"\n全部 {len(TESTS)} 个场景通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
