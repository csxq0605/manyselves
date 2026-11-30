"""The analyst's read-only tools while judging (2026-11-28): fetch data, run a registered test, read the result back.

The person decided the judging step gets read-only tools with a quota: the
model fetches data and asks for the program's registered deterministic tests
(``probes.TEST_TYPES`` and the survey reading check), reads each result back
and may revise its grading.  Every call answers with a receipt that names the
object, the window and the raw records it read (file, sheet, columns, filter,
time range, how many readings, the file's sha256).  A call that failed, or
that the quota did not let run, keeps that state on its receipt and is never
verified evidence.

The quota is per event (the preference P54, 3 by default: EveryMe 0.6's
review gives each case four calls, the last its verdict); a judging segment
(one brief, its correction round included) has P54 times its events, written
in the brief (``tool_quota.limit``).  0 turns the tools off (every call
answers "not run").  The receipts live in this
binding's memory, not in a file, so the tools stay pure reads of the run (a
written log would change what a resumed model call is checked against); the
program's check of the judgment (``check-judgment``) takes the segment's
receipts into its result, which the workflow carries to the ledger.  A
receipt the binding no longer holds (the process restarted between the
model's turn and the check) cannot be read back and is shown as such.
"""

from __future__ import annotations

import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from .grid import SelectorError, When
from .ledger import Ledger, compose
from .probes import RESULT_LABELS, TestRequest, result_label, run_reading, run_test
from .specs import ReadingCheck
from .store import RunDataError, SiteData, read_json

READ_TOOL = "energy-read-data"
TEST_TOOL = "energy-run-test"
READ_MAX_ROWS = 400  # what one read returns at most: a day per row over about thirteen months, or an hour per row over about sixteen days
KEYS = ("judge-", "ask-")  # a judging segment, or one business question of a diagnosis (and its review)
STATES = {"ran": "已执行", "failed": "失败", "not_run": "未执行（额度用完）"}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadRequest(_Strict):
    """Fetch one meter's energy over a window, by day or by hour, optionally only in some hours."""

    run_id: str = Field(min_length=1, description="说明包里的 run_id，照抄")
    key: str = Field(min_length=1, description="说明包的 key，照抄")
    meter: str = Field(min_length=1, description="表编号")
    start: str = Field(description="从哪天起（YYYY-MM-DD，含）")
    end: str = Field(description="到哪天止（YYYY-MM-DD，含）")
    step: Literal["day", "hour"] = Field(default="day", description="day 按天；hour 按小时")
    when: When | None = Field(default=None, description="只算这些时段（axes 里的维度），不写算全部")


class TestCall(_Strict):
    """Run one registered test on a row (or the survey reading check on some meters)."""

    run_id: str = Field(min_length=1, description="说明包里的 run_id，照抄")
    key: str = Field(min_length=1, description="说明包的 key，照抄")
    row: str = Field(min_length=1, description="行编号（judge 里的 id，或台账里别的行）")
    test: TestRequest | None = Field(default=None, description="test_types 里的一种检验和参数")
    reading: ReadingCheck | None = Field(default=None, description="或者：问卷理解的数据对照（meters、when、expect）")


def _quota_of(site: SiteData, key: str) -> int:
    """The segment's quota as its brief states it: P54 per event times the segment's events."""

    brief = read_json(site.path(f"analysis/briefs/{key}.json"))
    return max(0, int((brief.get("tool_quota") or {}).get("limit", 0)))


