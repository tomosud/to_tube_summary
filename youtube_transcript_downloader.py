import re
import os
import pyperclip
import sys
import requests
from concurrent.futures import ThreadPoolExecutor
#import subprocess
from youtube_transcript_api import YouTubeTranscriptApi
from ret_youyaku_html import do as create_summary, filter_description
from subtitle_language import detect_video_language, language_family, ordered_transcripts
from local_paths import open_file, pages_dir

import yt_dlp
from PIL import Image
import io

import html
import unicodedata

import urllib.parse
import json
from datetime import datetime

BASE_DIR = pages_dir()

def create_output_dirs(title):
    """出力用のディレクトリを作成"""
    # ファイル名をフォルダ名として使用
    output_dir = os.path.join(BASE_DIR, title)
    images_dir = os.path.join(output_dir, "images")
    
    # ディレクトリを作成
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(images_dir, exist_ok=True)
    
    return output_dir, images_dir

def download_and_slice_image(url, video_id, start_time, duration, cols, rows, fragment_idx, base_cell_size, images_dir):
    """画像をダウンロードしてスライスする"""
    try:
        # 画像をダウンロード
        response = requests.get(url)
        if response.status_code != 200:
            print(f"⚠️ 画像のダウンロードに失敗: {response.status_code}")
            return []

        # 画像をPILで開く
        img = Image.open(io.BytesIO(response.content))
        
        # デバッグ用に元画像を保存
        original_filename = f"{video_id}_original_{fragment_idx}.jpg"
        original_filepath = os.path.join(images_dir, original_filename)
        img.save(original_filepath, "JPEG")
        print(f"✅ 元画像を保存: {original_filename}")
        
        # 実際の画像サイズを取得
        actual_width, actual_height = img.size
        print(f"実際の画像サイズ: {actual_width}x{actual_height}")
        
        # 基準のセルサイズを使用
        cell_width, cell_height = base_cell_size
        print(f"基準セルサイズ: {cell_width}x{cell_height}, 分割: {cols}x{rows}")
        
        # 1セルあたりの時間を計算（デュレーションを総セル数で割る）
        cells_count = cols * rows
        time_per_cell = duration / cells_count
        
        sliced_images = []
        
        # 画像をグリッドに従ってスライス
        for row in range(rows):
            for col in range(cols):
                # 画像の切り出し範囲を計算
                left = col * cell_width
                top = row * cell_height
                right = left + cell_width
                bottom = top + cell_height
                
                # セル画像を切り出して保存
                cell = img.crop((left, top, right, bottom))
                print(f"セルサイズ: {cell.size[0]}x{cell.size[1]}")
                
                # グリッドポジションからタイムスタンプを計算
                cell_index = row * cols + col
                cell_start_time = start_time + (cell_index * time_per_cell)
                cell_end_time = cell_start_time + time_per_cell
                
                # 時間を文字列に変換（HHMMSS形式）
                start_time_str = format_time_vtt(cell_start_time).replace(":", "").replace(".", "")
                end_time_str = format_time_vtt(cell_end_time).replace(":", "").replace(".", "")
                
                # ファイル名を生成（Windows対応のタイムスタンプ形式）
                filename = f"{video_id}_t{start_time_str}_to_{end_time_str}_f{fragment_idx}.jpg"
                filepath = os.path.join(images_dir, filename)
                
                # 画像を保存
                cell.save(filepath, "JPEG")
                sliced_images.append((filepath, cell_start_time, cell_end_time))
        
        return sliced_images
    except Exception as e:
        print(f"⚠️ 画像処理エラー: {str(e)}")
        return []

