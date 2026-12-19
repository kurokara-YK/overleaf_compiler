"""アプリとして開く（アプリの一覧・右クリックの項目から）。サーバを裏で1つだけ動かし、ブラウザをアプリのウィンドウで開く。

サーバは起動したら ~/.local/share/overleaf-compiler/server.json に番号（pid）とポートを書く（server.py の serve）。
既に動いていればそれを使い、無ければ裏で起動する（端末は要らない）。ウィンドウは、Chromium 系のブラウザ
（Vivaldi・Chrome・Chromium・Brave・Edge。既定のブラウザを優先し、Snap 版は使わない）があればタブもアドレス欄も無い
アプリのウィンドウ（--app）で、無ければ普通のタブで開く。

  overleaf-compiler app                 一覧を開く（サーバが無ければ起動する）
  overleaf-compiler app --tab           アプリのウィンドウではなく、ブラウザのタブで開く
  overleaf-compiler app --background    サーバだけ起こしておく（ログイン時）
  overleaf-compiler stop                裏のサーバを止める
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import compat
from .compat import WINDOWS, pid_alive
from .install import APP, REPO, STATE, config, desktop_entry

SERVER = STATE / "server.json"
# アプリのウィンドウ専用のブラウザのプロフィール。普段のブラウザとは別のプロセスになるので、止めるときに閉じられる
PROFILE = STATE / "browser"
WM_CLASS = "overleaf-compiler"   # X11 のときのウィンドウの class
# アプリのウィンドウはこの名前で開く（*.localhost はブラウザが自分の PC として扱う）。Wayland では --app のウィンドウの
# app_id が --class ではなく「ブラウザ-ホスト名__-プロフィール」になるので、ほかのアプリと分けるため名前を変える
HOST = f"{APP}.localhost"
LOG = STATE / "server.log"
CHROMIUM = {"vivaldi": ["vivaldi-stable", "vivaldi"], "google-chrome": ["google-chrome", "google-chrome-stable"],
            "chromium": ["chromium", "chromium-browser"], "brave": ["brave-browser", "brave"],
            "microsoft-edge": ["microsoft-edge", "microsoft-edge-stable"]}
APP_ID = {"vivaldi": "vivaldi", "google-chrome": "chrome", "chromium": "chromium", "brave": "brave",
          "microsoft-edge": "msedge"}   # app_id の頭に付くブラウザの名前


# ---- 動いているサーバ ----
def server_info() -> dict | None:
    """裏で動いているサーバ（{pid, port, data}）。応答が無ければ None。"""
    try:
        s = json.loads(SERVER.read_text())
        if not pid_alive(s["pid"]):
            return None
        with urllib.request.urlopen(f"http://127.0.0.1:{s['port']}/api/info", timeout=2) as r:
            json.load(r)
        return s
    except (OSError, ValueError, KeyError):
        return None


def write_server(port: int, data: Path) -> None:
    """裏で動いているサーバとして記録する。ほかに生きているサーバが記録されていれば、上書きしない
    （別の置き場で起動した2つ目のサーバが、アプリの一覧から開くサーバを奪わないように）。"""
    if server_info():
        return
    STATE.mkdir(parents=True, exist_ok=True)
    SERVER.write_text(json.dumps({"pid": os.getpid(), "port": port, "data": str(data)}))


def clear_server() -> None:
    try:
        if json.loads(SERVER.read_text()).get("pid") == os.getpid():
            SERVER.unlink()
    except (OSError, ValueError):
        pass


def start_server(port: int = 8765) -> dict:
    """裏でサーバを起動し、応答するまで待つ。"""
    if s := server_info():
        return s
    STATE.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": str(REPO) + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")}
    with LOG.open("a") as log:
        # Windows では窓の無い python.exe（exe なら overleaf-compiler.exe）で動かす（pythonw だと latexmk のたびに黒い窓が出る）
        subprocess.Popen(compat.self_command("serve", "--no-browser", "--auto-stop", "--port", str(port)),
                         cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         **compat.detached())
    for _ in range(100):
        time.sleep(0.15)
        if s := server_info():
            return s
    raise RuntimeError(f"サーバが起動しない（{LOG} を見ること）")


def stop_server() -> bool:
    """アプリのウィンドウを閉じて、裏のサーバを止める。"""
    close_windows()
    s = None
    try:
        s = json.loads(SERVER.read_text())
        if not pid_alive(s["pid"]):
            raise OSError
        compat.terminate(s["pid"])
    except (OSError, ValueError, KeyError):
        return False
    compat.wait_gone(s["pid"], 4)
    SERVER.unlink(missing_ok=True)
    return True


# ---- ウィンドウ ----
def _default_browser() -> list[str] | None:
    """アプリのウィンドウを開く Chromium 系のブラウザの実行ファイル。既定のブラウザを先に試し、
    それが Chromium 系でないか Snap 版なら、入っているほかの Chromium 系を使う。"""
    if WINDOWS:
        return _default_browser_windows()
    try:
        d = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        d = ""
    for key in sorted(CHROMIUM, key=lambda k: k not in d):   # 既定のブラウザが先
        for n in CHROMIUM[key]:
            p = shutil.which(n)
            # Snap のブラウザは、専用のプロフィール（--user-data-dir）を自分の箱の外に作れず起動しない
            if p and not os.path.realpath(p).startswith("/snap/"):
                return [p]
    return None


# Windows の Chromium 系のブラウザ（実行ファイルの名前 → 入っている場所）。--app のウィンドウで開ける
WIN_BROWSERS = {"vivaldi.exe": r"Vivaldi\Application\vivaldi.exe", "chrome.exe": r"Google\Chrome\Application\chrome.exe",
                "brave.exe": r"BraveSoftware\Brave-Browser\Application\brave.exe",
                "msedge.exe": r"Microsoft\Edge\Application\msedge.exe"}
# 既定のブラウザの ProgId の置き場所。Windows 11 の新しい版は UserChoiceLatest に置き、古い UserChoice は
# 以前の値（Edge など）のまま残ることがあるので、新しい方を先に読む
_ASSOC = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations"
_PROGID_KEYS = [rf"{_ASSOC}\{scheme}\{k}" for k in (r"UserChoiceLatest\ProgId", "UserChoice") for scheme in ("https", "http")]


def _windows_progid() -> str:
    """既定のブラウザの ProgId（VivaldiHTM.xxxx・ChromeHTML・MSEdgeHTM・FirefoxURL-xxxx など）。分からなければ空。"""
    import winreg
    for key in _PROGID_KEYS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                if prog := str(winreg.QueryValueEx(k, "ProgId")[0]).strip():
                    return prog
        except OSError:
            continue
    return ""


def _progid_exe(prog: str) -> str | None:
    """ProgId の開くコマンド（HKCR\\<ProgId>\\shell\\open\\command）から、ブラウザの実行ファイルの場所を取り出す。"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, rf"{prog}\shell\open\command") as k:
            cmd = str(winreg.QueryValueEx(k, "")[0])
    except OSError:
        return None
    m = re.match(r'\s*"([^"]+)"|\s*(\S+)', cmd)
    exe_path = m and (m.group(1) or m.group(2))
    return exe_path if exe_path and Path(exe_path).is_file() else None