class ProbeDesk:
    """The receipts and the quota of each judging segment, for one binding."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace)
        self._lock = threading.Lock()
        self._logs: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._ledgers: dict[str, tuple[Any, Ledger, dict[str, Any]]] = {}

    # Receipts ------------------------------------------------------------------
    def receipts(self, run_id: str, key: str) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(entry) for entry in self._logs.get((run_id, key), [])]

    def _quota(self, run_id: str, key: str, limit: int) -> dict[str, int]:
        used = sum(1 for entry in self._logs.get((run_id, key), []) if entry["state"] != "not_run")
        return {"limit": limit, "used": used, "left": max(0, limit - used)}

    def _record(self, run_id: str, key: str, limit: int, tool: str, request: dict[str, Any], run: Any) -> dict[str, Any]:
        """Count the call, run it unless the quota is used up, and keep its receipt (a failed or refused call too)."""

        with self._lock:
            log = self._logs.setdefault((run_id, key), [])
            allowed = self._quota(run_id, key, limit)["left"] > 0
            entry: dict[str, Any] = {"receipt": f"R{len(log) + 1}", "tool": tool, "request": request, "state": "running" if allowed else "not_run"}
            log.append(entry)
        if allowed:
            try:
                body = run()
            except (RunDataError, SelectorError, ValueError, KeyError, IndexError) as exc:
                body = {"state": "failed", "why": f"没算成：{exc}"[:400]}
        else:
            body = {
                "state": "not_run",
                "why": f"本段的取数和检验额度（P54 每件的次数乘本段件数，共 {limit} 次）已用完：用已有的结果写判断，查不了的写缺条件、open 或现场问题",
            }
        with self._lock:
            entry.update(body)
            entry["state_label"] = STATES[entry["state"]]
            quota = self._quota(run_id, key, limit)
            return {**entry, "quota": quota}

    # Run data -----------------------------------------------------------------
    def _context(self, site: SiteData) -> tuple[Ledger, dict[str, Any]]:
        """The ledger the briefs were written from (kept while its file is unchanged) and the stop-versus-run facts."""

        from .analysis import _probe_context

        path = site.path("analysis/ledger.json")
        stamp = path.stat().st_mtime_ns if path.is_file() else None
        with self._lock:
            cached = self._ledgers.get(site.run_id)
        if cached is not None and cached[0] == stamp:
            return cached[1], cached[2]
        ledger = compose(site)
        pws = _probe_context(site)
        with self._lock:
            self._ledgers[site.run_id] = (stamp, ledger, pws)
        return ledger, pws

    def _open(self, run_id: str, key: str) -> tuple[SiteData, int] | dict[str, Any]:
        try:
            site = SiteData(self.workspace, run_id)
        except RunDataError as exc:
            return {"state": "failed", "why": str(exc), "receipt": None}
        if not site.path(f"analysis/briefs/{key}.json").is_file() or not key.startswith(KEYS):
            return {"state": "failed", "why": f"没有这个判断说明包：{key}（key 照抄说明包里的）", "receipt": None}
        return site, _quota_of(site, key)

    # Tools ----------------------------------------------------------------------
    def read(self, values: dict[str, Any]) -> dict[str, Any]:
        request = ReadRequest.model_validate(values)
        opened = self._open(request.run_id, request.key)
        if isinstance(opened, dict):
            return opened
        site, limit = opened
        payload = request.model_dump(mode="json", exclude_none=True)
        return self._record(request.run_id, request.key, limit, READ_TOOL, payload, lambda: self._read(site, request))

    def test(self, values: dict[str, Any]) -> dict[str, Any]:
        request = TestCall.model_validate(values)
        opened = self._open(request.run_id, request.key)
        if isinstance(opened, dict):
            return opened
        site, limit = opened
        payload = request.model_dump(mode="json", exclude_none=True)
        return self._record(request.run_id, request.key, limit, TEST_TOOL, payload, lambda: self._test(site, request))

    def _read(self, site: SiteData, request: ReadRequest) -> dict[str, Any]:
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
        return {
            "state": "ran",
            "rows": rows,
            "total_kwh": round(float(summed["kwh"].sum()), 2),
            "unit": "kWh",
            "trace": {
                "object": {"meter": request.meter, "name": grid.names.get(request.meter, "")},
                "window": window,
                "records": [_records(site, request.meter, first, last)],
            },
        }

    def _test(self, site: SiteData, request: TestCall) -> dict[str, Any]:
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
        "normalized": site.series_path(meter_id).relative_to(site.workspace).as_posix(),
    }


def receipt_label(entry: dict[str, Any] | None) -> str:
    """What a cited receipt is worth as evidence: only an executed test compared with shuffled data supports."""

    if entry is None:
        return "读不回（这次运行的回执里没有）"
    if entry["state"] != "ran":
        return STATES[entry["state"]] + "：不是已验证的证据"
    if entry["tool"] == READ_TOOL:
        return "已执行的取数（数据）"
    return f"已执行的检验：{entry.get('result_label', '')}"


def receipt_supports(entry: dict[str, Any] | None) -> bool:
    """An executed test that came out 是 against shuffled data: the only receipt that counts as a test supporting."""

    return bool(entry) and entry["state"] == "ran" and entry["tool"] == TEST_TOOL and entry.get("result") == "supports" and bool(entry.get("baseline"))


__all__ = [
    "READ_MAX_ROWS",
    "READ_TOOL",
    "STATES",
    "TEST_TOOL",
    "ProbeDesk",
    "ReadRequest",
    "TestCall",
    "receipt_label",
    "receipt_supports",
]
