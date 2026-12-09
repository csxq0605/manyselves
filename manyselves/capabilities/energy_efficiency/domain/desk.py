"""The analyst's read-only Tools on the run's data: fetch a meter's energy, run a registered test, read a source table, compute a chain.

The judging and the diagnosis call them as stateless packkit Tools
(``tools.py``, 2026-12-03): the runtime numbers each call along its
conversation (R1, R2…), keeps the turn's budget and journals the call.
``serve`` runs one call on the site the run kept for its Tools and keeps
the whole receipt with the journaled call; every receipt names the object,
the window and the raw records it read (file, sheet, columns, filter, time
range, how many readings, the file's sha256).  A call that failed, or that
the budget did not let run, keeps that state and is never verified
evidence.  A chain the check sends back is free the first few times in a
conversation (``FREE_REJECTIONS``), unless it is the same chain again.
"""

from __future__ import annotations

import json
import threading
from datetime import date, timedelta
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from .compute import (
    FREE_REJECTIONS,
    MAX_WINDOWS,
    ChainRejectedError,
    ChainRequest,
    ComputeError,
    Data,
    run_chain,
    run_chains,
)
from .grid import SelectorError, When
from .inputs import first_data_row, read_table
from .ledger import Ledger, compose
from .probes import RESULT_LABELS, TestRequest, result_label, run_reading, run_test
from .specs import ReadingCheck
from .store import RunDataError, SiteData, read_json

METER_TOOL = "energy-meter-reading"
REGISTERED_TOOL = "energy-registered-test"
SOURCE_TOOL = "energy-source-records"
CHAIN_TOOL = "energy-compute-chain"
RECORD_MAX_ROWS = 120  # rows of a source table one call returns at most
NO_MATCH_SAMPLES = 8  # values (or other columns) a zero-hit receipt names
READ_MAX_ROWS = 400  # what one read returns at most: a day per row over about thirteen months, or an hour per row over about sixteen days
STATES = {"ran": "已执行", "failed": "失败", "not_run": "未执行（额度用完）"}
RECEIPT_CHARS = 5500  # the agent loop shows a tool result of at most max_tool_result_chars (6,000 by default) and cuts off the rest, totals included
FILE_ROW = "文件行号"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RecordFilter(_Strict):
    column: str = Field(min_length=1, description="列名，照抄")
    op: Literal["eq", "contains", "from", "to", "filled"] = Field(default="eq", description="eq 等于；contains 含有；from、to 不早于、不晚于（日期或数，含两头；to 只写日期时含当天）；filled 有值")
    value: str = Field(default="", description="比的值；filled 不写")


# The requests: the runtime knows the run and the conversation.
class MeterReading(_Strict):
    """Fetch one meter's energy over a window, by day or by hour, optionally only in some hours."""

    meter: str = Field(min_length=1, description="表编号")
    start: str = Field(description="从哪天起（YYYY-MM-DD，含）")
    end: str = Field(description="到哪天止（YYYY-MM-DD，含）")
    step: Literal["day", "hour"] = Field(default="day", description="day 按天；hour 按小时")
    when: When | None = Field(default=None, description="只算这些时段（axes 里的维度），不写算全部")


class RegisteredTest(_Strict):
    """Run one registered test on a row (or the survey reading check on some meters)."""

    row: str = Field(min_length=1, description="行编号（judge 里的 id，或台账里别的行）")
    test: TestRequest | None = Field(default=None, description="test_types 里的一种检验和参数")
    reading: ReadingCheck | None = Field(default=None, description="或者：问卷理解的数据对照（meters、when、expect）")


class SourceRecords(_Strict):
    """Read columns of a source table the run did not read (COL-n), as they are written or added up by group."""

    table: str = Field(min_length=1, description="unread_columns 里的编号 COL-n")
    columns: list[str] = Field(default_factory=list, max_length=12, description="要看的列（读过、没读过的都可以），不分组时写")
    where: list[RecordFilter] = Field(default_factory=list, max_length=6, description="只看这些行，几条同时满足")
    group_by: list[str] = Field(default_factory=list, max_length=3, description="按这些列分组数行数；日期列写 列名@day、列名@month 按天、按月")
    total: list[str] = Field(default_factory=list, max_length=6, description="分组（或全部行）里要加总的数值列")


