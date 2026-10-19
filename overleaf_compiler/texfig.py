"""Word・HTML・Markdown に書き出す前の下ごしらえ（pandoc が読めない部分を、読める形にする）。

  - \\input・\\include を展開する（章ファイルの中の図や表も扱えるように）
  - TikZ の図と、複雑な表（\\multicolumn・\\multirow・\\shortstack を使うもの）は、同じ文書クラスとプリアンブルで
    その部分だけを LaTeX に組ませて PNG にし、\\includegraphics に置き換える（見出しの \\caption・\\label は残す）
  - 別の行に出す数式（equation・align・\\[ \\] など）も同じように画像にする。式の番号は元の組版（.aux）と同じにする
  - \\ref・\\eqref・\\cite を、元の組版（.aux・.bbl）と同じ番号の文字にする
  - 簡単な数式（$\\pm$・$-$ など）と \\, を普通の文字にする
  - よくある学会のクラスの題目・著者・概要の命令（\\name・\\abst など）を、pandoc が分かる形にする
組んだ PNG は中身が変わるまで使い回す（~/.cache/overleaf-compiler/word/figs）。
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .project import latexmk_args

failed = 0   # 直前の figures_to_images で組めなかった図・表の数（Word の表示を作り置きするか決める）
FIG_CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "overleaf-compiler" / "word" / "figs"
_SIMPLE_MATH = {r"\pm": "±", "-": "−", "+": "+", r"\times": "×", r"\mp": "∓", r"\sim": "〜", r"\circ": "°",
                r"\degree": "°", r"\cdot": "・", r"\leq": "≤", r"\geq": "≥", r"\le": "≤", r"\ge": "≥", r"\approx": "≈"}
_COMPLEX_TABLE = re.compile(r"\\(?:multicolumn|multirow|shortstack|makecell)\b")


def group(text: str, i: int) -> int:
    """text[i] の { に対応する } の次の位置。対応しなければ -1。"""
    depth = 0
    j = i
    while j < len(text):
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return -1


def strip_comments(text: str) -> str:
    return re.sub(r"(?<!\\)%.*", "", text)


def expand_inputs(text: str, base: Path, depth: int = 0) -> str:
    if depth > 8:
        return text
    def rep(m):
        name = m.group(2).strip()
        for cand in (base / name, base / f"{name}.tex"):
            if cand.is_file():
                return expand_inputs(strip_comments(cand.read_text(errors="replace")), base, depth + 1)
        return m.group(0)
    return re.sub(r"\\(input|include)\s*\{([^}]+)\}", rep, text)


def simple_text(text: str) -> str:
    """$\\pm$ のような1記号だけの数式と、\\, などの空白を普通の文字にする（Word の数式にすると崩れて見えるため）。"""
    for k, v in _SIMPLE_MATH.items():
        text = text.replace(f"${k}$", v).replace(f"${{{k}}}$", v)
    text = re.sub(r"\$\\pm\s*(\d+(?:\.\d+)?)\$", r"±\1", text)
    return text.replace("\\,", "\u2009").replace("\\;", " ").replace("\\:", " ")


def title_macros(text: str) -> str:
    """学会のクラスにある題目・著者・概要の命令を、pandoc が分かる \\author・abstract にする。"""
    if not re.search(r"\\author\s*[\[{]", text):
        m = re.search(r"\\(?:name|jname|authors?jp)\s*\{", text)
        if m:
            e = group(text, m.end() - 1)
            if e > 0:
                text = text[:m.start()] + "\\author{" + text[m.end():e - 1] + "}" + text[e:]
    if "\\begin{abstract}" not in text:
        m = re.search(r"\\(?:abst|jabstract|abstractjp)\s*\{", text.split("\\begin{document}")[-1])
        if m:
            off = text.find("\\begin{document}") + len("\\begin{document}") if "\\begin{document}" in text else 0
            s, e = off + m.start(), group(text, off + m.end() - 1)
            if e > 0:
                body = text[off + m.end():e - 1]
                text = text[:s] + text[e:]
                text = re.sub(r"\\maketitle", lambda _: "\\maketitle\n\\begin{abstract}\n" + body + "\n\\end{abstract}\n", text, count=1) \
                    if "\\maketitle" in text else text.replace("\\begin{document}", "\\begin{document}\n\\begin{abstract}\n" + body + "\n\\end{abstract}\n", 1)
    return text


def _render(tex: Path, preamble: str, body: str) -> Path | None:
    """preamble の文書で body だけを組んで、余白を切った PNG にする。組めなければ None。"""
    h = hashlib.sha1((preamble + "\0" + body + "\0" + _assets_sig(tex.parent, body)).encode()).hexdigest()[:20]
    png = FIG_CACHE / f"{h}.png"
    if png.exists():
        return png
    FIG_CACHE.mkdir(parents=True, exist_ok=True)
    out = FIG_CACHE / f"build-{h}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    # 原稿のフォルダには何も書かない。キャッシュの中で組み、原稿のフォルダ（画像・クラスファイル）は TEXINPUTS で読む
    src = out / f"ocfig-{h}.tex"
    src.write_text(preamble + "\n\\begin{document}\n\\pagestyle{empty}\\thispagestyle{empty}\n\\noindent\n"
                   + body + "\n\\end{document}\n")
    rc = tex.parent / "latexmkrc"
    env = {**os.environ, "max_print_line": "10000", "TEXINPUTS": f"{tex.parent}//:" + os.environ.get("TEXINPUTS", ""),
           "BIBINPUTS": f"{tex.parent}:"}
    try:
        subprocess.run(["latexmk", "-g", "-interaction=nonstopmode", *(["-r", str(rc)] if rc.is_file() else []),
                        *latexmk_args(tex), src.name], cwd=out, capture_output=True, timeout=180, env=env)
        pdf = out / f"{src.stem}.pdf"
        if not pdf.exists():
            return None
        crop = out / "crop.pdf"
        subprocess.run(["pdfcrop", "--margins", "4", str(pdf), str(crop)], capture_output=True, timeout=60, cwd=out)
        subprocess.run(["pdftoppm", "-png", "-singlefile", "-f", "1", "-l", "1", "-r", "300",
                        str(crop if crop.exists() else pdf), str(png.with_suffix(""))], capture_output=True, timeout=60)
        if png.exists():
            try:   # 300 dpi と書いておくと、pandoc が組んだときと同じ大きさで貼る
                from PIL import Image
                with Image.open(png) as im:
                    im.save(png, dpi=(300, 300))
            except Exception:
                pass
        return png if png.exists() else None
    except (subprocess.TimeoutExpired, OSError):
        return None
    finally:
        shutil.rmtree(out, ignore_errors=True)


def _assets_sig(base: Path, body: str) -> str:
    """図の中で使っている画像の更新時刻（画像を差し替えたら組み直す）。"""
    sig = []
    for name in re.findall(r"\\includegraphics\s*(?:\[[^\]]*\])?\s*\{([^}]+)\}", body):
        for f in base.glob(name + "*") if "*" not in name else []:
            if f.is_file():
                sig.append(f"{f}:{f.stat().st_mtime_ns}")
    return "|".join(sorted(sig))


def figures_to_images(tex: Path, text: str) -> str:
    """TikZ の図と複雑な表を、組んだ PNG の \\includegraphics に置き換える。"""
    global failed
    failed = 0
    preamble = tex.read_text(errors="replace").split("\\begin{document}")[0]
    if "\\documentclass" not in preamble:
        return text
    jobs = []   # (始まり, 終わり, 環境の名前, 中身, caption と label)
    for m in re.finditer(r"\\begin\{(figure\*?|table\*?)\}(\[[^\]]*\])?", text):
        env = m.group(1)
        end = text.find(f"\\end{{{env}}}", m.end())
        if end < 0:
            continue
        inner = text[m.end():end]
        is_fig = env.startswith("figure")
        if is_fig and "tikzpicture" not in inner:
            continue
        if not is_fig and not _COMPLEX_TABLE.search(inner):
            continue
        keep, body = [], inner
        for cmd in ("caption", "label"):   # 見出しと参照の名前は Word 側に残す（図の中からは外す）
            for cm in list(re.finditer(rf"\\{cmd}\s*(\[[^\]]*\])?\{{", body))[::-1]:
                e = group(body, cm.end() - 1)
                if e > 0:
                    keep.insert(0, body[cm.start():e])
                    body = body[:cm.start()] + body[e:]
        jobs.append((m.start(), end + len(f"\\end{{{env}}}"), env, body, keep))
    if not jobs:
        return text
    with ThreadPoolExecutor(4) as ex:
        pngs = list(ex.map(lambda j: _render(tex, preamble, j[3]), jobs))
    failed = pngs.count(None)
    for (s, e, env, _body, keep), png in sorted(zip(jobs, pngs), key=lambda x: -x[0][0]):
        if not png:
            continue
        caps = "\n".join(k for k in keep if k.startswith("\\caption")) + "\n" + "\n".join(k for k in keep if k.startswith("\\label"))
        # 段の幅で組んだので、その大きさのまま貼る（300 dpi と書いてある）。2段にまたがる図（figure*）は
        # Word では段をまたげないので、段の幅（A4・余白 20 mm・2段で約 81 mm）に縮める
        size = "[width=81mm]" if env.endswith("*") else ""
        img = f"\\centering\n\\includegraphics{size}{{{png}}}\n"
        new = f"\\begin{{{env}}}\n" + (caps + "\n" + img if env.startswith("table") else img + caps) + f"\n\\end{{{env}}}"
        text = text[:s] + new + text[e:]
    return text


# ---- 元の組版の番号（.aux・.bbl）----
def numbers(tex: Path) -> tuple[dict, dict]:
    r"""\label の番号と、文献の番号。組版が残した .aux（と biblatex なら .bbl）から読む。"""
    labels, cites = {}, {}
    aux = tex.with_suffix(".aux")
    if aux.is_file():
        a = aux.read_text(errors="replace")
        for m in re.finditer(r"\\newlabel\{([^}]+)\}\{\{([^{}]*)\}", a):
            labels[m.group(1)] = m.group(2).rstrip(".")
        for m in re.finditer(r"\\bibcite\{([^}]+)\}\{([^}]+)\}", a):
            cites[m.group(1)] = m.group(2)
    bbl = tex.with_suffix(".bbl")
    if not cites and bbl.is_file():   # biblatex（numeric）：.bbl の並び順が番号
        for i, k in enumerate(re.findall(r"\\entry\{([^}]+)\}", bbl.read_text(errors="replace")), 1):
            cites.setdefault(k, str(i))
    return labels, cites


def refs_to_text(text: str, labels: dict, cites: dict) -> str:
    r"""\ref・\eqref・\cite を、元の組版と同じ番号の文字にする（pandoc は [eq:side] のような文字にしてしまう）。"""
    def ref(m):
        keys = [k.strip() for k in m.group(3).split(",")]
        if not all(k in labels for k in keys):
            return m.group(0)
        n = ",".join(labels[k] for k in keys)
        return f"({n})" if m.group(1) == "eqref" else n
    text = re.sub(r"\\(eqref|ref|autoref|cref|Cref|pageref)(\*)?\{([^}]+)\}", ref, text)
    def cite(m):
        keys = [k.strip() for k in m.group(1).split(",")]
        if not cites or not all(k in cites for k in keys):
            return m.group(0)
        nums = [cites[k] for k in keys]
        if all(n.isdigit() for n in nums):
            nums = [str(n) for n in sorted(int(n) for n in nums)]
        return "[" + ",".join(nums) + "]"
    return re.sub(r"\\(?:cite|citep|citet|parencite|autocite|supercite)\*?(?:\[[^\]]*\])*\{([^}]+)\}", cite, text)


# ---- 独自の参照の命令（\Fig{fig:x} → Fig. 3、\reffig{x} → 図3 など）----
def _args(text: str, i: int, n: int, opt: bool) -> tuple[list[str], int] | None:
    """text[i:] から、[省略できる引数] と {引数} を n 個読む。読めなければ None。"""
    out = []
    j = i
    if opt:
        while j < len(text) and text[j] in " \t":
            j += 1
        if j < len(text) and text[j] == "[":
            e = text.find("]", j)
            if e < 0:
                return None
            out.append(text[j + 1:e])
            j = e + 1
            n -= 1
        else:
            out.append("")
            n -= 1
    for _ in range(n):
        while j < len(text) and text[j] in " \t\n":
            j += 1
        if j >= len(text) or text[j] != "{":
            return None
        e = group(text, j)
        if e < 0:
            return None
        out.append(text[j + 1:e - 1])
        j = e
    return out, j


def local_macros(tex: Path) -> dict:
    """原稿のフォルダのクラスファイル・.sty・主文書のプリアンブルにある、引数を取る命令の定義。"""
    srcs = [f.read_text(errors="replace") for f in sorted(tex.parent.glob("*.cls")) + sorted(tex.parent.glob("*.sty"))]
    srcs.append(tex.read_text(errors="replace").split("\\begin{document}")[0])
    macros = {}
    for t in srcs:
        t = strip_comments(t)
        for m in re.finditer(r"\\(?:re)?newcommand\*?\s*\{?\\([A-Za-z@]+)\}?\s*(?:\[(\d)\])?\s*(\[[^\]]*\])?\s*\{", t):
            e = group(t, m.end() - 1)
            if e > 0:
                macros[m.group(1)] = (int(m.group(2) or 0), bool(m.group(3)), t[m.end():e - 1])
        for m in re.finditer(r"\\[gex]?def\s*\\([A-Za-z@]+)((?:#\d)*)\s*\{", t):
            e = group(t, m.end() - 1)
            if e > 0:
                macros[m.group(1)] = (len(m.group(2)) // 2, False, t[m.end():e - 1])
    return macros


def _ref_of(macros: dict, name: str, args: list[str], depth: int = 0) -> tuple[str, str] | None:
    r"""命令 name を args で展開して、最初の \ref の手前の言葉（Fig. ・図・式( など）とラベルを返す。"""
    if depth > 4 or name not in macros:
        return None
    n, _opt, body = macros[name]
    for i, a in enumerate(args, 1):
        body = body.replace(f"#{i}", a)
    m = re.search(r"([^\s{}~\\]*)[\s~]*(?:\\[A-Za-z]+\s*)*\{?\s*\\ref\s*\{([^}]+)\}", body)
    if m:
        return m.group(1), m.group(2)
    for c in re.finditer(r"\\([A-Za-z@]+)", body):
        if c.group(1) in macros and c.group(1) != name:
            sub = macros[c.group(1)]
            got = _args(body, c.end(), sub[0], sub[1])
            if got:
                r = _ref_of(macros, c.group(1), got[0], depth + 1)
                if r:
                    return r
    return None


def ref_macros(tex: Path, text: str, labels: dict) -> str:
    macros = {k: v for k, v in local_macros(tex).items() if v[0] >= 1}
    if not macros or not labels:
        return text
    usable = {}
    for name, (n, opt, _b) in macros.items():   # 試しに展開して、\ref にたどり着く命令だけ使う
        if _ref_of(macros, name, ["x"] * n):
            usable[name] = (n, opt)
    if not usable:
        return text
    pat = re.compile(r"\\(" + "|".join(sorted(map(re.escape, usable), key=len, reverse=True)) + r")(?![A-Za-z@])")
    out, pos = [], 0
    for m in pat.finditer(text):
        if m.start() < pos:
            continue
        n, opt = usable[m.group(1)]
        got = _args(text, m.end(), n, opt)
        if not got:
            continue
        r = _ref_of(macros, m.group(1), got[0])
        if not r or r[1] not in labels:
            continue
        word, num = r[0].replace("\\textbf", ""), labels[r[1]]
        sep = " " if word and (word[-1].isascii() and (word[-1].isalpha() or word[-1] == ".")) else ""
        close = ")" if word.endswith("(") else ""
        out.append(text[pos:m.start()] + f"{word}{sep}{num}{close}")
        pos = got[1]
    return "".join(out) + text[pos:]


_MATH_ENVS = r"equation|align|gather|multline|eqnarray|flalign|alignat"


def math_to_images(tex: Path, text: str, labels: dict) -> str:
    r"""別の行に出す数式を、組んだ PNG にする。式の番号は \tag で元の組版と同じにする（ラベルの無い行は番号無し）。"""
    global failed
    preamble = tex.read_text(errors="replace").split("\\begin{document}")[0]
    if "\\documentclass" not in preamble:
        return text
    if "amsmath" not in preamble:
        preamble += "\n\\usepackage{amsmath}\n"
    head, sep, body = text.partition("\\begin{document}")
    if not sep:
        head, body = "", text
    jobs = []   # (始まり, 終わり, 組む数式)
    for m in re.finditer(r"\\begin\{(" + _MATH_ENVS + r")(\*?)\}(\{[^}]*\})?", body):
        env = m.group(1)
        end = body.find(f"\\end{{{env}{m.group(2)}}}", m.end())
        if end < 0:
            continue
        inner = body[m.end():end]
        star = "*"
        def tag(lm):
            k = lm.group(1)
            return f"\\tag{{{labels[k]}}}" if k in labels and not m.group(2) else ""
        inner = re.sub(r"\\label\{([^}]+)\}", tag, inner)
        if env == "eqnarray":
            src = "\\begin{align*}" + inner.replace("&=&", "&=").replace("& = &", "&=") + "\\end{align*}"
        else:
            src = f"\\begin{{{env}{star}}}{m.group(3) or ''}" + inner + f"\\end{{{env}{star}}}"
        jobs.append((m.start(), end + len(f"\\end{{{env}{m.group(2)}}}"), src))
    for m in re.finditer(r"\\\[(.+?)\\\]|\$\$(.+?)\$\$", body, re.S):
        inner = m.group(1) or m.group(2)
        if not any(s <= m.start() < e for s, e, _ in jobs):
            jobs.append((m.start(), m.end(), "\\[" + inner + "\\]"))
    if not jobs:
        return text
    with ThreadPoolExecutor(4) as ex:
        pngs = list(ex.map(lambda j: _render(tex, preamble, j[2]), jobs))
    failed += pngs.count(None)
    for (s0, e0, _src), png in sorted(zip(jobs, pngs), key=lambda x: -x[0][0]):
        if png:
            body = body[:s0] + f"\n\n\\begin{{center}}\\includegraphics{{{png}}}\\end{{center}}\n\n" + body[e0:]
    return head + sep + body


# ---- 本文中の簡単な数式を、Word の普通の文字（斜体・下付き・上付き）にする ----
# LibreOffice は Word の数式を本文の中で大きさや間隔を崩して描くので、簡単なものは文字にする。
# \frac や \sum のような命令を含む式は、そのまま（Word の数式）にする
_GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ", "eta": "η",
          "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
          "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
          "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω"}
_SYM = {"pm": "±", "mp": "∓", "times": "×", "cdot": "·", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠",
        "approx": "≈", "sim": "∼", "simeq": "≃", "propto": "∝", "infty": "∞", "circ": "°", "degree": "°", "prime": "′",
        "to": "→", "rightarrow": "→", "leftarrow": "←", "in": "∈", "ldots": "…", "cdots": "⋯", "dots": "…", "%": "%",
        "partial": "∂", "nabla": "∇", "{": "{", "}": "}", "_": "_", "&": "&", "#": "#", "lvert": "|", "rvert": "|", "mid": "|"}
_SPACED = {"=", "+", "−", "<", ">", "≤", "≥", "≠", "≈", "×", "±", "→", "∈", "∼", "∝"}
_UPRIGHT = {"mathrm", "text", "textrm", "mathup", "operatorname", "rm", "mathsf", "textsf", "mathtt", "texttt"}


def _math_text(src: str) -> str | None:
    r"""$ $ の中身を、LaTeX の文の命令（\textit・\textsubscript など）にする。できない式なら None。"""
    out, i, n = [], 0, len(src)

    def piece(j):   # _ ^ の後ろの1つ（{…} か1文字か \命令）
        while j < n and src[j] == " ":
            j += 1
        if j >= n:
            return None, j
        if src[j] == "{":
            e = group(src, j)
            return (src[j + 1:e - 1], e) if e > 0 else (None, j)
        if src[j] == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", src[j:])
            return m.group(0), j + len(m.group(0))
        return src[j], j + 1

    while i < n:
        c = src[i]
        if c.isalpha():
            j = i
            while j < n and src[j].isalpha():
                j += 1
            out.append("\\textit{" + src[i:j] + "}")
            i = j
        elif c.isdigit() or c in ".,()[]/:;!|'":
            out.append(c)
            i += 1
        elif c in "=+-<>":
            out.append({"-": "−"}.get(c, c))
            i += 1
        elif c in " \t\n":
            i += 1
        elif c in "{}":
            i += 1
        elif c in "_^":
            body, j = piece(i + 1)
            if body is None:
                return None
            inner = _math_text(body)
            if inner is None:
                return None
            out.append(("\\textsubscript{" if c == "_" else "\\textsuperscript{") + inner + "}")
            i = j
        elif c == "\\":
            m = re.match(r"\\([A-Za-z]+|.)", src[i:])
            name = m.group(1)
            i += len(m.group(0))
            if name in _UPRIGHT or name in ("mathbf", "boldsymbol", "bm", "mathit"):
                while i < n and src[i] == " ":
                    i += 1
                if i >= n or src[i] != "{":
                    return None
                e = group(src, i)
                raw = src[i + 1:e - 1]
                if name in _UPRIGHT:
                    out.append(raw.replace("\\,", " ").replace("\\ ", " "))
                else:
                    inner = _math_text(raw)
                    if inner is None:
                        return None
                    out.append(("\\textbf{" if name in ("mathbf", "boldsymbol", "bm") else "{") + inner + "}")
                i = e
            elif name in _GREEK:
                out.append("\\textit{" + _GREEK[name] + "}")
            elif name in _SYM:
                out.append(_SYM[name])
            elif name in (",", ";", ":", "!", " ", "quad", "qquad", "left", "right", "bigl", "bigr", "Bigl", "Bigr", "big", "Big"):
                out.append({",": " ", ";": " ", ":": " ", "quad": " ", "qquad": "  ", " ": " "}.get(name, ""))
            else:
                return None   # \frac・\sum・\sqrt・\bar など：Word の数式のままにする
        else:
            return None
    res = "".join(out)
    for op in _SPACED:   # = や + の前後に細い空白（組版の見た目に近づける）
        res = res.replace(op, f" {op} ")
    return res.replace("  ", " ").strip(" ")


def inline_math_to_text(text: str) -> str:
    head, sep, body = text.partition("\\begin{document}")
    if not sep:
        head, body = "", text
    def rep(m):
        src = m.group(1) if m.group(1) is not None else m.group(2)
        t = _math_text(src)
        return t if t is not None else m.group(0)
    body = re.sub(r"(?<![\\$])\$(?!\$)([^$]+?)(?<!\\)\$|\\\((.+?)\\\)", rep, body)
    return head + sep + body


def prepare(tex: Path, text: str) -> str:
    text = expand_inputs(text, tex.parent)
    text = title_macros(text)
    labels, cites = numbers(tex)
    text = figures_to_images(tex, text)
    text = math_to_images(tex, text, labels)
    text = ref_macros(tex, text, labels)
    text = refs_to_text(text, labels, cites)
    text = inline_math_to_text(text)
    return simple_text(text)
