#!/bin/sh
# macOS 用の .command から読み込む共通処理（Windows の各 .bat の前半にあたる）
cd "$(dirname "$0")" || exit 1
# Finder から起動すると PATH に ~/.local/bin が無いことがある（keyvault・uv の場所）
export PATH="$HOME/.local/bin:$PATH"
PY=".venv/bin/python"
if [ ! -x "$PY" ]; then
    echo "[ERROR] Python の環境がありません。先に setup.command を実行してください。"
    exit 1
fi
