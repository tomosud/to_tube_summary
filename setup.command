#!/bin/sh
# macOS 用のセットアップ（Windows の setup.bat にあたる）。仮想環境を作り直して必要なパッケージを入れる
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:$PATH"
echo "仮想環境をセットアップします..."
rm -rf .venv
if command -v uv >/dev/null 2>&1; then
    uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt || exit 1
else
    python3 -m venv .venv && .venv/bin/python -m pip install -r requirements.txt || exit 1
fi
echo "セットアップが完了しました。"
echo "APIキーは api_key_vault の keyvault set anthropic で保存します（まだの場合）。"
