"""The preparation inputs of a run, following EveryMe's A01–A05.

- A01 业务任务定义 ``task.yaml``: what the business asks, who uses the
  result, which decisions it should support, the objects and period, how
  deep to look, the constraints, and when to stop.  Anything not written is
  listed as 待定; nothing blocks on it.
- A02 收件与来源登记: every frozen file gets a source id, its role, its hash
  and the sheets that were read (``source_register``).
- A03 解析与对象登记: ``manifest.yaml`` says how to read the files; the
  program turns them into the company model (``company_model``).
- A04 分析偏好与现场假设: ``preferences.yaml`` (or ``分析偏好.xlsx``;
  the older name ``parameters.yaml`` still reads) holds values a person set,
  each with its source.  An analysis preference not set takes its value from
  the default file ``preferences_default.yaml`` beside this module, which
  says where each value came from; preferences are choices, not facts, and
  never go to the site checklist.  A site assumption not confirmed stays
  ASSUMED and goes to the site checklist.  Nothing blocks the run.
- A05 关键归属及可比条件确认 ``confirmations.yaml``: what a person with the
  right confirmed or rejected: which machines a meter measures, what a
  utility serves, tariff bindings, comparable groups, calendar days,
  parameters, inferences.  The program and the model only propose; a link
  stays CANDIDATE until a confirmation says otherwise.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .inputs import (
    MANIFEST_NAME,
    InputFormatError,
    Manifest,
    TableSource,
    TariffFileSpec,
    TreeJsonSpec,
    file_sha256,
)

Day = date  # a field of Confirmation is named ``date``
TASK_NAME = "task.yaml"
PARAMETERS_NAME = "parameters.yaml"
PREFERENCES_NAME = "preferences.yaml"
PREFERENCES_BOOK = "分析偏好.xlsx"
CONFIRMATIONS_NAME = "confirmations.yaml"
PREPARATION_NAMES = (TASK_NAME, PREFERENCES_NAME, PREFERENCES_BOOK, PARAMETERS_NAME, CONFIRMATIONS_NAME)
DEFAULT_PREFERENCES = Path(__file__).with_name("preferences_default.yaml")

# How a value came about (EveryMe 能效公司模型扩充定义 §2, with USER_CONFIRMED from its r5 task).
BASES: dict[str, str] = {
    "MEASURED": "量测",
    "REGISTERED": "登记（人在资料或参数文件里写的）",
    "DERIVED": "程序派生",
    "SOURCE_REPORTED": "现场答复",
    "USER_CONFIRMED": "有权人员确认",
    "CONVENTION": "分析偏好的默认值或工作约定（默认文件里写了来历）",
    "ASSUMED": "登记假设",
}
# Where a default value stands (2026-11-30): the knowledge base wants every threshold calibrated for the project
# (知识库 2285: 暂不具备数值依据的参数标“待标定”; 2376: 不能将案例P25、2%/5%……直接迁移; 827: 参数逐项给来源).
CALIBRATIONS: dict[str, str] = {
    "待标定": "程序设定的数，没有本项目依据，要按历史、工艺和试验标定（知识库 2285、2376）",
    "待确认": "沿用别的站点的配置，没经本项目确认（知识库 15）",
    "用户定": "用户定的",
    "组织": "怎样组织分析的设定（轮数、分段、额度），不影响结论",
    "结构": "结构选项或人填的规则，没有数值门槛",
}
STATUSES: dict[str, str] = {
    "CONFIRMED": "已确认",
    "PARTIAL": "部分确认",
    "CANDIDATE": "候选，待确认",
    "ASSUMED": "按假设",
    "CONFLICT": "有冲突",
    "REJECTED": "已被否定",
}

# Who to ask: a fixed set, chosen by the program from structured kinds.
ROLES: dict[str, str] = {
    "metering": "计量/电气负责人",
    "production": "生产计划/调度",
    "process": "工艺负责人",
    "equipment": "设备/公辅负责人",
    "energy_finance": "能源管理/电费经办",
    "data": "数据/系统管理员",
}
Role = Literal["metering", "production", "process", "equipment", "energy_finance", "data"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# A01 ---------------------------------------------------------------------------


class TaskPeriod(_Strict):
    start: datetime
    end: datetime

    @model_validator(mode="after")
    def ordered(self) -> "TaskPeriod":
        if self.start.tzinfo or self.end.tzinfo:
            raise ValueError("the task period is site local time without a time zone")
        if self.end <= self.start:
            raise ValueError("the task period ends before it starts")
        return self


class TaskDefinition(_Strict):
    """A01 业务任务定义. Every field may be left out; what is missing is listed as 待定."""

    request: str | None = Field(default=None, description="企业诉求：想解决什么问题")
    users: list[str] = Field(default_factory=list, description="结果给谁用")
    decisions: list[str] = Field(default_factory=list, description="要支持哪些决策")
    meters: list[str] = Field(default_factory=list, description="只看这些表（表编号）；不写时看全部")
    period: TaskPeriod | None = Field(default=None, description="只看这段时间（站点本地时间）")
    depth: str | None = Field(default=None, description="分析深度，例如“先筛一遍”“逐条到现场核实”")
    constraints: list[str] = Field(default_factory=list, description="约束和资源：不能停的设备、预算、现场能配合的时间等")
    stop_conditions: list[str] = Field(default_factory=list, description="审核与停止条件：什么情况下这一轮可以收")
    focus: str | None = Field(default=None, max_length=500, description="关注点，只作为给模型的提示")
    defined_by: str | None = Field(default=None, description="写这份任务说明的人")

    def pending(self) -> list[str]:
        """The parts of the task nobody wrote: listed as 待定."""

        labels = {
            "request": "企业诉求",
            "users": "结果使用者",
            "decisions": "要支持的决策",
            "depth": "分析深度",
            "constraints": "约束和资源",
            "stop_conditions": "审核与停止条件",
        }
        return [label for key, label in labels.items() if not getattr(self, key)]


# A04 ---------------------------------------------------------------------------
#
# Two kinds of values the program needs and nobody may have given:
#
# - 分析偏好 (``nature="preference"``): how the analysis is set up - where a
#   power band starts, which quantiles serve as references, how much shared
#   energy makes two factors one group.  They are choices, not facts about
#   the site, so they never go to the site checklist.  When a person did not
#   set one, its value comes from the default file next to this module
#   (``preferences_default.yaml``), which says where each value came from;
#   nothing is hidden in the code.
# - 现场假设 (``nature="site"``): what the program has to take about the site
#   when nobody told it (meters not nested, an unmapped meter serves every
#   machine).  They stay ASSUMED and go to the site checklist.


@dataclass(frozen=True)
class ParameterSpec:
    """One value the program uses, with what it is and what would replace it."""

    id: str
    key: str
    topic: str
    unit: str | None
    rule: str
    replaces_when: str
    affected: tuple[str, ...]
    nature: Literal["preference", "site"] = "preference"
    default: Any = None  # site assumptions only; preferences take theirs from the default file
    rationale: str = ""
    alternatives: tuple[Any, ...] = ()
    per_meter: bool = False
    ask: Role = "production"
    kind: Literal["number", "bool", "columns", "numbers", "rules"] = "number"
    bounds: tuple[float, float] | None = None


PARAMETERS: tuple[ParameterSpec, ...] = tuple(
    ParameterSpec(
        **{
            **row,
            "affected": tuple(row["affected"]),
            "alternatives": tuple(row.get("alternatives", ())),
            "bounds": tuple(row["bounds"]) if row.get("bounds") is not None else None,
        }
    )
    for row in yaml.safe_load(
        (Path(__file__).with_name("parameters_spec.yaml")).read_text(encoding="utf-8")
    )
)
# Preferences no longer used: a preferences file that still names them is read without them.
RETIRED_PREFERENCES = {
    "reference_quantiles": "P12（因子展开时的参照分位，2026-11-25 起不用）",
    # Read only by the card track (looks, residual rounds, judging), gone on 2026-12-06.
    "residual_rounds": "P33（补找剩余最多几轮，2026-12-06 起不用）",
    "residual_stop_share": "P34（补找什么时候停，2026-12-06 起不用）",
    "judge_chunk_rows": "P50（判断一段最多几行，2026-12-06 起不用）",
    "judge_tool_calls": "P54（判断时每件事取数和检验的额度，2026-12-06 起不用）",
}
PREFERENCES = tuple(spec for spec in PARAMETERS if spec.nature == "preference")
PARAMETER_BY_KEY = {spec.key: spec for spec in PARAMETERS}
PARAMETER_BY_ID = {spec.id: spec for spec in PARAMETERS}


class ParameterValue(_Strict):
    value: Any
    source: str = Field(min_length=1, description="来源或审核依据，例如“设备科 2026-11 给的铭牌功率”")
    reviewed_by: str | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    meters: list[str] = Field(default_factory=list, description="只对这些表（只有按表的参数可以写）")


class Parameters(_Strict):
    """A04 参数与事件规则: values a person set, each with its source."""

    version: str | None = None
    values: dict[str, ParameterValue | list[ParameterValue]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def known(self) -> "Parameters":
        for key in [key for key in self.values if key in RETIRED_PREFERENCES]:
            del self.values[key]
        for key, entries in self.values.items():
            spec = PARAMETER_BY_KEY.get(key)
            if spec is None:
                raise ValueError(f"unknown parameter {key!r}; the parameters are {sorted(PARAMETER_BY_KEY)}")
            for entry in entries if isinstance(entries, list) else [entries]:
                if entry.meters and not spec.per_meter:
                    raise ValueError(f"parameter {key} applies to the whole site; it takes no meters")
                _check_value(spec, entry.value)
        return self

    def entries(self, key: str) -> list[ParameterValue]:
        value = self.values.get(key)
        if value is None:
            return []
        return value if isinstance(value, list) else [value]


def _check_value(spec: ParameterSpec, value: Any) -> None:
    if spec.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"parameter {spec.key} is true or false")
        return
    if spec.kind == "columns":
        if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
            raise ValueError(f"parameter {spec.key} is a list of production record columns")
        return
    if spec.kind == "rules":
        # P39 holds reference specs and P40 residual specs, as the register's
        # 规格 sheet writes them (without a kind); the lens step reads each one.
        if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
            raise ValueError(f"parameter {spec.key} is a list of specs (one mapping each)")
        return
    if spec.kind == "numbers":
        if not isinstance(value, list) or not value:
            raise ValueError(f"parameter {spec.key} is a list of numbers")
        for item in value:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError(f"parameter {spec.key} is a list of numbers")
            if spec.bounds and not spec.bounds[0] <= float(item) <= spec.bounds[1]:
                raise ValueError(f"parameter {spec.key}: every number must be within {spec.bounds}")
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"parameter {spec.key} is a number")
    if spec.bounds and not spec.bounds[0] <= float(value) <= spec.bounds[1]:
        raise ValueError(f"parameter {spec.key} must be within {spec.bounds}")


# A05 ---------------------------------------------------------------------------

ConfirmationKind = Literal[
    "meter_asset",
    "service",
    "tariff_binding",
    "peer_group",
    "calendar",
    "parameter",
    "assumption",
    "commissioning",
    "meter_topology",
]
CONFIRMATION_KINDS: dict[str, str] = {
    "meter_asset": "表计量哪些机台或设备",
    "service": "公辅服务哪些机台",
    "tariff_binding": "表的电价绑定",
    "peer_group": "可比组",
    "calendar": "某天是开工日还是休息日",
    "parameter": "参数取值",
    "assumption": "口径推断或现场假设成不成立",
    "commissioning": "机台或表是否投用",
    "meter_topology": "表的上下级",
}


class Confirmation(_Strict):
    """One thing a person with the right confirmed, rejected or corrected (A05)."""

    kind: ConfirmationKind
    subject: str = Field(min_length=1, description="确认的对象：表编号、机台、组名、日期、参数名或推断编号")
    result: Literal["confirmed", "rejected", "corrected"] = "confirmed"
    confirmed_by: str = Field(min_length=1, description="有权确认的人")
    date: Day | None = None
    basis: str = Field(min_length=1, description="依据：看了什么、问了谁")
    note: str | None = None
    assets: list[str] = Field(default_factory=list, description="meter_asset：这块表计的机台或设备")
    boundary: str | None = Field(default=None, description="meter_asset：计量边界：这块表含哪些设备或支路")
    serves: list[str] = Field(default_factory=list, description="service：服务的机台；全部机台写 ALL")
    minimum_kw: float | None = Field(default=None, ge=0, description="service：停产时的必要最低服务功率（kW）")
    plan: str | None = Field(default=None, description="tariff_binding：电价方案编号")
    machines: list[str] = Field(default_factory=list, description="peer_group：组内可比的机台")
    day_status: Literal["OPERATING", "REST"] | None = Field(default=None, description="calendar：开工日或休息日")
    value: Any = Field(default=None, description="parameter：参数值")
    commissioned: bool | None = Field(default=None, description="commissioning：是否投用")
    children: list[str] = Field(default_factory=list, description="meter_topology：下级表")

    @model_validator(mode="after")
    def fields_of_kind(self) -> "Confirmation":
        need = {
            "service": ("serves", bool(self.serves) or self.minimum_kw is not None),
            "tariff_binding": ("plan", bool(self.plan)),
            "calendar": ("day_status", self.day_status is not None),
            "parameter": ("value", self.value is not None),
            "commissioning": ("commissioned", self.commissioned is not None),
            "meter_topology": ("children", bool(self.children)),
        }
        if self.kind in need and self.result != "rejected":
            name, present = need[self.kind]
            if not present:
                raise ValueError(f"a {self.kind} confirmation needs {name}")
        if self.kind == "parameter":
            spec = PARAMETER_BY_KEY.get(self.subject)
            if spec is None:
                raise ValueError(f"unknown parameter {self.subject!r}")
            if self.result != "rejected":
                _check_value(spec, self.value)
        if self.kind == "calendar":
            _day_range(self.subject)
        return self


def _day_range(subject: str) -> tuple[date, date]:
    """``2026-07-05`` or ``2026-07-05/2026-07-07`` (both days included)."""

    first, _, last = subject.partition("/")
    try:
        start = date.fromisoformat(first.strip())
        end = date.fromisoformat(last.strip()) if last else start
    except ValueError as exc:
        raise ValueError(f"a calendar confirmation's subject is a date or date/date, not {subject!r}") from exc
    if end < start:
        raise ValueError(f"calendar range {subject!r} ends before it starts")
    return start, end


def day_range(subject: str) -> tuple[date, date]:
    return _day_range(subject)


class Confirmations(_Strict):
    confirmations: list[Confirmation] = Field(default_factory=list)


# Loading -----------------------------------------------------------------------


def _load(folder: Path, name: str, model: type[BaseModel]) -> Any:
    path = Path(folder) / name
    if not path.is_file():
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise InputFormatError(f"{name} cannot be read: {exc}") from exc
    try:
        return model.model_validate(data or {})
    except (ValidationError, ValueError) as exc:
        raise InputFormatError(f"{name} does not follow the format: {exc}") from exc


def load_task(folder: Path) -> TaskDefinition | None:
    return _load(folder, TASK_NAME, TaskDefinition)


def load_parameters(folder: Path) -> Parameters | None:
    """A04 as a person gave it: ``preferences.yaml``, ``分析偏好.xlsx`` or the older ``parameters.yaml`` (only one)."""

    present = [name for name in (PREFERENCES_NAME, PREFERENCES_BOOK, PARAMETERS_NAME) if (Path(folder) / name).is_file()]
    if len(present) > 1:
        raise InputFormatError(f"只能放一份分析偏好，现在有 {present}")
    if not present:
        return None
    if present[0] == PREFERENCES_BOOK:
        return read_preferences_book(Path(folder) / PREFERENCES_BOOK)
    return _load(folder, present[0], Parameters)


def load_default_preferences(path: Path | None = None) -> dict[str, dict[str, Any]]:
    """The default file: every analysis preference with its value and where the value came from."""

    path = path or DEFAULT_PREFERENCES
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError, UnicodeDecodeError) as exc:
        raise InputFormatError(f"默认分析偏好 {path.name} 读不了：{exc}") from exc
    values = data.get("values") or {}
    defaults: dict[str, dict[str, Any]] = {}
    for spec in PREFERENCES:
        entry = values.get(spec.key)
        if not isinstance(entry, dict) or "value" not in entry or not entry.get("origin"):
            raise InputFormatError(f"默认分析偏好 {path.name} 缺 {spec.key}（要有 value 和 origin）")
        try:
            _check_value(spec, entry["value"])
        except ValueError as exc:
            raise InputFormatError(f"默认分析偏好 {path.name}：{exc}") from exc
        alternatives = entry.get("alternatives") or []
        if not isinstance(alternatives, list):
            raise InputFormatError(f"默认分析偏好 {path.name}：{spec.key} 的 alternatives 是一个列表")
        for alternative in alternatives:
            try:
                _check_value(spec, alternative)
            except ValueError as exc:
                raise InputFormatError(f"默认分析偏好 {path.name}：{spec.key} 的备选值 {exc}") from exc
        calibration = str(entry.get("calibration") or "")
        if calibration not in CALIBRATIONS:
            raise InputFormatError(f"默认分析偏好 {path.name}：{spec.key} 的 calibration 写 {'、'.join(CALIBRATIONS)} 之一")
        defaults[spec.key] = {"value": entry["value"], "origin": str(entry["origin"]), "alternatives": list(alternatives), "calibration": calibration}
    unknown = sorted(set(values) - set(defaults))
    if unknown:
        raise InputFormatError(f"默认分析偏好 {path.name} 里有不认识的项 {unknown}")
    return defaults


# 分析偏好.xlsx ------------------------------------------------------------------

BOOK_SHEET = "分析偏好"
BOOK_COLUMNS = ("编号", "键", "名称", "当前取值", "单位", "允许范围", "按表", "规则", "影响", "当前取值来历", "取值（改这里）", "只对这些表", "来源（改了就写）")


def _book_value(spec: ParameterSpec, text: Any) -> Any:
    if isinstance(text, str):
        text = text.strip()
    if spec.kind == "bool":
        if isinstance(text, bool):
            return text
        lowered = str(text).casefold()
        if lowered in {"是", "true", "yes", "1"}:
            return True
        if lowered in {"否", "false", "no", "0"}:
            return False
        raise ValueError(f"{spec.id} {spec.key} 填 是 或 否")
    if spec.kind == "rules":
        try:
            loaded = yaml.safe_load(str(text)) if not isinstance(text, list) else text
        except yaml.YAMLError as exc:
            raise ValueError(f"{spec.id} {spec.key} 填 JSON 或 YAML 列表：{exc}") from exc
        return loaded if isinstance(loaded, list) else [loaded]
    if spec.kind in {"columns", "numbers"}:
        parts = [part.strip() for part in re.split(r"[,，、;；]", str(text)) if part.strip()]
        return parts if spec.kind == "columns" else [float(part) for part in parts]
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return text
    return float(str(text))


def read_preferences_book(path: Path) -> Parameters:
    """The workbook a person filled: a row with a value in 取值（改这里） sets that preference."""

    try:
        frame = pd.read_excel(path, sheet_name=BOOK_SHEET, dtype=object)
    except (OSError, ValueError, KeyError) as exc:
        raise InputFormatError(f"{path.name} 读不了（要有工作表“{BOOK_SHEET}”）：{exc}") from exc
    missing = [column for column in ("键", "取值（改这里）") if column not in frame.columns]
    if missing:
        raise InputFormatError(f"{path.name} 缺列 {missing}")
    values: dict[str, list[dict[str, Any]]] = {}
    for number, row in frame.iterrows():
        raw = row.get("取值（改这里）")
        if raw is None or (isinstance(raw, float) and np.isnan(raw)) or (isinstance(raw, str) and not raw.strip()):
            continue
        key = str(row.get("键") or "").strip()
        spec = PARAMETER_BY_KEY.get(key)
        if spec is None:
            raise InputFormatError(f"{path.name} 第 {number + 2} 行：不认识的键 {key!r}")
        try:
            value = _book_value(spec, raw)
        except ValueError as exc:
            raise InputFormatError(f"{path.name} 第 {number + 2} 行：{exc}") from exc
        meters_text = row.get("只对这些表")
        meters = (
            [part.strip() for part in re.split(r"[,，、;；]", str(meters_text)) if part.strip()]
            if isinstance(meters_text, str)
            else []
        )
        source = row.get("来源（改了就写）")
        source = str(source).strip() if isinstance(source, str) and source.strip() else f"{BOOK_SHEET}表第 {number + 2} 行"
        values.setdefault(key, []).append({"value": value, "source": source, "meters": meters})
    try:
        return Parameters.model_validate({"values": values})
    except (ValidationError, ValueError) as exc:
        raise InputFormatError(f"{path.name} 不合格式：{exc}") from exc


def _shown(value: Any) -> Any:
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list) and any(isinstance(item, dict) for item in value):
        import json

        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "、".join(str(item) for item in value)
    return value


def preference_rows(params: "ParameterSet") -> list[dict[str, Any]]:
    """One row per preference value in force (the site-wide one, then any per meter)."""

    rows = []
    for spec in PREFERENCES:
        for entry in params.by_key[spec.key]:
            low, high = spec.bounds if spec.bounds else (None, None)
            rows.append(
                {
                    "编号": spec.id,
                    "键": spec.key,
                    "名称": spec.topic,
                    "当前取值": _shown(entry.value),
                    "单位": spec.unit or "",
                    "允许范围": "" if low is None else f"{low:g} 至 {high:g}",
                    "按表": "可以" if spec.per_meter else "不可以",
                    "规则": spec.rule,
                    "影响": "、".join(spec.affected),
                    "当前取值来历": entry.source,
                    "取值（改这里）": None,
                    "只对这些表": "、".join(entry.meters),
                    "来源（改了就写）": None,
                }
            )
    return rows


def write_preferences_book(params: "ParameterSet", path: Path) -> Path:
    """The workbook to change the preferences: the current values, and an empty column to fill."""

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    book = Workbook()
    sheet = book.active
    sheet.title = BOOK_SHEET
    sheet.append(list(BOOK_COLUMNS))
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    fill = PatternFill("solid", fgColor="FFF4CC")
    for row in preference_rows(params):
        sheet.append([row[column] for column in BOOK_COLUMNS])
        for column in ("取值（改这里）", "只对这些表", "来源（改了就写）"):
            sheet.cell(row=sheet.max_row, column=BOOK_COLUMNS.index(column) + 1).fill = fill
    widths = {"名称": 26, "规则": 60, "当前取值来历": 40, "影响": 18}
    for index, column in enumerate(BOOK_COLUMNS, start=1):
        sheet.column_dimensions[sheet.cell(row=1, column=index).column_letter].width = widths.get(column, 14)
        for cell in sheet.iter_cols(min_col=index, max_col=index, min_row=2).__next__():
            cell.alignment = Alignment(wrap_text=column in widths, vertical="top")
    notes = book.create_sheet("怎么改")
    for line in (
        "在“取值（改这里）”填新值，“来源（改了就写）”写谁定的、依据是什么；没填的行保持当前取值。",
        "按表设置：在“只对这些表”写表编号（逗号分隔），一行只管这些表；可以一项写几行。",
        "是/否 的项填“是”或“否”；多个数或多个列用逗号分隔。",
        "改好后把这个文件放进输入文件夹（文件名保持“分析偏好.xlsx”），在同一运行编号上续跑。",
        "分析偏好是怎样分析的选择，不是工厂的事实，不进现场核实清单。",
    ):
        notes.append([line])
    notes.column_dimensions["A"].width = 100
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)
    return path


def load_confirmations(folder: Path) -> Confirmations | None:
    return _load(folder, CONFIRMATIONS_NAME, Confirmations)


def merged_scope(request_scope: dict[str, Any], task: TaskDefinition | None) -> dict[str, Any]:
    """The run's scope: what the request names, else what the task definition names."""

    scope = dict(request_scope)
    if task is None:
        return scope
    if not scope.get("meters") and task.meters:
        scope["meters"] = list(task.meters)
    if not scope.get("start") and not scope.get("end") and task.period is not None:
        scope["start"] = task.period.start.isoformat(sep=" ")
        scope["end"] = task.period.end.isoformat(sep=" ")
    if not scope.get("focus") and task.focus:
        scope["focus"] = task.focus
    return scope


