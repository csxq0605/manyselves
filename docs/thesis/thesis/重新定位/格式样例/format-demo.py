#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
按北京大学工学院本科毕业论文 LaTeX 模板（PKU_COE_Thss）的版式，用 python-docx 生成 Word 的最小样例。

覆盖：A4 + 25/20/25/25 mm 页边距；三个分节（前置部分无页眉页码 / 正文页眉+“第 X 页”且从 1 起 /
参考文献及之后无页眉、页码续排）；前置标题；摘要关键词置于页面底部；TOC 域；“第一章”式章标题；
节/小节标题；正文 小四 固定值 20 磅、首行缩进 2 字符、段后约 0.5 行；上标引用 [n]；图题“图 2.1.”；
三线表与表题“表 2.1.”；OMML 公式 + 右侧“(2.1)”；代码框；参考文献（用 pybtex 直接解释学院 bst 生成）；
附录、致谢、原创性声明和使用授权说明；可选的“全角标点→半角”开关。

用法：
  python3 format-demo.py [--out format-demo.docx] [--bst PKU_COE_Thesis.bst] [--halfwidth-punct]
依赖：python-docx（必需）；pandoc（可选，LaTeX 公式 → OMML）；pybtex（可选，按 bst 生成参考文献）；Pillow（示意图）。
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Emu, Mm, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
SCRATCH = os.path.dirname(HERE)
DEFAULT_BST = os.path.join(SCRATCH, "tpl", "PKU_COE_Thss", "PKU_COE_Thesis.bst")
PYLIB = os.path.join(SCRATCH, "pylib")  # pybtex 安装位置（pip --target）

# ---------------------------------------------------------------- 版式常量（来自 setting.tex / main.tex）
TITLE = "面向复杂工程任务的多智能体工作流系统设计与优化研究"
SONG, HEI = "宋体", "黑体"                     # 中文：正文宋体，\sf 对应黑体
SERIF, SANS, MONO = "Times New Roman", "Arial", "Courier New"
PAGE_W, PAGE_H = Mm(210), Mm(297)
MARGIN_L, MARGIN_R, MARGIN_T, MARGIN_B = Mm(25), Mm(20), Mm(25), Mm(25)
HEADER_DIST, FOOTER_DIST = Mm(13), Mm(15)       # 由 headsep=7mm、footskip=7mm 实测折算
TEXT_W = Mm(165)                                # 版心宽 = 210 - 25 - 20 mm
BODY_PT, LINE_PT = 12, 20                       # 小四；\baselineskip=20pt → 固定值 20 磅
PARSKIP_PT = 9.4                                # parskip 宏包：0.5\baselineskip（ctex 12pt 下约 9.4pt）
PKU_RED = RGBColor(0x8C, 0x00, 0x00)            # cmyk(0,1,1,0.45)
SIZE = {"小二": 18, "三号": 16, "四号": 14, "小四": 12, "五号": 10.5}

# pPr 子元素的 schema 顺序（Word 对顺序敏感）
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
SECTPR_ORDER = ["headerReference", "footerReference", "footnotePr", "endnotePr", "type", "pgSz", "pgMar",
                "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols", "formProt", "vAlign", "noEndnote",
                "titlePg", "textDirection", "bidi", "rtlGutter", "docGrid", "printerSettings"]


def insert_ordered(parent, child, order):
    """按 schema 顺序把 child 插入 parent（同名元素先删除）。"""
    tag = child.tag.split("}")[1]
    for old in parent.findall(qn("w:" + tag)):
        parent.remove(old)
    idx = order.index(tag)
    for i, el in enumerate(parent):
        t = el.tag.split("}")[1]
        if t in order and order.index(t) > idx:
            el.addprevious(child)
            return child
    parent.append(child)
    return child


def el(tag, **attrs):
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(qn("w:" + k), str(v))
    return e


# ---------------------------------------------------------------- 字体与段落工具
def set_fonts(rpr_parent, east=SONG, latin=SERIF):
    """rpr_parent: style.element 或 run._r。设置中西文字体并清除主题字体属性。"""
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


