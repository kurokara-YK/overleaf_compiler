import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from overleaf_compiler import fonts
from overleaf_compiler.sync import SyncError

SOURCE = r'''\documentclass[uplatex,dvipdfmx]{jsarticle}
\usepackage[haranoaji,noalphabet]{pxchfon}
\usepackage{newtxtext,newtxmath}
\begin{document}
\section{見出し}
日本語の本文。 Latin text. $\alpha+\beta=\sum_{i=1}^{n}x_i^2$
\end{document}
'''


class FontSettingsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='oc-font-settings-')
        self.addCleanup(self.tmp.cleanup)
        self.tex = Path(self.tmp.name) / 'main.tex'
        self.tex.write_text(SOURCE)

    def test_restore_is_exact_and_switch_does_not_stack(self):
        with patch.object(fonts, 'catalogue', return_value=[dict(id='light', file='Light.otf', index=0, available=True)]):
            changed = fonts.updated(self.tex, SOURCE, 'light', 'termes')
            changed = fonts.updated(self.tex, changed, 'light', 'latin-modern')
        self.assertEqual(changed.count(fonts.START), 1)
        self.assertEqual(fonts.bundle(self.tex, 'original'), 'original')   # 画面で「原稿の指定のまま」を選んだとき
        self.assertEqual(fonts.updated(self.tex, changed, 'original', 'original'), SOURCE)

    def test_missing_and_arbitrary_fonts_are_rejected(self):
        with patch.object(fonts, 'catalogue', return_value=[dict(id='iwata', available=False)]):
            for name in ('iwata', '\\input{secret}', '../font.otf'):
                with self.assertRaises(SyncError):
                    fonts.updated(self.tex, SOURCE, name, 'original')

    def test_damaged_block_is_not_overwritten(self):
        with self.assertRaises(SyncError):
            fonts.updated(self.tex, fonts.START + '{}\n' + SOURCE, 'original', 'original')

    def compile(self, engine='uplatex'):
        args = [engine, '-interaction=nonstopmode', '-halt-on-error', self.tex.name]
        for cmd in (args, ['dvipdfmx', 'main.dvi']) if engine in ('uplatex', 'platex') else (args,):
            r = subprocess.run(cmd, cwd=self.tex.parent, capture_output=True, text=True, timeout=90)
            self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-5000:])
        output = subprocess.check_output(['pdffonts', str(self.tex.with_suffix('.pdf'))], text=True)
        return {re.sub(r'^[A-Z]{6}\+', '', row.split()[0]) for row in output.splitlines()[2:]}

    @unittest.skipUnless(all(shutil.which(t) for t in ('uplatex', 'dvipdfmx', 'pdffonts')), 'TeX Live が必要')
    def test_uptex_pdf_changes_font_and_restores_math(self):
        baseline = self.compile()
        for choice, expected in [('harano-light', 'HaranoAjiMincho-Light'), ('ipaex-mincho', 'IPAexMincho')]:
            self.tex.write_text(fonts.updated(self.tex, self.tex.read_text(), choice, 'latin-modern'))
            actual = self.compile()
            self.assertTrue(any(expected.lower() in f.lower() for f in actual), actual)
            self.assertTrue(any('LMRoman' in f for f in actual), actual)
            self.assertEqual({f for f in baseline if 'NewTX' in f or 'txsys' in f},
                             {f for f in actual if 'NewTX' in f or 'txsys' in f})
        self.tex.write_text(fonts.updated(self.tex, self.tex.read_text(), 'original', 'original'))
        self.assertEqual(self.compile(), baseline)

    @unittest.skipUnless(all(shutil.which(t) for t in ('uplatex', 'dvipdfmx', 'pdffonts', 'fc-scan', 'kpsewhich')),
                         'TeX Live と fontconfig が必要')
    def test_font_below_folder_is_copied_to_top(self):
        # dvipdfmx は「/」を含むフォント指定を読めないので、直下に複製してファイル名で指す
        (self.tex.parent / 'fonts').mkdir()
        shutil.copyfile(subprocess.check_output(['kpsewhich', 'ipaexm.ttf'], text=True).strip(),
                        self.tex.parent / 'fonts' / 'ipaexm.ttf')
        font = next(f for f in fonts.catalogue(self.tex) if f.get('file') == 'fonts/ipaexm.ttf')
        with self.assertRaises(SyncError):
            fonts.updated(self.tex, SOURCE, font['id'], 'original')
        copied = fonts.bundle(self.tex, font['id'])
        self.assertTrue((self.tex.parent / 'ipaexm.ttf').is_file())
        self.tex.write_text(fonts.updated(self.tex, SOURCE, copied, 'original'))
        self.assertIn(r'\setminchofont[0]{ipaexm.ttf}', self.tex.read_text())
        self.assertEqual(fonts.info(self.tex)['selected']['japanese'], copied)
        self.assertTrue(any('IPAexMincho' in f for f in self.compile()))

    @unittest.skipUnless(all(shutil.which(t) for t in ('lualatex', 'pdffonts')), 'LuaLaTeX が必要')
    def test_unicode_engines(self):
        for engine, preamble in [('lualatex', r'\documentclass{ltjsarticle}'),
                                 ('xelatex', r'\documentclass{article}\usepackage{xeCJK}')]:
            with self.subTest(engine=engine):
                if not shutil.which(engine):
                    continue
                for f in self.tex.parent.glob('main.*'):
                    if f != self.tex:
                        f.unlink()
                src = preamble + '\n' + '\\begin{document}\n日本語の本文。 Latin text.\n\\end{document}\n'
                self.tex.write_text(src)
                self.tex.write_text(fonts.updated(self.tex, src, 'harano-light', 'termes'))
                actual = self.compile(engine)
                self.assertTrue(any('HaranoAjiMincho-Light' in f for f in actual), actual)
                self.assertTrue(any('TeXGyreTermes' in f for f in actual), actual)


if __name__ == '__main__':
    unittest.main()
