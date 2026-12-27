"""生成済みページ(C:\\temp\\html)をローカルHTTPで配信するだけの小さなサーバー。

YouTube埋め込みは file:// では再生できない(エラー153)ため、http://127.0.0.1:8123 経由で開く。
- 既にサーバーが動いていれば新たに起動しない(多重起動・ポート競合の回避)
- --open <サブパス> : サーバー確認/起動後にブラウザで開く(未起動なら切り離して起動)
"""
import argparse
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

DEFAULT_PORT = 8123
PORT_TRIES = 20  # 8123が他プロセスに使われていたら 8124.. を順に試す
HOST = "127.0.0.1"
APP_ID = "tube-summary-pages"  # /api/ping で自分のサーバーかを識別する
DEFAULT_ROOT = r"C:\temp\html"
ROOT = os.environ.get("TUBE_PAGES_DIR") or DEFAULT_ROOT
PORT_FILE = os.path.join(ROOT, ".serve_pages_port")


def base_url(port):
    return f"http://{HOST}:{port}/"


def _ping(port, timeout=0.5):
    """そのポートで動いているのが自分(serve_pages)かどうか。"""
    try:
        with urllib.request.urlopen(base_url(port) + "api/ping", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8")).get("app") == APP_ID
    except Exception:
        return False


def find_running_port():
    """既に動いている自分のサーバーのポートを返す(なければ None)。"""
    candidates = []
    try:
        with open(PORT_FILE, "r", encoding="utf-8") as f:
            candidates.append(int(f.read().strip()))
    except Exception:
        pass
    if DEFAULT_PORT not in candidates:
        candidates.append(DEFAULT_PORT)
    for p in candidates:
        if _ping(p):
            return p
    return None

# --- GitHub Pages 公開(tube_pages リポジトリへコピー→commit→push) ---
PUBLISH_REPO = os.environ.get("TUBE_PAGES_REPO") or r"C:\work\script\tube_pages"
PUBLISH_SUBDIR = os.path.join("pages", "htmls")
PUBLIC_BASE_URL = "https://tomosud.github.io/tube_pages/pages/htmls/"
_publish_lock = threading.Lock()


def publish_repo_available():
    return (
        os.path.isdir(os.path.join(PUBLISH_REPO, ".git"))
        and os.path.isdir(os.path.join(PUBLISH_REPO, PUBLISH_SUBDIR))
    )


def _safe_page_dir(name):
    """ROOT直下の実在ディレクトリ名のみ許可(パス注入対策)。"""
    if not name or name != os.path.basename(name) or name in (".", ".."):
        return None
    full = os.path.join(ROOT, name)
    if os.path.isdir(full) and os.path.isfile(os.path.join(full, "index.html")):
        return full
    return None


def _dir_digest(path):
    """ページ内容の同一性判定用ダイジェスト(ファイル名+サイズ+主要ファイルのハッシュ)。"""
    h = hashlib.sha256()
    for base, dirs, files in sorted(os.walk(path)):
        dirs.sort()
        for fn in sorted(files):
            fp = os.path.join(base, fn)
            rel = os.path.relpath(fp, path).replace("\\", "/")
            try:
                size = os.path.getsize(fp)
            except OSError:
                continue
            h.update(f"{rel}|{size}|".encode("utf-8"))
            if fn in ("index.html", "data.js"):
                try:
                    with open(fp, "rb") as f:
                        h.update(hashlib.sha256(f.read()).digest())
                except OSError:
                    pass
    return h.hexdigest()


def publish_state(name):
    """'new' | 'outdated' | 'published' を返す。"""
    local = _safe_page_dir(name)
    if local is None:
        return None
    remote = os.path.join(PUBLISH_REPO, PUBLISH_SUBDIR, name)
    if not os.path.isdir(remote):
        return "new"
    return "published" if _dir_digest(local) == _dir_digest(remote) else "outdated"


def do_publish(name):
    """コピー→git add→commit→push。(ok, message) を返す。"""
    local = _safe_page_dir(name)
    if local is None:
        return False, "ページが見つかりません"
    if not publish_repo_available():
        return False, "公開リポジトリがありません"
    with _publish_lock:
        remote = os.path.join(PUBLISH_REPO, PUBLISH_SUBDIR, name)
        def git(*args, check=True):
            r = subprocess.run(
                ["git", "-C", PUBLISH_REPO] + list(args),
                capture_output=True, text=True, timeout=120,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if check and r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout or "git error").strip()[:500])
            return r

        def rebuild_pages_json():
            """一覧(pages/index.html)は pages.json から作られるので再生成する。"""
            build_py = os.path.join(PUBLISH_REPO, "pages", "build.py")
            if not os.path.exists(build_py):
                return
            r = subprocess.run(
                [sys.executable, build_py],
                capture_output=True, text=True, timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if r.returncode != 0:
                raise RuntimeError(
                    "pages.json 再生成に失敗: " + (r.stderr or r.stdout or "").strip()[:300])

        def sync_with_remote():
            """他PCの公開を取り込む。pages.json の競合は再生成で自動解決。"""
            r = git("pull", "--rebase", check=False)
            if r.returncode == 0:
                return
            conflicted = git("diff", "--name-only", "--diff-filter=U", check=False)
            names = [x for x in conflicted.stdout.split() if x]
            if names == ["pages/pages.json"]:
                rebuild_pages_json()
                git("add", "pages/pages.json")
                env_git = git("-c", "core.editor=true", "rebase", "--continue", check=False)
                if env_git.returncode == 0:
                    return
            git("rebase", "--abort", check=False)
            raise RuntimeError(
                "リモートとの同期に失敗: " + (r.stderr or r.stdout or "").strip()[:300])

        try:
            # 先に他PC分を取り込んでから自分の公開を載せる(複数PC運用対策)
            sync_with_remote()
            shutil.copytree(local, remote, dirs_exist_ok=True)
            rebuild_pages_json()

            rel = PUBLISH_SUBDIR.replace("\\", "/") + "/" + name
            git("add", "-A", rel, "pages/pages.json")
            staged = git("diff", "--cached", "--quiet", check=False)
            if staged.returncode == 0:
                return True, "変更なし(公開済みと同一)"
            git("commit", "-m", f"Publish {name} from local viewer")
            pushed = git("push", check=False)
            if pushed.returncode != 0:
                # push直前に他PCが公開した場合: 取り込み直して1回だけリトライ
                sync_with_remote()
                git("push")
            return True, "公開しました"
        except Exception as e:
            return False, str(e)


class PagesHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _query_page(self):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        return (q.get("page") or [""])[0]

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path in ("", "/"):
            self.send_index()
        elif path == "/api/ping":
            self.send_json({"app": APP_ID, "root": ROOT})
        elif path == "/api/publish-status":
            name = self._query_page()
            if not publish_repo_available():
                self.send_json({"repo": False})
                return
            state = publish_state(name)
            if state is None:
                self.send_json({"repo": True, "error": "unknown page"}, 404)
                return
            self.send_json({
                "repo": True,
                "state": state,
                "url": PUBLIC_BASE_URL + urllib.parse.quote(name) + "/index.html",
            })
        else:
            super().do_GET()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path != "/api/publish":
            self.send_json({"ok": False, "message": "not found"}, 404)
            return
        name = self._query_page()
        ok, message = do_publish(name)
        self.send_json({
            "ok": ok,
            "message": message,
            "url": PUBLIC_BASE_URL + urllib.parse.quote(name) + "/index.html",
        }, 200 if ok else 500)

    def send_index(self):
        root = self.directory
        items = []
        try:
            for name in os.listdir(root):
                full = os.path.join(root, name)
                index = os.path.join(full, "index.html")
                if os.path.isdir(full) and os.path.isfile(index):
                    # 生成時刻は data.js 基準（index.html はテンプレ差し替えで動くため）
                    stamp_file = os.path.join(full, "data.js")
                    if not os.path.isfile(stamp_file):
                        stamp_file = index
                    items.append((os.path.getmtime(stamp_file), name, os.path.isfile(os.path.join(full, "Thumbnail.jpg"))))
        except OSError:
            pass
        items.sort(reverse=True)
        rows = []
        for mtime, name, has_thumb in items:
            q = urllib.parse.quote(name)
            thumb = f'<img src="{q}/Thumbnail.jpg" loading="lazy">' if has_thumb else '<span class="ph"></span>'
            date = time.strftime("%Y-%m-%d", time.localtime(mtime))
            rows.append(
                f'<a class="item" href="{q}/index.html" data-mtime="{mtime:.0f}" data-name="{html.escape(name.lower())}">'
                f'{thumb}<span class="t">{html.escape(name.replace("_", " "))}</span>'
                f'<span class="d">{date}</span></a>'
            )
        body = "\n".join(rows) or "<p>ページがまだありません。</p>"
        page = f"""<!DOCTYPE html>
<html lang="ja"><head><meta charset="utf-8"><title>要約ページ一覧</title>
<style>
body{{background:#1b1b1b;color:#ddd;font-family:sans-serif;margin:0;padding:20px}}
h1{{font-size:20px;margin:0}}
.bar{{display:flex;align-items:center;gap:14px;margin:0 0 16px;flex-wrap:wrap}}
.sorts{{display:flex;gap:6px}}
.sorts button{{border:1px solid #555;border-radius:14px;background:#262626;color:#bbb;font-size:12px;padding:5px 12px;cursor:pointer}}
.sorts button:hover{{background:#333}}
.sorts button.on{{background:#3a2d1a;border-color:#ff9800;color:#ffcc80}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}}
.item{{position:relative;display:block;background:#262626;border-radius:6px;overflow:hidden;color:#ddd;text-decoration:none}}
.item:hover{{background:#333}}
.item img,.item .ph{{display:block;width:100%;aspect-ratio:16/9;object-fit:cover;background:#000}}
.item .t{{display:block;padding:8px 10px 22px;font-size:13px;line-height:1.4}}
.item .d{{position:absolute;right:10px;bottom:6px;font-size:11px;color:#888}}
</style></head><body>
<div class="bar"><h1>要約ページ一覧 ({len(items)})</h1>
<div class="sorts">
<button data-sort="new" class="on">新しい順</button>
<button data-sort="old">古い順</button>
<button data-sort="name">名前順</button>
</div></div>
<div class="grid">{body}</div>
<script>
(function() {{
  var grid = document.querySelector('.grid');
  var btns = document.querySelectorAll('.sorts button');
  function apply(mode) {{
    var items = Array.prototype.slice.call(grid.querySelectorAll('.item'));
    items.sort(function(a, b) {{
      if (mode === 'name') return a.getAttribute('data-name') < b.getAttribute('data-name') ? -1 : 1;
      var d = Number(a.getAttribute('data-mtime')) - Number(b.getAttribute('data-mtime'));
      return mode === 'old' ? d : -d;
    }});
    for (var i = 0; i < items.length; i++) grid.appendChild(items[i]);
  }}
  for (var i = 0; i < btns.length; i++) btns[i].addEventListener('click', function() {{
    for (var j = 0; j < btns.length; j++) btns[j].classList.remove('on');
    this.classList.add('on');
    try {{ localStorage.setItem('pages-sort', this.getAttribute('data-sort')); }} catch (e) {{}}
    apply(this.getAttribute('data-sort'));
  }});
  var saved = null;
  try {{ saved = localStorage.getItem('pages-sort'); }} catch (e) {{}}
  if (saved && saved !== 'new') {{
    for (var k = 0; k < btns.length; k++) {{
      if (btns[k].getAttribute('data-sort') === saved) {{ btns[k].click(); break; }}
    }}
  }}
}})();
</script>
</body></html>"""
        data = page.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class PagesServer(ThreadingHTTPServer):
    # Windowsでは SO_REUSEADDR があると使用中ポートへの bind が成功してしまい
    # 衝突を検出できないため無効化する
    allow_reuse_address = os.name != "nt"


def run_server():
    os.makedirs(ROOT, exist_ok=True)
    handler = partial(PagesHandler, directory=ROOT)
    server = None
    port = None
    last_err = None
    for p in range(DEFAULT_PORT, DEFAULT_PORT + PORT_TRIES):
        try:
            server = PagesServer((HOST, p), handler)
            port = p
            break
        except OSError as e:
            last_err = e
    if server is None:
        print(f"サーバーを起動できませんでした: {last_err}")
        return 1
    try:
        with open(PORT_FILE, "w", encoding="utf-8") as f:
            f.write(str(port))
    except Exception:
        pass
    print(f"配信中: {ROOT} -> {base_url(port)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def spawn_detached():
    exe = sys.executable
    flags = 0
    if os.name == "nt":
        pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(pythonw):
            exe = pythonw
        flags = (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW
        )
    subprocess.Popen(
        [exe, os.path.abspath(__file__)],
        creationflags=flags,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=os.environ.copy(),
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", nargs="?", const="", default=None, metavar="SUBPATH",
                        help="サーバー確認/起動後にブラウザで開く(省略時は一覧)")
    args = parser.parse_args()

    port = find_running_port()
    if args.open is None:
        if port is not None:
            print(f"既にサーバーが動いています: {base_url(port)}")
            return 0
        return run_server()

    if port is None:
        spawn_detached()
        for _ in range(30):
            time.sleep(0.2)
            port = find_running_port()
            if port is not None:
                break
        else:
            print("サーバーの起動を確認できませんでした")
            return 1
    sub = args.open.lstrip("/")
    webbrowser.open(base_url(port) + sub)
    return 0


if __name__ == "__main__":
    sys.exit(main())
