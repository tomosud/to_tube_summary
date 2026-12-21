"""PCごとに違う場所と、OSごとに違う操作をまとめる（Windows / macOS）。

- 生成ページの置き場所: 環境変数 TUBE_PAGES_DIR → Windows は C:\\temp\\html、それ以外は ~/tube_summary/html
- 公開用リポジトリ(tube_pages): 環境変数 TUBE_PAGES_REPO → このフォルダの隣の tube_pages → Windows の従来の場所
"""
import os
import shutil
import subprocess
import sys

IS_WINDOWS = sys.platform == "win32"
HERE = os.path.dirname(os.path.abspath(__file__))

WINDOWS_PAGES_DIR = r"C:\temp\html"
WINDOWS_PUBLISH_REPO = r"C:\work\script\tube_pages"


def pages_dir(env=None, windows=None):
    env = os.environ if env is None else env
    windows = IS_WINDOWS if windows is None else windows
    custom = (env.get("TUBE_PAGES_DIR") or "").strip()
    if custom:
        return os.path.expanduser(custom)
    if windows:
        return WINDOWS_PAGES_DIR
    return os.path.join(os.path.expanduser("~"), "tube_summary", "html")


def publish_repo(env=None, windows=None, here=HERE):
    env = os.environ if env is None else env
    windows = IS_WINDOWS if windows is None else windows
    custom = (env.get("TUBE_PAGES_REPO") or "").strip()
    if custom:
        return os.path.expanduser(custom)
    sibling = os.path.join(os.path.dirname(here), "tube_pages")
    if os.path.isdir(sibling) or not windows:
        return sibling
    return WINDOWS_PUBLISH_REPO


def open_file(path):
    """ファイルを既定のアプリで開く（HTTPサーバー経由で開けなかったときの予備）。"""
    if IS_WINDOWS:
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=False)
    else:
        subprocess.run(["xdg-open", path], check=False)


def keyvault_command():
    """api_key_vault の keyvault コマンドの場所。見つからなければ None。

    Finder から起動したときは PATH に ~/.local/bin が無いことがあるので、そこも探す。
    """
    found = shutil.which("keyvault")
    if found:
        return found
    candidate = os.path.join(os.path.expanduser("~"), ".local", "bin", "keyvault")
    return candidate if os.path.isfile(candidate) else None
