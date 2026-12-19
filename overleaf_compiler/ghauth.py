"""GitHub との連携（Git の画面の「原稿」で使う）。GitHub 公式の gh（GitHub CLI）に任せる。

ログインはデバイスコード方式：画面に出た8文字のコードを、ブラウザの github.com/login/device に入れて許可する。
アプリはパスワードもトークンも保存しない。保存は gh が行う（システムの鍵束か ~/.config/gh）ので、アプリを閉じても覚えている。
「連携をやめる」は gh auth logout。gh が無ければ ~/.local/bin に入れる（sudo 不要）。
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import threading
import urllib.request

from .compat import BIN, WINDOWS, exe, extract_one

HOST = "github.com"


class GhError(Exception):
    pass


def find_gh() -> str | None:
    if p := shutil.which("gh"):
        return p
    return str(BIN / exe("gh")) if (BIN / exe("gh")).exists() else None


def install_gh(_=None) -> dict:
    """gh の公式のリリースを ~/.local/bin（Windows は %LOCALAPPDATA%/overleaf-compiler/bin）に入れる。"""
    if find_gh():
        return {"gh": find_gh()}
    arch = "arm64" if platform.machine() in ("aarch64", "arm64") else "amd64"
    try:
        with urllib.request.urlopen("https://api.github.com/repos/cli/cli/releases/latest", timeout=30) as r:
            tag = json.load(r)["tag_name"]
        if WINDOWS:
            url = f"https://github.com/cli/cli/releases/download/{tag}/gh_{tag[1:]}_windows_{arch}.zip"
            extract_one(url, "bin/gh.exe", BIN / "gh.exe")
        else:
            url = f"https://github.com/cli/cli/releases/download/{tag}/gh_{tag[1:]}_linux_{arch}.tar.gz"
            extract_one(url, "/bin/gh", BIN / "gh")
    except Exception as e:
        raise GhError(f"gh を入れられなかった（{e}）")
    if not find_gh():
        raise GhError("gh を入れられなかった")
    return {"gh": find_gh()}


def _gh(*args: str, user: str | None = None, timeout: float = 60, input: str | None = None) -> str:
    exe = find_gh()
    if not exe:
        raise GhError("gh（GitHub CLI）が入っていない")
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"}
    if user:
        env["GH_TOKEN"] = token(user)
    r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout, env=env, input=input)
    if r.returncode:
        raise GhError((r.stderr or r.stdout).strip()[:800] or f"gh {args[0]} に失敗した")
    return r.stdout


# ---- アカウント ----
def accounts(_=None) -> dict:
    """連携しているアカウント（gh に保存されているもの）。"""
    if not find_gh():
        return {"gh": False, "accounts": []}
    exe = find_gh()
    r = subprocess.run([exe, "auth", "status", "--hostname", HOST, "--json", "hosts"], capture_output=True, text=True,
                       timeout=30, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
    try:
        hosts = json.loads(r.stdout or "{}").get("hosts", {}).get(HOST, [])
    except json.JSONDecodeError:
        hosts = []
    return {"gh": True, "accounts": [{"login": h.get("login"), "active": bool(h.get("active")), "ok": h.get("state") == "success",
                                      "scopes": h.get("scopes", "")} for h in hosts if h.get("login")],
            "login": _login_state()}


def token(user: str) -> str:
    exe = find_gh()
    r = subprocess.run([exe, "auth", "token", "--hostname", HOST, "--user", user], capture_output=True, text=True, timeout=30)
    if r.returncode or not r.stdout.strip():
        raise GhError(f"{user} の連携が切れている。もう一度ログインする")
    return r.stdout.strip()


def logout(body: dict) -> dict:
    """連携をやめる（gh に保存された、そのアカウントの権限を消す）。"""
    user = str(body.get("user", ""))
    exe = find_gh()
    if not exe or not user:
        raise GhError("アカウントを選ぶ")
    r = subprocess.run([exe, "auth", "logout", "--hostname", HOST, "--user", user], capture_output=True, text=True, timeout=30)
    if r.returncode:
        raise GhError((r.stderr or r.stdout).strip()[:500])
    return accounts()


# ---- デバイスコードでのログイン（裏で gh auth login --web を動かし、コードを画面に出す）----
_login: dict = {"proc": None, "code": "", "url": "", "state": "idle", "error": ""}


def _login_state() -> dict:
    p = _login["proc"]
    if p is not None and p.poll() is not None and _login["state"] == "waiting":
        _login["state"] = "done" if p.returncode == 0 else "error"
    return {k: _login[k] for k in ("code", "url", "state", "error")}


def login_start(_=None) -> dict:
    """新しいアカウントで連携する。"""
    return _device(["auth", "login", "--hostname", HOST, "--git-protocol", "https", "--web", "--skip-ssh-key",
                    "--scopes", "repo,read:org"])


def _device(args: list[str]) -> dict:
    """デバイスコードの手続きを裏で動かし、コードが出るまで待って返す。"""
    exe = find_gh()
    if not exe:
        raise GhError("gh（GitHub CLI）が入っていない")
    old = _login["proc"]
    if old is not None and old.poll() is None:
        old.terminate()
    # BROWSER=true：gh 自身はブラウザを開かない（画面の「GitHub を開く」で開く）
    env = {**os.environ, "BROWSER": "true", "GH_PROMPT_DISABLED": "1"}
    p = subprocess.Popen([exe, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, env=env)
    _login.update(proc=p, code="", url="https://github.com/login/device", state="starting", error="")

    def read():
        tail = []
        for line in p.stdout:
            tail = (tail + [line.strip()])[-6:]
            if m := re.search(r"one-time code:\s*([A-Z0-9]{4}-[A-Z0-9]{4})", line):
                _login.update(code=m.group(1), state="waiting")
            if m := re.search(r"(https://github\.com/login/device\S*)", line):
                _login["url"] = m.group(1)
        p.wait()
        if p.returncode:
            _login.update(state="error", error=" ".join(t for t in tail if t and "clipboard" not in t.lower())[-400:])
        else:
            _login["state"] = "done"
    threading.Thread(target=read, daemon=True).start()
    for _ in range(100):   # コードが出るまで少し待つ
        if _login["code"] or _login["state"] == "error":
            break
        threading.Event().wait(0.1)
    return _login_state()


def login_cancel(_=None) -> dict:
    p = _login["proc"]
    if p is not None and p.poll() is None:
        p.terminate()
    _login.update(state="idle", code="")
    return _login_state()


# ---- リポジトリとブランチ ----
def owners(q: dict) -> dict:
    """新しいリポジトリを作れる所（自分と、所属する組織）。"""
    user = q.get("user", "")
    orgs = json.loads(_gh("api", "user/orgs", "--paginate", user=user) or "[]")
    return {"owners": [user] + [o["login"] for o in orgs]}


def repos(q: dict) -> dict:
    user = q.get("user", "")
    out = _gh("api", "user/repos?per_page=100&sort=updated&affiliation=owner,collaborator,organization_member",
              "--paginate", "--jq", ".[] | {full_name, private, default_branch, updated_at, description}", user=user,
              timeout=120)
    items = [json.loads(l) for l in out.splitlines() if l.strip()]
    return {"repos": items}


def create_repo(body: dict) -> dict:
    user, owner, name = body.get("user", ""), body.get("owner", ""), str(body.get("name", "")).strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", name):
        raise GhError("リポジトリの名前は英数字と - _ . だけ（日本語は使えない）")
    path = "user/repos" if owner == user else f"orgs/{owner}/repos"
    priv = "true" if body.get("private", True) else "false"
    r = json.loads(_gh("api", "-X", "POST", path, "-f", f"name={name}", "-F", f"private={priv}",
                       "-f", f"description={body.get('description', '')}", user=user))
    return {"full_name": r["full_name"], "private": r["private"], "default_branch": r.get("default_branch") or "main"}


def branches(q: dict) -> dict:
    user, full = q.get("user", ""), q.get("repo", "")
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", full):
        raise GhError("リポジトリを選ぶ")
    out = _gh("api", f"repos/{full}/branches?per_page=100", "--paginate", "--jq", ".[].name", user=user)
    info = json.loads(_gh("api", f"repos/{full}", user=user))
    return {"branches": [b for b in out.splitlines() if b], "default": info.get("default_branch") or "main",
            "private": info.get("private", True), "empty": info.get("size", 0) == 0 and not out.strip()}


# ---- リポジトリとブランチの管理（名前・公開／非公開・既定のブランチ・ブランチ・削除）----
FULL = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")


def _repo(body: dict) -> tuple[str, str]:
    user, full = str(body.get("user", "")), str(body.get("repo", ""))
    if not user or not FULL.fullmatch(full):
        raise GhError("アカウントとリポジトリを選ぶ")
    return user, full


def user_info(user: str) -> dict:
    return json.loads(_gh("api", "user", user=user))


# ---- 共同編集者（持ち主の側）と、届いた招待（相手の側）----
_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")


GET = {"accounts": accounts, "owners": owners, "repos": repos, "branches": branches}
POST = {"install": install_gh, "login": login_start, "login_cancel": login_cancel, "logout": logout, "create": create_repo}
