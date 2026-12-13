"""Re-export shim — real implementation lives in manyselves.kits.tabular."""

from manyselves.kits.tabular import (  # noqa: F401
    add_list_validation,
    add_table_sheet,
    paint_columns,
    read_checked_sheet,
    sanitize_cell,
    style_sheet,
)

__all__ = [
    "add_list_validation",
    "add_table_sheet",
    "paint_columns",
    "read_checked_sheet",
    "sanitize_cell",
    "style_sheet",
]
