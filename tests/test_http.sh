#!/usr/bin/env bash
# Task 6 HTTP 集成测试:podman 起 nginx:alpine,逐项断言站点行为。
#   主容器端口 ${STATIC_HTTP_TEST_PORT:-13001};无 db 容器固定 13002(裁决 R3)。
# 前置:index.html、vendor/sqljs、deploy/nginx.conf、publish.sh register。
# 用法:bash tests/test_http.sh
set -euo pipefail

REPO=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PUBLISH="$REPO/docs/skills/static-site-publish/bin/publish.sh"
CONF_SRC="$REPO/deploy/nginx.conf"
IMAGE="docker.io/library/nginx:alpine"
NAME_MAIN="static-site-test"
NAME_NODB="static-site-test-nodb"
PORT="${STATIC_HTTP_TEST_PORT:-13001}"
NO_DB_PORT=13002

TMP=$(mktemp -d)
SITE="$TMP/site"
SITE_NODB="$TMP/site-nodb"
CONF="$TMP/default.conf"

cleanup() {
  podman rm -f "$NAME_MAIN" "$NAME_NODB" >/dev/null 2>&1 || true
  rm -rf "$TMP"
}
trap cleanup EXIT INT TERM

fail() { echo "FAIL: $*" >&2; exit 1; }
pass() { echo "PASS: $*"; }

if [ "$PORT" = "$NO_DB_PORT" ]; then
  fail "STATIC_HTTP_TEST_PORT=$PORT 与无 db 容器端口 $NO_DB_PORT 撞车,请换端口"
fi

# ---- 准备两个站点目录:主站点(index+vendor+db+页面);无 db 站点(index+vendor)----
mkdir -p "$SITE" "$SITE_NODB"
if [ -f "$REPO/index.html" ]; then
  cp "$REPO/index.html" "$SITE/"
  cp "$REPO/index.html" "$SITE_NODB/"
fi
cp -r "$REPO/vendor" "$SITE/"
cp -r "$REPO/vendor" "$SITE_NODB/"

# 生产 conf 监听 3001;容器内映射目标是 80,测试副本把 listen 改成 80
sed -e 's|__WEBROOT__|/usr/share/nginx/html|g' \
    -e 's/listen 3001/listen 80/' "$CONF_SRC" > "$CONF"

# ---- 经 publish.sh 注册 smoke-test(标题含"冒烟"),自动建 registry.db ----
STATIC_SITE_ROOT="$SITE" "$PUBLISH" register smoke-test \
  --title "冒烟测试页" --project "static-site-publish" >/dev/null
[ -f "$SITE/registry.db" ] || fail "publish.sh register 未生成 registry.db"
# register 只写库;页面目录由本测试补上,使 GET /smoke-test/ 可 200
mkdir -p "$SITE/smoke-test"
printf '<!doctype html><meta charset="utf-8"><title>冒烟测试页</title><h1>冒烟测试页</h1>\n' \
  > "$SITE/smoke-test/index.html"
# 本机 umask 027 会把拷出的文件压成 640/750,nginx:alpine 的 worker 用户
# (nginx,非 root)读不到 → 403;统一放开读权限与目录遍历
chmod -R a+rX "$SITE" "$SITE_NODB"

# ---- 起两个容器(先清掉可能残留的同名容器)----
podman rm -f "$NAME_MAIN" "$NAME_NODB" >/dev/null 2>&1 || true
podman run -d --name "$NAME_MAIN" --security-opt label=disable \
  -p "${PORT}:80" \
  -v "$SITE:/usr/share/nginx/html:ro" \
  -v "$CONF:/etc/nginx/conf.d/default.conf:ro" \
  "$IMAGE" >/dev/null
podman run -d --name "$NAME_NODB" --security-opt label=disable \
  -p "${NO_DB_PORT}:80" \
  -v "$SITE_NODB:/usr/share/nginx/html:ro" \
  -v "$CONF:/etc/nginx/conf.d/default.conf:ro" \
  "$IMAGE" >/dev/null

BASE="http://127.0.0.1:${PORT}"
BASE_NODB="http://127.0.0.1:${NO_DB_PORT}"

wait_up() {
  # 连续 3 次 200 才算就绪:容器启动初期偶发瞬时非 200/空响应,单次 200 不可靠
  local url="$1" name="$2" i j code ok
  for i in $(seq 1 60); do
    ok=0
    for j in 1 2 3; do
      code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 2 "$url" 2>/dev/null)
      if [ "$code" = "200" ]; then ok=$((ok + 1)); sleep 0.1; else ok=0; break; fi
    done
    [ "$ok" = 3 ] && return 0
    sleep 0.5
  done
  podman logs "$name" >&2 || true
  fail "容器 $name 就绪超时($url)"
}
wait_up "$BASE/" "$NAME_MAIN"
wait_up "$BASE_NODB/" "$NAME_NODB"

# ---- 断言 ----
assert_status() {
  local desc="$1" url="$2" expect="$3" got
  got=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url")
  [ "$got" = "$expect" ] || fail "$desc:期望 $expect 实得 $got"
  pass "$desc → $got"
}
assert_body() {
  local desc="$1" url="$2" needle="$3" body
  # 不用 curl|grep -q:pipefail 下 grep -q 提前退出会让 curl 吃 SIGPIPE(23),
  # 管道被误判失败;先取 body 再对 herestring 匹配
  body=$(curl -s --max-time 5 "$url") || fail "$desc:请求失败"
  grep -q -- "$needle" <<<"$body" \
    || fail "$desc:body 未含「$needle」"
  pass "$desc body 含「$needle」"
}

assert_status "GET /"             "$BASE/"             200
assert_body   "GET /"             "$BASE/"             "registry.db"
assert_status "GET /registry.db"  "$BASE/registry.db"  200

hdr=$(curl -s -D - -o /dev/null --max-time 5 "$BASE/registry.db" | tr -d '\r' \
      | grep -i '^cache-control:' || true)
[ "$hdr" = "Cache-Control: public, max-age=86400" ] \
  || fail "GET /registry.db 缓存头不符:got=[$hdr]"
pass "GET /registry.db 缓存头 = public, max-age=86400"

assert_status "GET /vendor/sqljs/sql-wasm.wasm" \
  "$BASE/vendor/sqljs/sql-wasm.wasm" 200

hdr=$(curl -s -D - -o /dev/null --max-time 5 "$BASE/vendor/sqljs/sql-wasm.wasm" | tr -d '\r' \
      | grep -i '^cache-control:' || true)
[ "$hdr" = "Cache-Control: public, max-age=604800, immutable" ] \
  || fail "GET /vendor/sqljs/sql-wasm.wasm 缓存头不符:got=[$hdr]"
pass "GET /vendor/sqljs/sql-wasm.wasm 缓存头 = public, max-age=604800, immutable"

assert_status "GET /smoke-test/"  "$BASE/smoke-test/"  200
assert_body   "GET /smoke-test/"  "$BASE/smoke-test/"  "冒烟"
assert_status "GET /.git/config"  "$BASE/.git/config"  403
assert_status "GET /no-such-path" "$BASE/no-such-path" 404

assert_status "无 db 容器 GET /"   "$BASE_NODB/"        200

echo "== 全部断言通过(端口 $PORT 主 / $NO_DB_PORT 无 db),容器与临时目录已清理 =="
