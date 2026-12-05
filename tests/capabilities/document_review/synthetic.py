"""合成的设备维护规程和检查表。答案和文件分开保存，答案从不交给模型（同能效二厂的做法）。"""

import random
from dataclasses import dataclass

TOPICS = [
    # (条目 id, 检查问题, 写明的句子, 写反的句子)
    ("c-inspect", "是否规定了巡检周期？", "每月巡检一次，记录温度和振动。", "巡检周期由班组自行决定，不作统一规定。"),
    ("c-spares", "是否规定了关键备件的最低库存？", "关键备件保持不少于两套库存。", "备件按需采购，不设库存。"),
    ("c-outage", "是否说明了停电时由谁负责切换备用电源？", "停电时由值班电工负责切换备用电源。", "停电时等待供电部门处理，现场不操作。"),
    ("c-lockout", "是否规定了检修前的上锁挂牌？", "检修前必须断电、上锁并挂牌，钥匙由检修负责人保管。", "小修可以不停电作业。"),
    ("c-records", "是否规定了维护记录的保存期限？", "维护记录保存不少于三年。", "维护记录不作保存要求。"),
    ("c-training", "是否要求新员工上岗前接受安全培训？", "新员工上岗前须完成八学时安全培训并考核合格。", "新员工由师傅带班，不另行培训。"),
]
FILLER = ["本规程适用于一号车间全部机电设备。", "各班组应遵守本规程。", "未尽事宜按公司相关制度执行。"]


@dataclass(frozen=True)
class Case:
    document: str
    checklist: list[dict]
    answers: dict[str, str]          # 条目 id -> met / not_met / insufficient
    quotes: dict[str, str]           # 条目 id -> 应当引用的原句（insufficient 没有）


def make_case(seed: int) -> Case:
    rnd = random.Random(seed)
    lines, answers, quotes = ["# 设备维护规程", rnd.choice(FILLER)], {}, {}
    for item_id, _question, good, bad in TOPICS:
        kind = rnd.choice(["met", "not_met", "insufficient"])
        answers[item_id] = kind
        if kind == "met":
            lines += [f"## {item_id}", good]
            quotes[item_id] = good
        elif kind == "not_met":
            lines += [f"## {item_id}", bad]
            quotes[item_id] = bad
        lines.append(rnd.choice(FILLER))
    checklist = [{"id": item_id, "question": question} for item_id, question, _g, _b in TOPICS]
    return Case("\n".join(lines), checklist, answers, quotes)
