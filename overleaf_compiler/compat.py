"""OS ごとの違いをここに集める（Ubuntu と Windows）。ほかのモジュールは OS を調べずに、ここの関数を呼ぶ。

置き場所
  Ubuntu   データ ~/.local/share/overleaf-compiler   設定 ~/.config/overleaf-compiler   キャッシュ ~/.cache/overleaf-compiler
           コマンド ~/.local/bin
  Windows  データ %LOCALAPPDATA%\\overleaf-compiler   設定 %APPDATA%\\overleaf-compiler   キャッシュ %LOCALAPPDATA%\\overleaf-compiler\\cache
           コマンド %LOCALAPPDATA%\\overleaf-compiler\\bin（ユーザーの PATH に足す）
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

APP = "overleaf-compiler"
WINDOWS = sys.platform == "win32"
REPO = Path(__file__).resolve().parent.parent   # exe のときは同梱物の場所（_internal）
HOME = Path.home()
# PyInstaller で作った exe（Windows の setup.exe で入れたもの）
FROZEN = bool(getattr(sys, "frozen", False))
# インストーラで入れたもの（setup.exe・.deb）。リポジトリから動かしているときは False。
# .deb は /usr/lib/overleaf-compiler/.installed を置く。入れたものは原稿を書類のフォルダに置き、
# コマンドとアプリの一覧への登録はインストーラが受け持つ（セットアップの画面では作らない）
INSTALLED = FROZEN or (REPO / ".installed").exists()

if WINDOWS:
    _LOCAL = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local")
    _ROAMING = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming")
    STATE = _LOCAL / APP                 # サーバの記録・ログ・変更履歴
    CONFIG_DIR = _ROAMING / APP
    CACHE = _LOCAL / APP / "cache"
    BIN = _LOCAL / APP / "bin"
else:
    STATE = Path(os.environ.get("XDG_DATA_HOME", HOME / ".local" / "share")) / APP
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config")) / APP
    CACHE = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / APP
    BIN = HOME / ".local" / "bin"

# Windows の Python は、文字コードを指定せずに読み書きすると CP932 になる。原稿・ログ・git の出力は UTF-8 なので、
# このプロセスから起動する Python（サーバ・画面）は UTF-8 モードで動かす
if WINDOWS:
    os.environ.setdefault("PYTHONUTF8", "1")


def ensure_utf8() -> None:
    """Windows で UTF-8 モードでなければ、UTF-8 モードで自分を起動し直す（入口の __main__ から呼ぶ）。"""
    # exe は作るときに UTF-8 モードを入れてある（packaging/windows/overleaf-compiler.spec）
    if WINDOWS and not FROZEN and not sys.flags.utf8_mode:
        sys.exit(subprocess.call([sys.executable, "-X", "utf8", *sys.orig_argv[1:]]))


# ---- 実行ファイル ----
def exe(name: str) -> str:
    """Windows では .exe を付けたファイル名。"""
    return f"{name}.exe" if WINDOWS else name


def tool_in(d: Path, name: str) -> Path | None:
    """フォルダ d の中のコマンド（Windows では name.exe / name.bat / name.cmd も探す）。"""
    for n in ([f"{name}.exe", f"{name}.bat", f"{name}.cmd", name] if WINDOWS else [name]):
        if (d / n).is_file():
            return d / n
    return None


def console_python() -> str:
    """端末のある Python。Windows で pythonw.exe から起動されたときは、隣の python.exe を使う
    （pythonw の子にすると、latexmk などのたびに黒い窓が出る）。"""
    p = Path(sys.executable)
    if WINDOWS and p.name.lower() == "pythonw.exe" and (p.parent / "python.exe").exists():
        return str(p.parent / "python.exe")
    return sys.executable


def gui_python() -> str:
    """画面だけの Python（Windows では黒い窓を出さない pythonw.exe）。"""
    p = Path(sys.executable)
    if WINDOWS and (p.parent / "pythonw.exe").exists():
        return str(p.parent / "pythonw.exe")
    return sys.executable


def frozen_exe(gui: bool = False) -> Path:
    """exe のときの実行ファイル。overleaf-compiler.exe は端末用（CLI・裏のサーバ）、
    overleaf-compiler-gui.exe は窓だけ（スタートメニュー・設定・セットアップの画面）。中身は同じ。"""
    return Path(sys.executable).with_name(f"{APP}-gui.exe" if gui else f"{APP}.exe")


# exe の画面の入口の名前（packaging/entry.py が gui のモジュールへ振り分ける）
GUI_ARGS = {"gui.main": "settings", "gui.installer": "setup", "gui.uninstaller": "uninstall"}


def self_command(*args: str) -> list[str]:
    """このプログラム自身を、同じ Python（exe）で起動するコマンド（裏のサーバ）。"""
    if FROZEN:
        return [str(frozen_exe()), *args]
    return [console_python(), "-m", "overleaf_compiler", *args]


def app_command(*args: str) -> list[str]:
    """overleaf-compiler 本体を起動するコマンド（cwd=REPO で動かす）。"""
    if FROZEN:
        return [str(frozen_exe()), *args]
    if WINDOWS:
        return [console_python(), "-X", "utf8", "-m", "overleaf_compiler", *args]
    return [str(REPO / "overleaf_compiler.sh"), *args]


def gui_command(module: str) -> list[str]:
    """設定・セットアップ・削除の画面（gui.main など）を起動するコマンド（cwd=REPO で動かす）。
    exe の削除は、setup.exe が入れたアンインストーラ（「アプリと機能」と同じもの）を使う。"""
    if FROZEN:
        unins = Path(sys.executable).with_name("unins000.exe")
        if module == "gui.uninstaller" and unins.exists():
            return [str(unins)]
        return [str(frozen_exe(gui=True)), GUI_ARGS[module]]
    if WINDOWS:
        return [gui_python(), "-X", "utf8", "-m", module]
    script = {"gui.installer": "setup.sh", "gui.uninstaller": "アンインストール.sh"}.get(module)
    return [str(REPO / script)] if script else [str(REPO / "overleaf_compiler.sh"), "settings"]


# ---- 子プロセス ----
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def detached() -> dict:
    """親と切り離して動かす子プロセスの Popen の引数（端末を閉じても止まらない。Windows では窓も出さない）。"""
    return {"creationflags": _NO_WINDOW | _NEW_GROUP} if WINDOWS else {"start_new_session": True}


def group() -> dict:
    """あとで子・孫ごと止められるように、新しいグループで動かす Popen の引数。"""
    return {"creationflags": _NEW_GROUP} if WINDOWS else {"start_new_session": True}


def spawn(cmd: list[str], **kw) -> subprocess.Popen:
    """GUI のボタンなどから、切り離して起動する（出力は捨てる）。"""
    kw.setdefault("cwd", REPO)
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            **detached(), **kw)


def pid_alive(pid: int) -> bool:
    """プロセスが動いているか。Windows の os.kill(pid, 0) はプロセスを終わらせてしまうので使わない。"""
    if pid <= 0:
        return False
    if not WINDOWS:
        try:
            os.kill(pid, 0)
        except PermissionError:
            return True
        except OSError:
            return False
        return True
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5   # 権限が無いだけ（動いている）
    try:
        code = wintypes.DWORD()
        return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
    finally:
        k32.CloseHandle(h)


def kill_tree(pid: int, force: bool = True) -> None:
    """プロセスを子・孫ごと止める（latexmk が起こした platex なども残さない）。
    Ubuntu は group() で起動したプロセスグループへ SIGTERM、Windows は taskkill /T。"""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", *(["/F"] if force else []), "/PID", str(pid)],
                       capture_output=True, creationflags=_NO_WINDOW)
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass


def terminate(pid: int) -> None:
    """裏のサーバなど、自分の子ではないプロセスを止める。"""
    if WINDOWS:
        kill_tree(pid, force=True)
    else:
        os.kill(pid, signal.SIGTERM)


def wait_gone(pid: int, seconds: float) -> bool:
    for _ in range(int(seconds * 10)):
        if not pid_alive(pid):
            return True
        time.sleep(0.1)
    return not pid_alive(pid)


# ---- ファイル ----
@contextmanager
def dir_lock(folder: Path):
    """フォルダ単位の排他（画面と CLI が同時に書いても壊れない）。
    Ubuntu はフォルダそのものを flock する。Windows はフォルダを固定できないので、一時フォルダに置いた鍵のファイルを使う
    （原稿のフォルダに余計なファイルを作らない）。"""
    if not WINDOWS:
        import fcntl
        fd = os.open(folder, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        return
    import hashlib
    import msvcrt
    d = Path(tempfile.gettempdir()) / f"{APP}-locks"
    d.mkdir(exist_ok=True)
    key = hashlib.sha1(str(folder.resolve()).lower().encode()).hexdigest()[:16]
    fd = os.open(d / f"{key}.lock", os.O_RDWR | os.O_CREAT)
    try:
        while True:
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.05)
        try:
            yield
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


def open_path(p: Path | str) -> None:
    """ファイル・フォルダ・URL を、OS の既定のアプリで開く。"""
    if WINDOWS:
        os.startfile(str(p))   # type: ignore[attr-defined]
        return
    for cmd in (["xdg-open", str(p)], ["gio", "open", str(p)]):
        if shutil.which(cmd[0]):
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return


def trash(p: Path) -> bool:
    """ごみ箱へ移す。移せたら True（Ubuntu は gio trash、Windows はごみ箱）。"""
    if not WINDOWS:
        return bool(shutil.which("gio")) and subprocess.run(["gio", "trash", str(p)], capture_output=True).returncode == 0
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]
    # FO_DELETE=3、FOF_ALLOWUNDO(0x40)|FOF_NOCONFIRMATION(0x10)|FOF_SILENT(0x4)|FOF_NOERRORUI(0x400)
    op = SHFILEOPSTRUCTW(None, 3, str(p.resolve()) + "\0", None, 0x40 | 0x10 | 0x4 | 0x400, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not p.exists()


def documents_dir() -> Path:
    """書類（ドキュメント）のフォルダ。Windows は既知のフォルダ（OneDrive に移していればそちら）、Ubuntu は xdg-user-dir。"""
    if WINDOWS:
        try:
            import ctypes
            from ctypes import wintypes
            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:   # CSIDL_PERSONAL
                return Path(buf.value)
        except OSError:
            pass
        return HOME / "Documents"
    try:
        d = subprocess.run(["xdg-user-dir", "DOCUMENTS"], capture_output=True, text=True, timeout=3).stdout.strip()
        if d and Path(d) != HOME and Path(d).is_dir():
            return Path(d)
    except (OSError, subprocess.SubprocessError):
        pass
    return HOME / "Documents" if (HOME / "Documents").is_dir() else HOME


def default_data() -> Path:
    """原稿の置き場の既定。リポジトリから動かすときは今までどおり data/、インストーラで入れたものは書類/overleaf-compiler。"""
    return documents_dir() / APP if INSTALLED else REPO / "data"


def downloads_dir() -> Path:
    if not WINDOWS:
        try:
            d = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True, text=True, timeout=3).stdout.strip()
            if d and Path(d).is_dir():
                return Path(d)
        except (OSError, subprocess.SubprocessError):
            pass
    return HOME / "Downloads" if (HOME / "Downloads").is_dir() else HOME


def extract_one(url: str, suffix: str, dest: Path) -> None:
    """配布物（.tar.gz か .zip）を落とし、名前が suffix で終わる1つのファイルだけを dest に書く（gh・pandoc）。"""
    import io
    import tarfile
    import urllib.request
    import zipfile
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=300) as r:
        if url.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(r.read())) as z:
                name = next((n for n in z.namelist() if n.endswith(suffix)), None)
                if not name:
                    raise RuntimeError(f"{suffix} が配布物に無い")
                dest.write_bytes(z.read(name))
        else:
            with tarfile.open(fileobj=r, mode="r|gz") as tf:
                for m in tf:
                    if m.name.endswith(suffix):
                        dest.write_bytes(tf.extractfile(m).read())
                        break
                else:
                    raise RuntimeError(f"{suffix} が配布物に無い")
    if not WINDOWS:
        dest.chmod(0o755)


# ---- 端末・通知 ----
def open_terminal(cmd: list[str], cwd: Path | str | None = None) -> bool:
    """新しい端末の窓で cmd を動かす。Windows は Windows Terminal（無ければ新しいコンソール）。"""
    if WINDOWS:
        try:
            if wt := shutil.which("wt"):
                subprocess.Popen([wt, "-w", "new", *(["-d", str(cwd)] if cwd else []), *cmd])
            else:
                subprocess.Popen(cmd, cwd=cwd, creationflags=subprocess.CREATE_NEW_CONSOLE)
            return True
        except OSError:
            return False
    # 端末（cmd を中で動かす書き方）。Ubuntu 26.04 では標準の端末が Ptyxis になる見込み。上から順に、動いたものを使う
    terminals = [("x-terminal-emulator", ["-e"]), ("ptyxis", ["--new-window", "--"]), ("gnome-terminal", ["--"]),
                 ("kgx", ["--"]), ("konsole", ["-e"]), ("xfce4-terminal", ["-x"]), ("xterm", ["-e"])]
    for term, flag in terminals:
        if not shutil.which(term):
            continue
        try:
            p = subprocess.Popen([term, *flag, *cmd], cwd=cwd, start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if p.wait(timeout=2) != 0:
                continue
        except subprocess.TimeoutExpired:
            pass
        except OSError:
            continue
        return True
    return False


def notify_error(msg: str) -> None:
    """端末が無い（アプリの一覧から開いた）ときに、エラーを画面に出す。"""
    if WINDOWS:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, APP, 0x10)
    elif shutil.which("zenity"):
        subprocess.Popen(["zenity", "--error", f"--title={APP}", "--width=380", f"--text={msg}"])


# ---- Windows のユーザー環境（PATH・ショートカット）----
def _broadcast_env() -> None:
    import ctypes
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 0x2, 5000, None)


def user_path() -> list[str]:
    """Windows のユーザーの PATH（レジストリ HKCU\\Environment）。"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            v, _ = winreg.QueryValueEx(k, "Path")
    except OSError:
        return []
    return [x for x in v.split(";") if x]


