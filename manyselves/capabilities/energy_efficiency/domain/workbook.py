"""The run record (运行记录) of energy-candidates, and the headers the diagnosis's choice table shares.

The run record is what the program read and computed, for whoever wants to
check it before the diagnosis; nothing in it is a model's judgment:

- 程序差额: every difference the lenses computed, the excess under each level
  of reference, and whether it is large enough (P36, or named in P67);
- 覆盖: per meter, the energy the lenses looked at once, twice or not at all;
- 特征档案: the feature records (KB steps 1 and 2);
- 饱和: the lenses in the order they add the most, and their independent
  discoveries;
- 对象属性: the objects' attributes the drafter took from the survey, and the
  ones refused;
- 待标定门槛: the numbers used at their default that still wait for
  calibration;
- the company model's sheets (``model_sheets``).

The preferences in force are written beside it (分析偏好.xlsx).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

from .foundation import load_model
from .ledger import Ledger, compose, system_of
from .lenses import LENSES
from .model_sheets import add_model_sheets
from .preparation import PARAMETERS, PREFERENCES_BOOK, write_preferences_book
from .store import DATA_DIR, SiteData, read_json, run_dir

DECISION_LABELS = {"keep": "保留", "drop": "不保留", "needs_data": "需补资料"}
LABEL_DECISIONS = {label: decision for decision, label in DECISION_LABELS.items()}
ID_HEADER = "编号"
CODE_HEADER = "核对码"
CHOICE_HEADER = "取舍"
NOTE_HEADER = "理由"
THRESHOLDS_NOTE = (
    "这一页列出这次按默认值用了的待标定、待确认的数（偏好文件里 calibration 写的状态）。知识库要求门槛按项目标定："
    "“暂不具备数值依据的参数标‘待标定’，写明标定测点与方法”（2285）；“阈值由历史、工艺和试验标定，不能将案例P25、2%/5%或某小时数直接迁移”（2376）；"
    "“没有通用项目阈值时默认无预设”（763）。这些数只用来定位、排序和组织，不判掉行（2026-11-30）。"
    "默认参照取 P25（P24、P28）是程序设定：知识库 1924 不主张固定“最小值优先”或默认 P25/P10，参照应按样本资格和可比域选；各档参照都列在“程序差额”页，诊断选择表里人可以换。"
    "要改哪个数，写进分析偏好（preferences.yaml 或 分析偏好.xlsx），在同一运行编号上续跑。"
)


# Texts ---------------------------------------------------------------------------


def levels_text(item: dict[str, Any]) -> str:
    return "；".join(
        f"{'【默认】' if level['label'] == item['default_level'] else ''}{level['label']}：{level['reference']} → {level['excess_kwh']:,.0f} kWh"
        for level in item["levels"]
    )


# Workbook --------------------------------------------------------------------------


def _cell(value: Any) -> Any:
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    if isinstance(value, (list, dict)):
        return ILLEGAL_CHARACTERS_RE.sub("", str(value))
    return value


def _table_sheet(book: Workbook, title: str, notes: list[str], head: list[str], rows: list[list[Any]]) -> None:
    sheet = book.create_sheet(title)
    for note in notes:
        sheet.append([note])
    sheet.append(head)
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append([_cell(value) for value in row])


def _feature_text(record: dict[str, Any], unit: str) -> str:
    if record["feature"] == "1.4.2":
        return f"每天 {record['slope_per_day']:+g} {unit}"
    return f"高出段外中位 {record['shift']:g} {unit}（段外中位 {record['reference']:g}，段内 P10–P90 {record['range'][0]:g}–{record['range'][1]:g}）"


def _feature_sheet(book: Workbook, features: dict[str, Any]) -> None:
    """The feature records (KB steps 1 and 2): every object, every feature computed, whether it stands out and why it is or is not a row."""

    if not features:
        return
    rows = []
    for entry in features.get("objects", []):
        records = entry.get("records")
        environment = entry.get("environment")
        if environment:
            rows.append(
                [
                    entry["meter"], entry["name"], entry["role"], entry["series"], environment["code"], environment["name"], environment["status"], "", "", "",
                    "缺：" + "；".join(environment["missing"]), "", "", "", "", environment["why"],
                ]
            )
        if not records:
            for code, status in (entry.get("cells") or {}).items():
                rows.append([entry["meter"], entry["name"], entry["role"], entry["series"], code, features["features"][code]["name"], status, "", "", "", "", "", "", "", "", ""])
            continue
        for record in records:
            rows.append(
                [
                    entry["meter"], entry["name"], entry["role"], entry["series"], record["feature"], features["features"][record["feature"]]["name"], record["kind"],
                    record["first"], record["last"], record["samples"], _feature_text(record, entry.get("unit", "")), record["excess_kwh"], record["identifiable_kwh"],
                    record["share_as_large_in_noise"], "是" if record["stands_out"] else "否", record.get("row") or record.get("why_no_row", ""),
                ]
            )
        lower = entry.get("lower")
        if lower:
            rows.append(
                [
                    entry["meter"], entry["name"], entry["role"], entry["series"], "", "低于其余时段（只描述）", lower["direction"], lower["first"], lower["last"], lower["samples"],
                    f"{lower['shift']:g} {entry.get('unit', '')}", "", "", lower["share_as_large_in_noise"], "是" if lower["stands_out"] else "否", "低于其余时段的一段不成行：可以拿来当参照写规格",
                ]
            )
    elsewhere = "；".join(f"{code} {item['name']}：{item['where']}" for code, item in (features.get("elsewhere") or {}).items())
    _table_sheet(
        book,
        "特征档案",
        [
            features.get("what", ""),
            "序列：" + "；".join(f"{kind} {text}" for kind, text in (features.get("series") or {}).items()),
            "方法：" + "；".join(f"{kind}：{text}" for kind, text in (features.get("method") or {}).items()),
            "其他运行特征在哪看：" + elsewhere,
            "1.3.1 环境耦合：每个对象都记一行（程序不按表名判断哪些受天气影响）；输入里没有天气、介质、室内服务条件的数据时写“未知”和缺什么，模型判断时把天气、实际服务需求、控制和计量列为竞争解释并写最小补证",
        ],
        ["表", "表名", "对象", "序列", "特征", "特征名", "形态", "起", "止", "样本数", "幅度", "超出 kWh（段外中位）", "可识别误差 kWh", "噪声给出同样大的比例", "分得出", "行或不成行的原因"],
        rows,
    )


def _text_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "、".join(str(part) for part in value) or "（空）"
    if isinstance(value, bool):
        return "是" if value else "否"
    return f"{value:g}" if isinstance(value, float) else str(value)


RECORD_BOOK = "运行记录.xlsx"


def _difference_rows(ledger: Ledger) -> list[list[Any]]:
    """Every difference the lenses computed, by system and size: the program's numbers, nothing a model said."""

    grid, large = ledger.grid, set(ledger.must_answer)
    rows = []
    for difference in sorted(ledger.differences, key=lambda entry: (system_of(ledger.grid, entry.meter), -entry.excess, entry.id)):
        levels = {"levels": difference.levels, "default_level": difference.default}
        rows.append(
            [
                difference.id, f"{difference.lens} {LENSES.get(difference.lens, (difference.lens, ''))[0]}", system_of(grid, difference.meter),
                difference.meter, grid.names.get(difference.meter, ""), difference.title, difference.selection, difference.default,
                round(difference.excess, 1), levels_text(levels), "是" if difference.in_union else "否", "是" if difference.id in large else "",
            ]
        )
    return rows


