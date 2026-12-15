"""Assemble thesis / midterm markdown, renumber citations, build docx (and measuring variants)."""
import re, sys, os, subprocess, copy
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.enum.text import WD_LINE_SPACING, WD_ALIGN_PARAGRAPH

SP = "/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad"
TH = f"{SP}/thesis"
OUT = f"{SP}/build/out"
os.makedirs(OUT, exist_ok=True)

# ---------- references ----------
def load_refs():
    refs = {}
    for line in open(f"{TH}/refs.md", encoding="utf-8"):
        m = re.match(r"^(R\d+) (.+)$", line.strip())
        if m:
            refs[m.group(1)] = m.group(2).strip()
    sec = open(f"{TH}/ch6-baseline-eval-research.md", encoding="utf-8").read().split("## 八、")[1].split("## 九、")[0]
    for line in sec.splitlines():
        m = re.match(r"^(N\d+) (.+)$", line.strip())
        if m:
            t = re.sub(r"（[^（）]*）\s*$", "", m.group(2).strip()).strip()
            refs[m.group(1)] = t
    return refs

CITE = re.compile(r"\[((?:[RN]\d+(?:-[RN]\d+)?)(?:,\s*[RN]\d+(?:-[RN]\d+)?)*)\]")

def expand(body):
    keys = []
    for part in re.split(r",\s*", body):
        if "-" in part:
            a, b = part.split("-")
            p = a[0]
            keys += [f"{p}{i}" for i in range(int(a[1:]), int(b[1:]) + 1)]
        else:
            keys.append(part)
    return keys

def compress(nums):
    nums = sorted(set(nums)); out = []; i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if j - i >= 2:
            out.append(f"{nums[i]}-{nums[j]}")
        else:
            out += [str(n) for n in nums[i:j + 1]]
        i = j + 1
    return "[" + ",".join(out) + "]"

def renumber(text, refs):
    order = {}
    def sub(m):
        nums = []
        for k in expand(m.group(1)):
            if k not in refs:
                raise SystemExit(f"unknown ref {k}")
            if k not in order:
                order[k] = len(order) + 1
            nums.append(order[k])
        return compress(nums)
    text = CITE.sub(sub, text)
    bib = sorted(order.items(), key=lambda kv: kv[1])
    return text, bib

# ---------- markdown transforms ----------
FIG = re.compile(r"^【(图[\d\-]+ [^】]+)】\s*$")

def transform(md, notes):
    lines = md.splitlines(); out = []; i = 0
    while i < len(lines):
        ln = lines[i]
        m = FIG.match(ln.strip())
        if m:
            cap = m.group(1); note = []
            j = i + 1
            while j < len(lines) and (lines[j].startswith(">") or (lines[j].strip() == "" and j + 1 < len(lines) and lines[j + 1].startswith(">"))):
                note.append(lines[j].lstrip("> ").strip()); j += 1
            notes.append((cap, " ".join(x for x in note if x)))
            out += ["", '::: {custom-style="FigPlaceholder"}', "［此处插入" + cap.split(" ")[0] + "，图待绘制］", ":::", "",
                    '::: {custom-style="FigCaption"}', cap, ":::", ""]
            i = j; continue
        if re.match(r"^表\d+(-\d+)? \S", ln.strip()) and not re.match(r"^表\d+(-\d+)?给出", ln.strip()):
            out += ["", '::: {custom-style="TabCaption"}', ln.strip(), ":::", ""]
            i += 1; continue
        out.append(ln); i += 1
    md = "\n".join(out)
    # highlight pending markers (no nested 】)
    md = re.sub(r"(【待补[^】]*】)", lambda m: "[" + m.group(1).replace("[", "\\[").replace("]", "\\]") + ']{custom-style="Pending"}', md)
    return md

def assemble_thesis(refs):
    parts = [open(f"{TH}/ch/{n}.md", encoding="utf-8").read().strip() for n in
             ["abstract", "ch1", "ch2", "ch3", "ch4", "ch5", "ch6", "ch7"]]
    md = "\n\n".join(parts)
    md, bib = renumber(md, refs)
    return md, bib

def assemble_midterm(refs):
    md = open(f"{TH}/ch/midterm.md", encoding="utf-8").read()
    md = md.split("## 参考文献")[0].rstrip()
    md, bib = renumber(md, refs)
    return md, bib

def bib_md(bib, refs, level="#"):
    s = [f"{level} 参考文献", ""]
    for k, n in bib:
        s += ['::: {custom-style="BibEntry"}', f"[{n}] " + refs[k].replace("*", "\\*"), ":::", ""]
    return "\n".join(s)

# ---------- docx styling ----------
def set_fonts(style_or_run_el, east, ascii_="Times New Roman"):
    rPr = style_or_run_el.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rPr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs"):
        rf.set(qn(a), ascii_)
    rf.set(qn("w:eastAsia"), east)
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        if rf.get(qn(a)) is not None:
            del rf.attrib[qn(a)]

