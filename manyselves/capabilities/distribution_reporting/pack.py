"""Distribution reporting as a pack (migration phase M).

render-existing, extract-template-skills and triage-writing-lessons are
written in Python (``flows/``, ``steps/``, ``model_steps/``, ``types.py``,
``start.py``); full-report is still the YAML of ``legacy.yaml``.  In this
phase the model sees what it saw: the tasks, the agent and the contracts it
reads and submits are the YAML ones.

full-report keeps a binding of its own (its preparation's input snapshot,
content snapshot and section tree), so the capability's runtime is the
router of ``adapters/runtime.py``, which runs the Python entrypoints on
this pack's binding.
"""

from manyselves.packkit import LegacyYaml, Pack

from .flows.lessons import triage_writing_lessons
from .flows.render import render_existing
from .flows.template_skills import extract_template_skills
from .start import start

# render-existing's frozen source stays with the Run when it is executed again.
FROZEN_INPUTS = ("input-snapshot.json", "frozen-project")


def _no_tools(_workspace: object) -> dict[str, object]:
    # The YAML entrypoint (full-report) runs in its own binding, with its own Tools.
    return {}


PACK = Pack(
    id="distribution-reporting",
    version="1.0.0",
    description="Declarative distribution reporting capability",
    entrypoints=[render_existing, extract_template_skills, triage_writing_lessons],
    start=start,
    frozen_inputs=FROZEN_INPUTS,
    legacy=LegacyYaml(capability_file="legacy.yaml", tool_implementations=_no_tools, entrypoints=("full-report",)),
    runtime="manyselves.capabilities.distribution_reporting.adapters.runtime:build_runtime_binding",
)
