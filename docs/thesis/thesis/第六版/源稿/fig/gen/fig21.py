# 图 2.1 系统总体结构
from figlib import *
F = Fig(960, 500, "fig-2.1")
DS = "4 3"
# ---------- 上层：能力包（随任务变化）
F.rect(16, 12, 928, 186, "#fff", MID, 1.1, dash="6 4", rx=6)
F.text(30, 29, "能力包（随任务变化）", 12.5, "start", "bold", MID)
# 通用的能力包结构框，实线
PX, PY, PW, PH = 30, 44, 530, 140
F.rect(PX, PY, PW, PH, "#fff", INK, 1.3, rx=3)
F.text(PX + 12, PY + 16, "能力包结构", 13.5, "start", "bold")
# 文件定义（浅色块）
DX, DY, DW, DH = PX + 12, PY + 30, PW - 24, 48
F.rect(DX, DY, DW, DH, LIGHT, INK, 1.0, rx=2)
F.text(DX + DW / 2, DY + 15, "文件定义", 13, weight="bold")
F.text(DX + DW / 2, DY + 34, "工具声明；工作流、失败处理规则与交互定义；数据模式与产出定义；智能体与模型任务定义", 11.5, check_w=DW - 10)
# 专用工具代码、接入代码
TY, TH, TW = DY + DH + 10, 38, 104
T1X = 256
T2X = T1X + TW + 14
F.box(T1X, TY, TW, TH, ["专用工具代码"], 12.5, sw=1.0)
F.box(T2X, TY, TW, TH, ["接入代码"], 12.5, sw=1.0)
# 两个具体能力包：大小、线型、底色完全相同，不画内部结构
IW, IH, IY = 128, 44, 116
I1X, I2X = 640, 796
for ix, name in ((I1X, "配电安全评估"), (I2X, "能效管理")):
    F.box(ix, IY, IW, IH, [name], 13, sw=1.1)
# 细虚线连向结构框
SX = PX + PW
L1Y, L2Y = 70, 54
F.path(f"M{I1X + IW / 2},{IY} L{I1X + IW / 2},{L1Y} L{SX},{L1Y}", sw=0.9, dash=DS)
F.path(f"M{I2X + IW / 2},{IY} L{I2X + IW / 2},{L2Y} L{SX},{L2Y}", sw=0.9, dash=DS)
F.text(SX + 12, 88, "按同一结构编写", 11.5, "start", fill=INK)

# ---------- 下层：统一运行时（各任务共用）
RX, RY, RW, RH = 16, 236, 928, 150
F.rect(RX, RY, RW, RH, LIGHT, INK, 1.4, rx=4)
F.text(588, RY + 18, "统一运行时（各任务共用）", 13.5, weight="bold")
SY, SH = RY + 36, 100
subs = [
    (30, 196, [("加载与", 13.5), ("执行前检查", 13.5)]),
    (240, 236, [("流程推进与", 13.5), ("并行调度", 13.5)]),
    (490, 214, [("模型调用", 13.5), ("", 6), ("会话、结构化提交", 11.5), ("与校验、失败处理", 11.5)]),
    (718, 212, [("状态保存、续跑", 13.5), ("与增量重执行", 13.5)]),
]
for x, w, ls in subs:
    F.rect(x, SY, w, SH, "#fff", INK, 1.1, rx=2)
    F.lines_text(x + w / 2, SY + SH / 2, ls, maxw=w - 8)
# ---------- 资源
RES_Y, RES_H = 424, 46
F.box(500, RES_Y, 124, RES_H, ["模型服务"], 13, sw=1.1)
F.rect(660, RES_Y, 270, RES_H, "#fff", INK, 1.1, rx=2)
F.lines_text(795, RES_Y + RES_H / 2, [("运行目录", 13), ("（运行状态、执行计划、会话历史、执行记录）", 11)], maxw=264)
F.path(f"M562,{SY+SH} L562,{RES_Y}")
F.path(f"M824,{SY+SH} L824,{RES_Y}")

# ---------- 上下层之间的连接
# 文件定义 → 加载与执行前检查
dx = 128
F.path(f"M{dx},{DY+DH} L{dx},{SY}", sw=1.3)
F.text(dx + 8, 216, "定义", 11.5, "start", halo=True)
# 专用工具代码、接入代码 → 流程推进与并行调度
for tx in (T1X + TW / 2, T2X + TW / 2):
    F.path(f"M{tx},{TY+TH} L{tx},{SY}", sw=1.3)
F.text((T1X + T2X + TW) / 2, 216, "工具实现与输入转换", 11.5, halo=True)

F.text(480, 488, "上层随任务变化，下层各任务共用", 12.5, fill=MID)
F.save("../src")