def first_line_chars(style_or_par, chars=2):
    """首行缩进 N 字符（firstLineChars=N*100，同时给出 firstLine 磅值兜底）。"""
    pPr = style_or_par.element.get_or_add_pPr() if hasattr(style_or_par, "element") else style_or_par._p.get_or_add_pPr()
    ind = pPr.find(qn("w:ind"))
    if ind is None:
        ind = insert_ordered(pPr, OxmlElement("w:ind"), PPR_ORDER)
    ind.set(qn("w:firstLineChars"), str(chars * 100))
    ind.set(qn("w:firstLine"), str(int(chars * BODY_PT * 20)))


def no_grid_snap(pPr):
    insert_ordered(pPr, el("w:snapToGrid", val=0), PPR_ORDER)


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


# ---------------------------------------------------------------- 域（PAGE / TOC）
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


# ---------------------------------------------------------------- 文本处理
def halfwidth(text, on):
    """setting.tex 末尾的可选设置：。→．（全角实心点 U+FF0E），，；： → 半角（后补空格模拟 xeCJK 间距）。"""
    if not on:
        return text
    return (text.replace("。", "．").replace("，", ", ").replace("；", "; ").replace("：", ": "))


CITE_RE = re.compile(r"\[@([^\]]+)\]")


def add_rich(par, text, cite_num, punct=False, italic=False):
    """支持 [@key1,key2] → 上标 [n1, n2]。"""
    pos = 0
    for m in CITE_RE.finditer(text):
        if m.start() > pos:
            r = par.add_run(halfwidth(text[pos:m.start()], punct))
            r.italic = italic
        nums = sorted(cite_num[k.strip()] for k in m.group(1).split(","))
        r = par.add_run("[" + ", ".join(str(n) for n in nums) + "]")
        r.font.superscript = True
        pos = m.end()
    if pos < len(text):
        r = par.add_run(halfwidth(text[pos:], punct))
        r.italic = italic


# ---------------------------------------------------------------- 参考文献：pybtex 解释学院 bst
DEMO_BIB = r"""
@article{liu2024lost,
  author  = {Liu, Nelson F. and Lin, Kevin and Hewitt, John and Paranjape, Ashwin and Bevilacqua, Michele and Petroni, Fabio and Liang, Percy},
  title   = {Lost in the Middle: How Language Models Use Long Contexts},
  journal = {Transactions of the Association for Computational Linguistics},
  volume  = {12}, pages = {157--173}, year = {2024}
}
@inproceedings{yao2023react,
  author    = {Yao, Shunyu and Zhao, Jeffrey and Yu, Dian and Du, Nan and Shafran, Izhak and Narasimhan, Karthik and Cao, Yuan},
  title     = {{ReAct}: Synergizing Reasoning and Acting in Language Models},
  booktitle = {International Conference on Learning Representations (ICLR)},
  year      = {2023}
}
@inproceedings{kwon2023paged,
  author    = {Kwon, Woosuk and Li, Zhuohan and Zhuang, Siyuan and Sheng, Ying and Zheng, Lianmin and Yu, Cody Hao and Gonzalez, Joseph E. and Zhang, Hao and Stoica, Ion},
  title     = {Efficient Memory Management for Large Language Model Serving with {PagedAttention}},
  booktitle = {Proceedings of the 29th Symposium on Operating Systems Principles (SOSP)},
  pages     = {611--626}, publisher = {ACM}, year = {2023}
}
@misc{packer2023memgpt,
  author       = {Packer, Charles and Wooders, Sarah and Lin, Kevin and Fang, Vivian and Patil, Shishir G. and Stoica, Ion and Gonzalez, Joseph E.},
  title        = {{MemGPT}: Towards {LLMs} as Operating Systems},
  howpublished = {arXiv preprint arXiv:2310.08560},
  year         = {2023}
}
@misc{langgraph,
  author       = {{LangChain}},
  title        = {{LangGraph}},
  howpublished = {\url{https://github.com/langchain-ai/langgraph}},
  note         = {访问日期: 2026-10-30},
  year         = {2026}
}
@article{zhao2024power,
  author  = {赵俊华 and 文福拴 and 黄建伟 and others},
  title   = {基于大语言模型的电力系统通用人工智能展望：理论与应用},
  journal = {电力系统自动化},
  volume  = {48}, number = {6}, pages = {13--28}, year = {2024}
}
"""

