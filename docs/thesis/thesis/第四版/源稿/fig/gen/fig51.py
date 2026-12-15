from figlib import *
F = Fig(900, 690, "fig-5.1")
CX, CW, CY, CH = 280, 340, 150, 312
F.cylinder(CX, CY, CW, CH, ry=16, sw=1.5)
F.text(CX + CW / 2, CY + 50, "判断表（判断记录）", 14, weight="bold")
RH = 48
rows = {"甲": 222, "乙": 302, "丙": 382}
C1, C2, CWD = CX + 40, CX + 188, 140
for k, y in rows.items():
    F.text(CX + 22, y + RH / 2, k, 14, weight="bold")
    for j, (cx, nm) in enumerate([(C1, "取值合规"), (C2, "关系一致")]):
        acc = (k == "乙" and j == 0)
        F.rect(cx, y, CWD, RH, "#fff", ACC if acc else INK, 2.6 if acc else 0.9, rx=2)
        F.text(cx + CWD / 2, y + 16, nm, 12.5, weight="bold" if acc else "normal", fill=ACC if acc else INK)
        F.text(cx + CWD / 2, y + 34, "判断标识、结论、所引编号", 10, fill=MID, check_w=CWD - 6)
GB, GA = 286, 366
# ---------- 左侧：判定者
F.text(95, 200, "判定者（按对象的会话）", 13, weight="bold")
for k, y in rows.items():
    F.box(30, y + 6, 130, 36, ["判定" + k + "的会话"], 13, fill=GRAY)
    if k != "乙":
        F.path(f"M160,{y+24} L{CX},{y+24}")
F.path(f"M160,{rows['乙']+16} L{CX},{rows['乙']+16}")
F.lines_text(220, 226, [("提交判断，", 11.5), ("按判断标识建表", 11.5)])
# 乙的重交 → 按判断标识合并 → 写回该格
F.poly([(140, rows["乙"] + 42), (140, 367), (182, 367)])
F.box(182, 350, 80, 34, [("按判断", 12), ("标识合并", 12)], 12)
F.poly([(262, 367), (270, 367), (270, 340), (CX, 340)])
F.lines_text(80, 367, [("写回：改为无法判定", 11), ("并说明缺少实测值", 11)], fill=ACC)
# ---------- 上方：程序检查、核验者、意见表
F.box(330, 70, 200, 34, ["程序检查（编号存在、关联一致）"], 12.5)
F.path(f"M430,104 L430,{CY}", start=True)
F.box(706, 70, 140, 34, ["核验者（隔离会话）"], 12.5, fill=GRAY)
F.box(690, 128, 172, 34, ["意见表（以对象名为键）"], 12.5)
F.path("M776,104 L776,128")
F.poly([(570, CY + 4), (570, 87), (706, 87)])
F.text(638, 77, "读判断表与程序意见", 11.5)
# 意见表 → 判定乙的会话（顶部绕行）
F.poly([(862, 145), (884, 145), (884, 36), (14, 36), (14, rows["乙"] + 24), (30, rows["乙"] + 24)])
F.text(440, 26, "按对象找回原会话，只重交这一条", 12.5)
# ---------- 右侧：程序生成的产出
OX, OW = 690, 150
def table(y, title, ent):
    F.rect(OX, y, OW, 26 + 25 * 3, "#fff", INK, 1.2, rx=2)
    F.text(OX + OW / 2, y + 13, title, 13, weight="bold")
    for i, k in enumerate(["甲", "乙", "丙"]):
        yy = y + 26 + 25 * i
        F.rect(OX + 6, yy + 2, OW - 12, 21, "#fff" if k == "乙" else LIGHT, ACC if k == "乙" else FAINT, 1.6 if k == "乙" else 0.8)
        F.text(OX + 14, yy + 12.5, f"{k}{ent}", 11.5, "start", fill=INK if k == "乙" else MID)
        if k != "乙":
            F.text(OX + OW - 12, yy + 12.5, "沿用", 11, "end", fill=MID)
TY, BY = 250, 400
table(TY, "检查结论表", "的一行")
table(BY, "写作简报", "的条目")
yC = TY + 26 + 25 + 12.5
yB = BY + 26 + 25 + 12.5
OPX, BUSX, PRX = 660, 675, 645
# 程序生成（实线总线）
F.path(f"M{CX+CW},236 L{OPX-6},236 A6,6 0 0 1 {OPX+6},236 L{BUSX},236 L{BUSX},{TY+13} L{OX},{TY+13}")
F.path(f"M{BUSX},{TY+13} L{BUSX},{BY+13} L{OX},{BY+13}")
F.dot(BUSX, TY + 13)
F.text(BUSX + 6, 376, "程序生成", 11.5, "start")
# 意见表 ⇢ 乙的取值合规（虚线，经甲乙两行间隙）
F.path(f"M{OX},152 L{OPX},152 L{OPX},{GB} L{C1+CWD/2},{GB} L{C1+CWD/2},{rows['乙']-1}", dash="5 3", sw=1.3, color=ACC)
F.lines_text(OPX + 8, 192, [("意见写明所指判断：", 11.5, "normal", ACC), ("依据不足（阻断）", 11.5, "normal", ACC)], anchor="start")
# 修正传播（粗虚线，经乙丙两行间隙）
F.path(f"M{C1+CWD/2},{rows['乙']+RH} L{C1+CWD/2},{GA} L{PRX},{GA} L{PRX},{yC} L{BUSX-6},{yC} A6,6 0 0 1 {BUSX+6},{yC} L{OX},{yC}", dash="7 4", sw=2.4, color=ACC)
F.path(f"M{PRX},{GA} L{PRX},{yB} L{OX},{yB}", dash="7 4", sw=2.4, color=ACC)
F.text(470, GA + 1, "修正传播：程序重新生成依赖它的部分", 11.5, fill=ACC, halo=True)
# ---------- 成文
F.path(f"M{OX+OW/2},{BY+101} L{OX+OW/2},530")
F.text(OX + OW / 2 + 8, 516, "依简报成文", 11.5, "start")
F.box(OX, 530, OW, 34, ["撰写者（模型）"], 13, fill=GRAY)
F.path(f"M{OX+OW/2},564 L{OX+OW/2},584")
F.doc(OX + 20, 584, OW - 40, 44, ["说明文字"], 13)
# 图例与图注
F.rect(30, 520, 26, 16, "#fff", INK, 1); F.text(62, 528, "程序步骤", 12, "start")
F.rect(140, 520, 26, 16, GRAY, INK, 1); F.text(172, 528, "模型回合", 12, "start")
F.lines_text(330, 646, [("注：说明文字已成文后才发现记录错误时，依赖该记录的段落交还撰写者", 11.5), ("在原写作会话中重写，并经程序复核（第七章的配电流程即如此）。", 11.5)], fill=MID)
F.save("../src")
