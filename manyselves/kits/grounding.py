"""Domain-neutral foundation tables and handle resolution for capability packs."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Handle pattern
# ---------------------------------------------------------------------------

HANDLE = re.compile(r"^[A-Z]{2,5}(\.[\w\-:]+)+$")
_PART = re.compile(r"[^\w\-:]+")


def handle_part(value: Any) -> str:
    text = str(value)
    cleaned = _PART.sub("_", text).strip("_")
    if cleaned == text:
        return text
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
    return f"{cleaned}-{digest[:4]}" if cleaned else f"X{digest[:6]}"


# ---------------------------------------------------------------------------
# Column / Table
# ---------------------------------------------------------------------------


@dataclass
class Column:
    unit: str | None
    method: str
    basis: str = "DERIVED"
    status: str = "CONFIRMED"
    assumption_ids: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "unit": self.unit,
            "basis": self.basis,
            "status": self.status,
            "method": self.method,
            "assumption_ids": list(self.assumption_ids),
        }


class Table:
    def __init__(
        self,
        name: str,
        description: str,
        key_columns: list[str],
        columns: dict[str, Column],
        limits: list[str] | None = None,
    ) -> None:
        if not re.fullmatch(r"[A-Z]{2,5}", name):
            raise ValueError(f"table names are 2-5 capital letters, not {name!r}")
        self.name = name
        self.description = description
        self.key_columns = key_columns
        self.columns = columns
        self.limits = list(limits or [])
        self.rows: list[dict[str, Any]] = []
        self._ids: set[str] = set()

    def add(
        self,
        keys: list[Any],
        values: dict[str, Any],
        *,
        status: str | None = None,
        limits: list[str] | None = None,
        assumption_ids: list[str] | None = None,
    ) -> str:
        if len(keys) != len(self.key_columns):
            raise ValueError(f"{self.name}: {len(self.key_columns)} keys expected")
        unknown = set(values) - set(self.columns)
        if unknown:
            raise ValueError(f"{self.name}: unknown columns {sorted(unknown)}")
        row_id = ".".join([self.name, *(handle_part(key) for key in keys)])
        if row_id in self._ids:
            raise ValueError(f"{self.name}: row {row_id} repeats")
        self._ids.add(row_id)
        row = {"id": row_id, **dict(zip(self.key_columns, keys, strict=True)), **values}
        row["status"] = status
        row["limits"] = list(limits or [])
        row["assumption_ids"] = sorted(set(assumption_ids or []))
        self.rows.append(row)
        return row_id

    def as_dict(self, *, schema_version: str) -> dict[str, Any]:
        return {
            "table": self.name,
            "schema_version": schema_version,
            "description": self.description,
            "key_columns": self.key_columns,
            "columns": {name: column.as_dict() for name, column in self.columns.items()},
            "limits": self.limits,
            "rows": self.rows,
        }


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class HandleError(ValueError):
    """A handle that names nothing in the foundation."""


# ---------------------------------------------------------------------------
# Foundation
# ---------------------------------------------------------------------------


class Foundation:
    """Read access to a run's foundation tables by handle."""

    def __init__(self, tables: dict[str, dict[str, Any]]) -> None:
        self.tables = tables
        self._rows: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
        for table in tables.values():
            for row in table["rows"]:
                self._rows[row["id"]] = (table, row)

    @classmethod
    def load(cls, directory: Path, *, schema: str | None = None) -> "Foundation":
        """Load all JSON foundation files from *directory*.

        If *schema* is ``None`` (default) every file whose ``schema_version``
        field is present is accepted.  Pass an explicit schema string to
        restrict loading to files with that exact version.
        """
        tables: dict[str, dict[str, Any]] = {}
        for path in sorted(Path(directory).glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            version = data.get("schema_version")
            if version is None:
                continue
            if schema is not None and version != schema:
                continue
            tables[data["table"]] = data
        return cls(tables)

    def row(self, row_id: str) -> dict[str, Any]:
        if row_id not in self._rows:
            raise HandleError(f"没有这一行：{row_id}")
        return self._rows[row_id][1]

    def split(self, handle: str) -> tuple[str, str | None]:
        if not HANDLE.match(handle or ""):
            raise HandleError(f"不是句柄：{handle!r}（形如 SL.<表编号>.ALL_IDLE.p50_kw）")
        if handle in self._rows:
            return handle, None
        row_id, _, column = handle.rpartition(".")
        if row_id in self._rows:
            table = self._rows[row_id][0]
            if column in table["columns"]:
                return row_id, column
            raise HandleError(f"{row_id} 没有列 {column}（有：{', '.join(table['columns'])}）")
        raise HandleError(f"底座里没有 {handle}")

    def value(self, handle: str) -> dict[str, Any]:
        row_id, column = self.split(handle)
        table, row = self._rows[row_id]
        if column is None:
            raise HandleError(
                f"{handle} 是一行，不是一个值；在后面加列名，例如 {handle}.{next(iter(table['columns']))}"
            )
        header = table["columns"][column]
        return {
            "id": handle,
            "value": row.get(column),
            "unit": header["unit"],
            "basis": header["basis"],
            "status": row["status"] or header["status"],
            "method": header["method"],
            "limits": [*table["limits"], *row["limits"]],
            "assumption_ids": sorted({*header["assumption_ids"], *row["assumption_ids"]}),
        }

    def rows(self, table: str, **filters: Any) -> list[dict[str, Any]]:
        data = self.tables.get(table)
        if data is None:
            raise HandleError(f"没有表 {table}（有：{', '.join(sorted(self.tables))}）")
        unknown = set(filters) - set(data["key_columns"])
        if unknown:
            raise HandleError(f"表 {table} 只能按 {data['key_columns']} 筛选")
        return [
            row
            for row in data["rows"]
            if all(str(row.get(name)) == str(value) for name, value in filters.items())
        ]


# ---------------------------------------------------------------------------
# Domain-neutral slot helpers
# ---------------------------------------------------------------------------


def format_value(value: float, unit: str) -> str:
    return f"{float(value):g}{unit or ''}"


def strip_slots(text: str, *patterns: re.Pattern[str]) -> str:
    for pat in patterns:
        text = pat.sub("", text)
    return text


__all__ = [
    "Column",
    "Foundation",
    "HANDLE",
    "HandleError",
    "Table",
    "format_value",
    "handle_part",
    "strip_slots",
]
