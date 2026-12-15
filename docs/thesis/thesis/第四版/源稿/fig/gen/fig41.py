from figlib import *
F = Fig(880, 630, "fig-4.1")
X = {"h": 100, "k": 322, "e": 548, "d": 768}
heads = [("h", ["执行宿主"], 150), ("k", ["无状态转移内核"], 150), ("e", ["动作执行器", ("（经端口调用模型与工具）", 11.5)], 170), ("d", ["运行目录", ("（冻结计划、运行状态、事件日志）", 11.5)], 196)]
for k, lines, w in heads:
    F.box(X[k] - w / 2, 12, w, 50, lines, 14, fill=LIGHT, weight="bold" if len(lines) == 1 else "normal")
    F.add(f'<line x1="{X[k]}" y1="62" x2="{X[k]}" y2="592" stroke="{MID}" stroke-width="1" stroke-dasharray="5 4"/>')
FS = 12.5
def msg(a, b, y, label, dash=None, sw=1.2, lab_dy=-10, fs=FS):
    F.path(f"M{X[a]},{y} L{X[b] + (-3 if X[b] > X[a] else 3)},{y}", dash=dash, sw=sw)
    if label:
        if isinstance(label, str): label = [label]
        n = len(label)
        cx = (X[a] + X[b]) / 2
        for i, l in enumerate(label):
            F.text(cx, y + lab_dy - (n - 1 - i) * (fs * 1.3), l, fs, halo=True)
msg("h", "d", 96, "读取冻结计划（首次运行时改为保存）")
# 循环框
F.rect(30, 116, 820, 446, "none", INK, 1.1)
F.add(f'<path d="M30,116 L210,116 L210,132 L200,142 L30,142 z" fill="{LIGHT}" stroke="{INK}" stroke-width="1.1"/>')
F.text(40, 129, "循环：直到无待执行效果", 12.5, "start", "bold")
msg("h", "k", 166, "送入事件")
msg("k", "h", 206, ["新状态 S′＋至多一个执行效果", "＋控制事件"], dash="5 3")
msg("h", "d", 246, "把 S′ 原子写入运行目录，追加事件日志")
msg("h", "e", 286, "普通动作：交给执行器")
msg("e", "h", 322, "状态补丁", dash="5 3")
# 宿主自身处理的动作：小回环
F.path("M100,352 L150,352 L150,392 L104,392")
F.lines_text(160, 372, [("并行、汇合、映射与子流程由宿主处理：", 12), ("为分支或条目建立子状态，递归调用同一内核", 12)], anchor="start", halo=True)
F.path(f"M100,420 L{X['d']-3},420", dash="5 3", sw=1.1)
F.text(560, 408, "子状态写入（父状态视图）", 12, halo=True)
F.text(560, 436, "映射条目至多每秒保存，回放阶段至多每两秒保存", 11.5, halo=True)
msg("h", "k", 474, "包装为“动作成功”事件送回")
# 出错路径（粗虚线）
F.path(f"M{X['e']},506 L{X['h']+3},506", dash="7 4", sw=2.2)
F.text(X['e'] + 8, 506, "执行器出错", 12, "start", halo=True)
F.path(f"M{X['h']},534 L{X['k']-3},534", dash="7 4", sw=2.2)
F.text(X['k'] + 10, 528, "送入携带已完成子状态的“动作失败”事件，", 12, "start", halo=True)
F.text(X['k'] + 10, 546, "状态随之保存", 12, "start", halo=True)
F.text(30, 614, "注：内核不读写磁盘、不调用模型和工具；事件日志不参与恢复。", 12.5, "start", fill=MID)
F.save("../src")