# 若无 pybtex，则使用预先由 pybtex 解释 bst 得到的 .bbl（内容与上面 bib 一致）
FALLBACK_BBL = r"""\begin{thebibliography}{1}
\bibitem{kwon2023paged}
Kwon, W., Li, Z., Zhuang, S., Sheng, Y., Zheng, L., Yu, C.~H., Gonzalez, J.~E., Zhang, H. and Stoica, I. (2023). Efficient memory management for large language model serving with {PagedAttention}. In \textit{Proceedings of the 29th Symposium on Operating Systems Principles (SOSP)}, 611--626, ACM.
\bibitem{langgraph}
{LangChain} (2026), {LangGraph}. \url{https://github.com/langchain-ai/langgraph}, 访问日期: 2026-10-30.
\bibitem{liu2024lost}
Liu, N.~F., Lin, K., Hewitt, J., Paranjape, A., Bevilacqua, M., Petroni, F. and Liang, P. (2024). Lost in the middle: How language models use long contexts. \textit{Transactions of the Association for Computational Linguistics}, 12, 157--173.
\bibitem{packer2023memgpt}
Packer, C., Wooders, S., Lin, K., Fang, V., Patil, S.~G., Stoica, I. and Gonzalez, J.~E. (2023), {MemGPT}: Towards {LLMs} as operating systems. arXiv preprint arXiv:2310.08560.
\bibitem{yao2023react}
Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K. and Cao, Y. (2023). {ReAct}: Synergizing reasoning and acting in language models. In \textit{International Conference on Learning Representations (ICLR)}.
\bibitem{zhao2024power}
赵俊华, 文福拴, 黄建伟 et~al. (2024). 基于大语言模型的电力系统通用人工智能展望：理论与应用. \textit{电力系统自动化}, 48(6), 13--28.
\end{thebibliography}
"""


def run_bst(bst_path, keys):
    """用 pybtex 的 BibTeX 解释器执行学院 bst，返回 bbl 文本；失败返回 None。"""
    if not os.path.exists(bst_path):
        return None
    env = dict(os.environ)
    if os.path.isdir(PYLIB):
        env["PYTHONPATH"] = PYLIB + os.pathsep + env.get("PYTHONPATH", "")
    with tempfile.TemporaryDirectory() as td:
        shutil.copy(bst_path, os.path.join(td, "PKU_COE_Thesis.bst"))
        with open(os.path.join(td, "refs.bib"), "w", encoding="utf-8") as f:
            f.write(DEMO_BIB)
        with open(os.path.join(td, "thesis.aux"), "w", encoding="utf-8") as f:
            f.write("".join(f"\\citation{{{k}}}\n" for k in keys))
            f.write("\\bibstyle{PKU_COE_Thesis}\n\\bibdata{refs}\n")
        p = subprocess.run([sys.executable, "-m", "pybtex", "-l", "bibtex", "thesis.aux"], cwd=td, env=env,
                           capture_output=True, text=True)
        bbl = os.path.join(td, "thesis.bbl")
        if p.returncode != 0 or not os.path.exists(bbl):
            return None
        return open(bbl, encoding="utf-8").read()


def parse_bbl(bbl):
    """bbl → [(key, [(text, italic), ...])]：\\textit→斜体，--→–，~→空格，去花括号，\\url→文本，et~al. 中文条目改“等”。"""
    items = []
    for key, body in re.findall(r"\\bibitem\{([^}]*)\}\s*(.*?)(?=\\bibitem|\\end\{thebibliography\})", bbl, re.S):
        body = " ".join(body.split())
        body = re.sub(r"\\url\{([^}]*)\}", r"\1", body)
        if re.search(r"[\u4e00-\u9fff]", body.split("(")[0]):
            body = body.replace(" et~al.", ", 等")
        segs = []
        pos = 0
        for m in re.finditer(r"\\textit\{((?:[^{}]|\{[^{}]*\})*)\}", body):
            segs.append((body[pos:m.start()], False))
            segs.append((m.group(1), True))
            pos = m.end()
        segs.append((body[pos:], False))
        clean = []
        for t, it in segs:
            t = t.replace("--", "\u2013").replace("~", " ").replace("{", "").replace("}", "").replace("\\&", "&")
            if t:
                clean.append((t, it))
        items.append((key, clean))
    return items


