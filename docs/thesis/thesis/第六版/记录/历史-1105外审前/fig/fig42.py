# 图 4.2 修改后重新执行时的复用判定示例
from figlib import *
F = Fig(1040, 470, "fig-4.2")
FS = 13.5
LF = 11.5
DS = "5 3"
BW, BH, GAP = 190, 54, 56
X0 = 40
names = [["程序步骤 1"], ["模型步骤 1"], ["程序步骤 2"], ["模型步骤 2"]]
xs = [X0 + i * (BW + GAP) for i in range(4)]

# kind: 'replay' 回放；'run' 实际执行；'maybe' 取决于前一步新结果
def row(y, title, kinds, notes, modified):
    F.text(20, y - BH / 2 - 44, title, 14, "start", "bold")
    for i, (x, ls, k) in enumerate(zip(xs, names, kinds)):
        if k == "replay":
            F.box(x, y - BH / 2, BW, BH, ls, FS, fill="#fff", rx=4)
        elif k == "run":
            F.box(x, y - BH / 2, BW, BH, ls, FS, fill=GRAY, sw=2.0, rx=4)
        else:
            F.box(x, y - BH / 2, BW, BH, ls, FS, fill="#fff", dash=DS, rx=4)
        if i < 3:
            F.path(f"M{x+BW},{y} L{xs[i+1]},{y}")
        F.lines_text(x + BW / 2, y + BH / 2 + 30, [(n, LF, "normal", MID) for n in notes[i]], lh=17, maxw=BW + GAP - 8)
    mx = xs[modified] + BW / 2
    F.text(mx, y - BH / 2 - 14, "▼ 修改处", 12, weight="bold")

Y1, Y2 = 104, 300
row(Y1, "(a) 修改模型步骤 1 的任务说明", ["replay", "run", "maybe", "maybe"], [
    ["键未变，回放"],
    ["所见输入改变，", "实际调用模型"],
    ["输入与原来相同则回放；", "不同则实际执行"],
    ["所见输入未变则回放，", "否则实际调用"],
], 1)
F.add(f'<line x1="20" y1="{(Y1+Y2)/2+10}" x2="1020" y2="{(Y1+Y2)/2+10}" stroke="{FAINT}" stroke-width="1" stroke-dasharray="4 3"/>')
row(Y2, "(b) 修改程序步骤 1 所用工具的代码", ["run", "maybe", "run", "maybe"], [
    ["代码摘要改变，", "实际执行"],
    ["所见输入未变则回放，", "否则实际调用"],
    ["位于首个未命中的", "程序步骤之后，实际执行"],
    ["所见输入未变则回放，", "否则实际调用"],
], 0)

# 图例
LY = 430
F.rect(40, LY - 12, 34, 24, "#fff", INK, 1.2, rx=3)
F.text(84, LY, "回放已保存的结果", 12.5, "start")
F.rect(300, LY - 12, 34, 24, GRAY, INK, 2.0, rx=3)
F.text(344, LY, "实际执行", 12.5, "start")
F.rect(500, LY - 12, 34, 24, "#fff", INK, 1.2, dash=DS, rx=3)
F.text(544, LY, "取决于前一步的新结果是否与原结果相同", 12.5, "start")
F.save("../src")
