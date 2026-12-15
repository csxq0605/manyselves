#!/bin/bash
# 用法：run.sh fig11 fig-1.1
D=/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/thesis4/fig
cd $D/gen && python3 $1.py && node render.js $D/src $D $2 && python3 -c "
from PIL import Image; p='$D/$2.png'; im=Image.open(p); w,h=im.size; dpi=w/150*25.4
im.save(p, dpi=(dpi,dpi)); print(w,h,'mm',round(150),round(h/dpi*25.4))"
