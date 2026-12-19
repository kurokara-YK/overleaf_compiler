# PyInstaller の設定。packaging/windows/build.ps1 から使う（pyinstaller packaging/windows/overleaf-compiler.spec）。
#
# 同じ中身から2つの exe を作り、1つのフォルダ（dist/overleaf-compiler）にまとめる。
#   overleaf-compiler.exe       端末用（CLI と裏のサーバ。窓は出さずに起動される）
#   overleaf-compiler-gui.exe   窓だけ（スタートメニュー・設定・セットアップの画面）
# 1ファイルにまとめない（onedir）のは、起動が速く、ウイルス対策ソフトに誤検知されにくいため。
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parents[1]
ICON = ROOT / "share" / "overleaf-compiler.ico"   # 16〜256px（packaging/make_ico.py で SVG から作ったもの）

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "overleaf_compiler" / "static"), "overleaf_compiler/static"),   # 画面（pdf.js・CodeMirror・フォントも）
        (str(ROOT / "share"), "share"),                                             # アイコン
        (str(ROOT / "gui" / "style.qss"), "gui"),                                   # 設定・セットアップの画面の見た目
    ],
    # 関数の中で import しているものも漏れなく入れる
    hiddenimports=collect_submodules("overleaf_compiler") + collect_submodules("gui"),
    excludes=["tkinter", "unittest", "pydoc_data"],
    noarchive=False,
)
pyz = PYZ(a.pure)
# Windows の Python は文字コードを指定しないと CP932 で読む。原稿・ログは UTF-8 なので UTF-8 モードで動かす
utf8 = [("X utf8", None, "OPTION")]   # python -X utf8 と同じ

cli = EXE(pyz, a.scripts, utf8, exclude_binaries=True, name="overleaf-compiler", console=True,
          icon=str(ICON) if ICON.exists() else None)
gui = EXE(pyz, a.scripts, utf8, exclude_binaries=True, name="overleaf-compiler-gui", console=False,
          icon=str(ICON) if ICON.exists() else None)
COLLECT(cli, gui, a.binaries, a.datas, name="overleaf-compiler")
