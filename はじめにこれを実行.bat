@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
rem Python を探す（py ランチャーを優先。Microsoft Store の python の偽物を避ける）
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (where python >nul 2>nul && set "PY=python")
if not defined PY (
  echo Python 3.10 以上が必要です。https://www.python.org/downloads/ から入れてください。
  echo 入れるときに「Add python.exe to PATH」に印を付けてください。
  pause
  exit /b 1
)
%PY% -c "import sys; sys.exit(sys.version_info < (3, 10))" || (
  echo Python 3.10 以上が必要です。https://www.python.org/downloads/ から新しいものを入れてください。
  pause
  exit /b 1
)
rem overleaf-compiler のセットアップ（Windows）。最初の1回だけ、このファイルをダブルクリックする。
rem 画面（PySide6）があればセットアップの画面を開く。無ければ入れる（pip。管理者の権限は要らない）。
%PY% -c "import PySide6" 2>nul || (
  echo セットアップの画面に使う PySide6 を入れます（pip install --user PySide6。200 MB ほど）
  %PY% -m pip install --user PySide6
)
%PY% -c "import PySide6" 2>nul && (
  rem 黒い窓を残さないよう、pyw（窓の無い Python）があればそれで開く
  where pyw >nul 2>nul && (start "" pyw -3 -X utf8 -m gui.installer) || (%PY% -X utf8 -m gui.installer)
  exit /b 0
)
echo 画面を使えないため、コマンドライン版で導入します。
%PY% -X utf8 -m overleaf_compiler.install install %*
pause
