"""Where one run keeps its frozen inputs, normalized data and results.

``Work/runs/<run_id>/energy-inputs/``  the input folder as it was when the run started
``Work/runs/<run_id>/energy/``         normalized data, evidence and the candidate register
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from .inputs import (
    MANIFEST_NAME,
    Batch,
    CalendarWindow,
    InputFormatError,
    Manifest,
    MeterQuality,
    MeterSpec,
    PeriodSpec,
    SiteFact,
    TariffSchedule,
    TariffSpec,
    load_manifest,
    manifest_files,
    safe_relative,
)
from .preparation import (
    PREPARATION_NAMES,
    Confirmations,
    Parameters,
    ParameterSet,
    TaskDefinition,
    load_confirmations,
    load_parameters,
    load_task,
)
from .series import Kind, MeterSeries
from .states import Segment

FROZEN_INPUTS = "energy-inputs"
PLANT_SCOPE = "PLANT"
DATA_DIR = "energy"
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


class RunDataError(ValueError):
    """A run's data is missing or a reference into it is not valid."""


def run_place(run_id: str) -> Path:
    """A run's directory relative to the workspace."""

    if not _RUN_ID.match(run_id or ""):
        raise RunDataError(f"not a run id: {run_id!r}")
    return Path("Work") / "runs" / run_id


def run_dir(workspace: Path, run_id: str) -> Path:
    return Path(workspace) / run_place(run_id)


# Files copied from a folder with no manifest, for the survey and the drafter.
SURVEYED_SUFFIXES = {".csv", ".xlsx", ".xlsm", ".json"}
MAX_SURVEYED_FILES = 200


def freeze_inputs(workspace: Path, run_id: str, input_dir: str) -> Path:
    """Copy the manifest and every file it names into the run, once.

    A folder without a manifest is copied whole (the files the reader could
    take), so the program can survey it and the model draft a manifest.
    """

    target = run_dir(workspace, run_id) / FROZEN_INPUTS
    if target.is_dir():
        return target
    root = Path(workspace).resolve()
    source = (root / input_dir).resolve()
    if not source.is_relative_to(root) or not source.is_dir():
        raise InputFormatError(f"input folder is not a project folder: {input_dir}")
    staging = target.with_name(f"{FROZEN_INPUTS}.partial")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    if (source / MANIFEST_NAME).is_file():
        manifest = load_manifest(source)
        shutil.copy2(source / MANIFEST_NAME, staging / MANIFEST_NAME)
        names = manifest_files(manifest)
    else:
        names = sorted(
            path.relative_to(source).as_posix()
            for path in source.rglob("*")
            if path.is_file()
            and path.suffix.casefold() in SURVEYED_SUFFIXES
            and not any(part.startswith(".") for part in path.relative_to(source).parts)
        )
        if not names:
            raise InputFormatError(f"{input_dir} has no {MANIFEST_NAME} and no .csv, .xlsx or .json file")
        if len(names) > MAX_SURVEYED_FILES:
            raise InputFormatError(f"{input_dir} has {len(names)} data files; at most {MAX_SURVEYED_FILES} without a manifest")
    # The preparation files besides the manifest (A01, A04, A05), when the folder has them.
    names += [name for name in PREPARATION_NAMES if (source / name).is_file() and name not in names]
    for name in names:
        path = safe_relative(source, name)
        destination = staging / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
    staging.rename(target)
    # Read them now, so a file that does not follow its format refuses the start.
    load_task(target)
    load_parameters(target)
    load_confirmations(target)
    return target


def json_bytes(value: Any) -> bytes:
    """A JSON file of a run, as ``write_json`` writes it."""

    return json.dumps(value, ensure_ascii=False, indent=2, default=_json_default).encode("utf-8")


def write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def write_json(path: Path, value: Any) -> None:
    write_bytes(path, json_bytes(value))


