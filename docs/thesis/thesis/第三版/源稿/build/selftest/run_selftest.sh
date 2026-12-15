#!/usr/bin/env bash
# 自测：两种模式各生成一次 docx → LibreOffice 预览 PDF → 页面 PNG → 页数统计 → XML 顺序检查
set -euo pipefail
B=/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis2/build
S=/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad
T=$B/selftest; O=$T/out
export FONTCONFIG_FILE=$S/tools/fonts.conf          # 沙箱预览用字体映射（黑体用模板自带 simhei.ttf）
mkdir -p $O && cd $T
python3 $B/build_thesis.py --front front.md --chapters ch1.md ch2.md --appendix appendix.md \
  --bib test.bib --alias alias.json --figdir fig --out $O/thesis-test.docx
python3 $B/build_thesis.py --mode midterm --chapters mid.md --bib test.bib --alias alias.json \
  --figdir fig --out $O/mid-test.docx --notes $O/mid-绘图说明.md
for f in thesis-test mid-test; do
  python3 $S/tools/lo_export.py $O/$f.docx $O/$f.pdf
  python3 $T/check_order.py $O/$f.docx
  python3 $B/count_pages.py $O/$f.pdf
done
rm -rf $O/png && mkdir $O/png
pdftoppm -r 70 -png $O/thesis-test.pdf $O/png/t
pdftoppm -r 70 -png $O/mid-test.pdf $O/png/m
echo "页面图片：$O/png/"
