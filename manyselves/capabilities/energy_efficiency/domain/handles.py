"""Compatibility shim — real implementation lives in manyselves.kits.grounding."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from manyselves.kits.grounding import (  # noqa: F401
    HANDLE,
    Column,
    HandleError,
    handle_part,
)
from manyselves.kits.grounding import (
    Foundation as _Foundation,
)
from manyselves.kits.grounding import (
    Table as _Table,
)

SCHEMA = "manyselves.energy.foundation.table.1"


class Table(_Table):
    """Energy-specific Table that defaults schema_version to SCHEMA."""

    def as_dict(self, *, schema_version: str = SCHEMA) -> dict[str, Any]:  # type: ignore[override]
        return super().as_dict(schema_version=schema_version)


class Foundation(_Foundation):
    """Energy-specific Foundation that defaults schema filter to SCHEMA."""

    @classmethod
    def load(cls, directory: Path, *, schema: str | None = SCHEMA) -> "Foundation":  # type: ignore[override]
        return super().load(directory, schema=schema)  # type: ignore[return-value]


__all__ = ["Column", "Foundation", "HANDLE", "HandleError", "SCHEMA", "Table", "handle_part"]
