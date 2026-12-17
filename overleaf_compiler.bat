@echo off
rem overleaf-compiler の起動（Windows）。インストール不要。overleaf_compiler.sh と同じ。
rem   overleaf_compiler.bat settings  設定・状態の画面（PySide6）
setlocal
set "HERE=%~dp0"
set "PYTHONPATH=%HERE:~0,-1%;%PYTHONPATH%"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
if /i "%~1"=="settings" (
  cd /d "%HERE%" && %PY% -X utf8 -m gui.main
  exit /b
)
%PY% -X utf8 -m overleaf_compiler %*