def _set_user_path(items: list[str]) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "Path", 0, winreg.REG_EXPAND_SZ, ";".join(items))
    _broadcast_env()


def add_user_path(d: Path) -> bool:
    """ユーザーの PATH の先頭に d を足す（既にあれば何もしない）。足したら True。今のプロセスの PATH にも足す。"""
    if str(d).lower() not in [x.lower() for x in os.environ.get("PATH", "").split(os.pathsep)]:
        os.environ["PATH"] = f"{d}{os.pathsep}{os.environ.get('PATH', '')}"
    items = user_path()
    if str(d).lower() in [os.path.expandvars(x).lower().rstrip("\\") for x in items]:
        return False
    _set_user_path([str(d), *items])
    return True


def remove_user_path(match) -> list[str]:
    """ユーザーの PATH から match(項目) が真のものを外す。外した項目を返す。"""
    items = user_path()
    gone = [x for x in items if match(x)]
    if gone:
        _set_user_path([x for x in items if not match(x)])
    return gone


START_MENU = (Path(os.environ.get("APPDATA", HOME)) / "Microsoft" / "Windows" / "Start Menu" / "Programs") if WINDOWS else None
STARTUP = START_MENU / "Startup" if START_MENU else None


def make_shortcut(lnk: Path, target: str, args: str = "", cwd: Path | None = None, icon: Path | None = None,
                  desc: str = "") -> None:
    """Windows のショートカット（.lnk）を作る（スタートメニュー・スタートアップ）。"""
    lnk.parent.mkdir(parents=True, exist_ok=True)
    q = lambda s: "'" + str(s).replace("'", "''") + "'"
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({q(lnk)});$s.TargetPath={q(target)};"
          f"$s.Arguments={q(args)};$s.WorkingDirectory={q(cwd or REPO)};$s.Description={q(desc)};"
          + (f"$s.IconLocation={q(icon)};" if icon else "") + "$s.Save()")
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True,
                       creationflags=_NO_WINDOW)
    if r.returncode or not lnk.exists():
        raise RuntimeError(f"ショートカットを作れなかった: {lnk}（{r.stderr.strip()}）")
