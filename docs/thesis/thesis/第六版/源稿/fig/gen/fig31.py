# 图 3.1 角色、模型任务、工具与数据模式之间的引用关系
from figlib import *
F = Fig(960, 585, "fig-3.1")
FS = 14
SUB = 11.5
# 列与行
C1X, C2X, C3X, CW = 30, 385, 740, 190
R1Y, R1H = 20, 64
R2Y, R2H = 196, 86
R3Y, R3H = 380, 56

def node(x, y, w, h, title, subs, fill="#fff"):
    F.rect(x, y, w, h, fill, INK, 1.3, rx=3)
    F.lines_text(x + w / 2, y + h / 2, [(title, FS, "bold")] + [(s, SUB) for s in subs], maxw=w - 10)

# 第一行
WFX, WFW = 300, 360
node(WFX, R1Y, WFW, R1H, "工作流", ["动作序列：调用、控制结构、变量读写 ④"], fill=LIGHT)
node(C3X, R1Y, CW, R1H, "工具实现", ["由接入代码登记"])
# 第二行
node(C1X, R2Y, CW, R2H, "角色", ["指令；可用工具；", "可接收、可产出的数据模式"])
node(C2X, R2Y, CW, R2H, "模型任务", ["目标、约束、输入输出、", "失败处理规则"])
node(C3X, R2Y, CW, R2H, "工具声明", ["实现引用、输入输出、副作用、", "能否并发、是否向模型开放"])
# 第三行
SX, SW = 300, 360
node(SX, R3Y, SW, R3H, "数据模式", ["JSON Schema 或数据模型"], fill=LIGHT)

c1, c2, c3 = C1X + CW / 2, C2X + CW / 2, C3X + CW / 2
r2top, r2bot, r2mid = R2Y, R2Y + R2H, R2Y + R2H / 2
LF = 11.5
# 工作流 → 模型任务
F.path(f"M{c2},{R1Y+R1H} L{c2},{r2top}", sw=1.2)
F.text(c2 + 8, 140, "调用（须在声明范围内）", LF, "start", halo=True)
# 工作流 → 工具声明
F.path(f"M{WFX+WFW-40},{R1Y+R1H} L{C3X+40},{r2top}", sw=1.2)
F.text(668, 128, "调用", LF, "start", halo=True)
# 工作流 → 角色（折线）
F.path(f"M{WFX},{R1Y+R1H/2} L{c1},{R1Y+R1H/2} L{c1},{r2top}", sw=1.2)
F.text((WFX + c1) / 2 + 10, R1Y + R1H / 2 - 12, "指定角色、建立会话", LF, halo=True)
# 工具声明 → 工具实现
F.path(f"M{c3+40},{r2top} L{c3+40},{R1Y+R1H}", sw=1.2)
F.text(c3 + 48, 140, "实现", LF, "start", halo=True)
# 模型任务 → 角色
F.path(f"M{C2X},{r2mid} L{C1X+CW},{r2mid}", sw=1.2)
F.text((C2X + C1X + CW) / 2, r2mid - 13, "执行者 ①", LF, halo=True)
# 模型任务 → 工具声明
F.path(f"M{C2X+CW},{r2mid} L{C3X},{r2mid}", sw=1.2)
F.text((C2X + CW + C3X) / 2, r2mid - 13, "向模型开放 ③", LF, halo=True)
# 角色 → 工具声明（下方折线）
YB = 322
F.path(f"M{c1+45},{r2bot} L{c1+45},{YB} L{c3-45},{YB} L{c3-45},{r2bot}", sw=1.2)
# 模型任务 → 数据模式（与上一条交叉，后画）
F.path(f"M{c2},{r2bot} L{c2},{R3Y}", sw=1.2)
F.text(285, YB, "可用工具 ③", LF, halo=True)
F.text(c2 + 8, 356, "输入、输出 ②", LF, "start", halo=True)
# 角色 → 数据模式
yS = R3Y + R3H / 2
F.path(f"M{c1-30},{r2bot} L{c1-30},{yS} L{SX},{yS}", sw=1.2)
F.text((c1 - 30 + SX) / 2 + 20, yS - 12, "可接收、可产出 ②", LF, halo=True)
# 工具声明 → 数据模式
F.path(f"M{c3+30},{r2bot} L{c3+30},{yS} L{SX+SW},{yS}", sw=1.2)
F.text((c3 + 30 + SX + SW) / 2, yS - 12, "输入、输出", LF, halo=True)

# 核对说明
NY = 470
notes = [
    "① 调用动作所指的角色须为模型任务声明的执行者，所用会话在到达调用处的各条路径上可能属于的角色中不得有其他角色（无法确定的留待执行时核对）；",
    "② 模型任务的输入、输出模式须在角色可接收、可产出之列；",
    "③ 模型任务向模型开放的工具须在角色的可用工具之列且声明为只读，角色的可用工具均须声明为向模型开放；",
    "④ 指工作流内部的上下游交接，来源的数据模式已知时须与接收方要求的数据模式相同（3.4.4 节）。",
    "图中未画交互、产出与失败处理规则三类定义。",
]
for i, s in enumerate(notes):
    F.text(40, NY + i * 21, s, 12, "start", check_w=890)
F.save("../src")
