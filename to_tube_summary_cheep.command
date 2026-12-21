#!/bin/sh
# macOS 用（Windows の to_tube_summary_cheep.bat にあたる）。ダブルクリックで実行できます
. "$(dirname "$0")/mac_common.sh"
echo "=== YouTube 要約（安価版） ==="
echo "クリップボードのURLから字幕を取得します..."
export ANTHROPIC_MODEL_STAGE1=claude-haiku-5-5
export ANTHROPIC_MODEL_STAGE2=claude-haiku-5-5
exec "$PY" youtube_transcript_downloader.py --from-bat
