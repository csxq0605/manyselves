from figlib import *
F = Fig(900, 730, "fig-2.1")
FS = 14
def marker(x, y, n):
    F.add(f'<circle cx="{x}" cy="{y}" r="9" fill="#fff" stroke="{ACC}" stroke-width="1.4"/>')
    F.text(x, y + 0.5, n, 12, fill=ACC, weight="bold")
CY = 240
# ---------- 第一行：准备与逐对象判定
F.box(10, CY - 25, 60, 50, ["输入", "材料"], FS, rx=12)
F.path(f"M70,{CY} L92,{CY}")
F.box(92, CY - 25, 60, 50, ["整理", "输入"], FS)
F.path(f"M152,{CY} L174,{CY}")
F.box(174, CY - 25, 60, 50, ["读出", "取值"], FS)
F.path(f"M234,{CY} L256,{CY}")
F.doc(256, CY - 26, 92, 54, ["输入记录", "与取值表"], 13)
F.path(f"M348,{CY} L368,{CY}")
F.box(368, CY - 25, 92, 50, ["通读材料", ("（读入会话）", 12.5)], FS, fill=GRAY)
# 三个对象条目
X0, IW = 488, 180
ys = {"甲": 60, "乙": 190, "丙": 320}
F.text(X0 + IW / 2, 38, "按对象分叉会话，并发上限 2", 13)
F.path(f"M460,{CY} L474,{CY}", end=False)
F.add(f'<line x1="474" y1="110" x2="474" y2="370" stroke="{INK}" stroke-width="1.2"/>')
F.dot(474, CY)
for k, y in ys.items():
    F.path(f"M474,{y+50} L{X0},{y+50}")
    F.rect(X0, y, IW, 100, "#fff", INK, 1.2, rx=4)
    F.text(X0 + 10, y + 14, "对象" + k, 14, "start", "bold")
    F.rect(X0 + 8, y + 26, IW - 16, 44, GRAY, INK, 1.0, rx=2)
    F.text(X0 + 27, y + 48, "判定", 13)
    bold = (k == "乙")
    F.rect(X0 + 46, y + 35, 60, 26, "#fff", ACC if bold else INK, 2.4 if bold else 0.9)
    F.text(X0 + 76, y + 48, "取值合规", 12.5)
    F.rect(X0 + 110, y + 35, 60, 26, "#fff", INK, 0.9)
    F.text(X0 + 140, y + 48, "关系一致", 12.5)
    F.box(X0 + 8, y + 76, IW - 16, 18, [("自查引用编号", 12.5)], 12.5, sw=1.0)
F.text(X0 + IW - 8, ys["丙"] + 14, "无关联", 12.5, "end", fill=MID)
# 甲乙之间的连接关系
F.path(f"M{X0+150},162 L{X0+150},188", dash="4 3", sw=1.1, start=True)
F.text(X0 + 140, 175, "登记有连接关系", 12, "end")
# 乙的依据不足
F.text(X0 + 4, ys["乙"] + 114, "取值合规：只有额定值，依据不足", 12, "start", fill=ACC)
marker(X0 + IW - 8, ys["乙"] + 26, "1")
# 汇到判断表
for k, y in ys.items():
    F.path(f"M{X0+IW},{y+50} L686,{y+50}", end=False)
F.add(f'<line x1="686" y1="110" x2="686" y2="370" stroke="{INK}" stroke-width="1.2"/>')
F.dot(686, CY)
F.path(f"M686,{CY} L698,{CY}")
F.table_shape(698, CY - 30, 108, 60, ["判断表", ("（按判断标识）", 12)], 14)
marker(806, CY - 30, "2")
F.path(f"M806,{CY} L826,{CY}")
F.box(826, CY - 25, 64, 50, ["关联", "检查"], FS)
# 换行连接
F.poly([(858, CY + 25), (858, 452), (55, 452), (55, 475)])
# ---------- 第二行：核验与汇总成文
R2 = 500
F.box(10, R2 - 25, 90, 50, ["核验", ("（隔离会话）", 12.5)], FS, fill=GRAY)
marker(100, R2 - 25, "3")
F.path(f"M100,{R2} L120,{R2}")
F.box(120, R2 - 25, 110, 50, ["意见表", ("（以对象名为键）", 12.5)], FS)
F.path(f"M230,{R2} L250,{R2}")
F.diamond(300, R2, 100, 66, ["有阻断", "意见？"], 13.5)
F.path(f"M350,{R2} L522,{R2}")
F.dot(502, R2)
F.text(366, R2 - 10, "否", 13)
F.box(522, R2 - 25, 46, 50, ["汇总"], FS)
F.path(f"M568,{R2} L586,{R2}")
F.box(586, R2 - 25, 68, 50, ["生成", "写作简报"], FS)
F.path(f"M654,{R2} L672,{R2}")
F.box(672, R2 - 25, 90, 50, ["撰写说明", ("（撰写会话）", 12.5)], FS, fill=GRAY)
F.path(f"M762,{R2} L780,{R2}")
F.box(780, R2 - 25, 44, 50, ["组稿"], FS)
F.path(f"M824,{R2} L842,{R2}")
F.doc(842, R2 - 26, 54, 56, ["检查", "结论"], 13.5)
# ---------- 第三行：是分支
R3 = 600
F.path(f"M300,{R2+33} L300,{R3-25}")
F.text(312, R2 + 52, "是", 13)
F.box(234, R3 - 25, 130, 50, ["按意见重做", ("（找回判定乙的会话）", 12)], FS, fill=GRAY)
F.path(f"M364,{R3} L382,{R3}")
F.box(382, R3 - 25, 76, 50, ["按判断标识", "合并"], 13.5)
F.path(f"M458,{R3} L476,{R3}")
F.box(476, R3 - 25, 54, 50, ["关联", "复查"], FS)
F.path(f"M503,{R3-25} L503,{R2+1}", end=False)
F.path(f"M503,{R3-25} L503,{R2+3}")
# 合并结果回写判断表
F.poly([(420, R3 - 25), (420, 436), (752, 436), (752, CY + 30)], dash="5 3", sw=1.3)
F.text(762, 404, "只替换乙的一条", 12.5, "start")
# ---------- 状态标注带
BY = 668
cells = [("1", "乙的回合：执行完成"), ("2", "乙的提交：被契约接受"), ("3", "任务：尚未完成（由核验发现）")]
cw = 880 / 3
for i, (n, s) in enumerate(cells):
    x = 10 + i * cw
    F.rect(x, BY, cw, 40, LIGHT, INK, 1.0)
    marker(x + 22, BY + 20, n)
    F.text(x + 40, BY + 20, s, 13.5, "start", check_w=cw - 46)
# 图例
F.rect(736, 22, 30, 16, "#fff", INK, 1)
F.text(772, 30, "程序步骤", 12.5, "start")
F.rect(736, 48, 30, 16, GRAY, INK, 1)
F.text(772, 56, "模型回合", 12.5, "start")
F.save("../src")
