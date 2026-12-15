from figlib import *
F = Fig(960, 310, "fig-2.2")
DS = "4 3"
BW, BH, G, X0, Y = 132, 64, 24, 20, 80
labels = [["启动", ("（主控或运行接口）", 11)], ["加载定义与", "执行前检查"], ["按计划推进", "并保存状态"],
          ["在指定会话中", "调用模型", "并按格式提交"], ["核验与", "定向重做"], ["交付结果"]]
xs = [X0 + i * (BW + G) for i in range(6)]
for i, (x, l) in enumerate(zip(xs, labels)):
    F.box(x, Y, BW, BH, l, 13.5, rx=10, fill=GRAY if i == 3 or i == 4 else "#fff")
    if i < 5:
        F.path(f"M{x+BW},{Y+BH/2} L{x+BW+G},{Y+BH/2}")
cx = [x + BW / 2 for x in xs]
# 执行前检查 → 拒绝启动
F.path(f"M{cx[1]},{Y+BH} L{cx[1]},{Y+BH+40}", dash=DS, sw=1.1)
F.box(cx[1] - 50, Y + BH + 40, 100, 30, ["拒绝启动"], 12.5, dash=DS, sw=1.1)
F.text(cx[1] + 8, Y + BH + 20, "定义有错", 11.5, "start", fill=ACC)
# 推进并保存状态：上方自环
F.path(f"M{cx[2]-34},{Y} C{cx[2]-34},{Y-46} {cx[2]+34},{Y-46} {cx[2]+34},{Y}", sw=1.1)
F.text(cx[2], Y - 56, "中断后续跑／修改后在原运行上重新执行", 11.5, fill=ACC)
# 调用模型：下方小弧
F.path(f"M{cx[3]+30},{Y+BH} C{cx[3]+30},{Y+BH+36} {cx[3]-30},{Y+BH+36} {cx[3]-30},{Y+BH}", sw=1.1)
F.text(cx[3], Y + BH + 42, "不合格时局部补交", 11.5, fill=ACC)
# 核验 → 调用模型：按条目重做（虚线，上方）
F.path(f"M{cx[4]-20},{Y} C{cx[4]-20},{Y-34} {cx[3]+20},{Y-34} {cx[3]+20},{Y}", dash=DS, sw=1.1)
F.text((cx[3] + cx[4]) / 2, Y - 34, "按条目重做", 11.5, fill=ACC, halo=True)
# 花括号：章节
def brace(x1, x2, y, label):
    m = (x1 + x2) / 2
    F.add(f'<path d="M{x1},{y} Q{x1},{y+7} {x1+10},{y+7} L{m-8},{y+7} Q{m},{y+7} {m},{y+14} Q{m},{y+7} {m+8},{y+7} L{x2-10},{y+7} Q{x2},{y+7} {x2},{y}" fill="none" stroke="{INK}" stroke-width="1.1"/>')
    F.text(m, y + 28, label, 13, weight="bold")
brace(xs[1] - 2, xs[1] + BW + 2, 226, "第三章")
brace(xs[2] - 2, xs[2] + BW + 2, 226, "第四章")
brace(xs[3] - 2, xs[4] + BW + 2, 226, "第五章")
# 底部用量记录横条
F.rect(X0, 272, xs[5] + BW - X0, 26, LIGHT, FAINT, 1, rx=2)
F.text(480, 285, "模型请求与词元用量记录（第六章实验依据）", 12)
F.save("../src")
