"""SVG から複数サイズ（16〜256px、PNG 圧縮）の .ico を作る。share/overleaf-compiler.ico はこれで作ったもの。

  python packaging/make_ico.py share/overleaf-compiler.svg share/overleaf-compiler.ico   （PySide6 が要る）
"""
import struct, sys
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
app = QGuiApplication([])
src, dst = sys.argv[1], sys.argv[2]
r = QSvgRenderer(src)
pngs = []
for n in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256):
    img = QImage(n, n, QImage.Format_ARGB32); img.fill(Qt.transparent)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing); r.render(p); p.end()
    ba = QByteArray(); b = QBuffer(ba); b.open(QIODevice.WriteOnly); img.save(b, "PNG"); pngs.append((n, bytes(ba)))
head = struct.pack("<HHH", 0, 1, len(pngs)); off = 6 + 16 * len(pngs); ents = b""; body = b""
for n, d in pngs:
    ents += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(d), off + len(body)); body += d
open(dst, "wb").write(head + ents + body)
print(dst, len(head + ents + body), "bytes")
