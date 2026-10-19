"""原稿のプリアンブルで本文フォントを切り替える。既存設定は残し、追加ブロックだけを戻せる。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from .project import detect_engine
from .sync import SyncError

START = '% overleaf-compiler fonts: '
END = '% end overleaf-compiler fonts\n'
BLOCK = re.compile(r'^% overleaf-compiler fonts: ([^\n]+)\n.*?^% end overleaf-compiler fonts\n', re.M | re.S)
# (id, 表示名, TeX Live のファイル名, fontconfig の「族名\t太さ」に当てる正規表現)
PRESETS = [
    ('harano-light', '原ノ味明朝 Light（細字）', 'HaranoAjiMincho-Light.otf', None),
    ('harano-regular', '原ノ味明朝 Regular（標準）', 'HaranoAjiMincho-Regular.otf', None),
    ('ipaex-mincho', 'IPAex明朝', 'ipaexm.ttf', None),
    ('harano-gothic', '原ノ味角ゴシック Medium', 'HaranoAjiGothic-Medium.otf', None),
    # 市販のフォント。TeX Live には無いので、PC に入れたもの・原稿フォルダに置いたものを族名で探す
    ('iwata-light', 'I-OTF明朝Pro L（イワタ細明朝）', 'IwaMinPro-Lt.otf',
     r'(I-OTF.*明朝|I-OTF-?Mincho|IwaMin).*\t.*\b(L|Light|Lt)\b'),
]
LATIN = {
    'original': ('原稿の指定のまま', '', ''),
    'latin-modern': ('Latin Modern', 'lmodern', 'Latin Modern Roman'),
    'termes': ('TeX Gyre Termes（Times 系）', 'tgtermes', 'TeX Gyre Termes'),
    'pagella': ('TeX Gyre Pagella（Palatino 系）', 'tgpagella', 'TeX Gyre Pagella'),
    'heros': ('TeX Gyre Heros（Helvetica 系）', 'tgheros', 'TeX Gyre Heros'),
}


def _run(args):
    if not shutil.which(args[0]):
        return ''
    try:
        r = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=15)
        return r.stdout if r.returncode == 0 else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''


def _safe_file(name):
    return not re.search(r'[{}\\%#\r\n"$&^~]', name)


def catalogue(tex: Path):
    fonts = []
    # fontconfig に登録された和文フォント。ファイルとコレクション番号を識別する。
    lines = _run(['fc-list', ':lang=ja', '--format', '%{family}\t%{style}\t%{file}\t%{index}\n']).splitlines()
    for f in sorted(tex.parent.rglob('*')):
        if f.suffix.lower() in ('.otf', '.ttf', '.ttc') and f.is_file():
            lines += _run(['fc-scan', '--format', '%{family}\t%{style}\t%{file}\t%{index}\n', str(f)]).splitlines()
    seen = set()
    for line in lines:
        parts = line.split('\t')
        if len(parts) != 4:
            continue
        family, style, file, index = parts
        if not index.isdigit() or int(index) > 65535 or not _safe_file(file) or not Path(file).is_file():
            continue
        key = (file, index)
        if key in seen:
            continue
        seen.add(key)
        font_id = 'installed-' + hashlib.sha256(repr(key).encode()).hexdigest()[:16]
        path = Path(file).resolve()
        if not _safe_file(str(path)):
            continue
        # 同梱済みフォントは zip / Overleaf へ持ち出せる相対パスで記録する。
        file = path.relative_to(tex.parent.resolve()).as_posix() if path.is_relative_to(tex.parent.resolve()) else str(path)
        # 族名は「英名,和名」のように並ぶ。和名があればそれを出す
        name = next((n for n in family.split(',') if not n.isascii()), family.split(',')[0])
        fonts.append(dict(id=font_id, label=f'{name} — {style.split(",")[0]}', project=not Path(file).is_absolute(),
                          file=file, index=int(index), available=True, local=Path(file).is_absolute(),
                          match=f'{family}\t{style}'))
    presets = []
    for ident, label, filename, family in PRESETS:
        found = _run(['kpsewhich', filename]).strip()
        match = next((f for f in fonts if Path(f['file']).name.lower() == filename.lower()
                      or family and re.search(family, f['match'], re.I)), None)
        presets.append(dict(id=ident, label=label, file=filename if found else match['file'] if match else filename,
                            index=match['index'] if match and not found else 0, available=bool(found or match),
                            local=bool(not found and match and match['local'])))
    return [dict(id='original', label='原稿の指定のまま', available=True, local=False), *presets,
            *sorted(fonts, key=lambda f: f['label'])]


def bundle(tex, japanese):
    """TeX の外（~/.local/share/fonts など）のフォントを原稿フォルダへ複製する。

    dvipdfmx は「/」を含むフォント指定（絶対パス・下の階層）を読めない。原稿フォルダの直下に置けば
    どのエンジンでもファイル名だけで見つかり、Overleaf へ渡す zip にも入る。
    複製したものを指す id（原稿フォルダのフォントとしての id）を返す。複製が要らなければそのまま返す。
    """
    font = next((f for f in catalogue(tex) if f['id'] == japanese), None)
    if not font or not font['available'] or '/' not in font.get('file', ''):
        return japanese
    src, dest = tex.parent / font['file'], tex.parent / Path(font['file']).name   # 原稿フォルダのものは相対パス
    if dest.exists() and dest.read_bytes() != src.read_bytes():
        raise SyncError(f'原稿フォルダに別の {dest.name} があるため、フォントを複製できません')
    if not dest.exists():
        shutil.copyfile(src, dest)
    copy = next((f for f in catalogue(tex) if f.get('file') == dest.name and f['index'] == font['index']), None)
    if not copy:
        raise SyncError(f'{dest.name} を原稿フォルダに複製しましたが、フォントとして読めません')
    return copy['id']


def split_settings(src):
    matches = list(BLOCK.finditer(src))
    if len(matches) > 1 or (START in src and not matches):
        raise SyncError('フォント設定ブロックが壊れているため、自動変更できません')
    if not matches:
        return src, {'japanese': 'original', 'latin': 'original'}
    m = matches[0]
    try:
        settings = json.loads(m.group(1))
        if not isinstance(settings, dict):
            raise ValueError()
    except (ValueError, TypeError):
        raise SyncError('フォント設定を読み取れません')
    return src[:m.start()] + src[m.end():], settings


def engine_of(tex):
    log = tex.with_suffix('.log')
    if log.is_file():
        m = re.search(r'format=(pdflatex|uplatex|platex|lualatex|xelatex)\b', log.read_text(errors='replace').split('\n', 1)[0])
        if m:
            return m.group(1)
    return detect_engine(tex)


def info(tex):
    src = tex.read_text(encoding='utf-8')
    _, selected = split_settings(src)
    output = _run(['pdffonts', str(tex.with_suffix('.pdf'))])
    embedded = sorted({re.sub(r'^[A-Z]{6}\+', '', line.split()[0]) for line in output.splitlines()[2:] if line.strip()})
    return dict(japanese=catalogue(tex), latin=[dict(id=k, label=v[0]) for k, v in LATIN.items()],
                selected=selected, engine=engine_of(tex), pdf_fonts=embedded)


def updated(tex, src, japanese, latin):
    if latin not in LATIN:
        raise SyncError('欧文フォントの指定が不正です')
    original, _ = split_settings(src)
    if japanese == latin == 'original':
        return original
    eng = engine_of(tex)
    lines = []
    if japanese != 'original':
        font = next((f for f in catalogue(tex) if f['id'] == japanese), None)
        if not font or not font['available']:
            raise SyncError('指定した和文フォントが見つかりません。フォントをインストールするか原稿内に配置してください')
        if '/' in font['file']:   # dvipdfmx は「/」を含む指定を読めない。先に bundle() で直下へ複製する
            raise SyncError('フォントを原稿フォルダの直下に複製してから指定してください')
        file, index = font['file'], font['index']
        if eng in ('platex', 'uplatex'):
            lines += [r'\makeatletter', r'\@ifpackageloaded{pxchfon}{}{\RequirePackage[noalphabet]{pxchfon}}',
                      r'\makeatother', rf'\setminchofont[{index}]{{{file}}}',
                      r'\AtBeginDocument{\renewcommand{\kanjifamilydefault}{\mcdefault}\mcfamily}']
        elif eng == 'lualatex':
            lines += [r'\RequirePackage{luatexja-fontspec}', rf'\setmainjfont[FontIndex={index}]{{{file}}}',
                      r'\AtBeginDocument{\renewcommand{\kanjifamilydefault}{\mcdefault}\mcfamily}']
        elif eng == 'xelatex':
            lines += [r'\RequirePackage{xeCJK}', rf'\setCJKmainfont[FontIndex={index}]{{{file}}}']
        else:
            raise SyncError('和文フォントの切り替えは pLaTeX・upLaTeX・LuaLaTeX・XeLaTeX に対応しています')
    if latin != 'original':
        _, package, family = LATIN[latin]
        if eng in ('lualatex', 'xelatex'):
            lines += [r'\RequirePackage{fontspec}', rf'\setmainfont{{{family}}}']
        else:
            # 文書クラスが読み込んだ欧文パッケージを維持し、本文の族だけ切り替える。
            roman = {'latin-modern': 'lmr', 'termes': 'qtm', 'pagella': 'qpl', 'heros': 'qhv'}[latin]
            # lmodern 自体は数式も変更するため、.fd の自動読込に任せる。
            lines += ([] if latin == 'latin-modern' else [rf'\RequirePackage{{{package}}}']) + [
                rf'\AtBeginDocument{{\renewcommand{{\rmdefault}}{{{roman}}}\renewcommand{{\familydefault}}{{\rmdefault}}\rmfamily}}']
    begin = re.search(r'^[ \t]*\\begin\s*\{document\}', original, re.M)
    if not begin:
        raise SyncError('主文書の \\begin{document} が見つかりません')
    settings = json.dumps(dict(japanese=japanese, latin=latin), ensure_ascii=True)
    block = START + settings + '\n' + '\n'.join(lines) + '\n' + END
    return original[:begin.start()] + block + original[begin.start():]