def write_record(workspace: Path, run_id: str, assumption_errors: Mapping[str, Any]) -> dict[str, Any]:
    """Write the run record and the preferences of a candidates run; what the run found, in counts."""

    site = SiteData(workspace, run_id)
    ledger = compose(site)
    book = Workbook()
    book.remove(book.active)
    _table_sheet(
        book,
        "程序差额",
        [
            "程序按各视角算出的“实际 − 参照”，每个视角在每块表上一条。差额本身不是损耗项：诊断按业务问题看这些差额，留哪些由人在诊断选择表里定。"
            "默认参照下不低于定位线 P36（只看绝对电量），或人在 P67 点名的，标“够大”。"
        ],
        ["编号", "视角", "系统", "表", "表名", "说明", "时段", "默认参照", "默认参照下超出 kWh", "各档参照与超出", "进合计", "够大"],
        _difference_rows(ledger),
    )
    _table_sheet(
        book,
        "覆盖",
        ["每块表的电：多少被视角看过（看过一次、两次以上、没看过），以及程序差额（同一格只算一次）。"],
        ["表", "表名", "系统", "全期电量 kWh", "数据覆盖率", "看过的视角", "看过 kWh", "看过两次以上 kWh", "没看过 kWh", "程序差额 kWh"],
        [
            [
                row["meter"], row["name"], row["system"], row["energy_kwh"], row["data_coverage"], "、".join(row["lenses"]),
                row["examined_kwh"], row["examined_twice_kwh"], row["not_examined_kwh"], row["differences_kwh"],
            ]
            for row in ledger.coverage
        ],
    )
    _feature_sheet(book, ledger.lens_run.notes.get("features") or {})
    saturation = ledger.saturation
    _table_sheet(
        book,
        "饱和",
        [f"视角按新增的超出贪心加入；独立发现是只有这一个视角在那片（{saturation['slice']}，超出不少于当天电量 × P41 {saturation['min_share']:g}）有发现。"],
        ["项", "视角", "名称", "新增 kWh", "累计 kWh", "有发现的片", "独立发现"],
        [["按新增电量加入", entry["lens"], entry["name"], entry["added_kwh"], entry["total_kwh"], "", ""] for entry in saturation["order"]]
        + [
            ["独立发现", entry["lens"], entry["name"], "", "", entry["slices"], f"{entry['independent_slices']} 片 / {entry['independent_kwh']} kWh"]
            for entry in saturation["discovery"]
        ],
    )
    path = site.path("assumptions.json")
    saved = read_json(path) if path.is_file() else {}
    _table_sheet(
        book,
        "对象属性",
        ["模型从问卷原话里摘的对象属性（O…）。程序只核对原话在那一行的回答里、值在原话里、表存在；退回一次仍不对的不收，列在后面。收下的也未经人确认。"],
        ["结果", "编号", "表", "属性", "值", "问卷行", "原话", "不收的原因"],
        [["收下", entry["id"], "、".join(entry["meters"]), entry["attribute"], entry["value"], entry["ref"], entry["quote"], ""] for entry in saved.get("objects", [])]
        + [
            ["不收", "", "、".join(entry.get("meters", [])), entry.get("attribute", ""), entry.get("value", ""), entry.get("ref", ""), entry.get("quote", ""), entry.get("why", "")]
            for entry in saved.get("objects_refused", [])
        ],
    )
    params = ledger.params
    _table_sheet(
        book,
        "待标定门槛",
        [THRESHOLDS_NOTE],
        ["编号", "是什么", "这次的值", "单位", "状态", "来历"],
        [
            [spec.id, spec.topic, _text_value(params.value(spec.key)), spec.unit or "", params.entry(spec.key).calibration_label(), params.entry(spec.key).source]
            for spec in sorted(PARAMETERS, key=lambda spec: spec.id)
            if params.entry(spec.key).calibration_label() in ("待标定", "待确认")
        ],
    )
    add_model_sheets(book, load_model(site))
    for name in book.sheetnames:
        for row in book[name].iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    cell.value = ILLEGAL_CHARACTERS_RE.sub("", cell.value)
    data_dir = run_dir(workspace, run_id) / DATA_DIR
    book.save(data_dir / RECORD_BOOK)
    paths = [data_dir / RECORD_BOOK, write_preferences_book(site.parameter_set(), data_dir / PREFERENCES_BOOK)]
    files = [path.resolve().relative_to(Path(workspace).resolve()).as_posix() for path in paths]
    period = site.period()
    return {
        "run_id": run_id,
        "site": site.manifest.site.name,
        "period": {"start": period[0].isoformat(sep=" "), "end": period[1].isoformat(sep=" ")},
        "counts": {
            "meters": len(ledger.grid.meters),
            "differences": len(ledger.differences),
            "differences_large": len(ledger.must_answer),
            "assumptions_drafted": sum(1 for entry in site.assumptions() if entry.get("origin") == "drafted"),
            "drafting_failed": bool(assumption_errors),
        },
        "files": files,
        "output_artifacts": [{"path": path} for path in files],
    }


__all__ = [
    "CHOICE_HEADER",
    "CODE_HEADER",
    "DECISION_LABELS",
    "ID_HEADER",
    "LABEL_DECISIONS",
    "NOTE_HEADER",
    "RECORD_BOOK",
    "THRESHOLDS_NOTE",
    "levels_text",
    "write_record",
]