# ---------------------------------------------------------------- OMML 公式（pandoc 转换）
def latex_to_omml(formulas):
    if not shutil.which("pandoc"):
        return [None] * len(formulas)
    md = "\n\n".join(f"${f}$" for f in formulas)
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "m.docx")
        subprocess.run(["pandoc", "-f", "markdown", "-o", out], input=md, text=True, check=True)
        import zipfile
        xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8")
    found = re.findall(r"<m:oMath>.*?</m:oMath>", xml, re.S)
    ns = ('xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math" '
          'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"')
    res = [parse_xml(s.replace("<m:oMath>", f"<m:oMath {ns}>", 1)) for s in found]
    return res + [None] * (len(formulas) - len(res))


# ---------------------------------------------------------------- 示意图
def make_demo_figure(path):
    from PIL import Image, ImageDraw, ImageFont
    W, H = 1500, 520
    im = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(im)
    font = None
    for fp in ["/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"]:
        if os.path.exists(fp):
            font = ImageFont.truetype(fp, 40)
    font = font or ImageFont.load_default()
    boxes = [("工作流声明", 60), ("运行时内核", 560), ("能力模块", 1060)]
    for label, x in boxes:
        d.rectangle([x, 160, x + 380, 360], outline="black", width=4)
        tw = d.textlength(label, font=font)
        d.text((x + 190 - tw / 2, 238), label, fill="black", font=font)
    for x in (440, 940):
        d.line([x, 260, x + 120, 260], fill="black", width=4)
        d.polygon([(x + 120, 248), (x + 120, 272), (x + 140, 260)], fill="black")
    d.text((60, 420), "（版式示例占位图，非论文正式插图）", fill="black", font=font)
    im.save(path, dpi=(300, 300))


