#!/bin/sh
# 静态目录站点发布脚本薄壳:转调同目录 publish.py(uv run --no-project,纯标准库)
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec uv run --no-project python "$DIR/publish.py" "$@"
