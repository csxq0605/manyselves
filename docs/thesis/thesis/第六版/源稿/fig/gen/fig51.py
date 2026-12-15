# 图 5.1 会话的分叉与审查循环中两个会话的延续
from figlib import *
F = Fig(750, 760, "fig-5.1")  # (a)(b) 上下排列，使插入 140 mm 宽时字号不致过小
FS = 13.5
LF = 12
LANE = "#9a9a9a"

# (a) 分叉
F.add('<g transform="translate(125,0)">')
F.text(250, 30, "(a) 从一个会话分叉出各条目的会话", 14, weight="bold")
F.rect(40, 145, 150, 120, "#fff", INK, 1.3, rx=8)
F.lines_text(115, 205, [("阅读会话", 14, "bold"), "（阅读者）", ("任务消息：阅读材料", LF), ("阅读者的回复", LF)], FS, lh=24, maxw=140)
for (y, n) in ((70, "1"), (230, "2")):
    F.rect(290, y, 170, 110, "#fff", INK, 1.3, rx=8)
    F.text(375, y + 22, f"条目 {n} 的会话", 13.5, weight="bold")
    F.rect(300, y + 40, 150, 26, GRAY, GRAY, 1, rx=3)
    F.text(375, y + 53, "继承：阅读会话的历史", LF, check_w=146)
    F.text(375, y + 86, f"条目 {n} 的作答", 13)
F.path("M190,185 L290,125", sw=1.3)
F.path("M190,225 L290,285", sw=1.3)
F.lines_text(240, 205, [("分叉（名称", 11.5), ("附加条目标识）", 11.5)], lh=16, halo=True)
F.text(375, 205, "互不可见", 12.5, fill=MID)

F.add('</g>')
F.add(f'<line x1="20" y1="368" x2="730" y2="368" stroke="{FAINT}" stroke-width="1" stroke-dasharray="4 3"/>')

# (b) 审查循环
F.add('<g transform="translate(-500,365)">')
F.text(890, 30, "(b) 审查循环中两个会话的延续", 14, weight="bold")
F.lines_text(860, 62, [("写作会话的历史：材料、初稿、意见、修改稿……；修改步骤读入稿件与意见", 12, "normal", MID)])
F.lines_text(548, 115, [("写作会话", 13.5, "bold"), ("（撰写者）", 12)], lh=20)
F.lines_text(548, 275, [("审查会话", 13.5, "bold"), ("（审查者）", 12)], lh=20)
top = [(600, "起草"), (800, "修改（第 1 轮后）"), (1000, "修改（第 2 轮后）")]
bot = [(690, "审查（第 1 轮）"), (890, "审查（第 2 轮）"), (1090, "审查（第 3 轮）")]
BW, BH = 140, 50
for x, s in top:
    F.box(x, 90, BW, BH, [s], 13, rx=4)
for x, s in bot:
    F.box(x, 250, BW, BH, [s], 13, rx=4)
for x1, x2 in ((740, 800), (940, 1000)):
    F.add(f'<line x1="{x1}" y1="115" x2="{x2}" y2="115" stroke="{LANE}" stroke-width="5"/>')
for x1, x2 in ((830, 890), (1030, 1090)):
    F.add(f'<line x1="{x1}" y1="275" x2="{x2}" y2="275" stroke="{LANE}" stroke-width="5"/>')
# 稿件：上道前一框 -> 后一修改框（粗灰线上方的细箭头）
for x1, x2 in ((740, 800), (940, 1000)):
    F.path(f"M{x1},102 L{x2},102", sw=1.2)
F.text(770, 89, "稿件", 11.5, halo=True)
# 稿件：写作 -> 审查
for (sx, ex) in ((670, 735), (900, 935), (1100, 1135)):
    F.path(f"M{sx},140 L{ex},250", sw=1.2)
# 意见：审查 -> 写作
for (sx, ex) in ((790, 835), (990, 1035)):
    F.path(f"M{sx},250 L{ex},140", sw=1.2)
F.text(683, 200, "稿件", 11.5, halo=True)
F.text(812, 182, "意见（不通过）", 11.5, halo=True)
F.lines_text(960, 335, [("图示为审查会话延续；若每轮重置，则审查框之间无灰线", 12, "normal", MID)])
F.add(f'<line x1="610" y1="365" x2="650" y2="365" stroke="{LANE}" stroke-width="5"/>')
F.text(660, 365, "同一会话中延续", 12, "start", fill=MID)
F.path("M800,365 L840,365", sw=1.2)
F.text(850, 365, "数据交接", 12, "start", fill=MID)

F.add('</g>')

F.save("../src")
