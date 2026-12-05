"""The photo reader's turn: a prompt file and the photo itself.

The reader copies what one photo shows, given where it sits in the table;
whether that matches the records, which the reader never sees, is the
flow's program step (``accept-photo-reading``).
"""

from __future__ import annotations

from manyselves.kernel.definitions import TaskImageInput
from manyselves.packkit import model_step

from ..types import PhotoItem, PhotoSubmission

# The agent stays the YAML one (agents/photo-reader.md) until D6d.
PHOTO_READER = "photo-reader"


@model_step(
    id="photo-reading",
    agent=PHOTO_READER,
    prompt="prompts/photo-reading.md",
    image=TaskImageInput(path_field="photo_path", media_type_field="media_type"),
    attention_budget_tokens=50000,
    recovery="typed-turn-recovery",
)
def read_photo(item: PhotoItem) -> PhotoSubmission:
    """Copy what one project photo shows, given where it sits in the table."""
