"""The four read-only Tools the diagnosis's model calls during its turns.

The runtime numbers each call along its conversation (R1, R2…), keeps the
turn's budget and journals the receipt; these only read and compute on the
run's data (``domain.desk.serve``).  They are the judging's Tools
(``energy-read-data`` and the others, ``tools/*.yaml``) under new ids and
without ``run_id`` / ``key`` in the request: the judging keeps the old ones,
with their quota per segment, until it moves too.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import RejectedCall, ToolContext, tool

from .domain import desk
from .domain.compute import ChainRequest
from .domain.compute_examples import chain_instructions
from .domain.desk import MeterReading, ProbeDesk, RegisteredTest, SourceRecords
from .domain.store import SiteData
from .types import ToolReceipt


@lru_cache(maxsize=16)
def _desk(workspace: Path) -> ProbeDesk:
    return ProbeDesk(workspace)  # only its reads and its cache of the ledger; no quota, no receipts


def _serve(name: str, request: Any, ctx: ToolContext) -> Any:
    workspace = Path(ctx.legacy.workspace).resolve()
    view, free = desk.serve(_desk(workspace), name, SiteData(workspace, ctx.run_id), request, ctx)
    if free:  # a chain the check sent back, the first few times: the model repairs it without losing a call
        raise RejectedCall(view, free=True)
    return view


_READ = (
    "meter 写表编号；start、end 写 YYYY-MM-DD（含两头）；step 写 day 或 hour；when 可选，只算这些时段（写法同 axes）。"
    "一次最多 400 行。每次调用都占额度一次（失败的也算），用完以后不再执行。"
    "返回的 receipt（R1、R2…）可以写进 grade 的 cites；state 不是 ran 的回执不能当证据。"
)
_TEST = (
    "row 写行编号；test 写 test_types 里的一种和它的参数（同原因里的 test），或者 reading 写 meters、when、expect"
    "（同问卷依据里的 reading_check），二者写一个。结果是 supports（是）、contradicts（否）或 cannot_test（查不了）；"
    "baseline 为 true 的“是”才和随机对照比过。每次调用都占额度一次（失败的也算），用完以后不再执行。"
    "receipt 可以写进 grade 的 cites；state 不是 ran 的回执不能当证据。"
    "要让原因定稿为 kept，仍把同一条检验写进那个原因的 test，程序核对时会再跑一次。"
)
_RECORDS = (
    "table 写 unread_columns 里的 COL-n；columns 写要看的列（这张表里读过、没读过的列都可以）；"
    "where 写条件（eq、contains、from、to、filled，几条同时满足）；要汇总的写 group_by（日期列可写 列名@day、列名@month）和 total，"
    "不分组只写 total 就是全部行加总。一次最多 120 行。每次调用都占额度一次（失败的也算）。"
    "返回的 receipt（R1、R2…）可以引；这些列是系统里登记的，登记得对不对没有核实。"
)


@tool(id=desk.METER_TOOL, parallel_safe=False, reuse_result=False, instructions=_READ)
def meter_reading(request: MeterReading, ctx: ToolContext) -> ToolReceipt:
    """While judging: one meter's energy over a window, by day or by hour, optionally only in some hours, with a receipt naming the object, the window and the raw records"""

    return _serve(desk.METER_TOOL, request, ctx)


@tool(id=desk.REGISTERED_TOOL, parallel_safe=False, reuse_result=False, instructions=_TEST)
def registered_test(request: RegisteredTest, ctx: ToolContext) -> ToolReceipt:
    """While judging: run one registered test (test_types) on a row, or lay the data beside a reading of a survey answer, with a receipt naming the object, the window and the raw records"""

    return _serve(desk.REGISTERED_TOOL, request, ctx)


@tool(id=desk.SOURCE_TOOL, parallel_safe=False, reuse_result=False, instructions=_RECORDS)
def source_records(request: SourceRecords, ctx: ToolContext) -> ToolReceipt:
    """While investigating a question: read columns of a source table the run did not read (COL-n), as written or counted and added up by group, with a receipt naming the file, the filter and how many rows"""

    return _serve(desk.SOURCE_TOOL, request, ctx)


@tool(id=desk.CHAIN_TOOL, parallel_safe=False, reuse_result=False, instructions=chain_instructions())
def compute_chain(request: ChainRequest, ctx: ToolContext) -> ToolReceipt:
    """While investigating a question: write a short chain of the knowledge base's generic operators (windows, shifting, grouping, tariff cost, quantiles, differences, ratios, the ordered split of a product's difference, constraints) on the run's data; the program checks it, runs it and returns a receipt"""

    return _serve(desk.CHAIN_TOOL, request, ctx)


# The order the model reads them in, the same in every diagnosis turn (one shared prefix).
PROBES = [meter_reading, registered_test, source_records, compute_chain]
