#!/bin/bash
# 用法: make.sh midterm|chapters|draft（draft 含已有各章）  输出到 /mnt/project-files/thesis/第六版/
set -e
R=/mnt/project-files/thesis/第六版; B=$R/源稿/build; T=/mnt/project-files/thesis/模板/PKU_COE_Thss
W=/tmp/claude-0/-home-user-manyselves/c8772911-8130-5db9-afb8-5d9faf6162b9/scratchpad/build6; mkdir -p $W; cd $W
export FONTCONFIG_FILE=$B/fonts.conf
COMMON="--bib $R/源稿/thesis.bib --alias $R/源稿/aliases.json --bst $T/PKU_COE_Thesis.bst --tpl $T --figdir $R/源稿/fig"
if [ "$1" = midterm ]; then
  python3 $B/build_thesis.py --mode midterm --chapters $R/源稿/mid/midterm.md $COMMON --out 中期报告.docx
  python3 $B/lo_export.py 中期报告.docx 中期报告-预览.pdf; python3 $B/count_pages.py 中期报告-预览.pdf
  cp 中期报告.docx 中期报告-预览.pdf $R/
elif [ "$1" = draft ]; then
  CHS=""; N=0; for i in 1 2 3 4 5 6 7; do [ -f $R/源稿/ch/ch$i.md ] && CHS="$CHS $R/源稿/ch/ch$i.md" && N=$i; done
  NUM=(零 一 二 三 四 五 六 七); OUT=毕业论文-第一至${NUM[$N]}章
  python3 $B/build_thesis.py --front $R/源稿/front/front.md --chapters $CHS $COMMON --out $OUT.docx
  python3 $B/lo_export.py $OUT.docx $OUT-预览.pdf; python3 $B/count_pages.py $OUT-预览.pdf
  cp $OUT.docx $OUT-预览.pdf $R/
else
  python3 $B/build_thesis.py --front $R/源稿/front/front.md --chapters $R/源稿/ch/ch1.md $R/源稿/ch/ch2.md $COMMON --out 毕业论文-第一二章.docx
  python3 $B/lo_export.py 毕业论文-第一二章.docx 毕业论文-第一二章-预览.pdf; python3 $B/count_pages.py 毕业论文-第一二章-预览.pdf
  cp 毕业论文-第一二章.docx 毕业论文-第一二章-预览.pdf $R/
fi
