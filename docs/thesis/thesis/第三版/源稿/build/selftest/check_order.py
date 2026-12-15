#!/usr/bin/env python3
"""自测辅助：检查 docx 中 pPr/rPr/tblPr/trPr/tcPr/sectPr 子元素是否符合 OOXML schema 顺序（Word 对顺序敏感）。"""
import sys, zipfile, re
sys.path.insert(0, "/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis2/build")
import build_thesis as b
from lxml import etree
RPR = ["rStyle","rFonts","b","bCs","i","iCs","caps","smallCaps","strike","dstrike","outline","shadow","emboss","imprint",
       "noProof","snapToGrid","vanish","webHidden","color","spacing","w","kern","position","sz","szCs","highlight","u",
       "effect","bdr","shd","fitText","vertAlign","rtl","cs","em","lang","eastAsianLayout","specVanish","oMath"]
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
orders = {"pPr": b.PPR_ORDER, "rPr": RPR, "tblPr": b.TBLPR_ORDER, "trPr": b.TRPR_ORDER, "tcPr": b.TCPR_ORDER,
          "sectPr": b.SECTPR_ORDER}
bad = 0
z = zipfile.ZipFile(sys.argv[1])
for name in z.namelist():
    if not re.match(r"word/(document|styles|header\d*|footer\d*)\.xml$", name):
        continue
    root = etree.fromstring(z.read(name))
    for tag, order in orders.items():
        for e in root.iter(W + tag):
            kids = [c.tag.split("}")[1] for c in e if c.tag.startswith(W)]
            idx = [order.index(k) if k in order else -1 for k in kids]
            unknown = [k for k, i in zip(kids, idx) if i < 0]
            known = [i for i in idx if i >= 0]
            if known != sorted(known) or len(set(kids)) != len(kids):
                bad += 1
                if bad <= 10: print(name, tag, kids)
            if unknown and tag != "rPr":
                print(name, tag, "unknown", unknown)
print("order problems:", bad)
