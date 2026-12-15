#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
统计 build_thesis.py 生成文档（经 Word / LibreOffice 导出的 PDF）的页数。

用法：python3 count_pages.py thesis.pdf [--json]
输出：总页数；正文起止页；参考文献起始页；不含参考文献的正文页数。

判定规则（依赖 build_thesis.py 的版式）：
- 正文起始页：页脚为“第 1 页”的第一页（论文模式下前置部分无页脚；中期报告从首页起编号）。
- 参考文献起始页：正文起始页之后，单独成行的“参考文献”标题首次出现的页（目录页在正文之前，不会误判）。
- 正文止页：论文模式中参考文献另起一页，止页 = 参考文献起始页 − 1；若“参考文献”标题不在页首
  （中期报告接排），该页算作正文的一部分，并在输出中注明。
- 页码同时给出 PDF 物理页号和页脚上印的页码（“第 X 页”）。
"""
import json
import re
import subprocess
import sys


def page_texts(pdf):
    out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", pdf, "-"], capture_output=True, text=True,
                         check=True).stdout
    pages = out.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    return pages


def printed_no(text):
    m = re.findall(r"第\s*(\d+)\s*页", text)
    return int(m[-1]) if m else None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        return 2
    pages = page_texts(args[0])
    n = len(pages)
    body_start = next((i + 1 for i, t in enumerate(pages) if printed_no(t) == 1), None)
    if body_start is None:
        body_start = next((i + 1 for i, t in enumerate(pages) if re.search(r"^\s*第\s*一\s*章", t, re.M)), 1)
    ref_start, ref_at_top = None, True
    for i in range(body_start - 1, n):
        lines = [ln.strip() for ln in pages[i].splitlines() if ln.strip()]
        for k, ln in enumerate(lines):
            if re.sub(r"\s", "", ln) == "参考文献":
                ref_start = i + 1
                ref_at_top = k == 0          # 参考文献节无页眉，标题若是本页第一行即另起一页
                break
        if ref_start:
            break
    if ref_start is None:
        body_end, body_pages, note = n, n - body_start + 1, "未找到“参考文献”标题，正文按至末页计"
    elif ref_at_top:
        body_end, body_pages, note = ref_start - 1, ref_start - body_start, ""
    else:
        body_end, body_pages, note = ref_start, ref_start - body_start + 1, "参考文献与正文同页接排，该页计入正文"
    res = {
        "total_pages": n,
        "body_start_pdf": body_start, "body_end_pdf": body_end,
        "body_start_printed": printed_no(pages[body_start - 1]),
        "body_end_printed": printed_no(pages[body_end - 1]) if body_end >= 1 else None,
        "references_start_pdf": ref_start,
        "references_start_printed": printed_no(pages[ref_start - 1]) if ref_start else None,
        "body_pages_excluding_references": body_pages,
        "note": note,
    }
    if "--json" in sys.argv:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        def pp(pdf_no, printed):
            return f"PDF 第 {pdf_no} 页" + (f"（页脚“第 {printed} 页”）" if printed else "")
        print(f"总页数：{n}")
        print(f"正文起止页：{pp(body_start, res['body_start_printed'])} — {pp(body_end, res['body_end_printed'])}")
        print("参考文献起始页：" + (pp(ref_start, res["references_start_printed"]) if ref_start else "未找到"))
        print(f"不含参考文献的正文页数：{body_pages}" + (f"（{note}）" if note else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
