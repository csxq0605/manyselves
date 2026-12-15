from figlib import *
F = Fig(860, 496, "fig-3.1")
T = 62
LW = 380
F.text(12, T - 2, "能力包编写的内容", 12.5, "start", fill=MID)
def cap(y, name, blocks, h):
    F.rect(10, y, LW, h, "#fff", INK, 1.2, rx=3)
    F.text(20, y + 15, name, 13.5, "start", "bold")
    n = len(blocks); gap = 6; bw = (LW - 12 - gap * (n - 1)) / n
    pos = []
    for i, (lines, dash) in enumerate(blocks):
        bx = 16 + i * (bw + gap)
        F.rect(bx, y + 28, bw, h - 36, "#fff", INK, 1.0, dash="4 3" if dash else None, rx=2)
        F.lines_text(bx + bw / 2, y + 28 + (h - 36) / 2, lines, 13, maxw=bw - 2)
        pos.append((bx, y + 28, bw, h - 36))
    return pos
S = 10.5
P = cap(T + 12, "配电安全评估报告", [
    (["声明", ("能力声明与", S), ("八类定义", S)], False),
    (["工具"], False),
    (["绑定", ("工具实现", S), ("映射、可选", S), ("扩展点", S)], False),
    (["主控提示", "片段", ("（可选）", S, "normal", MID)], True),
    (["命令工具", ("（可选）", S, "normal", MID)], True)], 104)
cap(T + 136, "清单审阅", [(["声明"], False), (["工具"], False), (["绑定"], False)], 70)
cap(T + 226, "参数调整", [(["声明"], False), (["工具"], False), (["绑定"], False)], 70)
F.box(10, T + 326, LW, 46, ["共享定义库", ("（默认回合恢复策略、核验意见契约）", 12)], 13.5)
BX = 414
for yy in (T + 64, T + 171, T + 261):
    F.path(f"M{10+LW},{yy} L{BX},{yy}", end=False)
F.add(f'<line x1="{BX}" y1="{T+64}" x2="{BX}" y2="{T+261}" stroke="{INK}" stroke-width="1.2"/>')
# ---------- 右栏：统一运行时
RX, RW = 530, 320
F.rect(RX, T, RW, 420, "#fff", INK, 1.6, rx=4)
F.text(RX + 10, T + 14, "统一运行时", 14, "start", "bold")
F.rect(RX + 10, T + 28, RW - 20, 30, LIGHT, INK, 1.0, rx=2)
F.text(RX + RW / 2, T + 43, "对外：通用运行接口、主控的查询与续跑工具、运行通知", 11.5, check_w=RW - 24)
def sub(y, h, title, lines):
    F.rect(RX + 10, y, RW - 20, h, "#fff", INK, 1.0, rx=2)
    F.text(RX + RW / 2, y + 16, title, 13.5, weight="bold")
    F.lines_text(RX + RW / 2, y + 16 + (h - 16) / 2, [(l, 12) for l in lines], maxw=RW - 30)
sub(T + 72, 86, "系统启动时", ["发现能力、标识全局唯一、", "并入共享定义库、引用闭包检查"])
sub(T + 172, 118, "启动运行时", ["编译与执行前检查、冻结计划、", "预解析程序步骤的工具实现、", "按入口契约或起始输入投影校验输入、", "幂等启动"])
sub(T + 304, 104, "执行与续跑时", ["状态演进、会话、类型化回合、恢复、", "原位重执行与版本、记账", "（见第四、五章）"])
# ---------- 连线
F.path(f"M{BX},{T+100} L{RX+10},{T+100}")
F.text(462, T + 89, "声明：加载", 12)
F.path(f"M{BX},{T+222} L{RX+10},{T+222}")
F.lines_text(460, T + 194, [("工具、绑定：", 11.5), ("按能力命名", 11.5), ("空间绑定", 11.5)])
F.dot(BX, T + 100); F.dot(BX, T + 222)
b3, b4 = P[3], P[4]
F.poly([(b3[0] + b3[2] / 2, b3[1]), (b3[0] + b3[2] / 2, T - 40), (RX + 230, T - 40), (RX + 230, T + 28)], dash="4 3", sw=1.1)
F.text(RX - 20, T - 50, "拼接到主控提示", 12)
F.poly([(b4[0] + b4[2] / 2, b4[1]), (b4[0] + b4[2] / 2, T - 16), (RX + 200, T - 16), (RX + 200, T + 28)], dash="4 3", sw=1.1)
F.text(RX - 20, T - 26, "挂接为主控工具", 12)
F.path(f"M{10+LW},{T+349} L510,{T+349} L510,{T+228} A6,6 0 0 0 510,{T+216} L510,{T+140} L{RX+10},{T+140}", dash="4 3", sw=1.1)
F.lines_text(478, T + 300, [("并入", 12), ("各能力", 12)])
F.text(12, T + 400, "注：左栏只画能力包编写的内容；虚线块为可选内容。", 12, "start", fill=MID)
F.save("../src")
