"""exe（PyInstaller）の入口。リポジトリから動かすときは使わない（python -m overleaf_compiler / gui.main など）。

  overleaf-compiler.exe <コマンド>      端末で使うコマンド（serve・check・app・stop など。overleaf-compiler と同じ）
  overleaf-compiler-gui.exe app         スタートメニューから開く（窓だけ。黒い窓は出ない）
  overleaf-compiler-gui.exe settings    設定・状態の画面
  overleaf-compiler-gui.exe setup       セットアップの画面（TeX Live などを入れる）
"""
import importlib
import sys

GUI = {"settings": "gui.main", "setup": "gui.installer", "uninstall": "gui.uninstaller"}

if __name__ == "__main__":
    # 端末への出力も UTF-8 にする（Windows の端末・リダイレクト先は既定で CP932 になり、「—」などで落ちる）
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if sys.argv[1:] == ["--build-check"]:   # build.ps1 が、作った exe を確かめる（UTF-8 モード・同梱物）
        from overleaf_compiler import compat, server
        print(f"utf8_mode={sys.flags.utf8_mode} static={(server.STATIC / 'index.html').is_file()} "
              f"icon={(compat.REPO / 'share' / 'overleaf-compiler.svg').is_file()} frozen={compat.FROZEN}")
        sys.exit(0 if sys.flags.utf8_mode and compat.FROZEN else 1)
    if len(sys.argv) > 1 and sys.argv[1] in GUI:
        sys.exit(importlib.import_module(GUI[sys.argv[1]]).main())
    from overleaf_compiler.cli import main
    main()
