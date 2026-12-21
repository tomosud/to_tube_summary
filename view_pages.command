#!/bin/sh
# macOS 用（Windows の view_pages.bat にあたる）。生成済みページの一覧をブラウザで開く
. "$(dirname "$0")/mac_common.sh"
exec "$PY" serve_pages.py --open ""