def _default_browser_windows() -> list[str] | None:
    """Windows の既定のブラウザが Chromium 系なら、その実行ファイル（アプリのウィンドウで開く）。
    既定のブラウザが Firefox など Chromium 系でなければ None（open_window が既定のブラウザのタブで開く）。
    既定のブラウザが分からないときだけ、入っている Chromium 系を探す。"""
    if prog := _windows_progid():
        p = _progid_exe(prog)
        if p and os.path.basename(p).lower() in WIN_BROWSERS:
            return [p]
        return None   # Chromium 系ではない（または開くコマンドが読めない）。既定のブラウザに任せる
    roots = [os.environ.get(v) for v in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)")]
    for rel in WIN_BROWSERS.values():
        for root in filter(None, roots):
            p = Path(root) / rel
            if p.is_file():
                return [str(p)]
    return None


TAB_BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "firefox", "vivaldi-stable",
                "brave-browser", "microsoft-edge"]


def open_tab(url: str) -> bool:
    """ふつうのブラウザのタブで開く。xdg-open → gio → 見つかったブラウザ の順に試し、1つでも動けば True。
    （Python の webbrowser に任せると、環境によっては何も開かないことがあるため、自分で順に試す）"""
    if WINDOWS:
        try:
            os.startfile(url)   # 既定のブラウザで開く
            return True
        except OSError:
            pass
    tries = []
    if os.environ.get("BROWSER"):
        tries.append([os.environ["BROWSER"].split(":")[0], url])
    tries += [["xdg-open", url], ["gio", "open", url], ["sensible-browser", url]]
    tries += [[b, url] for b in TAB_BROWSERS]
    for cmd in tries:
        if not shutil.which(cmd[0]):
            continue
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            continue
        try:
            if p.wait(timeout=3) != 0:   # すぐ失敗して終わったら次を試す（xdg-open は開いたらすぐ 0 で終わる）
                continue
        except subprocess.TimeoutExpired:
            pass                         # ブラウザ本体が起動して動き続けている
        return True
    print(f"\n  ブラウザを自動で開けなかった。次の URL をブラウザで開くこと:\n\n    {url}\n", file=sys.stderr)
    return False