def download_thumbnail_from_info(thumbnails, output_dir):
    """
    yt-dlpから取得したサムネイル情報を使ってサムネイル画像を保存

    優先順位:
    1. maxres (1280x720) - カスタムサムネイルまたは高解像度
    2. より大きい解像度のサムネイル

    Args:
        thumbnails: yt-dlpのinfo['thumbnails']リスト
        output_dir: 出力ディレクトリ（HTMLと同じ階層）

    Returns:
        str: 保存したサムネイルのパス、失敗時はNone
    """
    if not thumbnails:
        print("⚠️ サムネイル情報がありません")
        return None

    output_path = os.path.join(output_dir, "Thumbnail.jpg")

    # サムネイルを解像度でソート（大きい順）
    # widthとheightがない場合もあるので、preferenceやidで判断
    def get_resolution(t):
        w = t.get('width', 0) or 0
        h = t.get('height', 0) or 0
        return w * h

    sorted_thumbnails = sorted(thumbnails, key=get_resolution, reverse=True)

    for thumb in sorted_thumbnails:
        thumb_url = thumb.get('url')
        if not thumb_url:
            continue

        try:
            response = requests.get(thumb_url, timeout=10)
            if response.status_code == 200:
                content_length = len(response.content)
                # 小さすぎる画像はスキップ（プレースホルダーの可能性）
                if content_length < 5000:
                    continue

                with open(output_path, 'wb') as f:
                    f.write(response.content)
                width = thumb.get('width', '?')
                height = thumb.get('height', '?')
                print(f"✅ サムネイル画像を保存: {output_path} ({width}x{height})")
                return output_path
        except Exception as e:
            print(f"⚠️ サムネイル取得エラー: {str(e)}")
            continue

    print("⚠️ サムネイル画像の取得に失敗しました")
    return None

