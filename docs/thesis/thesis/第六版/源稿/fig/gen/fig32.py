# 图 3.2 两个小流程结构的控制流图
from figlib import *
F = Fig(1040, 520, "fig-3.2")
FS = 13.5
LF = 11.5

# ---------------- (a) 条件一侧赋值，汇合后读取
F.text(20, 22, "(a) 变量只在条件一侧赋值，汇合后读取", 14, "start", "bold")
AY = 118
F.diamond(90, AY, 120, 64, ["条件"], FS)
BW, BH = 130, 44
F.box(230, AY - 70, BW, BH, ["赋值 x"], FS)
F.box(230, AY + 26, BW, BH, ["其他处理"], FS)
F.box(470, AY - BH / 2, BW, BH, ["读取 x"], FS)
F.box(660, AY - BH / 2, 110, BH, ["结束"], FS, rx=10)
F.path(f"M90,{AY-32} L90,{AY-48} L230,{AY-48}")
F.path(f"M90,{AY+32} L90,{AY+48} L230,{AY+48}")
F.text(98, AY - 60, "成立", LF, "start", fill=MID)
F.text(98, AY + 60, "不成立", LF, "start", fill=MID)
F.path(f"M{230+BW},{AY-48} L415,{AY-48} L415,{AY-8} L470,{AY-8}")
F.path(f"M{230+BW},{AY+48} L415,{AY+48} L415,{AY+8} L470,{AY+8}")
F.path(f"M{470+BW},{AY} L660,{AY}")
F.lines_text(800, AY, [("经“其他处理”的路径上", 12, "normal", MID), ("x 未赋值，检查报告", 12, "normal", MID)], anchor="start")

# 分隔线
F.add(f'<line x1="20" y1="196" x2="1020" y2="196" stroke="{FAINT}" stroke-width="1" stroke-dasharray="4 3"/>')

# ---------------- (b) 带轮次上限的审查与修改
F.text(20, 222, "(b) 带轮次上限的审查与修改（建立会话的动作从略）", 14, "start", "bold")
Y = 340
NW, NH, GAP = 104, 52, 46
X0 = 22
names = [["起草"], ["逐轮", ("逐项循环", 11)], ["审查"], ["取结论"], ["判断", ("条件", 11)], ["修改"], ["回到", ("跳转", 11)]]
xs = [X0 + i * (NW + GAP) for i in range(len(names))]
# 自然循环底纹（逐轮 至 回到）
LX0, LX1 = xs[1] - 10, xs[6] + NW + 10
F.rect(LX0, Y - NH / 2 - 16, LX1 - LX0, NH + 32, LIGHT, FAINT, 1.0, rx=10)
F.text(LX1 - 8, Y + NH / 2 + 30, "自然循环", 12, "end", "bold", MID)
for x, ls in zip(xs, names):
    F.box(x, Y - NH / 2, NW, NH, ls, FS)
for i in range(len(xs) - 1):
    F.path(f"M{xs[i]+NW},{Y} L{xs[i+1]},{Y}")
F.text((xs[1] + NW + xs[2]) / 2, Y - 13, "循环体", 10.5, fill=MID)
F.text((xs[4] + NW + xs[5]) / 2, Y - 13, "不成立", 10.5, fill=MID)
# 回边：回到 → 逐轮（上方弧线）
ax0, ax1 = xs[6] + NW / 2, xs[1] + NW / 2
top = Y - NH / 2
F.path(f"M{ax0},{top} C{ax0},{top-70} {ax1},{top-70} {ax1},{top}", sw=1.3)
F.text((ax0 + ax1) / 2, top - 52, "回边（回到 → 逐轮）", 12, halo=True)
# 交付（结束）
DX, DY, DW, DH = 470, 440, 150, 46
F.box(DX, DY, DW, DH, ["交付", ("结束", 11)], FS, rx=10)
bot = Y + NH / 2
# 逐轮 → 交付（循环后）
F.path(f"M{xs[1]+NW/2},{bot} L{xs[1]+NW/2},{DY+DH/2} L{DX},{DY+DH/2}", sw=2.0)
F.text(xs[1] + NW / 2 + 8, bot + 38, "循环后（出口）", 11.5, "start", halo=True)
# 判断 → 交付（成立）
F.path(f"M{xs[4]+NW/2},{bot} L{xs[4]+NW/2},{DY+DH/2} L{DX+DW},{DY+DH/2}", sw=2.0)
F.text(xs[4] + NW / 2 + 8, bot + 38, "成立（出口）", 11.5, "start", halo=True)
F.save("../src")
