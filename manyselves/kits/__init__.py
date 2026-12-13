"""Shared kit utilities for capability packs.

Re-exports the most commonly used helpers so pack authors can write::

    from manyselves.kits.tabular import add_table_sheet, write_json_atomic
    from manyselves.kits.grounding import Foundation, Table, Column
    from manyselves.kits.review_loop import revise_rounds, pack_batches
"""

from manyselves.kits import docx_ooxml, grounding, review_loop, tabular

__all__ = ["docx_ooxml", "grounding", "review_loop", "tabular"]