def dl_images(url, images_dir, output_dir=None):
    """
    ストーリーボード画像とサムネイル画像をダウンロード

    各フラグメントの画像は以下のように処理されます：
    1. 元画像を保存（デバッグ用）
    2. 実際の画像サイズを取得して動的にスライス
    3. グリッドに従って画像を分割
    4. 各スライスに正確なタイムスタンプを付与

    Args:
        url: YouTube動画URL
        images_dir: ストーリーボード画像の保存先
        output_dir: サムネイル画像の保存先（HTMLと同じ階層）

    Returns:
        tuple: (storyboard_images, thumbnail_path)
            - storyboard_images: [(filepath, start_time, end_time), ...]
            - thumbnail_path: サムネイル画像のパス、失敗時はNone
    """
    with yt_dlp.YoutubeDL({'skip_download': True}) as ydl:
        info = ydl.extract_info(url, download=False)
        video_id = info['id']

    # サムネイル画像を取得（output_dirが指定されている場合）
    thumbnail_path = None
    if output_dir:
        print("\nサムネイル画像を取得中...")
        thumbnails = info.get('thumbnails', [])
        thumbnail_path = download_thumbnail_from_info(thumbnails, output_dir)

        # メタ情報をinfo.jsonとして保存
        print("\n動画情報を保存中...")
        video_info = {
            "title": info.get('title', ''),
            "uploader": info.get('uploader', ''),
            "channel": info.get('channel', ''),
            "description": info.get('description', ''),
            "upload_date": info.get('upload_date', ''),  # YYYYMMDD形式
            "duration": info.get('duration', 0),
            "view_count": info.get('view_count', 0),
            "video_id": video_id,
            "url": url,
            "processed_date": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        info_path = os.path.join(output_dir, "info.json")
        with open(info_path, 'w', encoding='utf-8') as f:
            json.dump(video_info, f, ensure_ascii=False, indent=2)
        print(f"✅ 動画情報を保存: {info_path}")

    # ストーリーボード形式を取得
    sb1_format = next((f for f in info.get("formats", [])
                    if f.get("format_note") == "storyboard" and f.get("format_id") == "sb0"), None)

    if sb1_format:
        print("✅ ストーリーボード情報:")
        print(f"画像サイズ: {sb1_format['width']}x{sb1_format['height']}")
        print(f"分割: {sb1_format['columns']}列 × {sb1_format['rows']}行")
        print(f"フラグメント数: {len(sb1_format['fragments'])}")
        
        # 最初のフラグメントから基準となるセルサイズを計算
        try:
            # 最初のフラグメントの画像を取得
            first_response = requests.get(sb1_format['fragments'][0]['url'])
            if first_response.status_code == 200:
                first_img = Image.open(io.BytesIO(first_response.content))
                base_width = first_img.size[0] // sb1_format['columns']
                base_height = first_img.size[1] // sb1_format['rows']
                base_cell_size = (base_width, base_height)
                print(f"基準セルサイズを設定: {base_width}x{base_height}")
            else:
                raise Exception("最初のフラグメントの取得に失敗しました")
        except Exception as e:
            print(f"⚠️ 基準セルサイズの計算エラー: {str(e)}")
            return []
        
        all_images = []
        current_time = 0
        
        # 各フラグメントを処理
        for idx, fragment in enumerate(sb1_format['fragments']):
            print(f"フラグメント {idx + 1}/{len(sb1_format['fragments'])} を処理中...")
              # 画像をダウンロードしてスライス
            images = download_and_slice_image(
                fragment['url'],
                video_id,
                current_time,
                fragment['duration'],
                sb1_format['columns'],
                sb1_format['rows'],
                idx,
                base_cell_size,
                images_dir
            )
            
            all_images.extend(images)
            current_time += fragment['duration']
        
        print(f"✅ 合計 {len(all_images)} 枚の画像を保存しました")
        return all_images, thumbnail_path
    else:
        print("⚠️ ストーリーボード形式が見つかりませんでした")
        return [], thumbnail_path

def sanitize_filename(title):
    """ファイル名・URLに使えて、日本語も読める形で安全な文字列を返す"""
    if not title:
        return ""

    # HTMLエンティティのデコード
    title = html.unescape(title)

    # 制御文字を除去
    title = ''.join(ch for ch in title if unicodedata.category(ch)[0] != 'C')

    # 記号を除去（ピリオド含む）
    title = re.sub(r'[\\/*?:"<>|&=%#@!`~^.\[\]{}();\'\",。、「」''""…]', '', title)

    # 空白をアンダースコアに
    title = re.sub(r'\s+', '_', title)

    # 連続するアンダースコアを1つに
    title = re.sub(r'_+', '_', title)

    # 前後のアンダースコアを除去
    title = title.strip('_')

    # 長さ制限（ファイル名の長さ上限 255文字以下）
    max_length = 100
    if len(title) > max_length:
        title = title[:max_length]

    return title

_ID_RE = re.compile(r'(?:v=|/)([0-9A-Za-z_-]{11})(?=[?&#/]|$)')

def get_video_id(url):
    """短縮 URL を含むあらゆる YouTube URL から動画 ID を取得（失敗時 None）"""
    try:
        url = requests.get(url, allow_redirects=True, timeout=5).url  # 常にリダイレクトを追跡
    except requests.RequestException:
        return None
    m = _ID_RE.search(url)
    return m.group(1) if m else None

'''
def get_video_id(url):
    """URLから動画IDを抽出"""
    pattern = r'(?:v=|/)([0-9A-Za-z_-]{11}).*'
    match = re.search(pattern, url)
    return match.group(1) if match else None
'''
def fetch_video_description(url):
    """動画のdescriptionをyt-dlpで取得して返す（失敗時はNone）"""
    try:
        with yt_dlp.YoutubeDL({'skip_download': True, 'quiet': True}) as ydl:
            info = ydl.extract_info(url, download=False)
            return info.get('description', '') or None
    except Exception as e:
        print(f"⚠️ description取得エラー: {str(e)}")
        return None

def fetch_video_identity(url):
    """字幕言語判定に使うタイトルと音声言語をyt-dlpから取得する。"""
    try:
        with yt_dlp.YoutubeDL({'skip_download': True, 'quiet': True}) as ydl:
            info = ydl.extract_info(url, download=False)

        language = info.get('language') or info.get('audio_language')
        if not language:
            # 動画全体のlanguageがない場合は、選択された音声形式の言語を使う。
            for fmt in info.get('requested_formats') or []:
                if fmt.get('acodec') != 'none' and fmt.get('language'):
                    language = fmt['language']
                    break

        return info.get('title') or None, language
    except Exception as e:
        print(f"⚠️ 動画言語メタデータ取得エラー: {str(e)}")
        return None, None

def get_youtube_title(video_id):
    """YouTubeの動画タイトルをWebページから取得"""
    try:
        url = f"https://www.youtube.com/watch?v={video_id}"
        response = requests.get(url)
        if response.status_code == 200:
            # タイトルを抽出（<title>タグの内容を取得）
            title_match = re.search(r'<title>(.*?)</title>', response.text)
            if title_match:
                title = title_match.group(1)
                # YouTubeのタイトルには " - YouTube" が付くので削除
                title = title.replace(" - YouTube", "")
                # HTMLエンティティ（&#39; → ' など）をデコード
                title = html.unescape(title).strip()
                return title
    except Exception as e:
        print(f"タイトル取得エラー: {str(e)}")
    return None

def download_transcript(video_id, output_dir, video_title=None, metadata_language=None):
    try:
        # 出力ディレクトリ作成
        os.makedirs(output_dir, exist_ok=True)
        
        # 動画のタイトルをWebページから取得
        print("動画タイトルを取得中...")
        video_title = video_title or get_youtube_title(video_id)
        original_title = video_title
        if video_title:
            video_title = sanitize_filename(video_title)
            print(f"動画タイトル: {original_title}")
            print(f"ファイル名: {video_title}")
        else:
            video_title = video_id
            print("タイトルを取得できませんでした。動画IDを使用します。")
        
        print("利用可能な字幕を確認中...")
        # 利用可能な字幕のリストを取得
        try:
            ytt_api = YouTubeTranscriptApi()
            transcript_list = ytt_api.list(video_id)
        except Exception as e:
            print(f"字幕リスト取得エラー: {str(e)}")
            # 英語エラーメッセージを日本語に変換して表示
            if "No transcripts were found" in str(e):
                print("この動画には字幕が見つかりませんでした。")
            elif "Request failed" in str(e):
                print("YouTubeへのリクエストが失敗しました。ネットワーク接続を確認してください。")
            return None
        
        # 原言語を判定し、その言語の字幕だけを使う。
        transcript = None
        transcript_language = None
        
        # まずすべての利用可能な字幕を表示
        available_transcripts = []
        print("\n利用可能な字幕言語:")
        for t in transcript_list:
            print(f"- {t.language} ({t.language_code})")
            available_transcripts.append(t)
            
        target_language, detection_reason = detect_video_language(
            original_title,
            metadata_language,
            available_transcripts,
        )
        target_label = '日本語' if target_language == 'ja' else '英語'
        print(f"\n動画の言語判定: {target_label}（{detection_reason}）")

        candidates = ordered_transcripts(available_transcripts, target_language)
        if not candidates:
            print("この動画には字幕が見つかりませんでした。")
            return None

        for candidate in candidates:
            candidate_family = language_family(getattr(candidate, 'language_code', None))
            if candidate_family != target_language:
                print(f"{target_label}字幕が見つからないため、{candidate.language} ({candidate.language_code}) の字幕を使用します。")
            generated_label = '・自動生成' if getattr(candidate, 'is_generated', False) else ''
            transcript_language = (
                f"{candidate.language} ({candidate.language_code}{generated_label})"
            )
            try:
                transcript = candidate.fetch()
                print(f"使用する字幕: {transcript_language}")
                break
            except Exception as e:
                print(f"{transcript_language}字幕の取得に失敗: {str(e)}")
        
        # 字幕が取得できたか確認
        if not transcript:
            print("字幕が取得できませんでした")
            return None
            
        if len(transcript) == 0:
            print("字幕データが空です")
            return None
            
        # VTT形式に変換
        print("VTT形式に変換中...")
        print(f"字幕エントリ数: {len(transcript)}")
        vtt_content = "WEBVTT\n\n"
        for i, entry in enumerate(transcript, 1):
            try:
                # FetchedTranscriptSnippetオブジェクトから直接属性にアクセス
                start_time = entry.start
                duration = entry.duration
                end_time = start_time + duration
                
                # 時間をVTT形式に変換 (HH:MM:SS.mmm)
                start_str = format_time_vtt(start_time)
                end_str = format_time_vtt(end_time)
                
                text = entry.text
                
                # VTTエントリを追加
                vtt_content += f"{start_str} --> {end_str}\n{text}\n\n"
            except Exception as e:
                print(f"字幕エントリ {i} の処理中にエラー: {str(e)}")
                # エラーが発生しても処理を継続
        
        # ファイル名を動画タイトルから生成
        if not video_title:
            # タイトルが取得できなかった場合は動画IDを使用
            output_file = os.path.join(output_dir, f"{video_id}.vtt")
        else:
            output_file = os.path.join(output_dir, f"{video_title}.vtt")
        
        # ファイル保存
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(vtt_content)
        
        return output_file
        
    except Exception as e:
        print(f"エラーが発生しました: {str(e)}")
        return None

def format_time(seconds):
    """秒数をSRT形式の時間文字列に変換 (HH:MM:SS,mmm)"""
    hours = int(seconds / 3600)
    minutes = int((seconds % 3600) / 60)
    seconds = seconds % 60
    milliseconds = int((seconds - int(seconds)) * 1000)
    
    return f"{hours:02d}:{minutes:02d}:{int(seconds):02d},{milliseconds:03d}"

def format_time_vtt(seconds):
    """秒数をVTT形式の時間文字列に変換 (HH:MM:SS.mmm)"""
    hours = int(seconds / 3600)
    minutes = int((seconds % 3600) / 60)
    seconds = seconds % 60
    milliseconds = int((seconds - int(seconds)) * 1000)
    
    return f"{hours:02d}:{minutes:02d}:{int(seconds):02d}.{milliseconds:03d}"

def is_running_from_bat():
    """batファイルから実行されているかどうかを判定"""
    return "--from-bat" in sys.argv

def is_detail_mode():
    """詳細モードかどうかを判定"""
    return "--detail" in sys.argv

def is_batch_mode():
    """Stage 2 を Message Batches（約50%引き・低速）で実行するか。"""
    return "--batch" in sys.argv


def get_vision_mode():
    """画像を要約に利用するモードを取得する。"""
    if "--vision" in sys.argv:
        return "balanced"
    for i, arg in enumerate(sys.argv):
        if arg == "--vision-mode" and i + 1 < len(sys.argv):
            mode = sys.argv[i + 1].lower()
            if mode in {"off", "balanced", "full"}:
                return mode
            raise ValueError(f"不正な --vision-mode: {mode}")
        if arg.startswith("--vision-mode="):
            mode = arg.split("=", 1)[1].lower()
            if mode in {"off", "balanced", "full"}:
                return mode
            raise ValueError(f"不正な --vision-mode: {mode}")
    return "off"

def open_in_browser(html_path):
    """生成ページをHTTPサーバー(serve_pages.py)経由で開く。失敗時は従来のfile://オープン。"""
    try:
        import subprocess
        import serve_pages
        rel = os.path.relpath(os.path.abspath(html_path), os.path.abspath(serve_pages.ROOT))
        if rel.startswith("..") or os.path.isabs(rel):
            raise ValueError("出力先が配信ルート外です")
        sub = "/".join(urllib.parse.quote(part) for part in rel.split(os.sep))
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "serve_pages.py")
        subprocess.run([sys.executable, script, "--open", sub], check=True, timeout=30)
        print("ブラウザでHTMLを開きました(HTTPサーバー経由)")
    except Exception as e:
        print(f"HTTP経由で開けなかったためfile://で開きます: {e}")
        open_file(html_path)
        print("ブラウザでHTMLを開きました")