def open_window(url: str, tab: bool = False) -> bool:
    """アプリのウィンドウ（専用のブラウザ）で開く。タブで開いたときは False（閉じたことを見張れない）。"""
    b = None if tab or config().get("window") == "tab" else _default_browser()
    if not b:
        open_tab(url)
        return False
    PROFILE.mkdir(parents=True, exist_ok=True)
    _sync_desktop(b[0])
    url = url.replace("://127.0.0.1:", f"://{HOST}:", 1)
    if "app=1" not in url:   # 画面が、自分がアプリのウィンドウだと分かるように（「Web で開く」ボタンを出す）
        url += ("&" if "?" in url else "?") + "app=1"
    cmd = [*b, f"--user-data-dir={PROFILE}", f"--class={WM_CLASS}", "--no-first-run", "--no-default-browser-check",
           f"--app={url}"]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **compat.group())
        code = p.wait(timeout=3)
    except subprocess.TimeoutExpired:
        if WINDOWS:   # Windows のプロフィールには番号を書いたファイルが無いので、自分で残す
            (PROFILE / PID_FILE).write_text(str(p.pid))
        return True                      # 専用のブラウザが動いている
    except OSError:
        code = 1
    if code == 0 and _browser_pid():     # すでに動いていた専用のブラウザに渡して、すぐ終わった
        return True
    open_tab(url)                        # アプリのウィンドウで開けなかった。ふつうのタブで開く
    return False


def _sync_desktop(exe: str) -> None:
    """.desktop の StartupWMClass を、このブラウザで開くウィンドウの app_id に合わせる（ドックが本体のアイコンにまとめ、
    起動中の印を付ける）。ブラウザが変わったときに書き直す。"""
    if WINDOWS:   # スタートメニューのショートカットには合わせる項目が無い
        return
    key = next((k for k, names in CHROMIUM.items() if os.path.basename(exe) in names), "chromium")
    f = desktop_entry()
    try:
        s = f.read_text(encoding="utf-8")
    except OSError:
        return
    new = re.sub(r"(?m)^StartupWMClass=.*$", f"StartupWMClass={APP_ID[key]}-{HOST}__-Default", s, count=1)
    if new != s:
        f.write_text(new, encoding="utf-8")


