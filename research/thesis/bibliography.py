"""Validate manuscript citations and render an auditable source-to-design index."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CITE = re.compile(r"\[(@[a-z][a-z0-9]*(?:;@[a-z][a-z0-9]*)*)\]")


def keys(match):
    return match[1][1:].split(";@")


def sources():
    references = json.loads((ROOT / "references.json").read_text())
    ordered = {}
    for p in sorted((ROOT / "chapters").glob("*.md")):
        body = p.read_text()
        if "[@" in CITE.sub("", body):
            raise ValueError(f"malformed source key in {p}")
        for block in CITE.finditer(body):
            for k in keys(block):
                ordered[k] = references[k]
    if unused := set(references) - set(ordered):
        raise ValueError(f"unused sources {unused}")
    return ordered


def url(ref):
    target = ref[-1]
    if target.startswith("https://"):
        return target
    if not re.fullmatch(r"[0-9]{4}\.[0-9]{4,5}v[0-9]+", target):
        raise ValueError(target)
    return "https://arxiv.org/abs/" + target


def review():
    refs = sources()
    notes = {}
    for line in (ROOT / "notes.tsv").read_text().splitlines():
        k, where, observed, use = line.split("\t")
        if k in notes:
            raise ValueError("duplicate locator")
        notes[k] = (where, observed, use)
    if notes.keys() != refs.keys():
        raise ValueError(notes.keys() ^ refs.keys())
    lines = [
        "# 文献与设计依据",
        "",
        "按各章首次引用顺序排列。点击题名查看原始文献或出版记录。表中注明摘要或出版记录的项目只用于对应范围。预印本使用版本号，年份按首次公开年份标注。文献中的分数保留原研究的分母，不与本文结果合并。",
        "",
        "|序号|文献|原文位置|要点|本文使用范围|",
        "|---:|---|---|---|---|",
    ]
    for n, (key, ref) in enumerate(refs.items(), 1):
        author, title, where, _ = ref
        lines.append(f"|{n}|[{title}]({url(ref)}) · {author} {where}|" + "|".join(notes[key]) + "|")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    (ROOT / "LITERATURE.md").write_text(review())