def _same_call(one: Any, other: dict[str, Any]) -> bool:
    """The same request again, its stated purpose aside."""

    return isinstance(one, dict) and {name: value for name, value in one.items() if name != "purpose"} == {name: value for name, value in other.items() if name != "purpose"}


def _view(answer: dict[str, Any], limit: int = RECEIPT_CHARS) -> dict[str, Any]:
    """What the model reads of a receipt: not its own request again, the totals before the rows, the rows cut to fit (and said so).

    The receipt the journal keeps is whole; only the answer is fitted.  Left
    alone, the agent loop would cut a long answer at its end, where the
    totals of a computation and the quota are.
    """

    dropped = ("request", "trace") if answer.get("tool") == CHAIN_TOOL else ("request",)  # a chain's trace (every file's sha256) is for the report, not for the next step
    view = {name: value for name, value in answer.items() if name not in dropped}
    if isinstance(view.get("results"), dict):
        view["results"] = {name: dict(result) if isinstance(result, dict) else result for name, result in view["results"].items()}  # the kept receipt stays whole
    # For batch receipts, also shallow-copy each chain's results so row lists can be trimmed.
    if isinstance(view.get("chains"), list):
        view["chains"] = [
            {k: v for k, v in {**chain, "results": {kk: dict(r) if isinstance(r, dict) else r for kk, r in chain.get("results", {}).items()}}.items() if k != "trace"}
            for chain in view["chains"]
        ]
    holders = []
    if isinstance(view.get("rows"), list):
        view["rows"] = view.pop("rows")  # after the totals
        holders.append(view)
    holders.extend(result for result in (view.get("results") or {}).values() if isinstance(result, dict) and isinstance(result.get("rows"), list))
    # Batch receipts: collect row holders from each chain's results.
    for chain in (view.get("chains") or []):
        holders.extend(result for result in (chain.get("results") or {}).values() if isinstance(result, dict) and isinstance(result.get("rows"), list))

    def size() -> int:
        return len(json.dumps(view, ensure_ascii=False, default=str))

    while size() > limit:
        holder = max(holders, key=lambda item: len(item["rows"]), default=None)
        if holder is None or not holder["rows"]:
            break
        rows = holder.pop("rows")
        kept = rows[: max(0, min(len(rows) - 1, len(rows) * 3 // 4))]
        holder["rows_given"] = len(kept)
        holder["rows_note"] = f"工具结果长度有限，rows 只给前 {len(kept)} 行；合计按全部行算。要看别的行：缩短日期、加条件，或者 OP010 排序、filter 筛出要的几行"
        holder["rows"] = kept
    return view


class ProbeDesk:
    """The Tools' reads of a site, with the ledger each site's briefs were written from kept while its file is unchanged."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ledgers: dict[str, tuple[Any, Ledger, dict[str, Any]]] = {}

    # Run data -----------------------------------------------------------------
    def _context(self, site: SiteData) -> tuple[Ledger, dict[str, Any]]:
        """The ledger the briefs were written from (kept while its file is unchanged) and the stop-versus-run facts.

        Kept per folder read: a snapshot of the site (``SiteData(root=...)``)
        is its own folder for each content.
        """

        from .analysis import _probe_context

        path = site.path("analysis/ledger.json")
        stamp = path.stat().st_mtime_ns if path.is_file() else None
        with self._lock:
            cached = self._ledgers.get(str(site.root))
        if cached is not None and cached[0] == stamp:
            return cached[1], cached[2]
        ledger = compose(site)
        pws = _probe_context(site)
        with self._lock:
            self._ledgers[str(site.root)] = (stamp, ledger, pws)
        return ledger, pws

    def _compute(self, site: SiteData, request: ChainRequest) -> dict[str, Any]:
        """Check the chain(s), run on the run's data, read the shown steps back; a chain the check sends back costs nothing the first few times."""

        from .foundation import load_foundation

        ledger, _pws = self._context(site)
        foundation = load_foundation(site)
        tasks = foundation.rows("TASK") if "TASK" in foundation.tables else []

        def read_records(params: dict[str, Any]) -> dict[str, Any]:
            return self._records_of(site, SourceRecords(**params), max_rows=MAX_WINDOWS)

        days = foundation.rows("DAY") if "DAY" in foundation.tables else []
        grid = ledger.grid
        first, last = date.fromisoformat(grid.day_keys[0]), date.fromisoformat(grid.day_keys[-1])
        listed = site.path("sources.json")
        hashes = {item["file"]: item.get("sha256") for item in (read_json(listed)["files"] if listed.is_file() else [])}

        if request.chains is not None:
            # Batch mode: run each chain independently, combine receipts.
            data = Data(grid=grid, tasks=tasks, read_records=read_records, day_rows=days)
            try:
                batch = run_chains(data, request)
            except ChainRejectedError as exc:
                return {"state": "failed", "why": "批量链没过检查：照 diagnostics 改了再交", "diagnostics": exc.problems, "_free": True}
            except ComputeError as exc:
                return {"state": "failed", "why": f"第 {exc.step} 步算不了：{exc.problem}", "diagnostics": [exc.diagnostic()], "_free": True}
            # Build per-chain traces and strip the internal tracking keys.
            chain_receipts = []
            for spec, chain_item in zip(request.chains, batch["chains"]):
                chain_meters = chain_item.pop("_used_meters", [])
                chain_tables = chain_item.pop("_used_tables", [])
                chain_records = [_records(site, m, first, last) for m in chain_meters]
                chain_steps = chain_item.get("steps", [])
                if any(step.op == "batches" for step in spec.steps) and site.manifest.production is not None:
                    production = site.manifest.production
                    chain_records.append({"table": "生产记录", "file": production.file, "sheet": production.sheet, "sha256": hashes.get(production.file)})
                chain_item["trace"] = {
                    "object": {"meters": chain_meters, "tables": chain_tables},
                    "window": {"from": first.isoformat(), "to": last.isoformat(),
                               "steps": [f"{s['id']} {s['op']}" for s in chain_steps]},
                    "records": chain_records,
                }
                chain_receipts.append(chain_item)
            merged_records = [_records(site, m, first, last) for m in sorted(data.used_meters)]
            if any(any(step.op == "batches" for step in spec.steps) for spec in request.chains) and site.manifest.production is not None:
                production = site.manifest.production
                merged_records.append({"table": "生产记录", "file": production.file, "sheet": production.sheet, "sha256": hashes.get(production.file)})
            return {
                "state": "ran",
                "chains": chain_receipts,
                "trace": {
                    "object": {"meters": sorted(data.used_meters), "tables": sorted(data.used_tables)},
                    "window": {"from": first.isoformat(), "to": last.isoformat()},
                    "records": merged_records,
                },
            }

        # Single-chain mode (existing behaviour).
        data = Data(grid=grid, tasks=tasks, read_records=read_records, day_rows=days)
        try:
            found = run_chain(data, request)
        except ChainRejectedError as exc:
            return {"state": "failed", "why": "链没过检查：照 diagnostics 改了再交", "diagnostics": exc.problems, "_free": True}
        except ComputeError as exc:
            return {"state": "failed", "why": f"第 {exc.step} 步算不了：{exc.problem}", "diagnostics": [exc.diagnostic()], "_free": True}
        records = [_records(site, meter, first, last) for meter in sorted(data.used_meters)]
        assert request.steps is not None
        if any(step.op == "batches" for step in request.steps) and site.manifest.production is not None:
            production = site.manifest.production
            records.append({"table": "生产记录", "file": production.file, "sheet": production.sheet, "sha256": hashes.get(production.file)})
        return {
            "state": "ran",
            "purpose": request.purpose,
            **found,
            "trace": {
                "object": {"meters": sorted(data.used_meters), "tables": sorted(data.used_tables)},
                "window": {"from": first.isoformat(), "to": last.isoformat(), "steps": [f"{step.id} {step.op}" for step in request.steps]},
                "records": records,
            },
        }

    def _records_of(self, site: SiteData, request: SourceRecords, max_rows: int = RECORD_MAX_ROWS) -> dict[str, Any]:
        from .diagnosis_base import load_base, source_of

        entry = next((item for item in load_base(site).get("unread_columns") or [] if item["id"] == request.table), None)
        if entry is None:
            raise ValueError(f"没有这张表：{request.table}（照抄 unread_columns 里的 COL-n）")
        source = source_of(site, entry["file"], entry["sheet"])
        frame = read_table(site.inputs, source, [])
        frame.columns = [str(name) for name in frame.columns]
        if FILE_ROW not in frame.columns:  # the row of the file each line is on, as the batches name it (R12): to put a column beside its batch
            frame[FILE_ROW] = [f"R{index + first_data_row(source)}" for index in range(len(frame))]
        named = [*request.columns, *(item.column for item in request.where), *(name.split("@")[0] for name in request.group_by), *request.total]
        unknown = [name for name in dict.fromkeys(named) if name not in frame.columns]
        if unknown:
            raise ValueError(f"{entry['file']} 没有这些列：{'、'.join(unknown)}；有 {'、'.join(name for name in frame.columns if not name.startswith('Unnamed'))}"[:380])
        if not request.columns and not request.group_by and not request.total:
            raise ValueError("写 columns（看原样的行），或者 group_by、total（按组数、加总）")
        keep = np.ones(len(frame), dtype=bool)
        for item in request.where:
            keep &= _matching(frame[item.column], item)
        chosen = frame[keep]
        cells: list[dict[str, Any]]
        if request.group_by or request.total:
            keys = [_group_key(chosen[name.split("@")[0]], name) for name in request.group_by]
            totals = {name: pd.to_numeric(chosen[name].astype(str).str.replace(",", "", regex=False), errors="coerce") for name in request.total}
            table = pd.DataFrame({f"g{number}": key.to_numpy() for number, key in enumerate(keys)} | {f"t{number}": column.to_numpy() for number, column in enumerate(totals.values())})
            table["n"] = 1
            spans = [f"g{number}" for number in range(len(keys))]
            grouped = table.groupby(spans, sort=True, dropna=False) if spans else [((), table)]
            cells = []
            for value, part in grouped:
                value = value if isinstance(value, tuple) else (value,)
                line: dict[str, Any] = {name: str(cell) for name, cell in zip(request.group_by, value, strict=True)}
                line["行数"] = int(part["n"].sum())
                for number, name in enumerate(totals):
                    column = part[f"t{number}"]
                    line[f"{name} 合计"] = round(float(column.sum()), 4)
                    line[f"{name} 有数的行"] = int(column.notna().sum())
                cells.append(line)
            cells.sort(key=lambda line: -line["行数"] if not any("@" in name for name in request.group_by) else 0)
        else:
            cells = [{name: "" if pd.isna(row[name]) else str(row[name]).strip()[:60] for name in request.columns} for _index, row in chosen.iterrows()]
        found = {"state": "ran", "rows": cells[:max_rows], "measured": {"table_rows": int(len(frame)), "rows_matched": int(keep.sum()), "rows_shown": min(len(cells), max_rows)}}
        if len(cells) > max_rows:
            found["why"] = f"有 {len(cells)} 行，只给前 {max_rows} 行：加条件或分组"
        if request.where and not keep.any():
            found["no_match"] = _no_match(frame, request.where)
            found["why"] = "没有一行同时满足这些条件：" + "；".join(line["说明"] for line in found["no_match"])
        listed = site.path("sources.json")
        hashes = {item["file"]: item.get("sha256") for item in (read_json(listed)["files"] if listed.is_file() else [])}
        return {
            **found,
            "trace": {
                "object": {"table": request.table, "file": entry["file"]},
                "window": {"filter": "；".join(f"{item.column} {item.op} {item.value}".strip() for item in request.where) or "全部行"},
                "records": [{"file": entry["file"], "sheet": entry["sheet"], "sha256": hashes.get(entry["file"]), "readings": int(keep.sum())}],
            },
        }

    def _read(self, site: SiteData, request: MeterReading) -> dict[str, Any]:
        ledger, _pws = self._context(site)
        grid = ledger.grid
        if request.meter not in grid.index:
            raise ValueError(f"没有这块表：{request.meter}")
        first, last = date.fromisoformat(request.start), date.fromisoformat(request.end)
        if last < first:
            raise ValueError("end 要不早于 start")
        stamps = pd.DatetimeIndex(grid.time)
        cell_day = np.array(grid.day_keys)[grid.day]
        inside = (cell_day >= first.isoformat()) & (cell_day <= last.isoformat())
        if not inside.any():
            raise ValueError(f"{request.start} 到 {request.end} 不在数据期里（{grid.day_keys[0]} 到 {grid.day_keys[-1]}）")
        mask = inside & grid.mask(request.when, request.meter) if request.when is not None else inside
        ok = grid.ok_of(request.meter)
        energy = grid.energy_of(request.meter)
        labels = stamps.strftime("%Y-%m-%d") if request.step == "day" else stamps.strftime("%Y-%m-%d %H:00")
        keys = sorted(set(labels[inside]))
        if len(keys) > READ_MAX_ROWS:
            raise ValueError(f"一次最多 {READ_MAX_ROWS} 行，这个窗口按{'天' if request.step == 'day' else '小时'}有 {len(keys)} 行：缩短窗口或改按天")
        frame = pd.DataFrame({"bucket": labels, "kwh": np.where(mask & ok, energy, 0.0), "data_h": (mask & ok) * grid.step_h, "selected_h": mask * grid.step_h})
        frame = frame[inside]
        summed = frame.groupby("bucket", sort=True)[["kwh", "data_h", "selected_h"]].sum()
        rows = [
            {"t": bucket, "kwh": round(float(row.kwh), 2), "hours_with_data": round(float(row.data_h), 2), "hours_selected": round(float(row.selected_h), 2)}
            for bucket, row in summed.iterrows()
            if request.when is None or row.selected_h > 0  # a bucket with no selected hour says nothing (a fifth of the rows read on 2026-11-30)
        ]
        window = {"from": first.isoformat(), "to": last.isoformat(), "step": request.step, "when": request.when.text() if request.when is not None else "全部时段"}
        found: dict[str, Any] = {}
        if not mask.any():
            found["why"] = f"{request.start} 到 {request.end} 里没有一段时间符合 when（{window['when']}）：这不说明没耗电，换时段或去掉 when 再看"
        elif not (mask & ok).any():
            found["why"] = f"符合条件的 {round(float(mask.sum() * grid.step_h), 2)} 小时这块表都没有读数：这不说明没耗电，是没有数据"
        band = grid.band_note(request.when, request.meter, inside)
        if band is not None:
            found["filter"] = band
            if band.get("说明"):
                found["why"] = f"{found['why']}；{band['说明']}" if found.get("why") else band["说明"]
        return {
            "state": "ran",
            "rows": rows,
            **found,
            "total_kwh": round(float(summed["kwh"].sum()), 2),
            "unit": "kWh",
            "trace": {
                "object": {"meter": request.meter, "name": grid.names.get(request.meter, "")},
                "window": window,
                "records": [_records(site, request.meter, first, last)],
            },
        }

    def _test(self, site: SiteData, request: RegisteredTest) -> dict[str, Any]:
        if (request.test is None) == (request.reading is None):
            raise ValueError("test 和 reading 写一个")
        ledger, pws = self._context(site)
        candidate = ledger.by_id.get(request.row)
        if candidate is None:
            raise ValueError(f"台账里没有这一行：{request.row}")
        period = (date.fromisoformat(ledger.grid.day_keys[0]), date.fromisoformat(ledger.grid.day_keys[-1]))
        if request.test is not None:
            outcome = run_test(ledger.grid, candidate, request.test, ledger.params, pws, ledger.lens_run.batches)
            label = result_label(outcome)
            meters = [candidate.meter]
        else:
            assert request.reading is not None
            outcome = run_reading(ledger.grid, request.reading, ledger.params)
            label = RESULT_LABELS[outcome["result"]]
            meters = [meter for meter in request.reading.meters if meter in ledger.grid.index]
        return {
            "state": "ran",
            "result": outcome["result"],
            "result_label": label,
            "baseline": bool(outcome.get("baseline", False)),  # a reading check lays the data beside a survey answer, it has no shuffled baseline
            "measured": outcome.get("measured", {}),
            "rule": outcome.get("rule", ""),
            "why": outcome.get("why", ""),
            "trace": {
                "object": {"row": candidate.id, "lens": candidate.lens, "meter": candidate.meter, "item": candidate.item},
                "window": {"row": candidate.selection, "from": period[0].isoformat(), "to": period[1].isoformat()},
                "records": [_records(site, meter, *period) for meter in meters],
            },
        }


# One call ------------------------------------------------------------------------------------


DESK_ENTRY = "desk_entry"  # what a stateless Tool keeps with its journaled call: the whole receipt


def serve(desk: ProbeDesk, tool: str, site: SiteData, request: BaseModel, ctx: Any) -> tuple[dict[str, Any], bool]:
    """One call of a stateless Tool: run it on the run's data, keep its whole receipt with the call; what the model reads, and whether it is free.

    The runtime numbers the call along its conversation (``ctx.receipt``),
    counts it against the turn's budget (``ctx.budget``) and does not run a
    call beyond it.  A failed call keeps its state and counts, as before.  A
    chain the check sends back costs nothing the first ``FREE_REJECTIONS``
    times in a conversation (the question and its revision together, as the
    segment's quota did), unless it is the same chain again: then it counts.
    A free one is for the Tool to turn back as such (``RejectedCall(free=True)``).
    """

    payload = request.model_dump(mode="json", exclude_none=True)
    runs = {METER_TOOL: desk._read, REGISTERED_TOOL: desk._test, SOURCE_TOOL: desk._records_of, CHAIN_TOOL: desk._compute}
    entry: dict[str, Any] = {"receipt": ctx.receipt, "tool": tool, "request": payload}
    try:
        body = runs[tool](site, request)
    except (RunDataError, SelectorError, ValueError, KeyError, IndexError) as exc:
        body = {"state": "failed", "why": f"没算成：{exc}"[:400]}
    rejected = body.pop("_free", False)
    own = [item for item in ctx.history if getattr(item, "conversation_id", None) == ctx.conversation_id]
    earlier = next((other for other in map(as_desk_receipt, own) if other["tool"] == tool and other.get("state") == "failed" and _same_call(other.get("request"), payload)), None)
    frees = sum(1 for item in own if item.free)
    free = False
    if rejected and earlier is not None:  # the same call sent back again: not a repair, and it says so
        body["why"] = f"和 {earlier['receipt']} 一字不差，上次没过的地方还在：照 diagnostics 改了再交（这次占额度）"
    elif rejected and frees < FREE_REJECTIONS:
        free = True  # a chain the check sent back: the model repairs it without losing a call (GenDAG §3.4)
        body["why"] = f"{body['why']}（这次检查没过，不占额度；本题还能这样免费改 {FREE_REJECTIONS - frees - 1} 次）"
    entry.update(body)
    entry["state_label"] = STATES[entry["state"]]
    if free:
        entry["free"] = True
    budget = ctx.budget
    if budget is not None and budget.limit is not None:
        used = budget.used + (0 if free else 1)
        entry["quota"] = {"limit": budget.limit, "used": used, "left": max(0, budget.limit - used)}
    ctx.keep({DESK_ENTRY: entry})
    return _view(entry), free


def as_desk_receipt(item: Any) -> dict[str, Any]:
    """A journaled call as the receipt the diagnosis reads (``numbers_of`` and the rest): the one the Tool kept, else what the runtime knows.

    A call the runtime did not run (the turn's budget used up) or turned back
    before the Tool (its request did not fit) keeps no receipt of its own; it
    reads as not run or failed, never as evidence.
    """

    detail = getattr(item, "detail", None)
    if isinstance(detail, dict) and isinstance(detail.get(DESK_ENTRY), dict):
        return {key: value for key, value in detail[DESK_ENTRY].items() if key != "quota"}
    state = "not_run" if item.state == "not_run" else "failed"
    why = item.result if isinstance(item.result, str) else json.dumps(item.result, ensure_ascii=False, default=str)
    return {"receipt": item.receipt, "tool": item.tool, "request": dict(item.arguments or {}), "state": state, "why": why[:400], "state_label": STATES[state]}


def _group_key(column: pd.Series, name: str) -> pd.Series:
    unit = name.partition("@")[2]
    if not unit:
        return column.map(lambda value: "" if pd.isna(value) else str(value).strip()[:60])
    if unit not in ("day", "month"):
        raise ValueError(f"{name}：@ 后面写 day 或 month")
    stamps = pd.to_datetime(column, errors="coerce")
    return stamps.dt.strftime("%Y-%m-%d" if unit == "day" else "%Y-%m").fillna("没有日期")


def _no_match(frame: pd.DataFrame, where: list[RecordFilter]) -> list[dict[str, Any]]:
    """Why a filter found nothing (2026-12-01): each condition's own hits, and where a missed value does appear.

    A zero-hit receipt used to say only "0 rows", and the model read it as
    "this did not happen" when the value sat in another column or was written
    another way.  The table is read as it is; nothing is guessed about what
    the value means.
    """

    lines: list[dict[str, Any]] = []
    for item in where:
        hits = int(_matching(frame[item.column], item).sum())
        line: dict[str, Any] = {"条件": f"{item.column} {item.op} {item.value}".strip(), "单独满足的行": hits}
        if hits == 0 and item.op in ("eq", "contains") and item.value.strip():
            elsewhere = []
            for name in frame.columns:
                if name == item.column or str(name).startswith("Unnamed"):
                    continue
                count = int(_matching(frame[name], RecordFilter(column=name, op=item.op, value=item.value)).sum())
                if count:
                    elsewhere.append({"列": name, "行数": count})
            texts = frame[item.column].map(lambda value: "" if pd.isna(value) else str(value).strip()[:30])
            common = texts[texts != ""].value_counts().head(NO_MATCH_SAMPLES)
            line["本列常见的值"] = [{"值": value, "行数": int(count)} for value, count in common.items()]
            line["这个值出现在别的列"] = sorted(elsewhere, key=lambda entry: -entry["行数"])[:NO_MATCH_SAMPLES]
            where_else = "、".join(f"{entry['列']}（{entry['行数']} 行）" for entry in line["这个值出现在别的列"])
            line["说明"] = f"{line['条件']} 一行也没有" + (f"；这个值出现在 {where_else}" if where_else else "；别的列里也没有这个值") + "；本列的写法见“本列常见的值”"
        elif hits == 0:
            line["说明"] = f"{line['条件']} 一行也没有"
        else:
            line["说明"] = f"{line['条件']} 单独满足 {hits} 行"
        lines.append(line)
    return lines


def _matching(column: pd.Series, item: RecordFilter) -> np.ndarray:
    texts = column.map(lambda value: "" if pd.isna(value) else str(value).strip())
    if item.op == "filled":
        return (texts != "").to_numpy()
    if item.op == "eq":
        return (texts == item.value.strip()).to_numpy()
    if item.op == "contains":
        return texts.str.contains(item.value.strip(), regex=False).to_numpy()
    try:
        limit: Any = float(item.value)
        values = pd.to_numeric(texts.str.replace(",", "", regex=False), errors="coerce")
    except ValueError:
        limit = pd.Timestamp(item.value)
        values = pd.to_datetime(column, errors="coerce")
        if item.op == "to" and len(item.value.strip()) <= 10:
            limit = limit + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
    return (values >= limit).to_numpy() if item.op == "from" else (values <= limit).to_numpy()


def _records(site: SiteData, meter_id: str, first: date, last: date) -> dict[str, Any]:
    """Where the readings of a meter in a window come from: the raw file and its columns, and how many readings fall in it."""

    spec = site.spec(meter_id)
    listed = site.path("sources.json")
    hashes = {entry["file"]: entry.get("sha256") for entry in (read_json(listed)["files"] if listed.is_file() else [])}
    series = site.series(meter_id)
    start = np.datetime64(first.isoformat())
    end = np.datetime64((last + timedelta(days=1)).isoformat())
    readings = int(((series.starts >= start) & (series.starts < end)).sum())
    return {
        "meter": meter_id,
        "file": spec.file,
        "sheet": spec.sheet,
        "sha256": hashes.get(spec.file),
        "time_column": spec.time_column,
        "value_column": spec.value_column,
        "filter": f"{spec.filter_column} = {spec.filter_value}" if spec.filter_column else None,
        "from": first.isoformat(),
        "to": last.isoformat(),
        "readings": readings,
        "normalized": site.shown(site.series_path(meter_id)),
    }


def receipt_label(entry: dict[str, Any] | None) -> str:
    """What a cited receipt is worth as evidence: only an executed test compared with shuffled data supports."""

    if entry is None:
        return "读不回（这次运行的回执里没有）"
    if entry["state"] != "ran":
        return STATES[entry["state"]] + "：不是已验证的证据"
    if entry["tool"] in (METER_TOOL, SOURCE_TOOL):
        return "已执行的取数（数据）"
    return f"已执行的检验：{entry.get('result_label', '')}"


def receipt_supports(entry: dict[str, Any] | None) -> bool:
    """An executed test that came out 是 against shuffled data: the only receipt that counts as a test supporting."""

    return bool(entry) and entry["state"] == "ran" and entry["tool"] == REGISTERED_TOOL and entry.get("result") == "supports" and bool(entry.get("baseline"))


__all__ = [
    "CHAIN_TOOL",
    "METER_TOOL",
    "READ_MAX_ROWS",
    "RECORD_MAX_ROWS",
    "REGISTERED_TOOL",
    "SOURCE_TOOL",
    "STATES",
    "MeterReading",
    "ProbeDesk",
    "RegisteredTest",
    "SourceRecords",
    "as_desk_receipt",
    "receipt_label",
    "receipt_supports",
    "serve",
]