_detached = False   # 「アプリを閉じて Web で開く」を押した（ウィンドウを閉じても、サーバは Web のために動き続ける）


def detach() -> None:
    global _detached
    _detached = True


def watch_window(on_close) -> None:
    """アプリのウィンドウ（専用のブラウザ）が閉じられたら on_close を呼ぶ（端末から起動したとき、サーバも終える）。"""
    def run():
        for _ in range(200):   # ウィンドウが開くまで待つ（最大 20 秒）
            if _browser_pid():
                break
            time.sleep(0.1)
        else:
            return
        gone = 0
        while True:
            time.sleep(1)
            gone = gone + 1 if not _browser_pid() else 0
            if gone >= 2:
                if not _detached:
                    on_close()
                return
    threading.Thread(target=run, daemon=True).start()


PID_FILE = "overleaf-compiler.pid"


def _browser_pid() -> int | None:
    """専用のプロフィールで動いているブラウザの番号（プロフィールの SingletonLock が「ホスト名-番号」を指す）。
    Windows は、起動したときに残した番号と、ブラウザが開いている間ずっと占有する lockfile で確かめる。"""
    if WINDOWS:
        try:
            pid = int((PROFILE / PID_FILE).read_text())
            lock = PROFILE / "lockfile"
            if not lock.exists() or not pid_alive(pid):
                return None
            try:
                os.close(os.open(lock, os.O_RDWR))   # 開けた＝誰も占有していない（ブラウザは閉じている）
                return None
            except PermissionError:
                return pid
        except (OSError, ValueError):
            return None
    try:
        pid = int(os.readlink(PROFILE / "SingletonLock").rsplit("-", 1)[1])
        os.kill(pid, 0)
        # 終わったのに後始末されていないプロセス（ゾンビ）は、もう動いていないとみなす
        if " Z " in f" {Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[-1]} ":
            return None
        return pid
    except (OSError, ValueError, IndexError):
        return None


def close_windows() -> bool:
    """アプリのウィンドウ（専用のブラウザ）を閉じる。ブラウザのタブで開いたものは閉じられない。"""
    pid = _browser_pid()
    if not pid:
        return False
    if WINDOWS:   # まず窓を閉じるよう頼み、閉じなければ止める
        compat.kill_tree(pid, force=False)
        if not compat.wait_gone(pid, 5):
            compat.kill_tree(pid)
        return True
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        time.sleep(0.1)
        try:
            os.kill(pid, 0)
        except OSError:
            return True
    os.kill(pid, signal.SIGKILL)
    return True


def _notify(msg: str) -> None:
    """アプリの一覧から開いたときは端末が無いので、画面に出す。"""
    if sys.stderr:
        print(msg, file=sys.stderr)
    if not (sys.stderr and sys.stderr.isatty()):
        compat.notify_error(msg)


def _needs_setup() -> bool:
    """TeX Live が無い（インストーラで入れた直後など）。"""
    from .install import latexmk
    return not latexmk()


def cmd_app(a) -> None:
    if _needs_setup() and not a.background:
        # 初めて開いた：セットアップの画面（TeX Live などを入れる）を出す。終わるとそのまま一覧を開く
        try:
            import PySide6  # noqa: F401
            compat.spawn(compat.gui_command("gui.installer"))
            return
        except ImportError:
            _notify("TeX Live が入っていない。端末で  python3 -m overleaf_compiler.install  を実行して入れること")
            sys.exit(1)
    try:
        s = start_server()
    except RuntimeError as e:
        _notify(str(e))
        sys.exit(1)
    if a.background:
        return
    open_window(f"http://127.0.0.1:{s['port']}/", a.tab)


def cmd_stop(_a) -> None:
    if not stop_server() and not close_windows():
        print("裏で動いているサーバは無い")
    else:
        print("ウィンドウを閉じて、サーバを止めた")
