"""The photo reader's turn: the existing YAML task, word for word (migration phase M).

The turn is the task as the model sees it now: the photo reader's
instructions, the task's objective and constraints, the photo itself and
its input and output contracts.  Only how the flow calls it is written here.
"""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

from ..types import PhotoItem, PhotoSubmission

# The agent stays the YAML one (agents/photo-reader.md) in migration phase M.
PHOTO_READER = "photo-reader"


@model_step(task=LegacyTask("photo-reading"))
def read_photo(item: PhotoItem) -> PhotoSubmission:
    """Copy what one project photo shows, given where it sits in the table."""