def process_video(url):
    """動画処理のメインロジック"""
    video_id = get_video_id(url)
    
    if not video_id:
        print("有効なYouTube URLではありません")
        return False
    
    # タイトルと音声言語を取得してディレクトリを作成
    video_title, metadata_language = fetch_video_identity(url)
    if metadata_language:
        print(f"動画メタデータの言語: {metadata_language}")
    video_title = video_title or get_youtube_title(video_id)
    if not video_title:
        video_title = video_id
    safe_title = sanitize_filename(video_title)
    
    # 出力ディレクトリを作成
    output_dir, images_dir = create_output_dirs(safe_title)
    
    # 字幕を処理
    result = download_transcript(
        video_id, output_dir,
        video_title=video_title,
        metadata_language=metadata_language,
    )
    
    if result:
        print(f"字幕が保存されました: {result}")
        
        # 要約処理の実行
        print("\n要約処理を開始します...")
        try:
            video_url = f"https://www.youtube.com/watch?v={video_id}&t="

            # 詳細モードかどうかを確認
            detail_mode = is_detail_mode()
            vision_mode = get_vision_mode()
            batch_mode = is_batch_mode()
            if batch_mode:
                print("Batchモード（Stage 2を Message Batches で実行）")
            if detail_mode:
                print("詳細モードで実行中...")
            if vision_mode != "off":
                print(f"画像要約モードで実行中: {vision_mode}")

            # description を並列処理の前に取得
            print("\n動画のdescriptionを取得中...")
            description = fetch_video_description(url)
            if description:
                print(f"\n{'='*50}")
                print("[Description 原文]")
                print(description)
                print('='*50)

                print("\n[Description フィルタ済み] AIで整理中...")
                description_filtered = filter_description(description, video_title)
                if description_filtered:
                    print(f"\n{'='*50}")
                    print("[Description フィルタ済み]")
                    print(description_filtered)
                    print('='*50)
                else:
                    print("⚠️ descriptionフィルタ結果が空でした（原文をそのまま使用）")
                    description_filtered = description
            else:
                print("⚠️ descriptionを取得できませんでした")
                description_filtered = None

            # ストーリーボードを裏で並列ダウンロードしながら要約を実行
            print("\nストーリーボード画像とサムネイルのダウンロードを開始（要約と並列実行）...")
            with ThreadPoolExecutor(max_workers=1) as executor:
                images_future = executor.submit(dl_images, url, images_dir, output_dir)
                html_path = create_summary(
                    result, video_title, output_dir, video_url,
                    images_future=images_future, detail_mode=detail_mode,
                    description=description_filtered, vision_mode=vision_mode,
                    batch_mode=batch_mode,
                )
            print(f"要約HTMLが作成されました: {html_path}")
            
            # VTTファイルを削除
            #os.remove(result)
            print("VTTファイルを削除しました")
            
            # HTMLをブラウザで開く
            open_in_browser(html_path)
            return True
        except Exception as e:
            print(f"要約処理でエラーが発生しました: {str(e)}")
            return False
    else:
        print("字幕の取得に失敗しました")
        return False