def get_style(doc, name, base="Normal", char=False):
    from docx.enum.style import WD_STYLE_TYPE
    try:
        return doc.styles[name]
    except KeyError:
        st = doc.styles.add_style(name, WD_STYLE_TYPE.CHARACTER if char else WD_STYLE_TYPE.PARAGRAPH)
        if not char:
            st.base_style = doc.styles[base]
        return st

def para_fmt(st, spacing, indent=True, align=None, before=0, after=0):
    pf = st.paragraph_format
    if spacing[0] == "multiple":
        pf.line_spacing_rule = WD_LINE_SPACING.MULTIPLE; pf.line_spacing = spacing[1]
    else:
        pf.line_spacing_rule = WD_LINE_SPACING.EXACTLY; pf.line_spacing = Pt(spacing[1])
    pf.first_line_indent = Pt(24) if indent else Pt(0)
    pf.space_before = Pt(before); pf.space_after = Pt(after)
    if align is not None:
        pf.alignment = align

def style_doc(path, spacing, title_centered_h1=True, midterm=False):
    d = Document(path)
    for s in d.sections:
        s.page_height, s.page_width = Cm(29.7), Cm(21.0)
        s.top_margin = s.bottom_margin = Cm(2.54); s.left_margin = s.right_margin = Cm(3.17)
        # page number footer
        fp = s.footer.paragraphs[0] if s.footer.paragraphs else s.footer.add_paragraph()
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = fp.add_run()
        for t, txt in (("begin", None), (None, " PAGE "), ("end", None)):
            if t:
                e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), t); r._r.append(e)
            else:
                e = OxmlElement("w:instrText"); e.set(qn("xml:space"), "preserve"); e.text = txt; r._r.append(e)
    body_styles = ["Normal", "Body Text", "First Paragraph"]
    for n in body_styles:
        st = get_style(d, n)
        st.font.size = Pt(12); st.font.color.rgb = RGBColor(0, 0, 0)
        set_fonts(st.element, "宋体")
        para_fmt(st, spacing, indent=True, align=WD_ALIGN_PARAGRAPH.JUSTIFY)
    comp = get_style(d, "Compact")
    comp.font.size = Pt(10.5); set_fonts(comp.element, "宋体")
    para_fmt(comp, ("multiple", 1.0), indent=False, align=WD_ALIGN_PARAGRAPH.LEFT)
    hdr = {"Heading 1": (16, WD_ALIGN_PARAGRAPH.CENTER, 24, 18), "Heading 2": (14, None, 12, 6), "Heading 3": (12, None, 6, 6)}
    for n, (size, al, b, a) in hdr.items():
        st = get_style(d, n)
        st.font.size = Pt(size); st.font.bold = True; st.font.italic = False
        st.font.color.rgb = RGBColor(0, 0, 0)
        set_fonts(st.element, "黑体")
        para_fmt(st, ("multiple", 1.5) if spacing[0] == "multiple" else ("exact", spacing[1]), indent=False,
                 align=al if al is not None else WD_ALIGN_PARAGRAPH.LEFT, before=b, after=a)
        st.paragraph_format.keep_with_next = True
        if n == "Heading 1" and not midterm:
            st.paragraph_format.page_break_before = True
    for n, sz, al in (("FigCaption", 10.5, WD_ALIGN_PARAGRAPH.CENTER), ("TabCaption", 10.5, WD_ALIGN_PARAGRAPH.CENTER),
                      ("FigPlaceholder", 10.5, WD_ALIGN_PARAGRAPH.CENTER)):
        st = get_style(d, n)
        st.font.size = Pt(sz); set_fonts(st.element, "宋体")
        para_fmt(st, ("multiple", 1.5) if spacing[0] == "multiple" else ("exact", spacing[1]), indent=False, align=al,
                 before=6 if n != "FigCaption" else 0, after=6 if n == "FigCaption" else 0)
        if n == "TabCaption" or n == "FigPlaceholder":
            st.paragraph_format.keep_with_next = True
    ph = get_style(d, "FigPlaceholder")
    ph.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
    ph.paragraph_format.space_before = Pt(36); ph.paragraph_format.space_after = Pt(36)
    bib = get_style(d, "BibEntry")
    bib.font.size = Pt(10.5); set_fonts(bib.element, "宋体")
    para_fmt(bib, ("multiple", 1.25), indent=False, align=WD_ALIGN_PARAGRAPH.LEFT)
    bib.paragraph_format.left_indent = Pt(21); bib.paragraph_format.first_line_indent = Pt(-21)
    pend = get_style(d, "Pending", char=True)
    rpr = pend.element.get_or_add_rPr()
    hl = OxmlElement("w:highlight"); hl.set(qn("w:val"), "yellow"); rpr.append(hl)
    # table cells & borders
    for t in d.tables:
        t.alignment = 1
        tblPr = t._tbl.tblPr
        b = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            e = OxmlElement(f"w:{edge}"); e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "4"); e.set(qn("w:color"), "000000")
            b.append(e)
        old = tblPr.find(qn("w:tblBorders"))
        if old is not None:
            tblPr.remove(old)
        tblPr.append(b)
        tw = tblPr.find(qn("w:tblW"))
        if tw is None:
            tw = OxmlElement("w:tblW"); tblPr.append(tw)
        tw.set(qn("w:type"), "pct"); tw.set(qn("w:w"), "5000")
        lay = tblPr.find(qn("w:tblLayout"))
        if lay is None:
            lay = OxmlElement("w:tblLayout"); tblPr.append(lay)
        lay.set(qn("w:type"), "autofit")
        # proportional column widths from max text length per column
        ncol = len(t.columns)
        lens = [0] * ncol
        for row in t.rows:
            for ci, c in enumerate(row.cells[:ncol]):
                lens[ci] = max(lens[ci], min(sum(2 if ord(ch) > 127 else 1 for ch in c.text), 50))
        tot = sum(max(l, 10) for l in lens) or 1
        avail = 21.0 - 2 * 3.17
        grid = t._tbl.tblGrid
        for ci, gc in enumerate(grid.findall(qn("w:gridCol"))):
            gc.set(qn("w:w"), str(int(Cm(avail).twips * max(lens[ci], 10) / tot)))
        for row in t.rows:
            for ci, c in enumerate(row.cells[:ncol]):
                c.width = Cm(avail * max(lens[ci], 10) / tot)
        nxt = t._tbl.getnext()
        if nxt is not None and nxt.tag == qn("w:p"):
            from docx.text.paragraph import Paragraph
            Paragraph(nxt, t._parent).paragraph_format.space_before = Pt(8)
        for row in t.rows:
            for c in row.cells:
                for p in c.paragraphs:
                    p.paragraph_format.first_line_indent = Pt(0)
                    p.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE
                    for r in p.runs:
                        r.font.size = Pt(10.5)
    # midterm title paragraph / abstract headings centered handled by H1 style
    d.save(path)

