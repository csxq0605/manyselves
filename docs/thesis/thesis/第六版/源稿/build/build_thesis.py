#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
北京大学工学院本科毕业论文 Word 构建器：Markdown 源稿 → .docx，版式按学院 LaTeX 模板 PKU_COE_Thss
（规格见 repos/format-spec.md 第 2、4 节；样例见 repos/format-demo.py）。

论文模式（默认）：
  python3 build_thesis.py --front front.md --chapters ch1.md ch2.md ... [--appendix app.md] \
      --bib refs.bib [--alias alias.json] --out thesis.docx
中期报告模式：
  python3 build_thesis.py --mode midterm --chapters mid.md ... --bib refs.bib [--alias alias.json] --out mid.docx

分工：pandoc 只负责解析 Markdown（-t json）和把 LaTeX 公式转成 OMML；版式全部由 python-docx 写入；
参考文献由 pybtex 的 BibTeX 解释器直接执行学院 bst 生成（编号顺序即 bst 的排序结果）。
"""
import argparse
import contextlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_COLOR_INDEX, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Emu, Mm, Pt, RGBColor
from lxml import etree

HERE = os.path.dirname(os.path.abspath(__file__))          # thesis2/build
THESIS2 = os.path.dirname(HERE)                              # thesis2
SCRATCH = os.path.dirname(THESIS2)                           # scratchpad
DEFAULT_TPL = os.path.join(SCRATCH, "tpl", "PKU_COE_Thss")
DEFAULT_BST = os.path.join(DEFAULT_TPL, "PKU_COE_Thesis.bst")
DEFAULT_FIGDIR = os.path.join(THESIS2, "fig")
PYLIB = os.path.join(SCRATCH, "pylib")                       # pybtex（pip --target 安装）

# ---------------------------------------------------------------- 版式常量（setting.tex / main.tex / format-spec 第 2 节）
TITLE_DEFAULT = "面向复杂工程任务的多智能体工作流系统设计与优化研究"
SONG, HEI = "宋体", "黑体"
SERIF, SANS, MONO = "Times New Roman", "Arial", "Courier New"
PAGE_W, PAGE_H = Mm(210), Mm(297)
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = Mm(25), Mm(20), Mm(25), Mm(25)
HEADER_DIST, FOOTER_DIST = Mm(13), Mm(15)
TEXT_W = Mm(165)
TEXT_W_PT = TEXT_W.pt
BODY_PT, LINE_PT = 12, 20
PARSKIP_PT = 9.4
PKU_RED = RGBColor(0x8C, 0x00, 0x00)
SIZE = {"二号": 22, "小二": 18, "三号": 16, "四号": 14, "小四": 12, "五号": 10.5}
CELL_MARGIN_PT = 5.4                     # Word 默认单元格左右边距 0.19 cm
BULLETS = ["•", "–", "◇", "·"]
CN_NUM = "零一二三四五六七八九"

PPR_ORDER = ["pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl", "numPr",
             "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens", "kinsoku", "wordWrap",
             "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
             "snapToGrid", "spacing", "ind", "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc",
             "textDirection", "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr",
             "sectPr", "pPrChange"]
TBLPR_ORDER = ["tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize",
               "tblW", "jc", "tblCellSpacing", "tblInd", "tblBorders", "shd", "tblLayout", "tblCellMar", "tblLook"]
TCPR_ORDER = ["cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar",
              "textDirection", "tcFitText", "vAlign", "hideMark"]
TRPR_ORDER = ["cnfStyle", "divId", "gridBefore", "gridAfter", "wBefore", "wAfter", "cantSplit", "trHeight",
              "tblHeader", "tblCellSpacing", "jc", "hidden"]
SECTPR_ORDER = ["headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar",
                "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols", "formProt", "vAlign", "noEndnote",
                "titlePg", "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings"]

PANDOC_FROM = "markdown-subscript-superscript-raw_html-raw_tex+east_asian_line_breaks"
PENDING_RE = re.compile(r"【待[^】]*】")
NUM = r"(?:[A-Z]|\d+)(?:\.\d+)*"              # 2.1、A.1、3
FIG_CAP_RE = re.compile(r"^图\s*(" + NUM + r")\.?\s*(.*)$", re.S)
TAB_CAP_RE = re.compile(r"^表\s*(" + NUM + r")\.?\s*(.*)$", re.S)
FIG_PREFIX_RE = re.compile(r"^图\s*" + NUM + r"\.?\s*")
TAB_PREFIX_RE = re.compile(r"^表\s*" + NUM + r"\.?\s*")
CHAP_RE = re.compile(r"^第([一二三四五六七八九十]+)章\s*(.*)$", re.S)
CHAP_PREFIX_RE = re.compile(r"^第[一二三四五六七八九十]+章\s*")
APPX_RE = re.compile(r"^附录\s*([A-Z])\s*(.*)$", re.S)
APPX_PREFIX_RE = re.compile(r"^附录\s*[A-Z]\s*")
SECNUM_RE = re.compile(r"^([A-Z0-9]+(?:\.\d+)+)\s*(.*)$", re.S)
SECNUM_PREFIX_RE = re.compile(r"^[A-Z0-9]+(?:\.\d+)+\s*")
MID_H1_PREFIX_RE = re.compile(r"^(?:第[一二三四五六七八九十]+章|[一二三四五六七八九十]+[、.．]|\d+(?:\.\d+)*[、.．]?(?=\s|[^\d.]))\s*")
MID_H2_PREFIX_RE = re.compile(r"^(?:（[一二三四五六七八九十]+）|\([一二三四五六七八九十]+\)|\d+(?:\.\d+)+|\d+[、.．])\s*")
MID_H3_PREFIX_RE = re.compile(r"^(?:\d+(?:\.\d+)*[、.．]?|（\d+）|\(\d+\))\s*")
WARNINGS = []
IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff")


def warn(msg):
    WARNINGS.append(msg)
    print("警告：" + msg, file=sys.stderr)


class BuildError(Exception):
    pass


# ================================================================ XML / 样式工具（沿用 format-demo.py）
def insert_ordered(parent, child, order):
    tag = child.tag.split("}")[1]
    for old in parent.findall(qn("w:" + tag)):
        parent.remove(old)
    idx = order.index(tag)
    for e in parent:
        t = e.tag.split("}")[1]
        if t in order and order.index(t) > idx:
            e.addprevious(child)
            return child
    parent.append(child)
    return child


def el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn("w:" + k), str(v))
    return e


def set_fonts(rpr_parent, east=SONG, latin=SERIF):
    rPr = rpr_parent.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        rFonts.attrib.pop(qn("w:" + a), None)
    rFonts.set(qn("w:ascii"), latin)
    rFonts.set(qn("w:hAnsi"), latin)
    rFonts.set(qn("w:cs"), latin)
    rFonts.set(qn("w:eastAsia"), east)


def fmt(pf, line=LINE_PT, rule="exact", before=0, after=0, align=None, left=None, first=None, hanging=None,
        keep_next=None, page_break=None):
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    if rule == "exact":
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
        pf.line_spacing = Pt(line)
    elif rule == "atleast":
        pf.line_spacing_rule = WD_LINE_SPACING.AT_LEAST
        pf.line_spacing = Pt(line)
    else:
        pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    if align is not None:
        pf.alignment = align
    if left is not None:
        pf.left_indent = left
    if first is not None:
        pf.first_line_indent = first
    if hanging is not None:
        pf.first_line_indent = -hanging
    if keep_next is not None:
        pf.keep_with_next = keep_next
    if page_break is not None:
        pf.page_break_before = page_break


def set_first_chars(style_or_par, chars):
    """首行缩进 N 字符：firstLineChars=N*100，并写 firstLine 磅值兜底；chars=0 时显式清零（覆盖继承）。"""
    pPr = style_or_par.element.get_or_add_pPr() if hasattr(style_or_par, "element") else style_or_par._p.get_or_add_pPr()
    ind = pPr.find(qn("w:ind"))
    if ind is None:
        ind = insert_ordered(pPr, OxmlElement("w:ind"), PPR_ORDER)
    ind.set(qn("w:firstLineChars"), str(int(chars * 100)))
    ind.set(qn("w:firstLine"), str(int(chars * BODY_PT * 20)))
    for a in ("hanging", "hangingChars"):
        ind.attrib.pop(qn("w:" + a), None)


def make_style(doc, name, base="Normal", east=SONG, latin=SERIF, size=BODY_PT, bold=False, color=None):
    styles = doc.styles
    try:
        st = styles[name]
    except KeyError:
        st = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    st.base_style = styles[base] if base and name != base else None
    set_fonts(st.element, east, latin)
    st.font.size = Pt(size)
    st.font.bold = bold
    st.font.italic = False
    st.font.color.rgb = color or RGBColor(0, 0, 0)
    return st


def add_field(par, instr, placeholder="", dirty=False):
    r = par.add_run()
    b = el("w:fldChar", fldCharType="begin")
    if dirty:
        b.set(qn("w:dirty"), "true")
    r._r.append(b)
    r = par.add_run()
    it = OxmlElement("w:instrText")
    it.set(qn("xml:space"), "preserve")
    it.text = f" {instr} "
    r._r.append(it)
    r = par.add_run()
    r._r.append(el("w:fldChar", fldCharType="separate"))
    par.add_run(placeholder)
    r = par.add_run()
    r._r.append(el("w:fldChar", fldCharType="end"))


def is_cjk(ch):
    if not ch or len(ch) != 1:
        return False
    o = ord(ch)
    return (0x2E80 <= o <= 0x9FFF) or (0xF900 <= o <= 0xFAFF) or (0xFF00 <= o <= 0xFFEF) or \
           (0x3000 <= o <= 0x303F) or (0xFE30 <= o <= 0xFE4F) or ch in "“”‘’…—"


def cjk_or_alnum(ch):
    return len(ch) == 1 and (is_cjk(ch) or (ch.isascii() and ch.isalnum()))


def text_width_pt(s, size=BODY_PT):
    w = 0.0
    for ch in s:
        if is_cjk(ch):
            w += size
        elif ch in "il.,;:'|!()[] ":
            w += size * 0.3
        elif ch.isupper() or ch in "mw":
            w += size * 0.72
        else:
            w += size * 0.5
    return w


def int2cn(n):
    if n < 10:
        return CN_NUM[n]
    if n < 20:
        return "十" + (CN_NUM[n % 10] if n % 10 else "")
    return CN_NUM[n // 10] + "十" + (CN_NUM[n % 10] if n % 10 else "")


def cn2int(s):
    if s == "十":
        return 10
    if "十" in s:
        a, b = s.split("十", 1)
        return (CN_NUM.index(a) if a else 1) * 10 + (CN_NUM.index(b) if b else 0)
    return CN_NUM.index(s) if s in CN_NUM else 0


# ================================================================ pandoc AST
def pandoc_blocks(path):
    if not shutil.which("pandoc"):
        raise BuildError("需要 pandoc 解析 Markdown，但未找到 pandoc。")
    p = subprocess.run(["pandoc", "-f", PANDOC_FROM, "-t", "json", path], capture_output=True, text=True)
    if p.returncode != 0:
        raise BuildError(f"pandoc 解析 {path} 失败：{p.stderr.strip()}")
    return json.loads(p.stdout)["blocks"]


def stringify(x):
    if isinstance(x, list):
        return "".join(stringify(i) for i in x)
    if not isinstance(x, dict):
        return ""
    t, c = x.get("t"), x.get("c")
    if t == "Str":
        return c
    if t in ("Space", "SoftBreak", "LineBreak"):
        return " "
    if t == "Math":
        return "$" + c[1].strip() + "$"
    if t == "Code":
        return c[1]
    if t == "Cite":
        return "[" + "; ".join("@" + ci["citationId"] for ci in c[0]) + "]"
    if t == "Quoted":
        q = ("‘", "’") if c[0]["t"] == "SingleQuote" else ("“", "”")
        return q[0] + stringify(c[1]) + q[1]
    if t in ("Link", "Image", "Span"):
        return stringify(c[1])
    if t in ("RawInline", "Note"):
        return ""
    if isinstance(c, list):
        return stringify(c)
    return ""


def walk(x, fn):
    if isinstance(x, dict):
        if "t" in x:
            fn(x)
        c = x.get("c")
        if isinstance(c, (list, dict)):
            walk(c, fn)
    elif isinstance(x, list):
        for i in x:
            walk(i, fn)


def clean_tex(latex):
    """去掉 \\tag{n}、\\label{}、\\nonumber，返回（规范化公式, 编号或 None）。"""
    tag = None
    m = re.search(r"\\tag\*?\s*\{([^{}]*)\}", latex)
    if m:
        tag = m.group(1).strip()
        latex = latex[:m.start()] + latex[m.end():]
    latex = re.sub(r"\\label\s*\{[^{}]*\}", "", latex)
    latex = re.sub(r"\\(?:nonumber|notag)\b", "", latex)
    return " ".join(latex.split()), tag


def convert_math(latex_list):
    """批量用 pandoc 把 LaTeX 公式转为 OMML，返回 {公式: oMath 的 XML 字符串}。"""
    uniq = [s for s in dict.fromkeys(latex_list) if s]
    out = {}
    if not uniq:
        return out
    if not shutil.which("pandoc"):
        warn("未找到 pandoc，公式按原文斜体输出。")
        return out
    md = "\n\n".join(f"MATHMARK{i}: ${s}$" for i, s in enumerate(uniq))
    with tempfile.TemporaryDirectory() as td:
        dst = os.path.join(td, "m.docx")
        p = subprocess.run(["pandoc", "-f", "markdown", "-o", dst], input=md, text=True, capture_output=True)
        if p.returncode != 0:
            warn("pandoc 公式转换失败：" + p.stderr.strip())
            return out
        xml = zipfile.ZipFile(dst).read("word/document.xml")
    root = etree.fromstring(xml)
    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
    for p in root.iter(W + "p"):
        txt = "".join(t.text or "" for t in p.iter(W + "t"))
        m = re.match(r"MATHMARK(\d+):", txt)
        if not m:
            continue
        om = p.find(".//" + M + "oMath")
        src = uniq[int(m.group(1))]
        if om is not None:
            # pandoc 为每个定界符组写出空的分隔符 <m:sepChr m:val=""/>；LibreOffice 及其导出的 PDF
            # 读到它会把右定界符显示成“)”（出现“[ … )”“| … )”）。只含一个 m:e 的定界符组不需要分隔符，删去即可；
            # Word 的显示不受影响。
            for d in om.iter(M + "d"):
                dpr = d.find(M + "dPr")
                if dpr is None or len(d.findall(M + "e")) != 1:
                    continue
                for sep in dpr.findall(M + "sepChr"):
                    if sep.get(M + "val", None) == "":
                        dpr.remove(sep)
            out[src] = etree.tostring(om, encoding="unicode")
        else:
            warn(f"公式无法转换为 OMML，按原文输出：{src}")
    return out


# ================================================================ 参考文献：pybtex 执行学院 bst
def read_bib_keys(path):
    txt = open(path, encoding="utf-8").read()
    keys = {}
    for m in re.finditer(r"@\s*(\w+)\s*[{(]\s*([^,\s]+)\s*,", txt):
        if m.group(1).lower() in ("comment", "string", "preamble"):
            continue
        k = m.group(2)
        if k.lower() in keys:
            warn(f"bib 中有重复键：{k}")
        keys[k.lower()] = k
    return keys


def run_bst(bst_path, bib_path, keys):
    """在临时目录中用 pybtex 的 BibTeX 解释器执行学院 bst，返回 bbl 文本。"""
    if PYLIB not in sys.path and os.path.isdir(PYLIB):
        sys.path.insert(0, PYLIB)
    try:
        import pybtex.bibtex as pbt
        import pybtex.errors as perr
    except ImportError as e:
        raise BuildError(f"无法导入 pybtex（应位于 {PYLIB}）：{e}")
    perr.set_strict_mode(False)
    td = tempfile.mkdtemp(prefix="bst_")
    shutil.copy(bst_path, os.path.join(td, "PKU_COE_Thesis.bst"))
    shutil.copy(bib_path, os.path.join(td, "refs.bib"))
    with open(os.path.join(td, "thesis.aux"), "w", encoding="utf-8") as f:
        f.write("".join(f"\\citation{{{k}}}\n" for k in keys))
        f.write("\\bibstyle{PKU_COE_Thesis}\n\\bibdata{refs}\n")
    cwd = os.getcwd()
    buf = io.StringIO()
    try:
        os.chdir(td)
        with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
            pbt.make_bibliography("thesis.aux")
        bbl = open("thesis.bbl", encoding="utf-8").read()
    except Exception as e:  # noqa: BLE001
        raise BuildError(f"pybtex 执行 bst 失败：{e}\n{buf.getvalue()}")
    finally:
        os.chdir(cwd)
        shutil.rmtree(td, ignore_errors=True)
    for line in buf.getvalue().splitlines():
        if line.strip() and "warning" in line.lower():
            warn("bst：" + line.strip())
    return bbl


def tex_to_text(s):
    s = re.sub(r"\\url\{([^}]*)\}", r"\1", s)
    try:
        if PYLIB not in sys.path and os.path.isdir(PYLIB):
            sys.path.insert(0, PYLIB)
        import codecs
        import latexcodec  # noqa: F401
        s = codecs.decode(s, "ulatex")
    except Exception:  # noqa: BLE001
        s = s.replace("--", "\u2013").replace("~", "\u00a0").replace("\\&", "&")
    s = s.replace("{", "").replace("}", "")
    return s


def parse_bbl(bbl):
    """bbl → [(key, [(text, italic), ...])]。"""
    items = []
    for key, body in re.findall(r"\\bibitem(?:\[[^\]]*\])?\{([^}]*)\}\s*(.*?)(?=\\bibitem|\\end\{thebibliography\})",
                                bbl, re.S):
        body = " ".join(body.replace("\\newblock", " ").split())
        if re.search(r"[\u4e00-\u9fff]", body.split("(")[0]):
            body = body.replace(" et~al.", ", 等").replace(" et al.", ", 等")
        segs, pos = [], 0
        for m in re.finditer(r"\\(?:textit|emph)\{((?:[^{}]|\{[^{}]*\})*)\}", body):
            segs.append((body[pos:m.start()], False))
            segs.append((m.group(1), True))
            pos = m.end()
        segs.append((body[pos:], False))
        clean = [(tex_to_text(t), it) for t, it in segs]
        items.append((key, [(t, it) for t, it in clean if t]))
    return items


# ================================================================ 声明页文字：取自模板 chap/*.tex
FALLBACK_COPYRIGHT = ("版权声明", "任何收存和保管本论文各种版本的单位和个人，未经本论文作者同意，不得将本论文转借他人，亦不得随意复制、"
                      "抄录、拍照或以任何方式传播。否则，引起有碍作者著作权之问题，将可能承担法律责任。")
FALLBACK_DECL = ("北京大学学位论文原创性声明和使用授权说明", [
    ("subtitle", "原创性声明"),
    ("para", "本人郑重声明：所呈交的学位论文，是本人在导师的指导下，独立进行研究工作所取得的成果。除文中已经注明引用的内容外，"
             "本论文不含任何其他个人或集体已经发表或撰写过的作品或成果。对本文的研究做出重要贡献的个人和集体，均已在文中以明确"
             "方式标明。本声明的法律结果由本人承担。"),
    ("sign", "论文作者签名："), ("sign", "日期：\u3000\u3000\u3000年\u3000\u3000月\u3000\u3000日"),
    ("subtitle", "学位论文使用授权说明"),
    ("para", "本人完全了解北京大学关于收集、保存、使用学位论文的规定，即："),
    ("item", "按照学校要求提交学位论文的印刷本和电子版本；"),
    ("item", "学校有权保存学位论文的印刷本和电子版，并提供目录检索与阅览服务，在校园网上提供服务；"),
    ("item", "学校可以采用影印、缩印、数字化或其它复制手段保存论文；"),
    ("sign", "论文作者签名："), ("sign", "日期：\u3000\u3000\u3000年\u3000\u3000月\u3000\u3000日")])


def _tex_clean(s):
    """把模板 tex 片段转成纯文字。注意 Python 正则的空白类会匹配全角空格，这里只处理半角空白。"""
    s = s.replace("\\qquad", "\u3000\u3000").replace("\\quad", "\u3000")
    s = re.sub(r"\\(?:vspace|hspace|thispagestyle)\*?\{[^}]*\}", "", s)
    s = re.sub(r"\\fontsize\{[^}]*\}\{[^}]*\}", "", s)
    s = re.sub(r"\\text(?:sf|bf|rm)\{([^}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:newpage|clearpage|phantomsection|centering|bfseries|sihao|bf|sf|par|noindent)(?![A-Za-z])", "", s)
    s = re.sub(r"[ \t\r\n]+", " ", s).strip(" ")
    cjk = "\u3000-\u303f\u4e00-\u9fff\uff00-\uffef"
    s = re.sub(r"(?<=[" + cjk + r"]) +| +(?=[" + cjk + r"])", "", s)   # 去掉与中文、全角空格相邻的半角空格
    return s


def read_tex(path):
    txt = open(path, encoding="utf-8").read()
    return "\n".join(re.sub(r"(?<!\\)%.*$", "", ln) for ln in txt.splitlines())


def load_copyright(tpl):
    path = os.path.join(tpl, "chap", "copyright.tex")
    try:
        src = read_tex(path)
        m = re.search(r"\\begin\{center\}(.*?)\\end\{center\}", src, re.S)
        title = _tex_clean(m.group(1))
        body = _tex_clean(src[m.end():])
        if title and body:
            return title, body
    except Exception as e:  # noqa: BLE001
        warn(f"读取 {path} 失败（{e}），使用内置文字。")
    return FALLBACK_COPYRIGHT


def load_declaration(tpl):
    path = os.path.join(tpl, "chap", "declaration.tex")
    try:
        src = read_tex(path)
        src = re.sub(r"\\addcontentsline\{[^}]*\}\{[^}]*\}\{[^}]*\}", "", src)
        m = re.search(r"\\chapter\*\{([^}]*)\}", src)
        title, src = m.group(1).strip(), src[m.end():]
        items = []

        def paras(chunk):
            for par in re.split(r"\n\s*\n", chunk):
                is_sign = "\\hspace" in par
                for line in (par.split("\n") if is_sign else [par]):
                    t = _tex_clean(line)
                    if t:
                        items.append(("sign" if is_sign else "para", t))

        pos = 0
        for m in re.finditer(r"\\begin\{(center|itemize)\}(.*?)\\end\{\1\}", src, re.S):
            paras(src[pos:m.start()])
            if m.group(1) == "center":
                items.append(("subtitle", _tex_clean(m.group(2))))
            else:
                for it in re.split(r"\\item\b", m.group(2))[1:]:
                    items.append(("item", _tex_clean(it)))
            pos = m.end()
        paras(src[pos:])
        if title and any(k == "sign" for k, _ in items):
            return title, items
    except Exception as e:  # noqa: BLE001
        warn(f"读取 {path} 失败（{e}），使用内置文字。")
    return FALLBACK_DECL


# ================================================================ 构建器
class Builder:
    def __init__(self, a):
        self.a = a
        self.mode = a.mode
        self.title = a.title
        self.punct = a.halfwidth_punct
        self.figdir = a.figdir
        self.alias = {}
        if a.alias:
            self.alias = json.load(open(a.alias, encoding="utf-8"))
        self.docs = []           # [(kind, path, blocks, raw)]
        self.cite_order = []     # 规范键（按首次出现）
        self.cite_where = {}     # 原始键 → [文件]
        self.math = {}
        self.cite_num = {}
        self.bib_items = []
        self.bib_keys = {}
        self.notes = []
        self.last_fig = None
        self.defined = {"图": set(), "表": set(), "式": set(), "附录": set()}
        self.stats = {"fig": 0, "fig_img": 0, "tab": 0, "eq": 0, "pending": 0}
        self.cur_src = ""
        self.chap_label = None   # 当前章标签（"2" 或 "A"）
        self.chap_count = 0
        self.counters = {}
        self.mid = [0, 0, 0]     # 中期模式的三级标题计数
        self.mid_notes = []      # 中期模式对源稿结构所做的规范化（构建结束时打印）

    # ------------------------------------------------------------ 第一遍：解析、收集引用与公式
    def load(self):
        a = self.a
        if self.mode == "thesis":
            if not a.front:
                raise BuildError("论文模式需要 --front 摘要文件。")
            self.front_path = a.front
            self.front_blocks = pandoc_blocks(a.front)
            self.docs.append(("front", a.front, self.front_blocks, open(a.front, encoding="utf-8").read()))
        elif a.front:
            warn("中期报告模式不使用 --front，已忽略。")
        for p in a.chapters:
            self.docs.append(("chapter", p, pandoc_blocks(p), open(p, encoding="utf-8").read()))
        if a.appendix:
            self.docs.append(("appendix", a.appendix, pandoc_blocks(a.appendix), open(a.appendix, encoding="utf-8").read()))

        maths = []
        for kind, path, blocks, raw in self.docs:
            def fn(x, path=path):
                if x["t"] == "Cite":
                    for ci in x["c"][0]:
                        k = ci["citationId"]
                        self.cite_where.setdefault(k, [])
                        if path not in self.cite_where[k]:
                            self.cite_where[k].append(path)
                        ck = self.canon(k)
                        if ck not in self.cite_order:
                            self.cite_order.append(ck)
                        if ci.get("citationSuffix") or ci.get("citationPrefix"):
                            warn(f"引用 [@{k}] 带前后缀（如页码），Word 版只输出编号。")
                elif x["t"] == "Math":
                    maths.append(clean_tex(x["c"][1])[0])
            walk(blocks, fn)
        self.math = convert_math(maths)

    def canon(self, k):
        seen = set()
        while k in self.alias and k not in seen:
            seen.add(k)
            k = self.alias[k]
        return k

    def resolve_refs(self):
        a = self.a
        if not self.cite_order:
            warn("正文中没有任何 [@KEY] 引用，参考文献为空。")
            return
        if not a.bib:
            raise BuildError("有引用但未给出 --bib。")
        self.bib_keys = read_bib_keys(a.bib)
        missing = [k for k in self.cite_order if k.lower() not in self.bib_keys]
        if missing:
            lines = []
            for ck in missing:
                origs = [k for k in self.cite_where if self.canon(k) == ck]
                for k in origs:
                    locs = []
                    for kind, path, blocks, raw in self.docs:
                        for i, ln in enumerate(raw.splitlines(), 1):
                            if re.search(r"@" + re.escape(k) + r"(?![\w:.#$%&\-+?<>~/])", ln):
                                locs.append(f"{os.path.basename(path)}:{i}")
                    alias_note = f"（别名 → {ck}）" if k != ck else ""
                    lines.append(f"  {k}{alias_note}：{', '.join(locs) or '?'}")
            msg = "以下引用键不在 bib 文件中：\n" + "\n".join(lines)
            if not a.allow_missing:
                raise BuildError(msg)
            warn(msg + "\n（--allow-missing：这些引用输出为 [?]）")
        keys = [self.bib_keys[k.lower()] for k in self.cite_order if k.lower() in self.bib_keys]
        if not keys:
            return
        bbl = run_bst(a.bst, a.bib, keys)
        self.bib_items = parse_bbl(bbl)
        num = {k.lower(): i + 1 for i, (k, _) in enumerate(self.bib_items)}
        for ck in self.cite_order:
            if ck.lower() in num:
                self.cite_num[ck] = num[ck.lower()]
            elif ck.lower() in self.bib_keys:
                raise BuildError(f"bst 输出中缺少条目 {ck}（请检查 bib 条目是否完整）。")

    # ------------------------------------------------------------ 行内：inline → 段（segments）
    def inl2segs(self, inls, f=None, out=None):
        f = f or {}
        out = [] if out is None else out
        for x in inls:
            t, c = x["t"], x.get("c")
            if t == "Str":
                out.append(["text", c, dict(f)])
            elif t in ("Space", "SoftBreak"):
                out.append(["space", " ", dict(f)])
            elif t == "LineBreak":
                out.append(["br", "", dict(f)])
            elif t == "Emph":
                self.inl2segs(c, {**f, "i": not f.get("i")}, out)
            elif t == "Strong":
                self.inl2segs(c, {**f, "b": True}, out)
            elif t == "Underline":
                self.inl2segs(c, {**f, "u": True}, out)
            elif t == "Strikeout":
                self.inl2segs(c, {**f, "s": True}, out)
            elif t == "Superscript":
                self.inl2segs(c, {**f, "sup": True}, out)
            elif t == "Subscript":
                self.inl2segs(c, {**f, "sub": True}, out)
            elif t == "SmallCaps":
                self.inl2segs(c, f, out)
            elif t == "Quoted":
                q = ("‘", "’") if c[0]["t"] == "SingleQuote" else ("“", "”")
                out.append(["text", q[0], dict(f)])
                self.inl2segs(c[1], f, out)
                out.append(["text", q[1], dict(f)])
            elif t == "Cite":
                out.append(["cite", [ci["citationId"] for ci in c[0]], dict(f)])
            elif t == "Code":
                out.append(["text", c[1], {**f, "code": True}])
            elif t == "Math":
                out.append(["math", clean_tex(c[1])[0], dict(f)])
            elif t in ("Link", "Span"):
                self.inl2segs(c[1], f, out)
            elif t == "Image":
                warn(f"{self.cur_src}：行内图片不受支持，仅输出其替代文字。")
                self.inl2segs(c[1], f, out)
            elif t == "Note":
                warn(f"{self.cur_src}：脚注不受支持（约定不用脚注），已忽略。")
            elif t == "RawInline":
                out.append(["text", c[1], dict(f)])
        return out

    @staticmethod
    def _edge(seg, last):
        if seg[0] == "text":
            return seg[1][-1] if last else seg[1][0]
        return {"math": "MATH", "cite": "CITE", "br": "BR"}[seg[0]]

    def norm(self, segs):
        """空格处理（与 xeCJK 一致：中文与西文/数字之间的空格由 Word 自动间距代替）、合并、高亮、半角标点。"""
        segs = [s for s in segs if not (s[0] == "text" and s[1] == "")]
        out = []
        for i, s in enumerate(segs):
            if s[0] != "space":
                out.append(s)
                continue
            prev = None
            for j in range(len(out) - 1, -1, -1):
                prev = self._edge(out[j], True)
                break
            nxt = None
            for j in range(i + 1, len(segs)):
                if segs[j][0] != "space":
                    nxt = self._edge(segs[j], False)
                    break
            if prev is None or nxt is None or prev == "BR" or nxt == "BR" or nxt == "CITE" or prev == " ":
                continue
            # Word 的中西文自动间距只作用于字母、数字：与括号等半角标点相邻的空格保留（如“式 (2.1) 中”）
            # 英文摘要中的弯引号按西文处理，其前后的空格保留
            if getattr(self, "latin", False) and (prev in "“”‘’" or nxt in "“”‘’"):
                pass
            elif (is_cjk(prev) and cjk_or_alnum(nxt)) or (is_cjk(nxt) and cjk_or_alnum(prev)):
                continue
            out.append(["text", " ", s[2]])
        merged = []
        for s in out:
            if merged and s[0] == "text" and merged[-1][0] == "text" and merged[-1][2] == s[2]:
                merged[-1][1] += s[1]
            else:
                merged.append([s[0], s[1], dict(s[2])])
        # 【待…】 黄色高亮（可跨越多个段）
        joined = "".join(s[1] if s[0] == "text" else "\x00" for s in merged)
        ranges = [(m.start(), m.end()) for m in PENDING_RE.finditer(joined)]
        self.stats["pending"] += len(ranges)
        if ranges:
            res, pos = [], 0
            for s in merged:
                n = len(s[1]) if s[0] == "text" else 1
                if s[0] != "text":
                    if any(a <= pos < b for a, b in ranges):
                        s[2]["hl"] = True
                    res.append(s)
                else:
                    cuts = sorted({0, n} | {min(max(x - pos, 0), n) for r in ranges for x in r})
                    for c0, c1 in zip(cuts, cuts[1:]):
                        if c1 > c0:
                            f = dict(s[2])
                            if any(a <= pos + c0 < b for a, b in ranges):
                                f["hl"] = True
                            res.append(["text", s[1][c0:c1], f])
                pos += n
            merged = res
        if self.punct:
            for s in merged:
                if s[0] == "text" and not s[2].get("code"):
                    s[1] = (s[1].replace("。", "．").replace("，", ", ").replace("；", "; ").replace("：", ": "))
        return merged

    def segs(self, inls):
        return self.norm(self.inl2segs(inls))

    def text_segs(self, text):
        return self.norm([["text", text, {}]])

    @staticmethod
    def strip_prefix(segs, regex):
        joined = "".join(s[1] if s[0] == "text" else "\x00" for s in segs)
        m = regex.match(joined)
        n = m.end() if m else 0
        out = []
        for s in segs:
            if n <= 0:
                out.append(s)
            elif s[0] == "text":
                if len(s[1]) > n:
                    out.append(["text", s[1][n:], s[2]])
                n -= len(s[1])
            else:
                n -= 1
        return out

    def cite_text(self, keys):
        nums = []
        for k in keys:
            n = self.cite_num.get(self.canon(k))
            if n is None:
                return "[?]"
            nums.append(n)
        nums = sorted(set(nums))
        parts, i = [], 0
        while i < len(nums):
            j = i
            while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
                j += 1
            if j - i >= 2:
                parts.append(f"{nums[i]}-{nums[j]}")
            else:
                parts.extend(str(n) for n in nums[i:j + 1])
            i = j + 1
        return "[" + ",\u00a0".join(parts) + "]"   # 不换行空格：上标引用不在逗号后断行

    def emit(self, p, segs):
        for kind, val, f in segs:
            if kind == "math":
                xml = self.math.get(val)
                if xml is not None:
                    # 行内公式：求和等大型运算符的上下限放在右下/右上（对应 LaTeX 行内样式），
                    # 避免上下限撑高行而在固定 20 磅行距下被裁切
                    xml = xml.replace('<m:limLoc m:val="undOvr"/>', '<m:limLoc m:val="subSup"/>')
                    p._p.append(parse_xml(xml))
                    continue
                r = p.add_run(val)
                r.italic = True
            elif kind == "br":
                r = p.add_run()
                r.add_break()
                continue
            elif kind == "cite":
                r = p.add_run(self.cite_text(val))
                r.font.superscript = True
            else:
                r = p.add_run(val)
                if f.get("code"):
                    set_fonts(r._r, SONG, MONO)
                elif getattr(self, "latin", False) and not any(is_cjk(c) and c not in "“”‘’" for c in val):
                    # 英文摘要：东亚字体槽也设为西文字体，弯引号等“歧义”字符不再按全角宋体显示
                    set_fonts(r._r, SERIF, SERIF)
                if f.get("i"):
                    r.italic = True
                if f.get("sup"):
                    r.font.superscript = True
                if f.get("sub"):
                    r.font.subscript = True
                if f.get("u"):
                    r.underline = True
                if f.get("s"):
                    r.font.strike = True
            if f.get("b"):
                r.bold = True
            if f.get("hl"):
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW

    def P(self, segs=None, style="论文正文"):
        p = self.doc.add_paragraph(style=style)
        if segs:
            self.emit(p, segs)
        return p

    def PT(self, text, style="论文正文"):
        return self.P(self.text_segs(text), style)

    # ------------------------------------------------------------ 样式
    def setup_styles(self):
        doc = self.doc
        settings = doc.settings.element
        tfl = settings.find(qn("w:themeFontLang"))
        if tfl is not None:
            tfl.set(qn("w:eastAsia"), "zh-CN")
        csc = settings.find(qn("w:characterSpacingControl"))
        if csc is not None:
            csc.set(qn("w:val"), "compressPunctuation")
        if self.mode == "thesis":
            upd = el("w:updateFields", val="true")
            anchor = None
            for t in ("hdrShapeDefaults", "footnotePr", "endnotePr", "compat"):
                anchor = settings.find(qn("w:" + t))
                if anchor is not None:
                    break
            anchor.addprevious(upd) if anchor is not None else settings.append(upd)

        rpr_default = doc.styles.element.find(qn("w:docDefaults")).find(qn("w:rPrDefault")).find(qn("w:rPr"))
        rf = rpr_default.find(qn("w:rFonts"))
        for a_ in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            rf.attrib.pop(qn("w:" + a_), None)
        rf.set(qn("w:ascii"), SERIF); rf.set(qn("w:hAnsi"), SERIF); rf.set(qn("w:eastAsia"), SONG); rf.set(qn("w:cs"), SERIF)
        lang = rpr_default.find(qn("w:lang"))
        if lang is not None:
            lang.set(qn("w:eastAsia"), "zh-CN")

        normal = make_style(doc, "Normal", base=None)
        fmt(normal.paragraph_format, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        normal.paragraph_format.widow_control = True
        insert_ordered(normal.element.get_or_add_pPr(), el("w:snapToGrid", val=0), PPR_ORDER)

        body = make_style(doc, "论文正文")
        fmt(body.paragraph_format, after=PARSKIP_PT, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        set_first_chars(body, 2)
        noind = make_style(doc, "论文正文无缩进", base="论文正文")
        noind.paragraph_format.first_line_indent = Pt(0)
        set_first_chars(noind, 0)

        ft = make_style(doc, "前置标题", east=HEI, latin=SANS, size=SIZE["小二"], bold=True)
        fmt(ft.paragraph_format, line=20, before=0, after=19, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True,
            page_break=True)

        if self.mode == "thesis":
            h1 = make_style(doc, "Heading 1", east=HEI, latin=SANS, size=SIZE["三号"], bold=True)
            fmt(h1.paragraph_format, line=24, before=21.5, after=24, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True,
                page_break=True, left=Pt(0), first=Pt(0))
            h2 = make_style(doc, "Heading 2", size=SIZE["三号"], bold=False)
            fmt(h2.paragraph_format, line=24, before=28, after=17.5, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True,
                left=Pt(0), first=Pt(0))
            h3 = make_style(doc, "Heading 3", size=SIZE["四号"], bold=False)
            fmt(h3.paragraph_format, line=20, before=18, after=5, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True,
                left=Pt(0), first=Pt(0))
        else:  # 中期报告：一级“一、”黑体四号；二级“（一）”宋体小四加粗；三级“1.”宋体小四
            h1 = make_style(doc, "Heading 1", east=HEI, latin=SANS, size=SIZE["四号"], bold=False)
            fmt(h1.paragraph_format, line=24, before=14, after=8, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True,
                page_break=False, left=Pt(0), first=Pt(0))
            h2 = make_style(doc, "Heading 2", size=SIZE["小四"], bold=True)
            fmt(h2.paragraph_format, line=20, before=6, after=6, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True,
                left=Pt(0), first=Pt(0))
            h3 = make_style(doc, "Heading 3", size=SIZE["小四"], bold=False)
            fmt(h3.paragraph_format, line=20, before=3, after=3, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True,
                left=Pt(0), first=Pt(0))
        for h, lvl in ((h1, 0), (h2, 1), (h3, 2)):
            rPr = h.element.get_or_add_rPr()
            for c in rPr.findall(qn("w:color")):
                rPr.remove(c)
            h.font.color.rgb = RGBColor(0, 0, 0)
            insert_ordered(h.element.get_or_add_pPr(), el("w:outlineLvl", val=lvl), PPR_ORDER)

        sub = make_style(doc, "声明小标题", size=SIZE["四号"], bold=True)
        fmt(sub.paragraph_format, line=24, before=0, after=21, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)

        toc1 = make_style(doc, "toc 1", east=HEI, latin=SANS, size=BODY_PT, bold=True)
        fmt(toc1.paragraph_format, line=LINE_PT, before=3, after=0, left=Pt(0))
        toc2 = make_style(doc, "toc 2", size=BODY_PT)
        fmt(toc2.paragraph_format, line=LINE_PT, before=0, after=0, left=Pt(18))
        toc3 = make_style(doc, "toc 3", size=BODY_PT)
        fmt(toc3.paragraph_format, line=LINE_PT, before=0, after=0, left=Pt(45))
        toc1.paragraph_format.tab_stops.add_tab_stop(TEXT_W, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.MIDDLE_DOT)
        for t in (toc2, toc3):
            t.paragraph_format.tab_stops.add_tab_stop(TEXT_W, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)

        fc = make_style(doc, "图题")
        fmt(fc.paragraph_format, before=4, after=12, align=WD_ALIGN_PARAGRAPH.CENTER)
        tc = make_style(doc, "表题")
        fmt(tc.paragraph_format, before=8, after=11, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)
        fp = make_style(doc, "图片段落")
        fmt(fp.paragraph_format, rule="single", before=6, after=0, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)
        ph = make_style(doc, "图占位文字", east=HEI, latin=SANS, size=SIZE["小四"], color=RGBColor(0x80, 0x80, 0x80))
        fmt(ph.paragraph_format, line=LINE_PT, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)
        cell = make_style(doc, "表格文字")
        fmt(cell.paragraph_format, line=LINE_PT, before=1, after=1, align=WD_ALIGN_PARAGRAPH.CENTER)
        sp = make_style(doc, "表后空")
        fmt(sp.paragraph_format, line=10, before=0, after=0)
        eq = make_style(doc, "公式")
        fmt(eq.paragraph_format, rule="atleast", line=LINE_PT, before=24, after=8)
        eq.paragraph_format.tab_stops.add_tab_stop(Emu(int(TEXT_W) // 2), WD_TAB_ALIGNMENT.CENTER)
        eq.paragraph_format.tab_stops.add_tab_stop(TEXT_W, WD_TAB_ALIGNMENT.RIGHT)
        lst = make_style(doc, "列表")
        fmt(lst.paragraph_format, after=PARSKIP_PT, left=Pt(30), hanging=Pt(15))
        code = make_style(doc, "代码", east=HEI, latin=MONO, size=10)
        fmt(code.paragraph_format, line=15, align=WD_ALIGN_PARAGRAPH.LEFT, left=Pt(24), hanging=Pt(24))
        bib = make_style(doc, "参考文献条目")
        fmt(bib.paragraph_format, after=4, left=Pt(24), hanging=Pt(24), align=WD_ALIGN_PARAGRAPH.JUSTIFY)
        sign = make_style(doc, "签名行")
        fmt(sign.paragraph_format, after=PARSKIP_PT, left=Pt(297), align=WD_ALIGN_PARAGRAPH.LEFT)
        hdr = make_style(doc, "Header", east=HEI, latin=SANS, size=SIZE["五号"])
        fmt(hdr.paragraph_format, rule="single", align=WD_ALIGN_PARAGRAPH.CENTER)
        ftr = make_style(doc, "Footer", east=HEI, latin=SANS, size=SIZE["五号"])
        fmt(ftr.paragraph_format, rule="single", align=WD_ALIGN_PARAGRAPH.CENTER)
        # 中期报告首页
        mt = make_style(doc, "中期报告标题", east=HEI, latin=SANS, size=SIZE["小二"], bold=True)
        fmt(mt.paragraph_format, line=30, before=6, after=18, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)
        mtt = make_style(doc, "中期报告题目", east=HEI, latin=SANS, size=SIZE["三号"])
        fmt(mtt.paragraph_format, line=26, before=0, after=18, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)
        mi = make_style(doc, "中期报告信息", size=SIZE["四号"])
        fmt(mi.paragraph_format, line=26, before=0, after=0, align=WD_ALIGN_PARAGRAPH.LEFT, left=Pt(150),
            keep_next=True)
        set_first_chars(mi, 0)

    def setup_section(self, sec):
        sec.page_width, sec.page_height = PAGE_W, PAGE_H
        sec.left_margin, sec.right_margin = MARGIN_L, MARGIN_R
        sec.top_margin, sec.bottom_margin = MARGIN_T, MARGIN_B
        sec.header_distance, sec.footer_distance = HEADER_DIST, FOOTER_DIST
        sec.gutter = Mm(0)

    def page_footer(self, sec):
        sec.footer.is_linked_to_previous = False
        fp = sec.footer.paragraphs[0]
        fp.style = self.doc.styles["Footer"]
        fp.add_run("第 ")
        add_field(fp, "PAGE", "1")
        fp.add_run(" 页")

    # ------------------------------------------------------------ 块级渲染
    def render_blocks(self, blocks):
        i = 0
        while i < len(blocks):
            b = blocks[i]
            t, c = b["t"], b.get("c")
            if t == "Header":
                self.header(c[0], c[2])
            elif t in ("Para", "Plain"):
                img = [x for x in c if x["t"] not in ("Space", "SoftBreak")]
                if len(img) == 1 and img[0]["t"] == "Image":
                    im = img[0]["c"]
                    self.figure(im[1], im[2][0], im[0])
                elif i + 1 < len(blocks) and blocks[i + 1]["t"] == "Table" and \
                        TAB_CAP_RE.match(stringify(c).strip()):
                    self.table(blocks[i + 1]["c"], c)
                    i += 1
                else:
                    self.para(c)
            elif t == "Figure":
                cap = [x for blk in b["c"][1][1] for x in (blk["c"] if blk["t"] in ("Plain", "Para") else [])]
                ims = []
                walk(b["c"][2], lambda x: ims.append(x) if x["t"] == "Image" else None)
                if not ims:
                    warn(f"{self.cur_src}：Figure 中没有图片，已跳过。")
                else:
                    im = ims[0]["c"]
                    self.figure(cap or im[1], im[2][0], im[0])
            elif t == "Table":
                self.table(c, None)
            elif t == "BlockQuote":
                self.blockquote(c)
            elif t == "BulletList":
                self.blist(c, False, 1, 1)
            elif t == "OrderedList":
                self.blist(c[1], True, c[0][0], 1)
            elif t == "CodeBlock":
                self.code(c[1])
            elif t == "Div":
                self.render_blocks(c[1])
            elif t == "LineBlock":
                for line in c:
                    self.para(line)
            elif t == "DefinitionList":
                for term, defs in c:
                    self.P(self.segs([{"t": "Strong", "c": term}]), "论文正文无缩进")
                    for d in defs:
                        self.render_blocks(d)
            elif t == "HorizontalRule":
                pass
            elif t == "RawBlock":
                warn(f"{self.cur_src}：原始 {c[0]} 块不受支持，已忽略。")
            else:
                warn(f"{self.cur_src}：未处理的块类型 {t}。")
            i += 1

    def para(self, inls, style="论文正文"):
        chunks, cur = [], []
        for x in inls:
            if x["t"] == "Math" and x["c"][0]["t"] == "DisplayMath":
                chunks.append(("text", cur))
                cur = []
                chunks.append(("math", x["c"][1]))
            else:
                cur.append(x)
        chunks.append(("text", cur))
        after_math = False
        for kind, v in chunks:
            if kind == "math":
                self.equation(v)
                after_math = True
            else:
                segs = self.segs(v)
                if not segs:
                    continue
                self.P(segs, "论文正文无缩进" if after_math else style)

    def equation(self, latex):
        clean, tag = clean_tex(latex)
        p = self.doc.add_paragraph(style="公式")
        p.add_run("\t")
        xml = self.math.get(clean)
        if xml is not None:
            p._p.append(parse_xml(xml))
        else:
            r = p.add_run(clean)
            r.italic = True
        if tag:
            p.add_run(f"\t({tag})")
            self.defined["式"].add(tag)
            self.check_seq("式", tag)
        else:
            warn(f"{self.cur_src}：独立公式没有 \\tag{{n}} 编号：{clean[:40]}")
        self.stats["eq"] += 1

    def check_seq(self, kind, num):
        """检查图、表、式编号是否与当前章一致且按顺序递增（只告警，不改写）。"""
        if not self.chap_label or "." not in num:
            return
        pre, _, n = num.rpartition(".")
        key = (kind, self.chap_label)
        exp = self.counters.get(key, 0) + 1
        if pre != self.chap_label or not n.isdigit() or int(n) != exp:
            warn(f"{self.cur_src}：{kind} {num} 的编号与位置不符（此处预期 {self.chap_label}.{exp}）。")
        if n.isdigit():
            self.counters[key] = int(n)

    def header(self, level, inls):
        segs = self.segs(inls)
        text = "".join(s[1] if s[0] == "text" else "" for s in segs).strip()
        if self.mode == "midterm":
            return self.mid_header(level, segs, text)
        if level == 1:
            m = CHAP_RE.match(text)
            ma = APPX_RE.match(text)
            if m:
                n = cn2int(m.group(1))
                self.chap_count += 1
                if n != self.chap_count:
                    warn(f"{self.cur_src}：章序号“第{m.group(1)}章”与出现顺序（第 {self.chap_count} 章）不一致。")
                self.chap_label = str(n)
                p = self.doc.add_paragraph(style="Heading 1")
                for ch in "第" + m.group(1):
                    r = p.add_run(ch)
                    r._r.get_or_add_rPr().append(el("w:spacing", val=53))
                p.add_run("章\u3000")
                self.emit(p, self.strip_prefix(segs, CHAP_PREFIX_RE))
            elif ma:
                self.chap_label = ma.group(1)
                self.defined["附录"].add(ma.group(1))
                p = self.doc.add_paragraph(style="Heading 1")
                p.add_run("附录 " + ma.group(1) + ("\u3000" if ma.group(2).strip() else ""))
                self.emit(p, self.strip_prefix(segs, APPX_PREFIX_RE))
            else:
                self.chap_label = None
                self.P(segs, "Heading 1")
            return
        if level in (2, 3):
            m = SECNUM_RE.match(text)
            p = self.doc.add_paragraph(style=f"Heading {level}")
            if m:
                num = m.group(1)
                if self.chap_label and not num.startswith(self.chap_label + "."):
                    warn(f"{self.cur_src}：标题编号 {num} 与所在章（{self.chap_label}）不符。")
                p.add_run(num + "\u3000")
                self.emit(p, self.strip_prefix(segs, SECNUM_PREFIX_RE))
            else:
                self.emit(p, segs)
            return
        warn(f"{self.cur_src}：第 {level} 级标题超出约定（最多三级），按加粗段首标题输出。")
        for s in segs:
            s[2]["b"] = True
        self.P(segs, "论文正文无缩进")

    def mid_header(self, level, segs, text):
        if level == 1:
            body = self.strip_prefix(segs, MID_H1_PREFIX_RE)
            plain = "".join(s[1] for s in body if s[0] == "text").strip()
            m = CHAP_RE.match(text)
            self.chap_label = str(cn2int(m.group(1))) if m else None
            p = self.doc.add_paragraph(style="Heading 1")
            if plain in ("参考文献", "致谢") or plain.startswith("附录"):
                self.emit(p, body)
                return
            self.mid = [self.mid[0] + 1, 0, 0]
            p.add_run(int2cn(self.mid[0]) + "、")
            self.emit(p, body)
        elif level == 2:
            self.mid = [self.mid[0], self.mid[1] + 1, 0]
            p = self.doc.add_paragraph(style="Heading 2")
            p.add_run("（" + int2cn(self.mid[1]) + "）")
            self.emit(p, self.strip_prefix(segs, MID_H2_PREFIX_RE))
        elif level == 3:
            self.mid[2] += 1
            p = self.doc.add_paragraph(style="Heading 3")
            p.add_run(f"{self.mid[2]}. ")
            self.emit(p, self.strip_prefix(segs, MID_H3_PREFIX_RE))
        else:
            for s in segs:
                s[2]["b"] = True
            self.P(segs, "论文正文无缩进")

    # ---------------- 图
    def find_image(self, target):
        exts = IMG_EXTS
        cands = []
        base = os.path.dirname(os.path.abspath(self.cur_src)) if self.cur_src else "."
        if os.path.splitext(target)[1].lower() in exts:
            cands += [os.path.join(self.figdir, target), os.path.join(self.figdir, os.path.basename(target)),
                      os.path.join(base, target)]
        else:
            for e in exts:
                cands += [os.path.join(self.figdir, target + e), os.path.join(self.figdir, os.path.basename(target) + e)]
        for c in cands:
            if os.path.isfile(c):
                return c
        return None

    def image_width(self, path, attr):
        kv = dict(attr[2]) if attr and len(attr) > 2 else {}
        w = kv.get("width")
        if w:
            m = re.match(r"^([\d.]+)\s*(%|cm|mm|in)?$", w.strip())
            if m:
                v, u = float(m.group(1)), m.group(2) or "%"
                mm = {"%": TEXT_W.mm * v / 100, "cm": v * 10, "mm": v, "in": v * 25.4}[u]
                return Mm(min(mm, TEXT_W.mm))
        try:
            from PIL import Image
            im = Image.open(path)
            wpx, hpx = im.size
            dpi = (im.info.get("dpi") or (0, 0))[0] or 0
            wmm = wpx / dpi * 25.4 if dpi and dpi >= 50 else 140.0
            wmm = min(wmm, 150.0)
            hmm = wmm * hpx / max(wpx, 1)
            if hmm > 190:
                wmm *= 190 / hmm
            return Mm(wmm)
        except Exception:  # noqa: BLE001
            return Mm(140)

    def figure(self, cap_inls, target, attr):
        cap_text = " ".join(stringify(cap_inls).split())
        m = FIG_CAP_RE.match(cap_text)
        segs = self.segs(cap_inls)
        if m:
            num, title = m.group(1), m.group(2)
            segs = self.strip_prefix(segs, FIG_PREFIX_RE)
            self.defined["图"].add(num)
            self.check_seq("图", num)
        else:
            num, title = None, cap_text
            warn(f"{self.cur_src}：图题不是“图 X.Y 标题”格式：{cap_text}")
        path = self.find_image(target)
        self.stats["fig"] += 1
        if path:
            self.stats["fig_img"] += 1
            p = self.doc.add_paragraph(style="图片段落")
            p.add_run().add_picture(path, width=self.image_width(path, attr))
        else:
            self.placeholder()
        p = self.doc.add_paragraph(style="图题")
        if num:
            p.add_run(f"图 {num}. ")
        self.emit(p, segs)
        self.last_fig = {"num": num, "title": title, "target": target, "found": path, "src": self.cur_src,
                         "notes": []}
        self.notes.append(self.last_fig)

    def placeholder(self):
        """居中的灰色虚线框（宽 120 mm、高约 5 cm），框内“图待绘制”。
        用三个带相同虚线边框的段落拼成一个框（Word 与 LibreOffice 都把相邻段落的相同边框合并为一个框），
        各段都“与下段同页”，使框与其后的图题不跨页分开。早先用单格表格实现，LibreOffice 不认表格单元格段落的
        “与下段同页”，预览中会出现框在页底、图题在下页顶端的情况。"""
        # 与上文留出间距：一个空的小段落
        self.P(None, "表后空").paragraph_format.keep_with_next = True
        side = Emu(int((TEXT_W - Mm(120)) / 2))
        total = Mm(50).pt
        mid = 22.0
        for k, h in enumerate(((total - mid) / 2, mid, (total - mid) / 2)):
            p = self.doc.add_paragraph(style="图占位文字")
            pf = p.paragraph_format
            pf.keep_with_next = True
            pf.keep_together = True
            pf.left_indent = side
            pf.right_indent = side
            pf.first_line_indent = 0
            pf.space_before = Pt(0)
            pf.space_after = Pt(0)
            pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY
            pf.line_spacing = Pt(h)
            pBdr = OxmlElement("w:pBdr")
            for sd in ("top", "left", "bottom", "right"):
                pBdr.append(el(f"w:{sd}", val="dashed", sz=8, space=0, color="999999"))
            insert_ordered(p._p.get_or_add_pPr(), pBdr, PPR_ORDER)
            if k == 1:
                p.add_run("图待绘制")

    def blockquote(self, blocks):
        text = " ".join(stringify(b["c"]) for b in blocks if b["t"] in ("Para", "Plain")).strip()
        if text.startswith("绘图说明"):
            md = self.blocks_md(blocks)
            md = re.sub(r"^\s*绘图说明\s*[：:]\s*", "", md)
            if self.last_fig is None:
                warn(f"{self.cur_src}：“绘图说明”前没有图，已按未关联图导出。")
                self.notes.append({"num": None, "title": "（未关联图）", "target": "", "found": None,
                                   "src": self.cur_src, "notes": [md]})
            else:
                self.last_fig["notes"].append(md)
            return
        warn(f"{self.cur_src}：普通引用块按正文段落输出：{text[:30]}")
        self.render_blocks(blocks)

    def blocks_md(self, blocks):
        out = []
        for b in blocks:
            t, c = b["t"], b.get("c")
            if t in ("Para", "Plain"):
                out.append(stringify(c).strip())
            elif t in ("BulletList", "OrderedList"):
                items = c if t == "BulletList" else c[1]
                for k, it in enumerate(items, 1):
                    mark = "-" if t == "BulletList" else f"{k}."
                    out.append(mark + " " + self.blocks_md(it).replace("\n\n", " "))
            elif t == "CodeBlock":
                out.append("```\n" + c[1] + "\n```")
            else:
                out.append(stringify(c).strip())
        return "\n\n".join(x for x in out if x)

    # ---------------- 表
    def cell_width_text(self, blocks):
        """估算列宽用的单元格文字：引用按上标宽度折算（约每个编号 3.5 个小字符）。"""
        s = stringify(blocks).strip()

        def cite(m):
            n = m.group(0).count("@")
            return "\u00b7" * max(2, round((2 + 3.5 * n) * 3.5 / (BODY_PT * 0.5)))
        return re.sub(r"\[@[^\]]*\]", cite, s)

    def table(self, tc, caption_inls):
        attr, caption, colspecs, head, bodies, foot = tc
        if caption_inls is None:
            cap_blocks = caption[1] if caption else []
            caption_inls = [x for blk in cap_blocks for x in (blk["c"] if blk["t"] in ("Plain", "Para") else [])]
        cap_text = " ".join(stringify(caption_inls).split())
        m = TAB_CAP_RE.match(cap_text)
        segs = self.segs(caption_inls)
        if m:
            num = m.group(1)
            segs = self.strip_prefix(segs, TAB_PREFIX_RE)
            self.defined["表"].add(num)
            self.check_seq("表", num)
        else:
            num = None
            warn(f"{self.cur_src}：表格前没有“表 X.Y 标题”段落，表题留空。")
        self.stats["tab"] += 1
        p = self.doc.add_paragraph(style="表题")
        if num:
            p.add_run(f"表 {num}. ")
        self.emit(p, segs)

        def cells_of(row):
            out = []
            for cell in row[1]:
                if cell[2] != 1 or cell[3] != 1:
                    warn(f"{self.cur_src}：表 {num} 含合并单元格，Word 版未合并。")
                out.append(cell[4])
            return out

        head_rows = [cells_of(r) for r in head[1]]
        head_rows = [r for r in head_rows if any(stringify(b).strip() for b in r)]
        body_rows = []
        for bd in bodies:
            body_rows += [cells_of(r) for r in bd[2]] + [cells_of(r) for r in bd[3]]
        body_rows += [cells_of(r) for r in foot[1]]
        rows = head_rows + body_rows
        ncol = len(colspecs)
        if not rows:
            return
        # 列宽：按内容估算（自然宽度 / 不可断最小宽度）。放得下就用自然宽度；
        # 放不下时，从最小宽度出发，每次把一字宽分给“最能降低表格总行数”的列（多行长表不再等分列宽）
        nat, mn = [0.0] * ncol, [0.0] * ncol
        cw = []
        for ri, r in enumerate(rows):
            roww = []
            for j, blocks in enumerate(r[:ncol]):
                s = self.cell_width_text(blocks)
                w = text_width_pt(s)
                roww.append(w)
                nat[j] = max(nat[j], w)
                # 不宜拆开的片段：短的【…】（…）(…)、引用（已折算为“·”串）、西文词与数字
                toks = re.findall(r"【[^】]{0,6}】|（[^）]{0,6}）|\([^)]{0,8}\)|\u00b7+|[A-Za-z0-9_\-./:%$\\^{}]+|.", s)
                mn[j] = max(mn[j], max((text_width_pt(t) for t in toks), default=0))
                if ri < len(head_rows) and ncol <= 6 and w <= 4 * BODY_PT + 0.5:
                    mn[j] = max(mn[j], w)   # 列数不多时，不超过 4 个字的表头不折行（如“接入方式”）
            roww += [0.0] * (ncol - len(roww))
            cw.append(roww)
        pad = 2 * CELL_MARGIN_PT + 2
        nat = [max(n, 24) + pad for n in nat]
        mn = [min(max(m, 12) + pad, n) for m, n in zip(mn, nat)]
        avail = TEXT_W_PT
        # 可读性下限：多行列每行至少放 3 个汉字（版心放得下时）
        mn3 = [min(max(m, 3 * BODY_PT + pad), n) for m, n in zip(mn, nat)]
        if sum(mn3) <= avail:
            mn = mn3
        if sum(nat) <= avail:
            widths = nat
        elif avail - sum(mn) <= 0:
            widths = [avail * m / sum(mn) for m in mn]
        else:
            def nlines(tw, w):
                per = max(math.floor((w - pad) / BODY_PT) * BODY_PT, BODY_PT)
                return max(1, math.ceil(tw / per - 1e-6)) if tw > 0 else 1

            def orphan(tw, w):
                # 末行只剩一个字（如“接入方/式”“内核控/制”）时略加惩罚
                per = max(math.floor((w - pad) / BODY_PT) * BODY_PT, BODY_PT)
                return 1 if tw > per and (tw - 1e-6) % per < BODY_PT * 1.05 else 0

            def cost(ws):
                tot = cells = orph = 0
                for roww in cw:
                    ls = [nlines(roww[k], ws[k]) for k in range(ncol)]
                    tot += max(ls)
                    cells += sum(ls)
                    orph += sum(orphan(roww[k], ws[k]) for k in range(ncol))
                return tot + 0.01 * cells + 0.3 * orph

            # 初值：按各列内容总量成比例分配（夹在最小宽度与自然宽度之间）
            weight = [sum(roww[k] for roww in cw) + 1.0 for k in range(ncol)]
            widths, fixed = [0.0] * ncol, set()
            while True:
                free = [k for k in range(ncol) if k not in fixed]
                if not free:
                    break
                rest = avail - sum(widths[k] for k in fixed)
                tw = sum(weight[k] for k in free)
                for k in free:
                    widths[k] = rest * weight[k] / tw
                clamped = False
                for k in free:
                    if widths[k] < mn[k]:
                        widths[k], clamped = mn[k], True
                        fixed.add(k)
                    elif widths[k] > nat[k]:
                        widths[k], clamped = nat[k], True
                        fixed.add(k)
                if not clamped:
                    break
            # 局部搜索：每次在两列之间挪一字宽，取使总行数下降最多的一步，直到不再下降
            step = float(BODY_PT)
            cur = cost(widths)
            for _ in range(400):
                best = None
                for a in range(ncol):
                    if widths[a] - step < mn[a]:
                        continue
                    for b in range(ncol):
                        if b == a or widths[b] + step > nat[b] + step - 1e-6:
                            continue
                        widths[a] -= step
                        widths[b] += step
                        c = cost(widths)
                        widths[a] += step
                        widths[b] -= step
                        if c < cur - 1e-9 and (best is None or c < best[0]):
                            best = (c, a, b)
                if best is None:
                    break
                cur, a, b = best
                widths[a] -= step
                widths[b] += step
        aligns = []
        for j, cs in enumerate(colspecs):
            al = cs[0]["t"]
            if al == "AlignLeft":
                aligns.append(WD_ALIGN_PARAGRAPH.LEFT)
            elif al == "AlignRight":
                aligns.append(WD_ALIGN_PARAGRAPH.RIGHT)
            elif al == "AlignCenter":
                aligns.append(WD_ALIGN_PARAGRAPH.CENTER)
            else:
                # 只看表体单元格：表头总是居中，表头折行不应使短内容（如“—”）的列改为左对齐
                nb = max([cw[ri][j] for ri in range(len(head_rows), len(rows))], default=0.0)
                nb = max(nb, 24) + pad
                multiline = nb > widths[j] + 0.5 or nb - pad > 8 * BODY_PT
                aligns.append(WD_ALIGN_PARAGRAPH.LEFT if multiline else WD_ALIGN_PARAGRAPH.CENTER)

        tb = self.doc.add_table(rows=len(rows), cols=ncol)
        tb.alignment = WD_TABLE_ALIGNMENT.CENTER
        tb.autofit = False
        tblPr = tb._tbl.tblPr
        insert_ordered(tblPr, el("w:tblW", w=int(sum(widths) * 20), type="dxa"), TBLPR_ORDER)
        borders = OxmlElement("w:tblBorders")
        for side, sz in (("top", 8), ("left", 0), ("bottom", 8), ("right", 0), ("insideH", 0), ("insideV", 0)):
            borders.append(el(f"w:{side}", val="single" if sz else "nil", sz=sz, space=0, color="000000"))
        insert_ordered(tblPr, borders, TBLPR_ORDER)
        insert_ordered(tblPr, el("w:tblLayout", type="fixed"), TBLPR_ORDER)
        for j, col in enumerate(tb.columns):
            col.width = Pt(widths[j])
        nhead = len(head_rows)
        for ri, r in enumerate(rows):
            row = tb.rows[ri]
            trPr = row._tr.get_or_add_trPr()
            insert_ordered(trPr, el("w:cantSplit"), TRPR_ORDER)
            if ri < nhead:
                insert_ordered(trPr, el("w:tblHeader"), TRPR_ORDER)
            for j in range(ncol):
                c = tb.cell(ri, j)
                c.width = Pt(widths[j])
                blocks = r[j] if j < len(r) else []
                first = True
                for blk in blocks:
                    if blk["t"] in ("Plain", "Para"):
                        p = c.paragraphs[0] if first else c.add_paragraph()
                        first = False
                        p.style = self.doc.styles["表格文字"]
                        p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER if ri < nhead else aligns[j]
                        self.emit(p, self.segs(blk["c"]))
                    else:
                        warn(f"{self.cur_src}：表格单元格中的 {blk['t']} 按纯文本输出。")
                        p = c.paragraphs[0] if first else c.add_paragraph()
                        first = False
                        p.style = self.doc.styles["表格文字"]
                        self.emit(p, self.text_segs(stringify(blk.get("c", ""))))
                if first:
                    c.paragraphs[0].style = self.doc.styles["表格文字"]
                if nhead and ri == nhead - 1:
                    tcb = OxmlElement("w:tcBorders")
                    tcb.append(el("w:bottom", val="single", sz=4, space=0, color="000000"))
                    insert_ordered(c._tc.get_or_add_tcPr(), tcb, TCPR_ORDER)
        self.P(None, "表后空")

    # ---------------- 列表、代码
    def blist(self, items, ordered, start, level):
        left = 30 + 18 * (level - 1)
        for k, item in enumerate(items):
            label = f"{start + k}." if ordered else BULLETS[min(level, len(BULLETS)) - 1]
            first = True
            for blk in item:
                t = blk["t"]
                if t in ("Plain", "Para") and first:
                    p = self.doc.add_paragraph(style="列表")
                    p.paragraph_format.left_indent = Pt(left)
                    r = p.add_run(label)
                    if not ordered and not self.a.black_bullets:
                        r.font.color.rgb = PKU_RED
                    p.add_run("\t")
                    self.emit(p, self.segs(blk["c"]))
                    first = False
                elif t in ("Plain", "Para"):
                    p = self.P(self.segs(blk["c"]), "列表")
                    p.paragraph_format.left_indent = Pt(left)
                    p.paragraph_format.first_line_indent = Pt(0)
                elif t == "BulletList":
                    self.blist(blk["c"], False, 1, level + 1)
                elif t == "OrderedList":
                    self.blist(blk["c"][1], True, blk["c"][0][0], level + 1)
                else:
                    self.render_blocks([blk])

    def code(self, text):
        ct = self.doc.add_table(rows=1, cols=1)
        tblPr = ct._tbl.tblPr
        b2 = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right"):
            b2.append(el(f"w:{side}", val="single", sz=4, space=0, color="000000"))
        insert_ordered(tblPr, b2, TBLPR_ORDER)
        insert_ordered(tblPr, el("w:tblInd", w=int(24 * 20), type="dxa"), TBLPR_ORDER)
        c = ct.cell(0, 0)
        c.width = Emu(int(TEXT_W) - int(Pt(48)))
        for i, ln in enumerate(text.rstrip("\n").split("\n"), 1):
            p = c.paragraphs[0] if i == 1 else c.add_paragraph()
            p.style = self.doc.styles["代码"]
            p.add_run(f"{i}\t{ln}")
        self.P(None, "表后空")

    # ------------------------------------------------------------ 前置部分（论文模式）
    def bottom_frame(self, p):
        fp = el("w:framePr", w=int(TEXT_W_PT * 20), hSpace=0, wrap="around", vAnchor="page", hAnchor="margin",
                xAlign="left", y=760 * 20)
        insert_ordered(p._p.get_or_add_pPr(), fp, PPR_ORDER)

    def front_matter(self):
        parts, cur = {}, None
        for b in self.front_blocks:
            if b["t"] == "Header" and b["c"][0] == 1:
                name = re.sub(r"[\s\u3000]", "", stringify(b["c"][2])).upper()
                cur = "zh" if name == "摘要" else "en" if name == "ABSTRACT" else None
                if cur is None:
                    warn(f"摘要文件中的一级标题“{name}”无法识别（应为“摘要”或“ABSTRACT”），其内容被忽略。")
                else:
                    parts[cur] = []
            elif cur:
                parts[cur].append(b)
        for need in ("zh", "en"):
            if need not in parts:
                raise BuildError(f"摘要文件缺少“# {'摘要' if need == 'zh' else 'ABSTRACT'}”部分。")
        kw_re = {"zh": re.compile(r"^\s*关键词\s*[：:]\s*(.*)$", re.S),
                 "en": re.compile(r"^\s*KEY\s*-?\s*WORDS?\s*[：:]\s*(.*)$", re.S | re.I)}
        out = {}
        for lang in ("zh", "en"):
            blocks = parts[lang]
            kws = None
            for i in range(len(blocks) - 1, -1, -1):
                if blocks[i]["t"] in ("Para", "Plain"):
                    m = kw_re[lang].match(stringify(blocks[i]["c"]).strip())
                    if m:
                        kws = [k.strip() for k in re.split(r"\s*[，,；;、]\s*", m.group(1).strip()) if k.strip()]
                        blocks = blocks[:i] + blocks[i + 1:]
                    break
            if kws is None:
                raise BuildError(f"摘要文件的{'摘要' if lang == 'zh' else 'ABSTRACT'}部分末行缺少"
                                 f"{'“关键词：……”' if lang == 'zh' else '“KEY WORDS: ……”'}。")
            out[lang] = (blocks, kws)

        self.cur_src = self.front_path
        title, body = load_copyright(self.a.tpl)
        p = self.PT(title, "前置标题")
        p.paragraph_format.page_break_before = False
        self.PT(body)

        for lang, head, after, style in (("zh", "摘\u3000要", 29, "论文正文"), ("en", "ABSTRACT", 27, "论文正文无缩进")):
            blocks, kws = out[lang]
            p = self.PT(head, "前置标题")
            p.paragraph_format.space_after = Pt(after)
            last = max((k for k, b in enumerate(blocks) if b["t"] in ("Para", "Plain")), default=None)
            if last is None:
                warn(f"{'摘要' if lang == 'zh' else 'ABSTRACT'} 正文为空。")
            self.latin = (lang == "en")
            for k, b in enumerate(blocks + [None]):
                # 关键词图文框锚定在其后的段落上：放在最后一段之前，保证与摘要末页同页并位于页底
                if k == (last if last is not None else len(blocks)):
                    kwp = self.doc.add_paragraph(style=style)
                    if lang == "zh":
                        r = kwp.add_run("关键词："); r.bold = True
                        self.emit(kwp, self.text_segs("，".join(kws)))
                    else:
                        r = kwp.add_run("KEY WORDS: "); r.bold = True
                        self.emit(kwp, self.text_segs(",\u2003".join(kws)))
                    self.bottom_frame(kwp)
                if b is None:
                    break
                if b["t"] in ("Para", "Plain"):
                    self.para(b["c"], style)
                else:
                    self.render_blocks([b])

        self.latin = False
        p = self.PT("目\u3000录", "前置标题")
        p.paragraph_format.space_before = Pt(15.5)
        p.paragraph_format.space_after = Pt(67)
        p = self.doc.add_paragraph(style="论文正文无缩进")
        add_field(p, 'TOC \\o "1-3" \\h \\z \\u', "（目录：在 Word 中右键此处“更新域”→“更新整个目录”）")

    # ------------------------------------------------------------ 后置部分
    def references(self):
        self.PT("参考文献", "Heading 1")
        n = len(self.bib_items)
        hang = 24 if n < 100 else 30
        for i, (key, segs) in enumerate(self.bib_items, 1):
            p = self.doc.add_paragraph(style="参考文献条目")
            p.paragraph_format.left_indent = Pt(hang)
            p.paragraph_format.first_line_indent = Pt(-hang)
            p.add_run(f"[{i}]\t")
            if any("http" in t for t, _ in segs):
                p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
            for t, it in segs:
                for piece in re.split(r"(【待[^】]*】)", t):
                    if not piece:
                        continue
                    r = p.add_run(piece)
                    r.italic = it and not re.search(r"[\u4e00-\u9fff]", piece)
                    if PENDING_RE.fullmatch(piece):
                        r.font.highlight_color = WD_COLOR_INDEX.YELLOW
        if not self.bib_items:
            self.PT("【待补：参考文献（正文尚无引用）】")

    def declaration(self):
        title, items = load_declaration(self.a.tpl)
        p = self.PT(title, "Heading 1")
        p.paragraph_format.space_after = Pt(6)
        prev = None
        for kind, text in items:
            if kind == "subtitle":
                p = self.PT(text, "声明小标题")
                if prev is not None:
                    p.paragraph_format.space_before = Pt(60)
            elif kind == "para":
                self.PT(text)
            elif kind == "item":
                p = self.doc.add_paragraph(style="列表")
                r = p.add_run(BULLETS[0])
                if not self.a.black_bullets:
                    r.font.color.rgb = PKU_RED
                p.add_run("\t")
                self.emit(p, self.text_segs(text))
            elif kind == "sign":
                p = self.PT(text, "签名行")
                if prev != "sign":
                    p.paragraph_format.space_before = Pt(30)
                if "作者签名" in text:   # 学院通知要求本人及导师签字：在作者签名后补导师签名行
                    self.PT("导师签名：", "签名行")
            prev = kind

    # ------------------------------------------------------------ 主流程
    def render_doc(self, kind, path, blocks):
        self.cur_src = path
        self.last_fig = None
        if kind == "appendix" and self.mode == "thesis":
            self.chap_label = None
        if self.mode == "midterm" and kind == "chapter":
            blocks = self.mid_normalize(blocks, path)
        self.render_blocks(blocks)

    def mid_normalize(self, blocks, path):
        """中期报告源稿的常见写法：首行“# 北京大学本科毕业论文中期报告”、次行“论文题目：…”，
        正文从“## 一、…”开始。首页已由构建器生成，这里去掉重复的报告标题与题目行，
        并把标题层级整体上移，使源稿中最高一级标题对应“一、”。"""
        blocks = list(blocks)
        if blocks and blocks[0]["t"] == "Header" and blocks[0]["c"][0] == 1 and \
                "中期报告" in stringify(blocks[0]["c"][2]):
            blocks.pop(0)
            note = "报告标题"
            if blocks and blocks[0]["t"] in ("Para", "Plain") and \
                    re.match(r"^\s*(?:论文)?题目\s*[：:]", stringify(blocks[0]["c"])):
                blocks.pop(0)
                note += "和“论文题目：”行"
            self.mid_notes.append(f"{os.path.basename(path)}：首页已生成，源稿开头的{note}不再重复输出。")
        levels = [b["c"][0] for b in blocks if b["t"] == "Header"]
        shift = (min(levels) - 1) if levels else 0
        if shift > 0:
            blocks = [dict(b, c=[b["c"][0] - shift] + b["c"][1:]) if b["t"] == "Header" else b for b in blocks]
            self.mid_notes.append(f"{os.path.basename(path)}：源稿最高一级标题为 {'#' * (shift + 1)}，"
                                  f"已整体上移 {shift} 级（{'#' * (shift + 1)} → “一、”，{'#' * (shift + 2)} → “（一）”）。")
        return blocks

    def build(self):
        self.load()
        self.resolve_refs()
        self.doc = Document()
        self.setup_styles()
        sec0 = self.doc.sections[0]
        self.setup_section(sec0)
        if self.mode == "thesis":
            self.front_matter()
            sec_body = self.doc.add_section(WD_SECTION.NEW_PAGE)
            self.setup_section(sec_body)
            sec_body.header.is_linked_to_previous = False
            hp = sec_body.header.paragraphs[0]
            hp.style = self.doc.styles["Header"]
            hp.add_run(self.title)
            pBdr = OxmlElement("w:pBdr")
            pBdr.append(el("w:bottom", val="single", sz=4, space=1, color="000000"))
            insert_ordered(hp._p.get_or_add_pPr(), pBdr, PPR_ORDER)
            self.page_footer(sec_body)
            insert_ordered(sec_body._sectPr, el("w:pgNumType", start=1), SECTPR_ORDER)
            for kind, path, blocks, raw in self.docs:
                if kind == "chapter":
                    self.render_doc(kind, path, blocks)
            sec_back = self.doc.add_section(WD_SECTION.NEW_PAGE)
            self.setup_section(sec_back)
            sec_back.header.is_linked_to_previous = False
            sec_back.header.paragraphs[0].style = self.doc.styles["Header"]
            sec_back.footer.is_linked_to_previous = True
            for e in sec_back._sectPr.findall(qn("w:pgNumType")):
                sec_back._sectPr.remove(e)
            self.chap_label = None
            self.references()
            for kind, path, blocks, raw in self.docs:
                if kind == "appendix":
                    self.render_doc(kind, path, blocks)
            self.chap_label = None
            self.PT("致谢", "Heading 1")
            self.PT("【待作者撰写】")
            self.declaration()
        else:
            self.page_footer(sec0)
            insert_ordered(sec0._sectPr, el("w:pgNumType", start=1), SECTPR_ORDER)
            self.PT("北京大学本科毕业论文中期报告", "中期报告标题")
            self.PT(self.title, "中期报告题目")
            for lab in ("姓\u3000\u3000名", "学\u3000\u3000号", "院\u3000\u3000系", "专\u3000\u3000业", "指导教师",
                        "日\u3000\u3000期"):
                self.PT(f"{lab}：【待填】", "中期报告信息")
            sp = self.P(None, "表后空")
            sp.paragraph_format.space_after = Pt(18)
            if self.a.midterm_cover_break:
                sp.paragraph_format.keep_with_next = False
                sp.add_run().add_break(WD_BREAK.PAGE)
            for kind, path, blocks, raw in self.docs:
                if kind == "chapter":
                    self.render_doc(kind, path, blocks)
            self.chap_label = None
            self.references()
            for kind, path, blocks, raw in self.docs:
                if kind == "appendix":
                    self.render_doc(kind, path, blocks)
        self.doc.core_properties.title = self.title
        if self.a.author:
            self.doc.core_properties.author = self.a.author
        self.check_crossrefs()
        os.makedirs(os.path.dirname(os.path.abspath(self.a.out)), exist_ok=True)
        self.doc.save(self.a.out)
        self.write_notes()

    def check_crossrefs(self):
        n = r"((?:[A-Z]|\d+)\.\d+)"
        pats = {"图": r"图\s*" + n, "表": r"表\s*" + n, "式": r"式\s*[(（]\s*" + n + r"\s*[)）]"}
        for kind, path, blocks, raw in self.docs:
            for kd, pat in pats.items():
                for m in re.finditer(pat, raw):
                    if m.group(1) not in self.defined[kd]:
                        line = raw.count("\n", 0, m.start()) + 1
                        warn(f"{os.path.basename(path)}:{line}：交叉引用“{kd} {m.group(1)}”找不到对应的{kd}。")
            if self.mode == "thesis" and kind != "front":
                for m in re.finditer(r"附录\s*([A-Z])(?![A-Za-z])", raw):
                    if m.group(1) not in self.defined["附录"]:
                        line = raw.count("\n", 0, m.start()) + 1
                        warn(f"{os.path.basename(path)}:{line}：交叉引用“附录 {m.group(1)}”找不到对应的附录。")

    def write_notes(self):
        path = self.a.notes or os.path.join(os.path.dirname(os.path.abspath(self.a.out)), "绘图说明.md")
        figs = [n for n in self.notes]
        lines = ["# 绘图说明", "",
                 f"> 由 build_thesis.py（{'论文' if self.mode == 'thesis' else '中期报告'}模式）从源稿的“> 绘图说明：”块自动导出，"
                 f"共 {len(figs)} 幅图。把图片按“文件名”放入 {os.path.abspath(self.figdir)} 后重新构建，即可替换 Word 中的占位框。", ""]
        for n in figs:
            head = f"图 {n['num']} {n['title']}" if n["num"] else n["title"]
            lines.append(f"## {head}")
            lines.append("")
            tgt = n["target"]
            if n["found"]:
                fname = os.path.basename(n["found"])
            elif os.path.splitext(tgt)[1].lower() in IMG_EXTS:
                fname = os.path.basename(tgt)
            else:
                fname = (os.path.basename(tgt) + ".png（或 .jpg）") if tgt else "（无）"
            state = f"已插入 {os.path.relpath(n['found'], os.path.dirname(os.path.abspath(path)))}" if n["found"] else "待绘制（Word 中为占位框）"
            lines.append(f"- 文件名：{fname}")
            lines.append(f"- 状态：{state}")
            lines.append(f"- 来源：{os.path.basename(n['src'])}")
            lines.append("")
            if n["notes"]:
                lines += ["\n\n".join(n["notes"]), ""]
            else:
                lines += ["（源稿中没有绘图说明）", ""]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        self.notes_path = path


def main(argv=None):
    ap = argparse.ArgumentParser(description="Markdown 源稿 → 按北大工学院模板版式的 .docx（论文 / 中期报告）")
    ap.add_argument("--mode", choices=["thesis", "midterm"], default="thesis")
    ap.add_argument("--front", help="摘要文件（含“# 摘要”“# ABSTRACT”两部分，末行为关键词）；论文模式必需")
    ap.add_argument("--chapters", nargs="+", required=True, help="各章 Markdown 文件，按顺序")
    ap.add_argument("--appendix", help="附录 Markdown 文件（可选）")
    ap.add_argument("--bib", help=".bib 文件")
    ap.add_argument("--alias", help="引用键别名 JSON：{别名: 规范键}")
    ap.add_argument("--out", required=True, help="输出 .docx")
    ap.add_argument("--title", default=TITLE_DEFAULT, help="论文题目（页眉、中期首页）")
    ap.add_argument("--author", help="写入文档属性的作者（可选）")
    ap.add_argument("--figdir", default=DEFAULT_FIGDIR, help="图片目录（fig-2.1.png 等），默认 thesis2/fig")
    ap.add_argument("--notes", help="绘图说明导出路径，默认与 --out 同目录的“绘图说明.md”")
    ap.add_argument("--bst", default=DEFAULT_BST)
    ap.add_argument("--tpl", default=DEFAULT_TPL, help="学院模板目录（取 chap/copyright.tex、declaration.tex 文字）")
    ap.add_argument("--allow-missing", action="store_true", help="bib 中缺键时不报错，输出 [?]（仅草稿用）")
    ap.add_argument("--halfwidth-punct", action="store_true", help="模拟模板可选的全角→半角标点设置")
    ap.add_argument("--black-bullets", action="store_true", help="列表符号用黑色（默认按模板用北大红）")
    ap.add_argument("--midterm-cover-break", action="store_true", help="中期报告首页信息后分页（默认正文接排）")
    a = ap.parse_args(argv)
    b = Builder(a)
    try:
        b.build()
    except BuildError as e:
        print("错误：" + str(e), file=sys.stderr)
        return 2
    s = b.stats
    print(f"已生成 {a.out}（{'论文' if a.mode == 'thesis' else '中期报告'}模式）")
    print(f"  引用键 {len(b.cite_order)} 个 → 参考文献 {len(b.bib_items)} 条（pybtex + 学院 bst）")
    print(f"  图 {s['fig']} 幅（已有图片 {s['fig_img']}，占位 {s['fig'] - s['fig_img']}），表 {s['tab']} 个，"
          f"编号公式 {s['eq']} 个，【待…】标记 {s['pending']} 处")
    for n in b.mid_notes:
        print("  说明：" + n)
    print(f"  绘图说明 → {b.notes_path}")
    if WARNINGS:
        print(f"  警告 {len(WARNINGS)} 条（见上方 stderr）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
