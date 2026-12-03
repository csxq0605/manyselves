from manyselves.packkit import model_step

from .roles import WRITER
from .types import Item, Note


@model_step(agent=WRITER, prompt="prompts/note-item.md")
def note_item(item: Item) -> Note:
    """Note one item."""