def pandoc(md_path, docx_path, toc):
    cmd = ["pandoc", md_path, "-f", "markdown+tex_math_dollars-auto_identifiers", "-o", docx_path]
    if toc:
        cmd += ["--toc", "--toc-depth=2", "-M", "toc-title=目录"]
    subprocess.run(cmd, check=True)

def build(name, md, toc, midterm, variants):
    mdp = f"{OUT}/{name}.md"
    open(mdp, "w", encoding="utf-8").write(md)
    res = {}
    for tag, spacing in variants:
        dp = f"{OUT}/{name}{tag}.docx"
        pandoc(mdp, dp, toc)
        style_doc(dp, spacing, midterm=midterm)
        res[tag] = dp
    return res

if __name__ == "__main__":
    refs = load_refs()
    notes = []
    th_md, th_bib = assemble_thesis(refs)
    mt_md, mt_bib = assemble_midterm(refs)
    # clean (source) markdown with numbered refs, for delivery
    open(f"{OUT}/毕业论文初稿.src.md", "w", encoding="utf-8").write(th_md + "\n\n" + "\n".join(["# 参考文献", ""] + [f"[{n}] {refs[k]}\n" for k, n in th_bib]))
    open(f"{OUT}/中期报告.src.md", "w", encoding="utf-8").write(mt_md + "\n\n" + "\n".join(["## 参考文献", ""] + [f"[{n}] {refs[k]}\n" for k, n in mt_bib]))
    th = transform(th_md, notes) + "\n\n" + bib_md(th_bib, refs, "#")
    mt = transform(mt_md, []) + "\n\n" + bib_md(mt_bib, refs, "##")
    variants = [("", ("multiple", 1.5)), ("_m15", ("exact", 23.4)), ("_m10", ("exact", 15.6))]
    build("毕业论文初稿", th, True, False, variants)
    build("中期报告", mt, False, True, variants)
    with open(f"{OUT}/图表绘制说明.md", "w", encoding="utf-8") as f:
        f.write("# 毕业论文图表绘制说明\n\n正文中每张图的位置已用“此处插入图X”占位，下面是每张图应画的内容。\n\n")
        for cap, note in notes:
            f.write(f"## {cap}\n\n{note.replace('绘图说明：', '', 1)}\n\n")
    print("thesis refs", len(th_bib), "midterm refs", len(mt_bib), "figures", len(notes))
    print("unused in thesis:", sorted(set(refs) - {k for k, _ in th_bib}, key=lambda k: (k[0], int(k[1:]))))
