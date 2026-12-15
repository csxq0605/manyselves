import sqlite3, sys, json, os, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pb import parse

db, outdir = sys.argv[1], sys.argv[2]
os.makedirs(outdir, exist_ok=True)
os.makedirs(os.path.join(outdir, "versions"), exist_ok=True)
con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
TZ = datetime.timezone(datetime.timedelta(hours=8))

def fields(b):
    d = {}
    for f, wt, v in parse(b) or []:
        d.setdefault(f, []).append(v)
    return d

def s(v):
    return v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else str(v)

def ts(meta):
    m = fields(meta).get(1)
    if not m: return ""
    t = fields(m[0])
    sec = t.get(1, [0])[0]
    return datetime.datetime.fromtimestamp(sec, TZ).strftime("%Y-%m-%d %H:%M")

def get(d, *path):
    cur = d
    for p in path:
        if p not in cur: return None
        v = cur[p][0]
        if p == path[-1]: return v
        cur = fields(v)
    return None

lines = []
files = {}   # path -> content
versions = []
user_n = 0
first_ts = last_ts = None
for idx, st, b in con.execute("select idx, step_type, step_payload from steps order by idx"):
    top = fields(b)
    t = ts(top[5][0]) if 5 in top else ""
    first_ts = first_ts or t; last_ts = t or last_ts
    if st == 14:
        u = fields(top[19][0])
        text = s(u[2][0]) if 2 in u else ""
        user_n += 1
        lines.append(f"\n---\n\n## 🧑 用户（第 {user_n} 条 · {t}）\n")
        for att in u.get(9, []):
            a = fields(att)
            lines.append(f"> 📎 附件：`{s(a.get(4,[b''])[0])}`（{s(a.get(1,[b''])[0])}）\n")
        lines.append(text.strip() + "\n")
    elif st == 15:
        r = fields(top[20][0])
        think = s(r[3][0]).strip() if 3 in r else ""
        reply = s(r[1][0]).strip() if 1 in r else ""
        calls = []
        for c in r.get(7, []):
            cf = fields(c)
            name = s(cf[2][0])
            try:
                args = json.loads(s(cf[3][0]))
            except Exception:
                args = {}
            summ = args.get("toolSummary") or ""
            if name == "run_command":
                summ = summ or args.get("CommandLine", "")
                detail = f"`{args.get('CommandLine','')[:160]}`"
            elif name == "read_file":
                detail = f"`{args.get('AbsolutePath') or args.get('Path') or args.get('File') or ''}`"
            elif name == "search_web":
                detail = f"「{args.get('query') or args.get('Query') or ''}」"
            elif name in ("write_file", "edit_file"):
                p = args.get("Path", "")
                detail = f"`{os.path.basename(p)}`"
                base = os.path.basename(p)
                if name == "write_file":
                    files[base] = args.get("Content", "")
                else:
                    old, new = args.get("Target", ""), args.get("Replacement", "")
                    cur = files.get(base, "")
                    if old and old in cur:
                        files[base] = cur.replace(old, new, 1)
                    else:
                        print(f"WARN edit miss at step {idx} on {base}", file=sys.stderr)
                versions.append((idx, t, name, base))
                vpath = os.path.join(outdir, "versions", f"step{idx:03d}_{base}")
                with open(vpath, "w") as fh: fh.write(files[base])
                try:
                    am = args.get("ArtifactMetadata", "")
                    summ = summ or am.split("'Summary': '",1)[1].split("'",1)[0]
                except Exception:
                    pass
            else:
                detail = ""
            calls.append(f"- `{name}` {detail} {('— ' + summ) if summ and name not in ('run_command',) else ''}".rstrip())
        if think or calls:
            lines.append(f"\n<details><summary>Gemini 思考与操作（{t}）</summary>\n")
            if think: lines.append("\n" + think + "\n")
            if calls: lines.append("\n" + "\n".join(calls) + "\n")
            lines.append("\n</details>\n")
        if reply:
            lines.append(f"\n## 🤖 Gemini（{t}）\n\n{reply}\n")
    elif st == 23:
        c = fields(top[30][0])
        summ = s(c[5][0]).strip() if 5 in c else ""
        lines.append(f"\n<details><summary>（上下文压缩：Antigravity 自动生成的对话摘要 · {t}）</summary>\n\n{summ}\n\n</details>\n")
    elif st == 101:
        n = fields(top[114][0])
        title = get(n, 2, 1)
        lines.append(f"\n> ⏱ 后台任务完成：{s(title) if title else ''}（{t}）\n")
    # 132 = tool results: omitted (outputs are long; calls listed above)

head = f"""# 与 Gemini（Google Antigravity）的毕设对话记录

- 来源：`081bea1e-fc70-42c3-a07b-2185eedfa07c_副本.db`（Antigravity 本地会话库，只读解析）
- 时间：{first_ts} — {last_ts}（北京时间）
- 用户消息 {user_n} 条；工具输出（读文件、命令结果、搜索结果）已省略，只保留调用摘要（折叠）
- Gemini 生成的两份文档最终版另存为：`开题审核表_Gemini终版.md`、`文献综述与中期报告_Gemini终版.md`；历次版本在 `versions/`
"""
with open(os.path.join(outdir, "Gemini对话记录.md"), "w") as fh:
    fh.write(head + "\n".join(lines))
names = {"pku_coe_thesis_proposal.md": "开题审核表_Gemini终版.md",
         "pku_coe_literature_review_and_midterm.md": "文献综述与中期报告_Gemini终版.md"}
for base, content in files.items():
    with open(os.path.join(outdir, names.get(base, base)), "w") as fh: fh.write(content)
for v in versions: print(v)
print({k: len(v) for k, v in files.items()})