# Resolving parameters ------------------------------------------------------------------------


@dataclass
class ResolvedParameter:
    spec: ParameterSpec
    value: Any
    basis: str
    status: str
    source: str
    reviewed_by: str | None = None
    meters: list[str] = field(default_factory=list)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    notes: list[str] = field(default_factory=list)
    alternatives: list[Any] = field(default_factory=list)
    calibration: str = ""  # where the default stands (``CALIBRATIONS``); a value a person set or confirmed is theirs

    def calibration_label(self) -> str:
        if self.basis == "CONVENTION":
            return self.calibration
        return "现场假设" if self.basis == "ASSUMED" else "人定"

    def as_dict(self) -> dict[str, Any]:
        spec = self.spec
        return {
            "id": spec.id,
            "key": spec.key,
            "topic": spec.topic,
            "value": self.value,
            "unit": spec.unit,
            "basis": self.basis,
            "status": self.status,
            "source": self.source,
            "reviewed_by": self.reviewed_by,
            "meters": self.meters,
            "valid_from": self.valid_from.isoformat(sep=" ") if self.valid_from else None,
            "valid_until": self.valid_until.isoformat(sep=" ") if self.valid_until else None,
            "rule": spec.rule,
            "nature": spec.nature,
            "rationale": spec.rationale,
            "replaces_when": spec.replaces_when,
            "alternatives": list(self.alternatives),
            "affected": list(spec.affected),
            "ask": spec.ask,
            "notes": self.notes,
            "calibration": self.calibration_label(),
        }