# ---------------------------------------------------------------- 文档构建
def build(out_path, bst_path, punct):
    doc = Document()

    # 文档级设置：中文、Word 打开时提示更新域（目录页码）
    settings = doc.settings.element
    tfl = settings.find(qn("w:themeFontLang"))
    if tfl is not None:
        tfl.set(qn("w:eastAsia"), "zh-CN")
    csc = settings.find(qn("w:characterSpacingControl"))
    if csc is not None:
        csc.set(qn("w:val"), "compressPunctuation")
    upd = el("w:updateFields", val="true")
    anchor = None
    for t in ("hdrShapeDefaults", "footnotePr", "endnotePr", "compat"):
        anchor = settings.find(qn("w:" + t))
        if anchor is not None:
            break
    anchor.addprevious(upd) if anchor is not None else settings.append(upd)

    # docDefaults 去主题字体
    rpr_default = doc.styles.element.find(qn("w:docDefaults")).find(qn("w:rPrDefault")).find(qn("w:rPr"))
    rf = rpr_default.find(qn("w:rFonts"))
    for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        rf.attrib.pop(qn("w:" + a), None)
    rf.set(qn("w:ascii"), SERIF); rf.set(qn("w:hAnsi"), SERIF); rf.set(qn("w:eastAsia"), SONG); rf.set(qn("w:cs"), SERIF)
    lang = rpr_default.find(qn("w:lang"))
    if lang is not None:
        lang.set(qn("w:eastAsia"), "zh-CN")

    # ---------------- 样式
    normal = make_style(doc, "Normal", base=None)
    fmt(normal.paragraph_format, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    normal.paragraph_format.widow_control = True
    no_grid_snap(normal.element.get_or_add_pPr())

    body = make_style(doc, "论文正文")
    fmt(body.paragraph_format, after=PARSKIP_PT, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    first_line_chars(body, 2)

    body_noind = make_style(doc, "论文正文无缩进", base="论文正文")
    body_noind.paragraph_format.first_line_indent = Pt(0)
    body_noind.element.get_or_add_pPr().find(qn("w:ind")).set(qn("w:firstLineChars"), "0")  # 覆盖继承的 200

    front_title = make_style(doc, "前置标题", east=HEI, latin=SANS, size=SIZE["小二"], bold=True)
    fmt(front_title.paragraph_format, line=20, before=0, after=19, align=WD_ALIGN_PARAGRAPH.CENTER,
        keep_next=True, page_break=True)

    h1 = make_style(doc, "Heading 1", east=HEI, latin=SANS, size=SIZE["三号"], bold=True)
    fmt(h1.paragraph_format, line=24, before=21.5, after=24, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True,
        page_break=True, left=Pt(0), first=Pt(0))
    h2 = make_style(doc, "Heading 2", size=SIZE["三号"], bold=False)
    fmt(h2.paragraph_format, line=24, before=28, after=17.5, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True,
        left=Pt(0), first=Pt(0))
    h3 = make_style(doc, "Heading 3", size=SIZE["四号"], bold=False)
    fmt(h3.paragraph_format, line=20, before=18, after=5, align=WD_ALIGN_PARAGRAPH.LEFT, keep_next=True,
        left=Pt(0), first=Pt(0))
    for h in (h1, h2, h3):
        h.font.italic = False
        rPr = h.element.get_or_add_rPr()
        for c in rPr.findall(qn("w:color")):
            rPr.remove(c)
        h.font.color.rgb = RGBColor(0, 0, 0)

    sub_title = make_style(doc, "声明小标题", size=SIZE["四号"], bold=True)
    fmt(sub_title.paragraph_format, line=24, before=0, after=21, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)

    toc1 = make_style(doc, "toc 1", east=HEI, latin=SANS, size=BODY_PT, bold=True)
    fmt(toc1.paragraph_format, line=LINE_PT, before=3, after=0, left=Pt(0))
    toc2 = make_style(doc, "toc 2", size=BODY_PT)
    fmt(toc2.paragraph_format, line=LINE_PT, before=0, after=0, left=Pt(18))
    toc3 = make_style(doc, "toc 3", size=BODY_PT)
    fmt(toc3.paragraph_format, line=LINE_PT, before=0, after=0, left=Pt(45))
    toc1.paragraph_format.tab_stops.add_tab_stop(TEXT_W, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.MIDDLE_DOT)
    for t in (toc2, toc3):
        t.paragraph_format.tab_stops.add_tab_stop(TEXT_W, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)

    fig_cap = make_style(doc, "图题")
    fmt(fig_cap.paragraph_format, before=4, after=12, align=WD_ALIGN_PARAGRAPH.CENTER)
    tab_cap = make_style(doc, "表题")
    fmt(tab_cap.paragraph_format, before=8, after=11, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)
    fig_par = make_style(doc, "图片段落")
    fmt(fig_par.paragraph_format, rule="single", before=6, after=0, align=WD_ALIGN_PARAGRAPH.CENTER, keep_next=True)
    cell = make_style(doc, "表格文字")
    fmt(cell.paragraph_format, line=LINE_PT, before=1, after=1, align=WD_ALIGN_PARAGRAPH.CENTER)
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

    # ---------------- 页面设置（第 1 节：前置部分）
    def setup(sec):
        sec.page_width, sec.page_height = PAGE_W, PAGE_H
        sec.left_margin, sec.right_margin = MARGIN_L, MARGIN_R
        sec.top_margin, sec.bottom_margin = MARGIN_T, MARGIN_B
        sec.header_distance, sec.footer_distance = HEADER_DIST, FOOTER_DIST
        sec.gutter = Mm(0)

    sec_front = doc.sections[0]
    setup(sec_front)

    def P(text="", style="论文正文", cites=None, italic=False):
        p = doc.add_paragraph(style=style)
        if text:
            add_rich(p, text, cites or {}, punct, italic)
        return p

    # ---------------- 引用编号：由 bst 排序结果决定（按第一作者字母序）
    cite_keys = ["yao2023react", "liu2024lost", "kwon2023paged", "packer2023memgpt", "langgraph", "zhao2024power"]
    bbl = run_bst(bst_path, cite_keys)
    bbl_source = "pybtex+学院 bst" if bbl else "预生成 bbl"
    bib_items = parse_bbl(bbl or FALLBACK_BBL)
    cite_num = {k: i + 1 for i, (k, _) in enumerate(bib_items)}

    # ---------------- 前置部分：版权声明 / 摘要 / ABSTRACT / 目录（无页眉页脚、无页码）
    p = P("版权声明", "前置标题"); p.paragraph_format.page_break_before = False
    P("任何收存和保管本论文各种版本的单位和个人，未经本论文作者同意，不得将本论文转借他人，亦不得随意复制、抄录、"
      "拍照或以任何方式传播。否则，引起有碍作者著作权之问题，将可能承担法律责任。")

    def bottom_frame(p):
        """把段落放进页面底部的文字框（对应模板里 figure[b] 浮动体放关键词）。
        模板中关键词行墨迹上沿距页顶约 765.5bp（略低于版心底边 771bp），这里用相对页面的绝对位置 y=760bp。"""
        fp = el("w:framePr", w=int(TEXT_W.pt * 20), hSpace=0, wrap="around", vAnchor="page", hAnchor="margin",
                xAlign="left", y=760 * 20)
        insert_ordered(p._p.get_or_add_pPr(), fp, PPR_ORDER)

    # 关键词段落紧跟标题写入（框架段落锚定到其后的段落，放在摘要正文之前才能保证与摘要同页）
    p = P("摘\u3000要", "前置标题")
    p.paragraph_format.space_after = Pt(29)      # abstract.tex 比版权声明多一个 \vspace{10pt}
    p = doc.add_paragraph(style="论文正文")
    r = p.add_run(halfwidth("关键词：", punct)); r.bold = True
    p.add_run(halfwidth("多智能体系统，工作流运行时，上下文预算，缓存复用，工程报告生成", punct))
    bottom_frame(p)
    P("（中文摘要示例段落，仅用于检查版式：正文小四号宋体，西文 Times New Roman，行距固定值 20 磅，首行缩进 2 字符，"
      "段后约 0.5 行，两端对齐。）")

    p = P("ABSTRACT", "前置标题")
    p.paragraph_format.space_after = Pt(27)
    p = doc.add_paragraph(style="论文正文无缩进")
    r = p.add_run("KEY WORDS: "); r.bold = True
    p.add_run("multi-agent system,\u2003workflow runtime,\u2003context budgeting,\u2003prompt caching")
    bottom_frame(p)
    P("(English abstract placeholder for layout checking. The template sets no first-line indent for the English "
      "abstract; text is Times New Roman, 12 pt, exactly 20 pt line spacing, justified.)", "论文正文无缩进")

    p = P("目\u3000录", "前置标题")
    p.paragraph_format.space_before = Pt(15.5)
    p.paragraph_format.space_after = Pt(67)      # 模板中“目 录”与首条目间距很大（墨迹间距约 75pt）
    p = doc.add_paragraph(style="论文正文无缩进")
    add_field(p, 'TOC \\o "1-3" \\h \\z \\u', "（目录域：在 Word 中右键“更新域”→“更新整个目录”）")

    # ---------------- 第 2 节：正文（页眉=题目+0.5 磅下划线；页脚“第 X 页”；页码从 1 起）
    sec_body = doc.add_section(WD_SECTION.NEW_PAGE)
    setup(sec_body)
    sec_body.header.is_linked_to_previous = False
    sec_body.footer.is_linked_to_previous = False
    hp = sec_body.header.paragraphs[0]
    hp.style = doc.styles["Header"]
    hp.add_run(TITLE)
    pBdr = OxmlElement("w:pBdr")
    pBdr.append(el("w:bottom", val="single", sz=4, space=1, color="000000"))   # sz 单位 1/8 磅：4 = 0.5 磅
    insert_ordered(hp._p.get_or_add_pPr(), pBdr, PPR_ORDER)
    fp_ = sec_body.footer.paragraphs[0]
    fp_.style = doc.styles["Footer"]
    fp_.add_run("第 ")
    add_field(fp_, "PAGE", "1")
    fp_.add_run(" 页")
    insert_ordered(sec_body._sectPr, el("w:pgNumType", start=1), SECTPR_ORDER)

    def chapter(no_cn, title):
        p = doc.add_paragraph(style="Heading 1")
        if no_cn:
            for ch in "第" + no_cn:      # “第\,一\,章”：字间加约 1/6 em
                r = p.add_run(ch)
                r._r.get_or_add_rPr().append(el("w:spacing", val=53))
            p.add_run("章\u3000" + title)
        else:
            p.add_run(title)
        return p

    def heading(level, number, title):
        p = doc.add_paragraph(style=f"Heading {level}")
        p.add_run(f"{number}\u3000{title}")
        return p

    # 第一章
    chapter("一", "引言")
    P("（示例段落）本节用于检查正文版式与引用标注：上标方括号编号，编号顺序由学院 bst 的排序规则决定（按第一作者姓氏字母序），"
      "因此正文中首次出现的编号不一定从 1 开始[@yao2023react]。", cites=cite_num)
    P("（示例段落）第二段，用于观察段间距（模板 parskip 宏包带来的约 0.5 行段后距）与首行缩进[@zhao2024power]。",
      cites=cite_num)

    # 第二章
    chapter("二", "版式示例")
    heading(2, "2.1", "文字段落")
    P("（示例段落）中英文混排时 Word 默认在中文与西文/数字之间自动加间距，对应 xeCJK 的自动间距，例如 LLM 与 Agent "
      "两词两侧[@liu2024lost,kwon2023paged]。行距为固定值 20 磅，与 main.tex 中 \\baselineskip=20pt 一致。", cites=cite_num)
    heading(3, "2.1.1", "有序列表")
    for i, t in enumerate(["第一项", "第二项", "第三项"], 1):
        p = P(style="列表"); p.add_run(f"{i}.\t{t}")
    heading(3, "2.1.2", "无序列表")
    for t in ["第一项", "第二项（模板的项目符号为北大红，可选）"]:
        p = P(style="列表")
        r = p.add_run("•"); r.font.color.rgb = PKU_RED
        p.add_run("\t" + t)

    heading(2, "2.2", "图片")
    P("（示例段落）图题位于图下方，编号按章，“图 2.1.”后接题名；交叉引用写作“图 2.1”。")
    img = os.path.join(tempfile.gettempdir(), "format_demo_fig.png")
    make_demo_figure(img)
    p = doc.add_paragraph(style="图片段落")
    p.add_run().add_picture(img, width=Mm(110))
    P("图 2.1. 声明式工作流运行时示意（占位）。", "图题")

    heading(2, "2.3", "表格")
    P("（示例段落）表题位于表上方，“表 2.1.”；表格为三线表（顶线、底线 1 磅，栏目线 0.5 磅，无竖线）。")
    P("表 2.1. 三线表示例。", "表题")
    rows = [("配置", "说明", "备注"), ("A", "示例内容", "—"), ("B", "示例内容", "—")]
    tb = doc.add_table(rows=len(rows), cols=3)
    tb.alignment = WD_TABLE_ALIGNMENT.CENTER
    tb.autofit = False
    for col in tb.columns:              # 必须同时写 gridCol，LibreOffice 按 gridCol 排版
        col.width = Mm(30)
    tblPr = tb._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for side, sz in (("top", 8), ("left", 0), ("bottom", 8), ("right", 0), ("insideH", 0), ("insideV", 0)):
        borders.append(el(f"w:{side}", val="single" if sz else "nil", sz=sz, space=0, color="000000"))
    insert_ordered(tblPr, borders, TBLPR_ORDER)
    for ri, row in enumerate(rows):
        for ci, txt in enumerate(row):
            c = tb.cell(ri, ci)
            c.width = Mm(30)
            c.paragraphs[0].style = doc.styles["表格文字"]
            c.paragraphs[0].add_run(txt)
            if ri == 0:
                tcb = OxmlElement("w:tcBorders")
                tcb.append(el("w:bottom", val="single", sz=4, space=0, color="000000"))
                insert_ordered(c._tc.get_or_add_tcPr(), tcb, TCPR_ORDER)
    P("")

    heading(2, "2.4", "公式")
    formulas = [r"C_{\text{used}} = \sum_{i=1}^{n} c_i \le B", r"\hat{y} = \arg\max_{y} P(y \mid x)"]
    omml = latex_to_omml(formulas)
    for k, (f, om) in enumerate(zip(formulas, omml), 1):
        p = doc.add_paragraph(style="公式")
        p.add_run("\t")
        if om is not None:
            p._p.append(om)
        else:
            r = p.add_run(f); r.italic = True
        p.add_run(f"\t(2.{k})")
        P(f"式 (2.{k}) 为示例公式：公式居中，编号“(章.序)”右对齐；公式段落用“最小值”行距，避免固定值行距裁切。",
          "论文正文无缩进")

    heading(2, "2.5", "代码")
    P("（示例段落）代码用等宽字体 10 磅、单线框、左侧行号（对应模板 listings 设置）。")
    ct = doc.add_table(rows=1, cols=1)
    tblPr = ct._tbl.tblPr
    b2 = OxmlElement("w:tblBorders")
    for side in ("top", "left", "bottom", "right"):
        b2.append(el(f"w:{side}", val="single", sz=4, space=0, color="000000"))
    insert_ordered(tblPr, b2, TBLPR_ORDER)
    insert_ordered(tblPr, el("w:tblInd", w=int(24 * 20), type="dxa"), TBLPR_ORDER)
    lines = ["workflow:", "  name: demo", "  steps: [plan, draft, verify]"]
    c = ct.cell(0, 0)
    c.width = Emu(int(TEXT_W) - int(Pt(48)))
    for i, ln in enumerate(lines, 1):
        p = c.paragraphs[0] if i == 1 else c.add_paragraph()
        p.style = doc.styles["代码"]
        p.add_run(f"{i}\t{ln}")
    P("")

    # ---------------- 第 3 节：参考文献、附录、致谢、声明（无页眉、页码续排）
    sec_back = doc.add_section(WD_SECTION.NEW_PAGE)
    setup(sec_back)
    sec_back.header.is_linked_to_previous = False
    sec_back.header.paragraphs[0].style = doc.styles["Header"]
    sec_back.footer.is_linked_to_previous = True
    for e in sec_back._sectPr.findall(qn("w:pgNumType")):   # add_section 会复制上一节的“起始页码=1”，必须删掉才能续排
        sec_back._sectPr.remove(e)

    chapter(None, "参考文献")
    for i, (key, segs) in enumerate(bib_items, 1):
        p = doc.add_paragraph(style="参考文献条目")
        p.add_run(f"[{i}]\t")
        for t, it in segs:
            r = p.add_run(t)
            r.italic = it and not re.search(r"[\u4e00-\u9fff]", t)   # 中文刊名不用斜体

    chapter(None, "附录 A")
    heading(2, "A.1", "附录示例")
    P("（示例段落）附录中的图、表、式编号为“图 A.1”“表 A.1”“(A.1)”。")

    chapter(None, "致谢")
    P("（致谢示例段落）")

    p = chapter(None, "北京大学学位论文原创性声明和使用授权说明")
    p.paragraph_format.space_after = Pt(6)      # 模板此处有 \vspace{-20pt}
    P("原创性声明", "声明小标题")
    P("本人郑重声明：所呈交的学位论文，是本人在导师的指导下，独立进行研究工作所取得的成果。除文中已经注明引用的内容外，"
      "本论文不含任何其他个人或集体已经发表或撰写过的作品或成果。对本文的研究做出重要贡献的个人和集体，均已在文中以明确"
      "方式标明。本声明的法律结果由本人承担。")
    p = P("论文作者签名：", "签名行"); p.paragraph_format.space_before = Pt(39)
    P("日期：\u3000\u3000 年\u3000\u3000 月\u3000\u3000 日", "签名行")
    p = P("学位论文使用授权说明", "声明小标题"); p.paragraph_format.space_before = Pt(90)
    P("本人完全了解北京大学关于收集、保存、使用学位论文的规定，即：")
    for t in ["按照学校要求提交学位论文的印刷本和电子版本；",
              "学校有权保存学位论文的印刷本和电子版，并提供目录检索与阅览服务，在校园网上提供服务；",
              "学校可以采用影印、缩印、数字化或其它复制手段保存论文；"]:
        p = P(style="列表")
        r = p.add_run("•"); r.font.color.rgb = PKU_RED
        p.add_run("\t" + halfwidth(t, punct))
    p = P("论文作者签名：", "签名行"); p.paragraph_format.space_before = Pt(39)
    P("日期：\u3000\u3000 年\u3000\u3000 月\u3000\u3000 日", "签名行")

    doc.core_properties.title = TITLE
    doc.save(out_path)
    return bbl_source, len(bib_items)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "format-demo.docx"))
    ap.add_argument("--bst", default=DEFAULT_BST)
    ap.add_argument("--halfwidth-punct", action="store_true", help="模拟 setting.tex 末尾的全角→半角标点设置（可选）")
    a = ap.parse_args()
    src, n = build(a.out, a.bst, a.halfwidth_punct)
    print(f"wrote {a.out}  (references: {n} items via {src})")


if __name__ == "__main__":
    main()