if __name__ == "__main__":
    print("=== YouTube字幕ダウンローダー (Transcript API版) ===")
    try:
        # 実行方法に応じてURLを取得
        if not is_running_from_bat():
            # pyファイルから直接実行した場合はデバッグ用URLを使用
            url = "https://www.youtube.com/watch?v=fXdp-K882aE"
            print(f"デバッグモード: {url}")
        else:
            # batファイルから実行した場合はクリップボードからURL取得
            try:
                url = pyperclip.paste().strip()
                if not url.startswith("http"):
                    url = input("YouTube動画のURLを入力してください: ").strip()
            except:
                url = input("YouTube動画のURLを入力してください: ").strip()
        
        # 動画処理を実行
        max_retries = 8
        for i in range(max_retries):
            if process_video(url):
                # 処理成功
                break
            else:
                # 処理失敗
                print(f"\nリトライします... ({i+1}/{max_retries})")
                if i < max_retries - 1:
                    import time
                    time.sleep(2)
                    print(f"\n同じURL({url})でリトライします...")
                    continue
                else:
                    print("\nリトライ回数上限に達しました。")
                    while True:
                        retry = input("Enterキーを押してリトライ (最大3回)、他のキーを押して終了...")
                        if retry.strip() == "":
                            # リトライ処理を3回まで行う
                            max_retries_after_limit = 3
                            for j in range(max_retries_after_limit):
                                if process_video(url):
                                    # 処理成功
                                    break  # 内側のループを抜ける
                                else:
                                    # 処理失敗
                                    print(f"\nリトライします... ({j+1}/{max_retries_after_limit})")
                                    if j < max_retries_after_limit - 1:
                                        import time
                                        time.sleep(2)
                                        print(f"\n同じURL({url})でリトライします...")
                                        continue  # 内側のループの次のイテレーションへ
                                    else:
                                        print("\nリトライ回数上限に達しました。処理を終了します。")
                                        break  # 内側のループを抜ける
                            else:
                                break  # 内側のループが成功した場合、外側のループを抜ける
                            break  # 内側のループを抜ける
                        else:
                            break  # 外側のループを抜ける
                    break
    except Exception as e:
        print(f"予期せぬエラー: {str(e)}")
        input("Enterキーを押して終了...")
    finally:
        sys.exit(0)
