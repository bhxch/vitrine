#!/usr/bin/env python3
"""publish 脚本测试(register/update/unregister/list,Task 1-2;并发场景 Task 3)。

纯标准库,直接运行:uv run --no-project python tests/test_publish.py
断言用 assert;失败打印场景名,存在失败则最终 sys.exit(1)。
所有调用均为 CLI 黑盒(subprocess 跑 publish.sh),不经 import。
"""

import json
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
    """把 docs/skills/static-site-publish/bin 拷到 tmp/skill/bin,返回 tmp/skill/bin/publish.sh。
    布局与安装形态一致:bin 的上级 = skill 根,.env 兜底就在那里(publish.py load_env 找
    script_dir().parent/.env)。所有配置相关测试都用副本,避免读到源仓库的 .env。"""
    dst = tmp / "skill" / "bin"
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


def popen_register(publish: Path, args: list[str], root: Path) -> subprocess.Popen:
    """以 Popen 启动一个 register 进程(env 规则同 run),用于并发场景。"""
    env = {k: v for k, v in os.environ.items() if not k.startswith("STATIC_SITE_")}
    env["STATIC_SITE_ROOT"] = str(root)
    return subprocess.Popen(
        [str(publish), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )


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
        publish = fresh_bin(tmp)  # 副本 skill 根(tmp/skill/)无 .env
        r = run(publish, register_args("some-page"))  # env 亦无任何 STATIC_SITE_*
        assert r.returncode == 2, f"rc={r.returncode} stderr={r.stderr}"
        assert "STATIC_SITE_ROOT 未配置" in r.stderr, f"stderr={r.stderr!r}"


def test_config_precedence():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        tmp_a = tmp / "from-env-file"
        tmp_b = tmp / "from-shell"
        env_file = publish.parent.parent / ".env"  # skill 根 = bin 的上级
        env_file.write_text(
            "# 注释行\n"
            f"STATIC_SITE_ROOT={tmp_a}\n"
            'STATIC_SITE_PUBLIC_URL="https://quoted.example/"\n'
            "STATIC_SITE_AGENT_URL=http://plain.example/\n",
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


def test_register_concurrency_same_path():
    """8 进程并发抢注同一 path:恰好 1 个 rc 0,其余 7 个 rc 1 且报已存在;db 恰一行。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        args = register_args("race-page")
        procs = [popen_register(publish, args, root) for _ in range(8)]
        results = [p.communicate() for p in procs]
        codes = [p.returncode for p in procs]
        winners = [i for i, code in enumerate(codes) if code == 0]
        assert len(winners) == 1, (
            f"期望恰好 1 个成功,实得 {len(winners)}: "
            f"codes={codes} stderrs={[r[1] for r in results]}"
        )
        for i in range(len(results)):
            if i in winners:
                continue
            err = results[i][1]
            assert codes[i] == 1, f"进程 {i} rc={codes[i]}(期望 1)stderr={err!r}"
            assert "已存在" in err, f"进程 {i} stderr={err!r}"
        conn = sqlite3.connect(root / "registry.db")
        try:
            rows = conn.execute("SELECT path FROM pages").fetchall()
        finally:
            conn.close()
        assert len(rows) == 1, f"期望 db 恰一行,实得 {len(rows)}: {rows}"
        assert rows[0][0] == "race-page", f"db 行 path={rows[0][0]!r}"


def test_register_concurrency_different_paths():
    """8 进程并发各注册不同 path:全部 rc 0(防过度串行/busy 失败),db 恰 8 行。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        paths = [f"multi-{i}" for i in range(8)]
        procs = [popen_register(publish, register_args(p), root) for p in paths]
        results = [p.communicate() for p in procs]
        for i, p in enumerate(procs):
            assert p.returncode == 0, (
                f"path {paths[i]} rc={p.returncode} stderr={results[i][1]!r}"
            )
        conn = sqlite3.connect(root / "registry.db")
        try:
            rows = conn.execute("SELECT path FROM pages").fetchall()
        finally:
            conn.close()
        assert len(rows) == 8, f"期望 db 恰 8 行,实得 {len(rows)}: {rows}"
        assert {r[0] for r in rows} == set(paths), f"db 行集合不符: {rows}"


def test_update_leading_dash_path():
    """update 的 path 以单个 - 开头(如 -x):摘取机制把 -x 回填为 path
    (否则 argparse 会 rc 2),随后按"path 不存在"业务失败。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        r = run(publish, ["update", "-x", "--title", "新标题"], root=tmp / "site")
        assert r.returncode == 1, f"rc={r.returncode} stderr={r.stderr}"
        assert "不存在" in r.stderr, f"stderr={r.stderr!r}"


def test_unregister_leading_dash_path():
    """unregister 的 path 以单个 - 开头:同样回填成功并按"path 不存在"拒绝。"""
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        r = run(publish, ["unregister", "-x"], root=tmp / "site")
        assert r.returncode == 1, f"rc={r.returncode} stderr={r.stderr}"
        assert "不存在" in r.stderr, f"stderr={r.stderr!r}"


def test_update_ok():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        assert run(publish, register_args("upd-page"), root=root).returncode == 0
        r = run(publish, ["update", "upd-page", "--title", "新标题"], root=root)
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        conn = sqlite3.connect(root / "registry.db")
        try:
            row = conn.execute(
                "SELECT title, project, created_at, updated_at FROM pages"
                " WHERE path='upd-page'"
            ).fetchone()
        finally:
            conn.close()
        assert row is not None, "更新后行丢失"
        title, project, created_at, updated_at = row
        assert title == "新标题", f"title={title!r}"
        assert project == "demo", f"project 不应被改动: {project!r}"
        assert updated_at >= created_at, (
            f"updated_at={updated_at} < created_at={created_at}"
        )
        assert TS_RE.fullmatch(updated_at), f"updated_at 格式不对: {updated_at}"
        # 只给 --project 同理:title 不动,project 变,updated_at 刷新
        r2 = run(publish, ["update", "upd-page", "--project", "web"], root=root)
        assert r2.returncode == 0, f"rc={r2.returncode} stderr={r2.stderr}"
        conn = sqlite3.connect(root / "registry.db")
        try:
            row2 = conn.execute(
                "SELECT title, project, created_at, updated_at FROM pages"
                " WHERE path='upd-page'"
            ).fetchone()
        finally:
            conn.close()
        title2, project2, created_at2, updated_at2 = row2
        assert title2 == "新标题", f"title 不应被改动: {title2!r}"
        assert project2 == "web", f"project={project2!r}"
        assert updated_at2 >= created_at2, (
            f"updated_at={updated_at2} < created_at={created_at2}"
        )


def test_update_requires_field():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        assert run(publish, register_args("need-field"), root=root).returncode == 0
        r = run(publish, ["update", "need-field"], root=root)
        assert r.returncode == 1, f"rc={r.returncode} stderr={r.stderr}"
        assert "至少指定" in r.stderr, f"stderr={r.stderr!r}"
        assert db_paths(root / "registry.db") == ["need-field"], "拒绝时不得改库"


def test_update_missing_path():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        assert run(publish, register_args("real-page"), root=root).returncode == 0
        r = run(publish, ["update", "ghost-page", "--title", "t"], root=root)
        assert r.returncode == 1, f"rc={r.returncode} stderr={r.stderr}"
        assert "不存在" in r.stderr, f"stderr={r.stderr!r}"
        assert db_paths(root / "registry.db") == ["real-page"], "不存在时不得改库"


def test_unregister_ok():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        assert run(publish, register_args("bye-page"), root=root).returncode == 0
        r = run(publish, ["unregister", "bye-page"], root=root)
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        assert "页面目录需自行删除" in r.stdout, f"stdout={r.stdout!r}"
        assert str(root / "bye-page") in r.stdout, f"stdout 应含目录路径: {r.stdout!r}"
        assert db_paths(root / "registry.db") == [], "行未删除"
        r2 = run(publish, ["unregister", "bye-page"], root=root)
        assert r2.returncode == 1, f"二次注销 rc={r2.returncode} stderr={r2.stderr}"
        assert "不存在" in r2.stderr, f"stderr={r2.stderr!r}"


def test_list_json_and_filter():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        publish = fresh_bin(tmp)
        root = tmp / "site"
        for path_, project in (("pa", "demo"), ("pb", "web"), ("pc", "demo")):
            args = ["register", path_, "--title", f"{path_} 标题", "--project", project]
            assert run(publish, args, root=root).returncode == 0, path_
        # 直接改 updated_at 为互不相同定值:pa 最新,pc 最旧
        conn = sqlite3.connect(root / "registry.db")
        try:
            for path_, ts in (
                ("pa", "2026-01-03T00:00:00Z"),
                ("pb", "2026-01-02T00:00:00Z"),
                ("pc", "2026-01-01T00:00:00Z"),
            ):
                conn.execute("UPDATE pages SET updated_at=? WHERE path=?", (ts, path_))
            conn.commit()
        finally:
            conn.close()
        r = run(publish, ["list", "--json"], root=root)
        assert r.returncode == 0, f"rc={r.returncode} stderr={r.stderr}"
        data = json.loads(r.stdout)
        assert isinstance(data, list) and len(data) == 3, f"json={r.stdout!r}"
        assert [e["path"] for e in data] == ["pa", "pb", "pc"], f"顺序错误: {data}"
        assert data[0]["updated_at"] == "2026-01-03T00:00:00Z", f"updated_at={data[0]!r}"
        for e in data:
            assert list(e.keys()) == [
                "path", "title", "project", "created_at", "updated_at",
            ], f"键不精确: {list(e.keys())}"
        r2 = run(publish, ["list", "--project", "demo", "--json"], root=root)
        assert r2.returncode == 0, f"rc={r2.returncode} stderr={r2.stderr}"
        demo = json.loads(r2.stdout)
        assert [e["path"] for e in demo] == ["pa", "pc"], f"过滤错误: {demo}"
        # 默认人类可读表:rc 0 且含所有 path
        r3 = run(publish, ["list"], root=root)
        assert r3.returncode == 0, f"rc={r3.returncode} stderr={r3.stderr}"
        for path_ in ("pa", "pb", "pc"):
            assert path_ in r3.stdout, f"表格缺 {path_}: {r3.stdout!r}"
        # 无 db 的新 root:rc 0,--json 输出 [],且不得自动创建 db(裁决 R2)
        empty_root = tmp / "empty"
        r4 = run(publish, ["list", "--json"], root=empty_root)
        assert r4.returncode == 0, f"rc={r4.returncode} stderr={r4.stderr}"
        assert json.loads(r4.stdout) == [], f"应为空数组: {r4.stdout!r}"
        assert not (empty_root / "registry.db").exists(), "list 不得自动创建 db"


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
    test_register_concurrency_same_path,
    test_register_concurrency_different_paths,
    test_update_ok,
    test_update_requires_field,
    test_update_missing_path,
    test_unregister_ok,
    test_update_leading_dash_path,
    test_unregister_leading_dash_path,
    test_list_json_and_filter,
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
