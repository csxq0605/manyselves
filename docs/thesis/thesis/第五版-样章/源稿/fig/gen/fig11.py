from figlib import *
F = Fig(980, 380, "fig-1.1")
DARK = "#cfcfcf"
# ---------- 左栏
F.rect(10, 10, 410, 360, LIGHT, FAINT, 1, rx=8)
F.text(215, 32, "各工程任务各写一套", 15, weight="bold")
names = [["配电安全", "评估报告"], ["清单审阅"], ["参数调整"]]
xs = [24, 156, 288]; W = 120
for x, n in zip(xs, names):
    F.box(x, 52, W, 42, n, 13.5, weight="bold", sw=1.2)
    for i, s in enumerate(["工具", "流程", "交付格式", "智能体规则"]):
        F.box(x + 8, 104 + i * 32, W - 16, 26, [s], 12.5, fill="#fff", stroke=MID, sw=0.9)
    F.box(x, 238, W, 76, ["调度·会话", "结果检查", "保存与恢复"], 12.5, fill=DARK, sw=1.2)
# 花括号：重复实现
y = 322
F.add(f'<path d="M24,{y} Q24,{y+8} 40,{y+8} L200,{y+8} Q215,{y+8} 215,{y+16} Q215,{y+8} 230,{y+8} L392,{y+8} Q408,{y+8} 408,{y}" fill="none" stroke="{ACC}" stroke-width="1.2"/>')
F.text(215, 352, "相同的底层控制代码重复实现", 13, fill=ACC)
# ---------- 空心箭头
F.add(f'<path d="M428,172 L452,172 L452,160 L474,190 L452,220 L452,208 L428,208 z" fill="#fff" stroke="{INK}" stroke-width="1.3"/>')
# ---------- 右栏
F.rect(482, 10, 488, 360, "#fff", FAINT, 1, rx=8)
F.text(690, 32, "拆分之后", 15, weight="bold")
cx = [494, 628, 762]; CW = 124
cn = ["配电安全评估报告", "清单审阅", "参数调整"]
for x, n in zip(cx, cn):
    F.rect(x, 56, CW, 104, "#fff", INK, 1.2, rx=2)
    F.text(x + CW / 2, 74, "能力包", 12, fill=MID)
    F.text(x + CW / 2, 96, n, 13 if len(n) > 6 else 13.5, weight="bold", check_w=CW - 6)
    F.lines_text(x + CW / 2, 132, [("文件定义", 11.5), ("＋专用工具＋接入代码", 11.5)], maxw=CW - 4)
    F.path(f"M{x+CW/2},160 L{x+CW/2},214")
F.rect(494, 214, 392, 92, DARK, INK, 1.4, rx=2)
F.text(690, 240, "通用运行时", 15, weight="bold")
F.text(690, 270, "调度·会话·结果检查·保存与恢复", 13.5, check_w=380)
F.text(690, 340, "各任务只写能力包，底层执行功能共用一份", 12.5, fill=MID)
# 右侧括号：三项优化
F.add(f'<path d="M892,214 Q900,214 900,222 L900,252 Q900,260 906,260 Q900,260 900,268 L900,298 Q900,306 892,306" fill="none" stroke="{ACC}" stroke-width="1.2"/>')
F.lines_text(936, 260, [("执行前检查", 11.5, "normal", ACC), ("中断恢复与", 11.5, "normal", ACC), ("修改后复用", 11.5, "normal", ACC), ("会话组织与", 11.5, "normal", ACC), ("输出纠正", 11.5, "normal", ACC)], lh=17)
F.save("../src")
