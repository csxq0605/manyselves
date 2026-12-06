"""The company model as sheets of the run record (运行记录).

Laid out by the program from what the run holds: the task (A01), the
sources (A02), the objects and links (A03), the parameters in force (A04),
the confirmations applied (A05), the data gaps and the inferences' state.
"""

from __future__ import annotations

import json
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font

from .preparation import BASES, ROLES, STATUSES

TASK_LABELS = {
    "request": "企业诉求",
    "users": "结果使用者",
    "decisions": "要支持的决策",
    "meters": "对象",
    "period": "期间",
    "depth": "分析深度",
    "constraints": "约束和资源",
    "stop_conditions": "审核与停止条件",
    "focus": "关注点",
    "defined_by": "定义人",
}


def _text(value: Any) -> Any:
    """A cell: numbers and text as they are, anything else as compact text."""

    if value is None or isinstance(value, (int, float, str, bool)):
        return value
    if isinstance(value, dict) and "value" in value and "basis" in value:
        unit = f" {value['unit']}" if value.get("unit") else ""
        return f"{_text(value['value'])}{unit}（{BASES.get(value['basis'], value['basis'])}，{STATUSES.get(value['status'], value['status'])}）"
    if isinstance(value, list) and all(isinstance(entry, (str, int, float)) for entry in value):
        return "、".join(str(entry) for entry in value)
    return json.dumps(value, ensure_ascii=False)


def task_rows(model: dict[str, Any]) -> list[list[Any]]:
    task = model.get("task") or {}
    rows = [[TASK_LABELS.get(key, key), _text(value)] for key, value in task.items() if key in TASK_LABELS and value]
    for pending in task.get("pending", []):
        rows.append([pending, "待定（没人写，不阻塞；结论的适用范围按待定理解）"])
    return rows


SOURCE_HEAD = ["编号", "文件", "用途", "读了的工作表", "没读的工作表", "字节", "SHA-256"]


def source_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [
        [
            entry["source_id"],
            entry["file"],
            _text(entry.get("roles", [])),
            _text(entry.get("sheets_read") or []),
            _text(entry.get("sheets_not_read") or []),
            entry.get("bytes"),
            entry.get("sha256"),
        ]
        for entry in model.get("sources", [])
    ]


OBJECT_HEAD = ["类型", "编号", "内容"]


def object_rows(model: dict[str, Any]) -> list[list[Any]]:
    rows = []
    for kind, entries in (model.get("objects") or {}).items():
        for entry in entries:
            rest = {key: value for key, value in entry.items() if key != "id"}
            rows.append([kind, entry["id"], "；".join(f"{key}：{_text(value)}" for key, value in rest.items() if value not in (None, [], {}))])
    return rows


LINK_HEAD = ["关系", "从", "到", "依据", "状态", "边界", "确认人", "说明"]


def link_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [
        [
            link["type"],
            link["from"],
            link["to"],
            BASES.get(link.get("basis"), link.get("basis")),
            STATUSES.get(link.get("status"), link.get("status")),
            link.get("boundary"),
            link.get("confirmed_by"),
            link.get("note"),
        ]
        for link in model.get("links", [])
    ]


PARAMETER_HEAD = ["编号", "参数", "取值", "单位", "依据", "状态", "来源", "适用的表", "规则", "为什么", "换掉它要什么", "备选", "影响", "问谁"]


def parameter_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [
        [
            entry["id"],
            entry["topic"],
            _text(entry["value"]),
            entry.get("unit"),
            BASES.get(entry["basis"], entry["basis"]),
            STATUSES.get(entry["status"], entry["status"]),
            entry.get("source"),
            _text(entry.get("meters") or []) or "全部",
            entry.get("rule"),
            entry.get("rationale"),
            entry.get("replaces_when"),
            _text(entry.get("alternatives") or []),
            _text(entry.get("affected") or []),
            ROLES.get(entry.get("ask", ""), entry.get("ask")),
        ]
        for entry in model.get("parameters", [])
    ]


GAP_HEAD = ["编号", "缺口", "要问的", "问谁", "影响", "补上以后", "对象"]


def gap_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [
        [gap["id"], gap["what"], gap["question"], gap["ask_label"], _text(gap["affects"]), gap["unlocks"], _text(gap["objects"])]
        for gap in model.get("gaps", [])
    ]


CONFIRMATION_HEAD = ["类型", "对象", "结果", "确认人", "日期", "依据", "用到了哪里"]


def confirmation_rows(model: dict[str, Any]) -> list[list[Any]]:
    record = model.get("confirmations") or {}
    return [
        [
            entry.get("kind_label") or entry.get("kind"),
            entry.get("subject"),
            entry.get("result"),
            entry.get("confirmed_by"),
            entry.get("date"),
            entry.get("basis"),
            "；".join(entry.get("effects", [])),
        ]
        for entry in [*record.get("applied", []), *record.get("unmatched", [])]
    ]


INFERENCE_HEAD = ["编号", "关于", "推断", "依据", "来源", "状态", "确认人"]


def inference_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [
        [entry["id"], entry["topic"], entry["inference"], entry.get("basis_text"), entry.get("origin"), STATUSES.get(entry["status"], entry["status"]), entry.get("confirmed_by")]
        for entry in model.get("inferences", [])
    ]


def model_sheets(model: dict[str, Any] | None) -> list[tuple[str, list[str], list[list[Any]], list[str]]]:
    if not model:
        return []
    sheets: list[tuple[str, list[str], list[list[Any]], list[str]]] = [
        ("任务定义", ["项", "内容"], task_rows(model), ["A01：这次任务的定义。"]),
        ("收件登记", SOURCE_HEAD, source_rows(model), ["A02：冻结在这次运行里的文件。"]),
        ("对象", OBJECT_HEAD, object_rows(model), ["A03：公司模型的对象；每个值带依据和状态。"]),
        ("关联", LINK_HEAD, link_rows(model), ["A03：计量、服务、归属关系；候选的没人确认。"]),
        ("参数", PARAMETER_HEAD, parameter_rows(model), ["A04：程序用到的参数。依据为“约定”的是分析偏好（怎样分析的设定，默认值和来历在默认偏好文件里，改法见“计算口径”页）；依据为“假设”的是现场假设，没人确认过，在现场核实清单里。"]),
        ("人工确认", CONFIRMATION_HEAD, confirmation_rows(model), ["A05：有权的人确认、否定或更正过的事项。"]),
        ("资料缺口", GAP_HEAD, gap_rows(model), ["程序推不出、要现场确认的事。"]),
    ]
    rows = inference_rows(model)
    if rows:
        sheets.append(("推断状态", INFERENCE_HEAD, rows, ["口径推断经确认后的状态。"]))
    return sheets


def add_model_sheets(book: Workbook, model: dict[str, Any] | None) -> None:
    for title, head, rows, notes in model_sheets(model):
        sheet = book.create_sheet(title)
        for note in notes:
            sheet.append([note])
        sheet.append(head)
        for cell in sheet[sheet.max_row]:
            cell.font = Font(bold=True)
        for row in rows:
            sheet.append(row)


__all__ = [
    "add_model_sheets",
    "model_sheets",
]
