"""full-report's photo reading steps: the existing photo reading functions (migration phase M).

Each step builds the value its YAML Tool took and calls the function that
Tool called (``runtime/photo_reading.py``): the photos still to read
over the fixed lanes, one lane's photos, one reading accepted against the
recorded values the reader never sees, and all of the run's readings
persisted.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.models.preparation import PreparationContext
from ..types import (
    PhotoItem,
    PhotoPlan,
    PhotoReading,
    PhotoSubmission,
    PhotoSummary,
    Preparation,
    YesNo,
)
from .front import call, front
from .run_files import TREE


@step(id="prepare-photo-reading", legacy_files=True, files=(*TREE, "preparation/photo-readings.json"))
def prepare_photo_reading(ctx: StepContext, context: Preparation) -> PhotoPlan:
    """Plan the photos still to read in this run over fixed lanes."""

    return call(ctx, front(ctx).photos.prepare, context, PreparationContext)


@step(id="photo-reading-requires-agent", legacy_files=True, files=TREE)
def photo_reading_requires_agent(ctx: StepContext, plan: PhotoPlan) -> YesNo:
    """Select whether any photo still needs the photo reader."""

    return call(ctx, front(ctx).photos.requires_agent, plan)


@step(id="select-photo-reading-lane", legacy_files=True, files=TREE)
def select_photo_reading_lane(ctx: StepContext, plan: PhotoPlan, lane_id: str) -> list[PhotoItem]:
    """Select the photos assigned to one lane."""

    return call(ctx, front(ctx).photos.select_lane, {"plan": plan, "lane_id": lane_id})


@step(id="accept-photo-reading", legacy_files=True, files=(*TREE, "preparation/photo-expected.json"))
def accept_photo_reading(ctx: StepContext, item: PhotoItem, result: PhotoSubmission) -> PhotoReading:
    """Accept one typed photo reading."""

    return call(ctx, front(ctx).photos.accept, {"item": item, "result": result})


@step(id="reduce-photo-reading", legacy_files=True, files=(*TREE, "preparation/photo-readings.json"))
def reduce_photo_reading(ctx: StepContext, plan: PhotoPlan, outcomes: dict[str, Any]) -> PhotoSummary:
    """Persist all photo readings of this run."""

    return call(ctx, front(ctx).photos.reduce, {"plan": plan, "outcomes": outcomes})
