# 图 4.1 运行时的状态推进与持久化
from figlib import *
F = Fig(1120, 520, "fig-4.1")
FS = 13.5
LF = 11.5
DS = "4 3"

# 推进部分
PX, PY, PW, PH = 40, 40, 330, 190
F.rect(PX, PY, PW, PH, LIGHT, INK, 1.3, rx=8)
F.text(PX + PW / 2, PY + 26, "推进部分（不持有状态）", 14.5, weight="bold")
F.lines_text(PX + PW / 2, PY + 112, [
    "输入：执行计划、运行状态、事件",
    "就地求值条件、跳转与逐项循环，",
    "累计控制动作的求值次数",
    "输出：新的运行状态、下一个动作",
], FS, lh=26, maxw=PW - 20)

# 执行部分
EX, EY, EW, EH = 610, 40, 470, 190
F.rect(EX, EY, EW, EH, "#fff", INK, 1.3, rx=8)
F.text(EX + EW / 2, EY + 26, "执行部分", 14.5, weight="bold")
F.lines_text(EX + EW / 2, EY + 112, [
    "程序步骤：调用专用工具（同一运行中依次执行）",
    "模型步骤：在指定会话中调用模型",
    "并行分支、子流程、逐项执行：",
    "以子状态嵌套推进，进度并入父状态",
], FS, lh=26, maxw=EW - 20)

# 推进 -> 执行（下一个动作）
F.path(f"M{PX+PW},{PY+70} L{EX},{EY+70}", sw=1.3)
F.text((PX + PW + EX) / 2, PY + 54, "新的运行状态、下一个动作", 12.5, halo=True)
# 执行 -> 推进（事件）
F.path(f"M{EX},{EY+140} L{PX+PW},{PY+140}", sw=1.3)
F.lines_text((PX + PW + EX) / 2, PY + 112, [("计划、状态与事件：", 12.5), ("动作成功（含结果）或失败", 12.5)], lh=17, halo=True)

# 运行目录
RX, RY, RW, RH = 40, 340, 1040, 150
F.rect(RX, RY, RW, RH, "#fff", INK, 1.3, dash=None, rx=4)
F.text(RX + 14, RY + 22, "运行目录", 14.5, "start", "bold")
col = [
    ["执行计划（含所依赖定义的快照）", "运行状态（整份，含嵌套子状态）", "启动输入与输入副本、步骤代码摘要"],
    ["会话历史与模型结果", "程序步骤记录（结果与文件改动）", "模型调用记录"],
    ["事件日志（逐条追加，", "用于进度显示与追溯）"],
]
cx = [RX + 30, RX + 380, RX + 730]
for x, items in zip(cx, col):
    for i, s in enumerate(items):
        F.text(x, RY + 60 + i * 28, s, 13, "start", check_w=330)

# 执行 -> 运行目录：保存状态
x1 = EX + 30
F.path(f"M{x1},{EY+EH} L{x1},{RY}", sw=1.3)
F.lines_text(x1 + 8, (EY + EH + RY) / 2, [("通常在每次状态转移后", LF), ("写入推进所得的运行状态", LF)], anchor="start", halo=True)
# 运行目录 -> 执行：续跑读入（虚线）
x2 = EX + 190
F.path(f"M{x2},{RY} L{x2},{EY+EH}", stroke=MID, sw=1.1, dash=DS)
F.lines_text(x2 + 8, (EY + EH + RY) / 2, [("续跑时读入计划与", LF, "normal", MID), ("状态，交推进部分", LF, "normal", MID)], anchor="start", halo=True)
# 执行 -> 运行目录：记录
x3 = EX + 340
F.path(f"M{x3},{EY+EH} L{x3},{RY}", sw=1.3)
F.lines_text(x3 + 8, (EY + EH + RY) / 2, [("写入会话历史、", LF), ("模型结果与两类", LF), ("执行记录", LF)], anchor="start", halo=True)

F.save("../src")
