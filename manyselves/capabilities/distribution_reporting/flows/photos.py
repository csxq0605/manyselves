"""full-report's photo reading: the flow, as the YAML wrote it (migration phase M).

The program plans the photos still to read in this Run over eight fixed
lanes.  The lanes run side by side; in each, every photo is read in a new
conversation of the photo reader and the reading is accepted by the
program against the recorded values the reader never sees.  The program
then persists all of the Run's readings.  full-report (YAML) calls it by
its workflow id, its context under the YAML's variable
(``preparation-context``).
"""

from __future__ import annotations

from manyselves.packkit import Conversation, Flow, Fresh, flow, in_order, together, value, when

from ..model_steps.photos import read_photo
from ..roles import PHOTO_READER
from ..runtime.models.photo_reading import PHOTO_READING_LANES
from ..steps.photos import (
    accept_photo_reading,
    photo_reading_requires_agent,
    prepare_photo_reading,
    reduce_photo_reading,
    select_photo_reading_lane,
)
from ..types import PhotoItem, PhotoPlan, PhotoReading, PhotoSummary, Preparation


def _lane(lane: str) -> Flow:
    """Lane ``lane``: its photos one by one, each read in a new conversation (the YAML's instance of it)."""

    @flow(id=f"read-one-photo-{lane}", description=f"Read and accept one photo of lane {lane}")
    def read_one(item: PhotoItem, conversation: Conversation) -> PhotoReading:
        submission = read_photo(item, conversation=conversation, call_id=f"read-photo-{lane}")
        return accept_photo_reading(item=item, result=submission, call_id=f"accept-photo-reading-{lane}")

    @flow(id=f"distribution-photo-reading-lane-{lane}", max_iterations=5000,
          description=f"Photo reading lane {lane}, one photo per reader turn")
    def read_lane(plan: PhotoPlan) -> list[PhotoReading]:
        photos = select_photo_reading_lane(plan=plan, lane_id=lane, call_id=f"select-photo-lane-{lane}")
        return in_order(photos, read_one, conversation=Fresh(PHOTO_READER, key=f"photo-reading-lane-{lane}"),
                        call_id=f"each-photo-lane-{lane}")

    return read_lane


LANES = {lane: _lane(lane) for lane in PHOTO_READING_LANES}


@flow(id="distribution-photo-reading", input_variable="preparation-context")
def photo_reading(context: Preparation) -> PhotoSummary:
    """Read every project photo once per run against its bound table records."""

    plan = prepare_photo_reading(context)
    needed = photo_reading_requires_agent(plan)
    outcomes = when(
        needed.truthy(),
        then=lambda: together(
            call_id="photo-reading-lanes",
            concurrency=len(LANES),
            **{lane: (lambda lane=lane: LANES[lane](plan, call_id=f"read-photo-lane-{lane}")) for lane in LANES},
        ),
        otherwise=lambda: value({}, type=dict),
        call_id="choose-photo-reading-path",
    )
    return reduce_photo_reading(plan=plan, outcomes=outcomes)
