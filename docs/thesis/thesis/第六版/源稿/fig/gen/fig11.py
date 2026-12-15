# 图 1.1 论文章节结构
from figlib import *
W = 950
F = Fig(W, 604, "fig-1.1")
DS = "4 3"
CX = 475                      # 第一、二、六、七章的中轴
cells_c = [125, 310, 500]      # 第六章三个小格的中心
CW = 170                      # 小格宽
CHW = 156                     # 第三至五章框宽
ch_c = [395, 610, 825]        # 第三至五章框的中心

# ---------- 第一层：绪论
F.box(CX - 110, 14, 220, 40, ["第一章 绪论"], 14.5, weight="bold", sw=1.3)
F.path(f"M{CX},54 L{CX},82", sw=1.4)

# ---------- 第二层：任务需求与系统总体设计
X2, Y2, W2, H2 = CX - 250, 82, 500, 104
F.rect(X2, Y2, W2, H2, "#fff", INK, 1.3, rx=2)
F.text(CX, Y2 + 20, "第二章 复杂工程任务的特征分析与系统总体设计", 14, weight="bold", check_w=W2 - 10)
F.box(X2 + 24, Y2 + 42, 216, 46, ["能力包（随任务变化）"], 13, fill=LIGHT, sw=1.0)
F.box(X2 + W2 - 240, Y2 + 42, 216, 46, ["统一运行时（共同执行职责）"], 13, fill=LIGHT, sw=1.0)

# ---------- 第三层：表示、执行与校验
L3X1, L3X2, Y3, Y3B = 295, 925, 222, 360
AX = (L3X1 + L3X2) / 2
F.path(f"M{AX},{Y2+H2} L{AX},{Y3}", sw=1.4)
F.rect(L3X1, Y3, L3X2 - L3X1, Y3B - Y3, "#fff", MID, 1.1, dash="6 4", rx=6)
F.text(L3X1 + 14, Y3 + 17, "表示、执行与校验", 12.5, "start", "bold", MID)
CHY, CHH = 254, 72
chs = [("第三章", ("声明式工作流表示", "与执行前静态检查"), "重点：执行前检查"),
       ("第四章", ("运行时执行模型、状态", "持久化与增量重执行"), "重点：增量重执行"),
       ("第五章", ("多智能体会话管理", "与结构化输出校验"), "会话组织与结果校验")]
for c, (a, b, note) in zip(ch_c, chs):
    F.rect(c - CHW / 2, CHY, CHW, CHH, "#fff", INK, 1.3, rx=2)
    F.lines_text(c, CHY + CHH / 2, [(a, 14, "bold"), (b[0], 12.5), (b[1], 12.5)], maxw=CHW - 8)
    F.text(c, CHY + CHH + 17, note, 11.5, fill=MID, check_w=CHW)
# 第三章 → 第四章：执行计划
ym = CHY + CHH / 2 + 8
F.path(f"M{ch_c[0]+CHW/2},{ym} L{ch_c[1]-CHW/2},{ym}", sw=1.0)
F.text((ch_c[0] + ch_c[1]) / 2, ym - 13, "执行计划", 11, check_w=ch_c[1] - ch_c[0] - CHW)
# 第五章 → 第四章：会话历史与校验结果
F.path(f"M{ch_c[2]-CHW/2},{ym} L{ch_c[1]+CHW/2},{ym}", sw=1.0)
F.text((ch_c[1] + ch_c[2]) / 2, ym - 13, "会话历史", 11, check_w=ch_c[2] - ch_c[1] - CHW)
F.text((ch_c[1] + ch_c[2]) / 2, ym + 15, "校验结果", 11, check_w=ch_c[2] - ch_c[1] - CHW)

# ---------- 第四层：工程任务的系统对照实验
X6, Y6, Y6B = 25, 400, 512
gap_c = 740
F.path(f"M{gap_c},{Y3B} L{gap_c},{Y6}", sw=1.4)
F.rect(X6, Y6, L3X2 - X6, Y6B - Y6, "#fff", INK, 1.3, rx=2)
cells = ["同一运行时上的两项任务", "运行的完成与接续", "修改后的检查与复用"]
CY, CH = Y6 + 16, 38
for c, s in zip(cells_c, cells):
    F.box(c - CW / 2, CY, CW, CH, [s], 13, fill=LIGHT, sw=1.0)
F.text((X6 + L3X2) / 2, Y6B - 26, "第六章 工程任务的系统对照实验", 14.5, weight="bold")
# 虚线回连：实验所检验的章节
F.poly([(cells_c[0], CY), (cells_c[0], Y2 + 20), (X2, Y2 + 20)], dash=DS, sw=1.0)
F.path(f"M{cells_c[1]},{CY} L{cells_c[1]},{Y3B}", dash=DS, sw=1.0)
F.path(f"M455,{CY} L455,{CHY+CHH}", dash=DS, sw=1.0)
F.path(f"M545,{CY} L545,{CHY+CHH}", dash=DS, sw=1.0)

# ---------- 第五层：总结与展望
F.path(f"M{CX},{Y6B} L{CX},{Y6B+30}", sw=1.4)
F.box(CX - 110, Y6B + 30, 220, 40, ["第七章 总结与展望"], 14.5, weight="bold", sw=1.3)

# ---------- 图例（右下角）
LX, LY = 720, 552
F.path(f"M{LX},{LY} L{LX+40},{LY}", sw=1.4)
F.text(LX + 50, LY, "章节承接", 12, "start")
F.path(f"M{LX},{LY+24} L{LX+40},{LY+24}", dash=DS, sw=1.0)
F.text(LX + 50, LY + 24, "实验所检验的章节", 12, "start")
F.save("../src")
