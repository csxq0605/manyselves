from figlib import *
F = Fig(900, 470, "fig-4.2")
# ================= 左半：状态树
F.box(20, 18, 230, 46, [("顶层运行状态", 13.5, "bold"), ("（变量、会话、动作状态、下一位置）", 11.5)], 13)
F.box(30, 96, 220, 30, ["映射：逐对象判定（并发上限 2）"], 12.5)
F.path("M135,64 L135,96", end=False, sw=2.6, color=ACC)
# 甲
F.rect(20, 160, 100, 58, GRAY, INK, 1.0, rx=3)
F.lines_text(70, 189, [("对象甲", 13, "bold"), ("已完成，", 11.5), ("只留结果", 11.5)])
def node(x, y, w, name, st, style):
    fill = GRAY if style == "done" else "#fff"
    sw = 2.4 if style == "cut" else 1.0
    dash = "4 3" if style == "todo" else None
    F.rect(x, y, w, 34, fill, INK, sw, dash=dash, rx=2)
    F.lines_text(x + w / 2, y + 17, [(name, 12), (st, 11, "normal", MID if style != "done" else INK)])
for name, x, steps in [("乙", 134, [("分叉会话", "已完成", "done"), ("判定回合", "已完成", "done"), ("自查", "未开始", "todo")]),
                       ("丙", 290, [("分叉会话", "已完成", "done"), ("判定回合", "进行中被中断", "cut"), ("自查", "未开始", "todo")])]:
    F.rect(x, 160, 136, 152, "#fff", INK, 1.0, rx=3)
    F.text(x + 14, 173, "对象" + name, 13, "start", "bold")
    for i, (a, b, c) in enumerate(steps):
        node(x + 12, 186 + i * 40, 112, a, b, c)
# 映射到条目的连线
F.add(f'<line x1="70" y1="143" x2="358" y2="143" stroke="{INK}" stroke-width="1.1"/>')
F.path("M140,126 L140,143", end=False, sw=1.1)
F.path("M202,143 L202,160", end=False, sw=1.1)
for cx in (70, 358):
    F.path(f"M{cx},143 L{cx},160", end=False, sw=1.1)
# 续跑位置的加粗路径：根 → 映射 → 乙 → 自查
F.path("M140,126 L140,286 L146,286", end=False, sw=2.6, color=ACC)
F.rect(146, 266, 112, 34, "none", ACC, 2.4, rx=2)
F.text(20, 330, "续跑位置：逐对象判定［乙］→ 自查", 12.5, "start", "bold", ACC)
# 小插图：其他嵌套
F.rect(270, 8, 156, 126, "#fff", MID, 1, dash="5 3", rx=4)
F.path("M250,41 L270,41", end=False, sw=1, dash="3 3", color=MID)
F.box(280, 15, 136, 24, [("并行分支子状态", 12)], 12, sw=1)
F.box(280, 44, 136, 38, [("子流程子运行状态", 12), ("（内含映射子状态）", 11)], 12, sw=1)
F.lines_text(348, 107, [("子流程子状态已完成而", 11), ("父动作未记完成时", 11), ("重新开始", 11)], fill=MID)
# 图例
ly = 358
F.rect(20, ly, 26, 16, GRAY, INK, 1); F.text(52, ly + 8, "已完成", 11.5, "start")
F.rect(110, ly, 26, 16, "#fff", INK, 2.4); F.text(142, ly + 8, "进行中被中断", 11.5, "start")
F.rect(236, ly, 26, 16, "#fff", INK, 1, dash="4 3"); F.text(268, ly + 8, "未开始", 11.5, "start")
ry = 352
F.rect(456, ry, 26, 16, LIGHT, INK, 1); F.text(488, ry + 8, "续跑时取回结果", 11.5, "start")
F.rect(596, ry, 26, 16, "#fff", INK, 1.8); F.text(628, ry + 8, "续跑时重新执行", 11.5, "start")
F.text(876, ry + 8, "各轴自左向右为启动顺序", 11.5, "end", fill=MID)
# 分隔线
F.add(f'<line x1="440" y1="12" x2="440" y2="456" stroke="{FAINT}" stroke-width="1"/>')
# ================= 右半：四种续跑规则
X0 = 456
def blk(x, y, w, lines, kind):
    if kind == "get":
        F.rect(x, y, w, 38, LIGHT, INK, 1.0, rx=2)
    else:
        F.rect(x, y, w, 38, "#fff", INK, 1.8, rx=2)
    F.lines_text(x + w / 2, y + 19, lines, 11.5, maxw=w - 4)
def axis(y, title, items):
    F.text(X0, y, title, 12.5, "start", "bold")
    x = X0
    for w, parts in items:
        if len(parts) == 1:
            blk(x, y + 12, w, parts[0][0], parts[0][1])
        else:
            w1 = w * 0.5
            blk(x, y + 12, w1, parts[0][0], parts[0][1])
            blk(x + w1, y + 12, w - w1, parts[1][0], parts[1][1])
        x += w + 8
    F.path(f"M{X0},{y+58} L{X0+420},{y+58}", sw=1, color=MID)
W1, W2, W3 = 92, 162, 148
axis(24, "按启动顺序回放", [(W1, [(["甲：取回"], "get")]), (W2, [(["乙：重新执行"], "run")]), (W3, [(["丙：重新执行"], "run")])])
axis(110, "超步检查点（每个条目一个节点）", [(W1, [(["甲：取回"], "get")]), (W2, [(["乙：整体重新执行"], "run")]), (W3, [(["丙：整体重新执行"], "run")])])
both = [(W1, [(["甲：取回"], "get")]), (W2, [(["乙：取回", "判定回合"], "get"), (["执行自查"], "run")]), (W3, [(["丙：重新执行", "判定回合"], "run")])]
axis(196, "任务级或子图检查点（由开发者包装）", both)
axis(282, "按条目子状态续跑（本文）", both)
# 第三、四轴之间的括号
F.path(f"M{X0-6},{214} L{X0-12},{214} L{X0-12},{334} L{X0-6},{334}", end=False, sw=1.2)
F.lines_text(X0 + 210, 394, [("括号：第三、四轴恢复结果相同；差别在于是否需要", 12), ("开发者包装并组织检查点", 12)])
F.lines_text(X0 + 210, 440, [("注：第一轴规则取自动态工作流的文档，第二、三轴规则", 11), ("取自图式编排框架的检查点与函数式接口文档。", 11)], fill=MID)
F.save("../src")