def read_json(path: Path) -> Any:
    if not path.is_file():
        raise RunDataError(f"run data is missing: {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, pd.Timestamp)):
        return pd.Timestamp(value).isoformat(sep=" ")
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def series_kind(spec: MeterSpec) -> Kind:
    return "energy" if spec.has_energy else "instant"


@lru_cache(maxsize=256)
def _read_series(path: str, mtime_ns: int, kind: Kind) -> pd.DataFrame:
    del mtime_ns
    columns = ["time"] if kind == "instant" else ["start", "end"]
    return pd.read_csv(path, parse_dates=columns)


TASK_FILE = "task.json"
# Written when the model drafted the manifest: which draft was kept and what still looked odd.
ORIGIN_FILE = "manifest-origin.json"


def write_task_scope(workspace: Path, run_id: str, scope: dict[str, Any]) -> None:
    write_json(run_dir(workspace, run_id) / DATA_DIR / TASK_FILE, scope)


def task_scope(root: Path) -> dict[str, Any] | None:
    path = root / DATA_DIR / TASK_FILE
    return read_json(path) if path.is_file() else None


def narrowed(manifest: Manifest, scope: dict[str, Any] | None) -> Manifest:
    """The manifest cut to the meters and times the run was asked about."""

    if not scope:
        return manifest
    update: dict[str, Any] = {}
    if scope.get("meters"):
        known = {meter.id for meter in manifest.meters}
        unknown = sorted(set(scope["meters"]) - known)
        if unknown:
            raise InputFormatError(f"the run asks for meters the inputs do not have: {unknown}")
        update["meters"] = [meter for meter in manifest.meters if meter.id in scope["meters"]]
        update["prechecks"] = [
            check.model_copy(update={"meters": [m for m in check.meters if m in scope["meters"]]})
            if check.meters != "all"
            else check
            for check in manifest.prechecks
            if check.meters == "all" or set(check.meters) & set(scope["meters"])
        ]
    if scope.get("start") or scope.get("end"):
        start = pd.Timestamp(scope["start"]).to_pydatetime() if scope.get("start") else None
        end = pd.Timestamp(scope["end"]).to_pydatetime() if scope.get("end") else None
        if manifest.period is not None:
            start = max(start, manifest.period.start) if start else manifest.period.start
            end = min(end, manifest.period.end) if end else manifest.period.end
        if start is None or end is None:
            raise InputFormatError("a run limited by start or end needs both, or a period in the manifest")
        update["period"] = PeriodSpec(start=start, end=end)
    return manifest.model_copy(update=update) if update else manifest


class SiteData:
    """Read access to one run's frozen manifest and normalized data.

    ``root`` reads them from elsewhere than the run's directory: a folder
    holding the same files, such as the snapshot of the site a pack's step
    or Tool reads (the pack's ``Site``); then no workspace is needed.  Paths
    shown to a person or a model still name the run's directory (``shown``).

    The JSON files a step wrote after that folder was made are handed over
    as ``notes`` (name under ``energy/`` → value) and read before the folder
    (``note``).  What a step writes into the run goes through ``deliver``:
    into the run's directory, or to whatever the caller hands in.
    """

    def __init__(self, workspace: Path | None, run_id: str, root: Path | None = None, *,
                 notes: dict[str, Any] | None = None, deliver: Callable[[str, bytes], Any] | None = None) -> None:
        if workspace is None and root is None:
            raise RunDataError("a run's data is read from its workspace or from a folder")
        self.workspace = Path(workspace) if workspace is not None else None
        self.run_id = run_id
        self.place = run_place(run_id)
        self.root = Path(root) if root is not None else Path(workspace) / self.place
        self.notes: dict[str, Any] = dict(notes or {})
        self._deliver = deliver
        self.inputs = self.root / FROZEN_INPUTS
        self.data = self.root / DATA_DIR
        if not (self.inputs / MANIFEST_NAME).is_file():
            raise RunDataError(f"run {run_id} has no frozen energy inputs")
        self.manifest: Manifest = narrowed(load_manifest(self.inputs), self.task_scope())

    def task_scope(self) -> dict[str, Any] | None:
        """What the person asked this run to look at: meters, times, a focus."""

        return task_scope(self.root)

    # Preparation inputs (A01, A04, A05) ---------------------------------------
    def task(self) -> TaskDefinition | None:
        return load_task(self.inputs)

    def parameters(self) -> Parameters | None:
        return load_parameters(self.inputs)

    def confirmations(self) -> Confirmations | None:
        return load_confirmations(self.inputs)

    def parameter_set(self) -> ParameterSet:
        if getattr(self, "_parameter_set", None) is None:
            production = self.manifest.production
            try:
                period = self.period()
            except RunDataError:
                period = None
            self._parameter_set = ParameterSet(
                self.parameters(),
                self.confirmations(),
                period,
                production.product_column if production else None,
            )
        return self._parameter_set

    # Paths -----------------------------------------------------------------
    def series_path(self, meter_id: str) -> Path:
        self.manifest.meter(meter_id)
        return self.data / "series" / f"{meter_id}.csv"

    def path(self, name: str) -> Path:
        return self.data / name

    def shown(self, path: Path) -> str:
        """A path this reads, as it is in the run's directory, relative to the workspace."""

        return (self.place / Path(path).relative_to(self.root)).as_posix()

    def note(self, name: str) -> Any | None:
        """A JSON file of the run's data (``energy/<name>``): as handed over, else as in the folder; None without it."""

        if name in self.notes:
            return self.notes[name]
        path = self.path(name)
        return read_json(path) if path.is_file() else None

    def deliver(self, name: str, data: bytes) -> str:
        """Write a file of the run (``name`` relative to its directory); its path relative to the workspace."""

        relative = (self.place / name).as_posix()
        if self._deliver is not None:
            self._deliver(relative, data)
        elif self.workspace is None:
            raise RunDataError(f"nowhere to write {name}: the run's data was read from a folder")
        else:
            write_bytes(self.workspace / relative, data)
        return relative

    def save_json(self, name: str, value: Any) -> str:
        """Write a JSON file of the run's data (``energy/<name>``) and read it from now on; its path relative to the workspace."""

        data = json_bytes(value)
        self.notes[name] = json.loads(data)
        return self.deliver(f"{DATA_DIR}/{name}", data)

    # Normalized data ---------------------------------------------------------
    def meter_ids(self) -> list[str]:
        return [meter.id for meter in self.manifest.meters]

    def spec(self, meter_id: str) -> MeterSpec:
        try:
            return self.manifest.meter(meter_id)
        except KeyError as exc:
            raise RunDataError(f"unknown meter: {meter_id}") from exc

    def series(self, meter_id: str) -> MeterSeries:
        spec = self.spec(meter_id)
        path = self.series_path(meter_id)
        if not path.is_file():
            raise RunDataError(f"meter {meter_id} has not been prepared")
        kind = series_kind(spec)
        frame = _read_series(str(path), path.stat().st_mtime_ns, kind)
        return MeterSeries(meter_id, kind, frame, spec.interval_minutes)

    def quality(self, meter_id: str) -> MeterQuality:
        meters = read_json(self.path("meters.json"))
        for meter in meters["meters"]:
            if meter["id"] == meter_id:
                return MeterQuality.model_validate(meter["quality"])
        raise RunDataError(f"meter {meter_id} has no quality record")

    def period(self) -> tuple[datetime, datetime]:
        value = read_json(self.path("meters.json"))["period"]
        if value is None:
            raise RunDataError("the run has no data period")
        return (
            pd.Timestamp(value["start"]).to_pydatetime(),
            pd.Timestamp(value["end"]).to_pydatetime(),
        )

    def batches(self) -> list[Batch] | None:
        path = self.path("production.json")
        if not path.is_file():
            return None
        return [Batch.model_validate(item) for item in read_json(path)["batches"]]

    def calendar(self) -> list[CalendarWindow] | None:
        path = self.path("calendar.json")
        if not path.is_file():
            return None
        return [CalendarWindow.model_validate(item) for item in read_json(path)["windows"]]

    def facts(self) -> list[SiteFact] | None:
        path = self.path("facts.json")
        if not path.is_file():
            return None
        return [SiteFact.model_validate(item) for item in read_json(path)["facts"]]

    def tariff(self) -> TariffSchedule | None:
        """The tariffs resolved when the inputs were parsed; None without a tariff."""

        if self.manifest.tariff is None:
            return None
        if getattr(self, "_tariff", None) is None:
            path = self.path("tariff.json")
            if not path.is_file():
                raise RunDataError("the run's tariff has not been prepared")
            data = read_json(path)
            self._tariff = TariffSchedule(
                [TariffSpec.model_validate(item) for item in data["tariffs"]], data["currency"]
            )
        return self._tariff

    def segments(self) -> list[Segment] | None:
        """The state axis cut from the production records; None without them."""

        path = self.path("states.json")
        if not path.is_file():
            return None
        if getattr(self, "_segments", None) is None:
            self._segments = [
                Segment(
                    start=pd.Timestamp(item["start"]).to_pydatetime(),
                    end=pd.Timestamp(item["end"]).to_pydatetime(),
                    running=frozenset(item["running"]),
                    unknown=frozenset(item["unknown"]),
                    recorded=item["recorded"],
                )
                for item in read_json(path)["segments"]
            ]
        return self._segments

    def manifest_origin(self) -> dict[str, Any] | None:
        """How the manifest came about when the model drafted it; None when a person wrote it."""

        path = self.root / ORIGIN_FILE
        return read_json(path) if path.is_file() else None

    def topology(self) -> dict[str, Any] | None:
        """The meters' candidate rows in the asset list and nodes in the plant tree; None without either."""

        path = self.path("topology.json")
        return read_json(path) if path.is_file() else None

    def machine_meter(self, machine: str) -> str | None:
        for meter in self.manifest.meters:
            if machine in meter.production_machines:
                return meter.id
        return None

    def partitions(self) -> dict[str, list[str]]:
        value = read_json(self.path("partitions.json"))
        return {item["partition_id"]: item["meter_ids"] for item in value["partitions"]}

    def scope_meters(self, partition_id: str) -> list[str] | None:
        """The meters a scope may read: a partition's, or every meter for the plant-wide pass."""

        if partition_id == PLANT_SCOPE:
            return self.meter_ids()
        return self.partitions().get(partition_id)

    def assumptions(self) -> list[dict[str, Any]]:
        """The inferences about the data: written in the manifest, then drafted in the run."""

        origin = "manifest-drafted" if self.manifest_origin() else "manifest"
        listed = [
            {**entry.model_dump(mode="json"), "origin": origin, "meter_ids": [], "basis_fact_ids": [], "check_notes": []}
            for entry in self.manifest.assumptions
        ]
        path = self.path("assumptions.json")
        if path.is_file():
            listed += read_json(path)["drafted"]
        return listed


__all__ = [
    "ORIGIN_FILE",
    "PLANT_SCOPE",
    "DATA_DIR",
    "FROZEN_INPUTS",
    "RunDataError",
    "SiteData",
    "freeze_inputs",
    "json_bytes",
    "narrowed",
    "task_scope",
    "write_task_scope",
    "read_json",
    "run_dir",
    "run_place",
    "series_kind",
    "write_json",
]
