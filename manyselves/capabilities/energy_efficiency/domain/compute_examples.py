"""The compute tool's instructions: the operator catalog and four chains of other plants' experts (2026-12-02).

The chains come from appendix C of the knowledge base, groups HB and ZQ:
two other plants.  The group BS comes from the very expert report the
Hangji runs are scored against, so none of it is shown to a model while
Hangji is the test.  The chains only show how operators combine; every
object, number and clock time in them is a placeholder the model replaces
and gives the source of.  They are chosen to cover the operator families
once each (shift and tariff cost with constraints; the ordered split of a
product; windows by threshold and by rule, and their difference; a ratio
of two meters and its spread).  Two of them (HB-07, HB-04) are also the
kind of computation two Hangji items need: a Hangji score after this is
not clean evidence that the model searches by itself; the made-up second
plant is the check of that.  ``write_tool_file`` rewrites
``tools/energy-compute.yaml``; a test checks the file says the same.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from .compute import catalog_text

PACK = Path(__file__).resolve().parents[1]

EXAMPLES = [
    (
        "知识库附录 C HB-07“整炉平移错峰：全曲线净收益”（另一家厂），改成按批：一台机的每批整批平移几个候选钟点，平移前后按本次电价计价相减；平移后落进休息日的另列",
        {
            "purpose": "<机台> 每批整批平移开工能省多少电度电费、哪几批平移后落进休息日",
            "steps": [
                {"id": "s1", "op": "batches", "params": {"machines": ["<机台>"]}},
                {"id": "s2", "op": "meter", "params": {"meters": ["<这台机的表>"]}},
                {"id": "s3", "op": "cut", "use": {"series": "s2", "windows": "s1"}},
                {"id": "s4", "op": "OP024", "use": {"energy": "s3"}, "params": {"by": ["entity"]}},
                {"id": "s5", "op": "OP006", "use": {"series": "s3"}, "params": {"hours": [-12, -6, 6, 12]}, "why": "候选偏移量是自己定的搜索范围，不是现场能执行的排程"},
                {"id": "s6", "op": "OP024", "use": {"energy": "s5"}, "params": {"by": ["entity", "offset_h"]}},
                {"id": "s7", "op": "OP014", "use": {"left": "s6", "right": "s4"}, "params": {"on": ["entity"], "left_column": "cost", "right_column": "cost", "name": "cost_change"}},
                {"id": "s8", "op": "OP010", "use": {"values": "s7"}, "params": {"column": "cost_change", "k": 1, "descending": False, "by": ["entity"]}},
                {"id": "s9", "op": "OP006", "use": {"windows": "s1"}, "params": {"hours": [-12, -6, 6, 12]}},
                {"id": "s10", "op": "OP026", "params": {"day_status": "REST"}},
                {"id": "s11", "op": "OP004", "use": {"left": "s9", "right": "s10"}, "params": {"operation": "intersect"}},
            ],
            "show": ["s8", "s11"],
        },
    ),
    (
        "知识库附录 C HB-04“阶段超时电量与超功率电量分解”（另一家厂）的思路：单耗 = 平均功率 × 时长 ÷ 数量，和同组单耗最低的一批比，按“功率→时长→数量”的顺序逐个替换，拆出每个因子各占多少（每单位；写 scale 就乘成 kWh）",
        {
            "purpose": "<机台> 每批比同组最好的一批多用的电，功率、时长、数量各占多少",
            "steps": [
                {"id": "s1", "op": "batches", "params": {"machines": ["<机台>"], "usable_only": True}},
                {"id": "s2", "op": "OP010", "use": {"values": "s1"}, "params": {"column": "kwh_per_unit", "k": 1, "descending": False, "by": ["group_key"]}},
                {"id": "s3", "op": "join", "use": {"left": "s1", "right": "s2"}, "params": {"on": ["group_key"], "columns": ["avg_kw", "hours", "quantity"]}},
                {
                    "id": "s4",
                    "op": "OP017",
                    "use": {"factors": "s3"},
                    "params": {
                        "factors": [
                            {"name": "功率", "base": "avg_kw_right", "current": "avg_kw"},
                            {"name": "时长", "base": "hours_right", "current": "hours"},
                            {"name": "数量", "base": "quantity_right", "current": "quantity", "inverse": True},
                        ],
                        "scale": "quantity",
                    },
                },
            ],
            "show": ["s4"],
        },
    ),
    (
        "知识库附录 C HB-17“食堂空调按服务时间窗计量”（另一家厂）：设备实际开着的时段去掉该服务的时段，剩下的按天汇总电量",
        {
            "purpose": "<表> 在服务时段以外开着的时段和电量",
            "steps": [
                {"id": "s1", "op": "meter", "params": {"meters": ["<表>"]}},
                {"id": "s2", "op": "OP005", "use": {"series": "s1"}, "params": {"above_kw": 5, "min_hours": 0.5}, "why": "5 kW 是看这块表停着时的功率定的开机门槛，写清凭哪段数"},
                {"id": "s3", "op": "OP026", "params": {"clock": "07:00-19:00", "weekdays": [1, 2, 3, 4, 5]}, "why": "服务时段出自问卷哪一行"},
                {"id": "s4", "op": "OP004", "use": {"left": "s2", "right": "s3"}, "params": {"operation": "difference"}},
                {"id": "s5", "op": "OP007", "use": {"series": "s1", "windows": "s4"}, "params": {"by": ["date"]}},
            ],
            "show": ["s5"],
        },
    ),
    (
        "知识库附录 C ZQ11“冷水机水泵与主机电量比”（另一家厂）：两块表逐日电量之比和它的离散",
        {
            "purpose": "<水泵表> 和 <主机表> 逐日电量比是否稳定",
            "steps": [
                {"id": "s1", "op": "meter", "params": {"meters": ["<水泵表>", "<主机表>"]}},
                {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["meter", "date"]}},
                {"id": "s3", "op": "filter", "use": {"values": "s2"}, "params": {"where": [{"column": "meter", "op": "eq", "value": "<水泵表>"}]}},
                {"id": "s4", "op": "filter", "use": {"values": "s2"}, "params": {"where": [{"column": "meter", "op": "eq", "value": "<主机表>"}]}},
                {"id": "s5", "op": "OP015", "use": {"numerator": "s3", "denominator": "s4"}, "params": {"on": ["date"], "left_column": "kwh", "right_column": "kwh", "name": "pump_share"}},
                {"id": "s6", "op": "OP009", "use": {"values": "s5"}, "params": {"column": "pump_share"}},
            ],
            "show": ["s5", "s6"],
        },
    ),
]

TEXT = [
    "run_id、key 照抄 input。底稿的比法和 energy-run-test 的检验都算不出来、但要回答这一题（或者你想到值得算的事）时，用这个工具自己组一条计算链：steps 按顺序写，每一步选一个算子（op），用 use 接前面的步（端口 → 步号），params 写参数，why 写参数从哪来（问卷哪行、知识库哪节、底稿哪条、还是你自己定的搜索范围）。程序先检查整条链（算子、端口、类型、参数），没过的回 diagnostics，写明哪一步、哪个字段、要什么；前 3 次没过不占额度，照着改了再交。过了就在本次运行的冻结数据上算，show 里的步（最多 3 个，不写就是最后一步）每步先回合计、再回最多 60 行（合计只加电量、电费、小时、数量这类量；均值、比值、分位、每单位的分量和读表的列在 not_totalled 里不加，要加用 OP009 的 sum）。整张回执最多约 6000 字，行多了只给前几行（rows_note 写着），合计照样按全部行：要的是合计就 show 汇总那一步，别 show 几十行的明细。每次执行都占本题额度一次。返回的 receipt（R1、R2…）可以引，写数时照抄回执里的。",
    "算子只是通用的算法，不带任何厂的对象和门槛：表编号、机台、钟点、门槛、偏移量都要你写，并在 why 里写来历。算出来的是你自己拟的口径，不是已确认的损耗：写进结论时说清用的什么参照、还有什么没排除，最后由人选。",
    "数据有三种：series（每块表每个时段的电量）、windows（时间窗，每个窗一个 entity，带字段）、table（表）；一个数就是一行的表。批次窗的字段有 machine、meter、product、group_key、quantity、kwh、hours、avg_kw、kwh_per_unit、prep_hours、prep_kwh、process_kwh、stop_hours、off_hours、文件行号；读表（records）每行也有“文件行号”，可以按它接到批次上。",
    "算子：",
    "<<CATALOG>>",
    "范例（都出自别的厂的专家计算链，只示范怎么组合；尖括号里换成这次的对象，数字和钟点换成有来历的）：",
]


def instructions() -> str:
    lines = [catalog_text() if line == "<<CATALOG>>" else line for line in TEXT]
    for number, (source, chain) in enumerate(EXAMPLES, start=1):
        lines.append(f"{number}. {source}：{json.dumps(chain, ensure_ascii=False)}")
    return "\n".join(lines)


def write_tool_file() -> None:
    doc = {
        "id": "energy-compute",
        "version": "0.1.0",
        "description": "While investigating a question: write a short chain of the knowledge base's generic operators (windows, shifting, grouping, tariff cost, quantiles, differences, ratios, the ordered split of a product's difference, constraints) on the run's data; the program checks it, runs it and returns a receipt",
        "instructions": instructions(),
        "implementation": "capability:energy-efficiency:energy-compute",
        "input_contract": "energy-compute-request",
        "output_contract": "energy-tool-receipt",
        "side_effect": "pure_read",
        "parallel_safe": False,
        "reuse_result": False,
        "model_visible": True,
    }
    (PACK / "tools/energy-compute.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=100000), encoding="utf-8")
    (PACK / "contracts/energy-compute-request.yaml").write_text(
        "id: energy-compute-request\nversion: 0.1.0\ndescription: A chain of the knowledge base's generic operators on the run's data, while investigating a question\nadapter: pydantic\nmodel: manyselves.capabilities.energy_efficiency.domain.compute:ComputeRequest\n",
        encoding="utf-8",
    )



EXCLUDED_GROUPS = ("BS-",)  # appendix C chains drawn from the Hangji expert report itself


# The stateless compute Tool (energy-compute-chain, 2026-12-03) ------------------------------------------
NEW_NAMES = {
    "energy-read-data": "energy-meter-reading",
    "energy-run-test": "energy-registered-test",
    "energy-read-records": "energy-source-records",
    "energy-compute": "energy-compute-chain",
}
_OLD_NAME = re.compile(r"energy-(?:read-data|run-test|read-records|compute)(?![-\w])")


def renamed(text: str) -> str:
    """The judging Tools' names in a text, as the stateless Tools the diagnosis calls are named."""

    return _OLD_NAME.sub(lambda found: NEW_NAMES[found.group(0)], text)


def chain_instructions() -> str:
    """What the model reads about energy-compute-chain: the same as energy-compute, without copying the run and the key."""

    return renamed(instructions()).removeprefix("run_id、key 照抄 input。")
