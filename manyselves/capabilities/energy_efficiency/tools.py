from __future__ import annotations

from typing import Any

from manyselves.runtime.durable import RejectedCall, ToolContext, ToolSpec

from .domain import desk
from .domain.compute import ChainRequest
from .domain.compute_examples import chain_instructions
from .domain.desk import MeterReading, ProbeDesk, RegisteredTest, SourceRecords
from .domain.knowledge_md import KnowledgeLookup, lookup_knowledge
from .types import ToolReceipt

_DESK = ProbeDesk()  # its reads and its cache of each site's ledger; the runtime keeps the receipts and the budget


def _serve(name: str, request: Any, ctx: ToolContext) -> Any:
    from .workflows import site_data

    view, free = desk.serve(_DESK, name, site_data(ctx), request, ctx)
    if free:  # a chain the check sent back, the first few times: the model repairs it without losing a call
        raise RejectedCall(view, free=True)
    return view


KB_TOOL = "energy-knowledge-lookup"
_KB = (
    "mode 写 toc（索引）、search（按关键词搜索章节）或 section（按标题读章节，最多 6000 字）。"
    "query 写搜索关键词或章节标题前缀；toc 时留空。只读，每次占一次工具额度。"
    "知识库只供参考，不能充当现场取数或检验回执。"
)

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


def _kb_probe() -> ToolSpec:
    def invoke(request: Any, ctx: ToolContext) -> Any:
        root = getattr(ctx, "knowledge_root", None) or getattr(ctx, "global_knowledge_root", None)
        return lookup_knowledge(KnowledgeLookup.model_validate(request), ctx.workspace / "Knowledge", root)

    return ToolSpec(KB_TOOL, invoke, input_model=KnowledgeLookup, instructions=_KB,
                    parallel_safe=False, reuse_result=False, read_only=True)


def _probe(name: str, model: type, instructions: str) -> ToolSpec:
    def invoke(request: Any, ctx: ToolContext) -> ToolReceipt:
        return _serve(name, request, ctx)

    return ToolSpec(name, invoke, input_model=model, output_model=ToolReceipt, instructions=instructions,
                    parallel_safe=False, reuse_result=False, read_only=True)


# Keep one shared tool prefix across diagnosis turns.
PROBES = [
    _probe(desk.METER_TOOL, MeterReading, _READ),
    _probe(desk.REGISTERED_TOOL, RegisteredTest, _TEST),
    _probe(desk.SOURCE_TOOL, SourceRecords, _RECORDS),
    _probe(desk.CHAIN_TOOL, ChainRequest, chain_instructions()),
    _kb_probe(),
]

meter_reading, registered_test, source_records, compute_chain = PROBES[:4]