class ParameterSet:
    """Every parameter's value for one run: set by a person, confirmed, or the registered default."""

    def __init__(
        self,
        parameters: Parameters | None,
        confirmations: Confirmations | None,
        period: tuple[datetime, datetime] | None,
        product_column: str | None,
    ) -> None:
        self.by_key: dict[str, list[ResolvedParameter]] = {}
        entries = confirmations.confirmations if confirmations else []
        confirmed = {entry.subject: entry for entry in entries if entry.kind == "parameter"}
        # A confirmation of a parameter assumption by its id keeps the default value.
        by_id = {entry.subject: entry for entry in entries if entry.kind == "assumption"}
        defaults = load_default_preferences()
        self.defaults = defaults
        for spec in PARAMETERS:
            if spec.nature == "preference":
                default = defaults[spec.key]["value"]
                if spec.key == "peer_group_columns" and not default:
                    default = [product_column] if product_column else []
                first = ResolvedParameter(spec, default, "CONVENTION", "CONFIRMED", f"默认分析偏好：{defaults[spec.key]['origin']}")
                first.alternatives = list(defaults[spec.key]["alternatives"])
                first.calibration = defaults[spec.key]["calibration"]
            else:
                first = ResolvedParameter(spec, spec.default, "ASSUMED", "ASSUMED", "程序登记的现场假设")
            resolved: list[ResolvedParameter] = [first]
            for entry in parameters.entries(spec.key) if parameters else []:
                item = ResolvedParameter(
                    spec,
                    entry.value,
                    "REGISTERED",
                    "CONFIRMED",
                    entry.source,
                    entry.reviewed_by,
                    list(entry.meters),
                    entry.valid_from,
                    entry.valid_until,
                )
                if period and (
                    (entry.valid_from and entry.valid_from > period[0])
                    or (entry.valid_until and entry.valid_until < period[1])
                ):
                    item.status = "PARTIAL"
                    item.notes.append("有效期没有覆盖整个数据期；程序仍按它算整个数据期")
                if entry.meters:
                    resolved.append(item)
                else:
                    resolved[0] = item
            confirmation = confirmed.get(spec.key)
            judged = by_id.get(spec.id)
            if confirmation is None and judged is not None and resolved[0].basis in {"ASSUMED", "CONVENTION"}:
                if judged.result == "confirmed":
                    resolved[0] = ResolvedParameter(
                        spec, resolved[0].value, "USER_CONFIRMED", "CONFIRMED", judged.basis, judged.confirmed_by
                    )
                else:
                    resolved[0].status = "REJECTED"
                    resolved[0].notes.append(f"{judged.confirmed_by} 否定了这条假设：{judged.basis}；程序仍按它算，结果要重看")
            if confirmation is not None:
                if confirmation.result == "rejected":
                    resolved[0].status = "REJECTED"
                    resolved[0].notes.append(f"{confirmation.confirmed_by} 否定了这个取值：{confirmation.basis}")
                else:
                    resolved[0] = ResolvedParameter(
                        spec, confirmation.value, "USER_CONFIRMED", "CONFIRMED",
                        confirmation.basis, confirmation.confirmed_by,
                    )
            self.by_key[spec.key] = resolved

    def value(self, key: str, meter_id: str | None = None) -> Any:
        return self.entry(key, meter_id).value

    def alternatives(self, key: str) -> list[Any]:
        """Values to compare with, for a preference still at its default; none once a person set it."""

        spec = PARAMETER_BY_KEY[key]
        if spec.nature != "preference" or self.by_key[key][0].basis != "CONVENTION":
            return list(spec.alternatives)
        return list(self.defaults[key]["alternatives"])

    def entry(self, key: str, meter_id: str | None = None) -> ResolvedParameter:
        entries = self.by_key[key]
        if meter_id is not None:
            for item in entries[1:]:
                if meter_id in item.meters:
                    return item
        return entries[0]

    def assumed_ids(self, keys: tuple[str, ...], meter_id: str | None = None) -> list[str]:
        """The ids of the parameters among ``keys`` that are still a registered assumption."""

        return [
            PARAMETER_BY_KEY[key].id
            for key in keys
            if self.entry(key, meter_id).basis == "ASSUMED"
        ]

    def as_list(self) -> list[dict[str, Any]]:
        return [item.as_dict() for entries in self.by_key.values() for item in entries]


