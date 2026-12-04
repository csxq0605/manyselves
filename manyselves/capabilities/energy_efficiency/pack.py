"""Energy efficiency as a pack.

Everything is Python and prompt files: the four entry flows (``flows/``),
the program steps (``steps/``), the model turns (``model_steps/`` with
``prompts/``), the rules the program checks them by (``rules/``), the
Tools the model calls (``tools/``), what flows between them (``types.py``
and ``domain/``) and the agents (``roles.py`` with ``agents/``).
"""

from manyselves.packkit import Pack

from .adapters.runtime import FROZEN
from .flows.candidates import energy_candidates
from .flows.diagnosis import energy_diagnosis
from .flows.diagnosis_report import energy_diagnosis_report
from .flows.report import energy_report
from .roles import AGENTS, CANDIDATE_REGISTER, DIAGNOSIS, DIAGNOSIS_REPORT, REPORT
from .start import start

_DESCRIPTION = (
    "Find energy-loss items in meter data by program lenses (loss = actual − reference), let the analyst look "
    "where the lenses cannot see and judge causes, screen the items by the preference rules; a person or the "
    "person's rules choose what the report keeps"
)

PACK = Pack(
    id="energy-efficiency",
    version="0.1.0",
    description=_DESCRIPTION,
    entrypoints=[energy_candidates, energy_report, energy_diagnosis, energy_diagnosis_report],
    agents=AGENTS,
    outputs=[CANDIDATE_REGISTER, REPORT, DIAGNOSIS, DIAGNOSIS_REPORT],
    start=start,
    frozen_inputs=FROZEN,
    # The domain functions the steps wrap still raise plain exceptions for what the data or an answer
    # lacks, so an item's error stays among the items' errors, as before the YAML was gone.
    map_failures="legacy",
)
