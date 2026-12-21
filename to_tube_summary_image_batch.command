#!/bin/sh
# macOS 用（Windows の to_tube_summary_image_batch.bat にあたる）。ダブルクリックで実行できます
. "$(dirname "$0")/mac_common.sh"
echo "=== YouTube 要約（画像つき・Batch） ==="
echo "クリップボードのURLから字幕を取得します..."
export ANTHROPIC_MODEL_STAGE1=claude-sonnet-5-5
export ANTHROPIC_MODEL_STAGE2=claude-sonnet-5-5
exec "$PY" youtube_transcript_downloader.py --from-bat --vision-mode full --batch