# A02 ---------------------------------------------------------------------------


def _sheets(path: Path) -> list[str] | None:
    if path.suffix.casefold() not in {".xlsx", ".xlsm"}:
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            text = archive.read("xl/workbook.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return None
    return [
        name.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
        for name in re.findall(r"<sheet [^>]*name=\"([^\"]*)\"", text)
    ]


def source_register(folder: Path, manifest: Manifest) -> list[dict[str, Any]]:
    """A02: every frozen file with a source id, its roles, its hash and what of it was read."""

    roles: dict[str, list[str]] = {}
    read_sheets: dict[str, set[str | None]] = {}

    def add(name: str, role: str, sheet: str | None = None) -> None:
        roles.setdefault(name, [])
        if role not in roles[name]:
            roles[name].append(role)
        read_sheets.setdefault(name, set()).add(sheet)

    add(MANIFEST_NAME, "读法（A03）")
    for meter in manifest.meters:
        add(meter.file, f"表计读数：{meter.id}", meter.sheet)
    labelled = (
        (manifest.production, "生产记录"),
        (manifest.calendar, "日历"),
        (manifest.tariff, "电价"),
        (manifest.site_facts, "现场调研答复"),
        (manifest.assets, "台账"),
        (manifest.plant_tree, "工厂树"),
    )
    for source, label in labelled:
        if isinstance(source, TableSource):
            add(source.file, label, source.sheet)
        elif isinstance(source, TariffFileSpec):
            add(source.file, label, source.price_sheet)
            add(source.file, label, source.period_sheet)
        elif isinstance(source, TreeJsonSpec):
            add(source.file, label)
    for name, label in (
        (TASK_NAME, "任务定义（A01）"),
        (PREFERENCES_NAME, "分析偏好（A04）"),
        (PREFERENCES_BOOK, "分析偏好（A04）"),
        (PARAMETERS_NAME, "分析偏好（A04，旧文件名）"),
        (CONFIRMATIONS_NAME, "确认记录（A05）"),
    ):
        if (Path(folder) / name).is_file():
            add(name, label)
    register = []
    for number, name in enumerate(sorted(roles, key=lambda item: (item != MANIFEST_NAME, item)), start=1):
        path = Path(folder) / name
        sheets = _sheets(path)
        used = read_sheets.get(name, set())
        entry: dict[str, Any] = {
            "source_id": f"S{number:02d}",
            "file": name,
            "roles": roles[name],
            "sha256": file_sha256(path),
            "bytes": path.stat().st_size,
        }
        if sheets is not None:
            # A sheet the manifest did not name is the first one, which pandas reads.
            named = {sheet if sheet is not None else sheets[0] for sheet in used} if sheets else set()
            entry["sheets_read"] = [sheet for sheet in sheets if sheet in named]
            entry["sheets_not_read"] = [sheet for sheet in sheets if sheet not in named]
        register.append(entry)
    return register


def source_ids(register: list[dict[str, Any]]) -> dict[str, str]:
    return {entry["file"]: entry["source_id"] for entry in register}


__all__ = [
    "BASES",
    "CONFIRMATIONS_NAME",
    "CONFIRMATION_KINDS",
    "Confirmation",
    "Confirmations",
    "DEFAULT_PREFERENCES",
    "PARAMETERS",
    "PARAMETERS_NAME",
    "PREFERENCES",
    "PREFERENCES_BOOK",
    "PREFERENCES_NAME",
    "PARAMETER_BY_ID",
    "PARAMETER_BY_KEY",
    "PREPARATION_NAMES",
    "ParameterSet",
    "ParameterSpec",
    "Parameters",
    "ROLES",
    "STATUSES",
    "TASK_NAME",
    "TaskDefinition",
    "day_range",
    "load_confirmations",
    "load_default_preferences",
    "load_parameters",
    "preference_rows",
    "read_preferences_book",
    "write_preferences_book",
    "load_task",
    "merged_scope",
    "source_ids",
    "source_register",
]
