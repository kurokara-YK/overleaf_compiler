"""実際の TeX / dvipdfmx で，初回と保存後のフォント・数式の描画を比較する。"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from overleaf_compiler.builder import Watcher


TOOLS = ("latexmk", "uplatex", "dvipdfmx", "pdffonts", "pdftoppm")
RC = "$latex = 'uplatex %O %S';\n$dvipdf = 'dvipdfmx -f font.map %O -o %D %S';\n$pdf_mode = 3;\n"
SOURCE = r"""\documentclass[uplatex]{jsarticle}
\usepackage{amsmath}
\begin{document}
日本語の本文。 Latin text.
\[ \alpha + \beta = \sum_{i=1}^{n} \frac{x_i^2}{\sqrt{2\pi}} \]
\end{document}
"""


@unittest.skipUnless(all(shutil.which(t) for t in TOOLS), "TeX Live / poppler-utils が必要")
class FontConsistencyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="oc-font-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tex = self.root / "main.tex"
        self.tex.write_text(SOURCE)
        self.map = self.root / "font.map"
        self.set_map("HaranoAjiGothic-Medium")
        self.rc = self.root / "latexmkrc"
        self.rc.write_text(RC)
        self.watcher = Watcher(self.tex)
        # 設定削除後の形式キャッシュも一時フォルダに置く。
        self.watcher._fmt_dir = lambda: self.root / "fmt-cache"

    def set_map(self, font):
        self.map.write_text(f"uprml-h UniJIS2004-UTF16-H {font}.otf\n")

    def fonts(self):
        self.assertTrue(self.watcher.ok, self.watcher.errors)
        return subprocess.check_output(["pdffonts", str(self.watcher.pdf)], text=True)

    def pixels(self):
        return subprocess.check_output(["pdftoppm", "-r", "72", "-singlefile", str(self.watcher.pdf)])

    def test_save_preserves_fonts_and_math_rendering(self):
        for name in ("latexmkrc", ".latexmkrc"):
            with self.subTest(config=name):
                dest = self.root / name
                if self.rc != dest:
                    self.rc.rename(dest)
                    self.rc = dest
                self.watcher._full(force=True)
                self.assertIn("HaranoAjiGothic-Medium", self.fonts())
                self.assertIn("CMMI", self.fonts())
                before = self.pixels()
                self.tex.write_text(self.tex.read_text() + "% saved\n")
                self.watcher._incremental()
                self.assertIn("HaranoAjiGothic-Medium", self.fonts())
                self.assertEqual(before, self.pixels())

    def test_font_map_change_is_detected_and_applied(self):
        self.watcher._full(force=True)
        before = self.watcher._snapshot()
        self.set_map("HaranoAjiMincho-Regular")
        after = self.watcher._snapshot()
        self.assertIn(str(self.map), before)
        self.assertNotEqual(before[str(self.map)], after[str(self.map)])
        self.watcher._incremental()
        self.assertIn("HaranoAjiMincho-Regular", self.fonts())
        self.assertNotIn("HaranoAjiGothic-Medium", self.fonts())

    def test_config_removal_and_addition_are_detected_and_applied(self):
        self.watcher._full(force=True)
        before = self.watcher._snapshot()
        self.rc.unlink()
        self.assertIsNotNone(before[str(self.rc)])
        self.assertIsNone(self.watcher._snapshot()[str(self.rc)])
        self.watcher._incremental()
        self.assertIn("HaranoAjiMincho-Regular", self.fonts())
        self.rc.write_text(RC)
        self.assertIsNotNone(self.watcher._snapshot()[str(self.rc)])
        self.watcher._incremental()
        self.assertIn("HaranoAjiGothic-Medium", self.fonts())


if __name__ == "__main__":
    unittest.main()
