#!/bin/bash
# overleaf-compiler_<版>_all.deb を作る（Ubuntu）。GitHub Actions（.github/workflows/release.yml）も同じものを使う。
#
#   bash packaging/linux/build-deb.sh            → dist/overleaf-compiler_<版>_all.deb
#   sudo apt install ./dist/overleaf-compiler_<版>_all.deb   で入れる（App Center でダブルクリックでもよい）
#   sudo apt remove overleaf-compiler                        で消す（原稿・TeX Live は残る）
#
# 入れるもの   本体（/usr/lib/overleaf-compiler）・コマンド（/usr/bin/overleaf-compiler）・アプリの一覧とアイコン
# 入れないもの TeX Live・pandoc・gh（初めて開いたときのセットアップの画面で ~/texlive・~/.local/bin に入れる）
# Python は Ubuntu のものを使う（同梱しない）。画面の PySide6 は依存として apt が入れる
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
ROOT="$(pwd)"

VERSION="${OC_VERSION:-$(sed -n 's/^version *= *"\([^"]*\)".*/\1/p' pyproject.toml | tr -d '\r')}"
PKG="overleaf-compiler"
# 組み立ては一時フォルダで（Windows のフォルダ /mnt/c の上だと、ファイルの権限が正しく付かないため）
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
STAGE="$WORK/${PKG}_${VERSION}_all"
LIB="$STAGE/usr/lib/$PKG"
echo "$PKG $VERSION を作る"

mkdir -p "$LIB" "$STAGE/usr/bin" "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/scalable/apps" "$STAGE/usr/share/doc/$PKG" "$STAGE/DEBIAN"

# 本体。原稿（data/）・テスト・開発用のものは入れない
cp -r overleaf_compiler gui share "$LIB/"
cp overleaf_compiler.sh setup.sh アンインストール.sh "$LIB/"
find "$LIB" -name "__pycache__" -prune -exec rm -rf {} +
find "$LIB" -name "*.pyc" -delete
find "$LIB" -type d -exec chmod 755 {} +
find "$LIB" -type f -exec chmod 644 {} +
touch "$LIB/.installed"   # compat.INSTALLED：原稿は 書類/overleaf-compiler、コマンドと一覧の登録はこの .deb が受け持つ
chmod 755 "$LIB/overleaf_compiler.sh" "$LIB/setup.sh" "$LIB/アンインストール.sh"
ln -s "../lib/$PKG/overleaf_compiler.sh" "$STAGE/usr/bin/$PKG"

# アプリの一覧（右クリックの項目つき）とアイコン
sed -e "s|@EXEC@|/usr/bin/$PKG|g" -e "s|@ICON@|$PKG|g" share/$PKG.desktop.in > "$STAGE/usr/share/applications/$PKG.desktop"
cp share/$PKG.svg "$STAGE/usr/share/icons/hicolor/scalable/apps/$PKG.svg"
cp README.md "$STAGE/usr/share/doc/$PKG/README.md"

SIZE=$(du -sk "$STAGE/usr" | cut -f1)
cat > "$STAGE/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Section: tex
Priority: optional
Architecture: all
Installed-Size: $SIZE
Depends: python3 (>= 3.10), python3-pyside6.qtwidgets, python3-pyside6.qtgui, python3-pyside6.qtcore, perl, xdg-utils
Recommends: git
Suggests: libreoffice-writer, poppler-utils
Maintainer: kurokara-YK <noreply@github.com>
Homepage: https://github.com/kurokara-YK/overleaf_compiler
Description: Overleaf の原稿をローカルで編集・コンパイルする
 Overleaf からダウンロードした LaTeX の原稿を、Overleaf と同じ画面のまま
 ローカルで直して組み、Overleaf へ戻す zip を作る。
 TeX Live は、初めて開いたときのセットアップの画面でホームフォルダ（~/texlive）に入れる。
EOF

# 消すときに、裏のサーバとアプリのウィンドウを止める（使っている全員の分）
cat > "$STAGE/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "upgrade" ]; then
    pkill -f "overleaf_compiler serve" 2>/dev/null || true
fi
exit 0
EOF
chmod 755 "$STAGE/DEBIAN/prerm"

mkdir -p dist
dpkg-deb --root-owner-group --build "$STAGE" "dist/${PKG}_${VERSION}_all.deb"
ls -la "dist/${PKG}_${VERSION}_all.deb"
