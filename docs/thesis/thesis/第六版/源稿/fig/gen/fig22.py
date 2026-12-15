# 图 2.2 一次运行与一次修改的过程（主干）
from figlib import *
F = Fig(832, 300, "fig-2.2")
DS = "4 3"
FS = 13.5
BH = 58
BW = 168
GAP = 40
X0 = 20

def row(y, label, items, start_shade=None):
    F.text(X0, y - BH / 2 - 16, label, 14, "start", "bold")
    xs = []
    x = X0
    for i, lines in enumerate(items):
        F.box(x, y - BH / 2, BW, BH, lines, FS, fill=LIGHT if i == start_shade else "#fff", rx=8)
        xs.append(x)
        if i < len(items) - 1:
            F.path(f"M{x+BW},{y} L{x+BW+GAP},{y}")
        x += BW + GAP
    return xs

Y1, Y2 = 70, 250
top = row(Y1, "一次运行", [["定义加载与", "编译检查"], ["建立运行状态"], ["按计划执行", "并保存进度"], ["交付结果"]], start_shade=0)
bot = row(Y2, "一次修改", [["修改定义", "或工具代码"], ["重新编译检查"], ["按新定义推进，", "逐步判定复用或执行"], ["交付新版本"]], start_shade=1)

# 检查不通过：拒绝启动（虚线支路）
cx = top[0] + BW / 2
F.path(f"M{cx},{Y1+BH/2} L{cx},{Y1+BH/2+34}", dash=DS, sw=1.1)
F.text(cx, Y1 + BH / 2 + 50, "定义有误：拒绝启动，尚未调用模型", 11.5, fill=MID)

# 中断恢复：执行过程的支路
ex = top[2] + BW / 2
F.path(f"M{ex-30},{Y1+BH/2} C{ex-30},{Y1+BH/2+40} {ex+30},{Y1+BH/2+40} {ex+30},{Y1+BH/2}", dash=DS, sw=1.1)
F.text(ex, Y1 + BH / 2 + 50, "中断后从保存的状态继续", 11.5, fill=MID)

# 修改分支依赖运行记录
rx = bot[2] + BW / 2
F.path(f"M{top[2]+BW/2+50},{Y1+BH/2+58} L{rx+50},{Y2-BH/2}", dash=DS, sw=1.1)
F.text(rx + 58, (Y1 + Y2) / 2 + 22, "执行记录", 11.5, "start", fill=MID)

F.save("../src")
