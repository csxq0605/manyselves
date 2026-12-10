from manyselves.packkit import Pack

from .flows.candidates import energy_candidates
from .flows.diagnosis import energy_diagnosis
from .flows.diagnosis_report import energy_diagnosis_report
from .roles import AGENTS, CANDIDATE_RECORD, DIAGNOSIS, DIAGNOSIS_REPORT
from .start import start
from .steps.site import FROZEN

_DESCRIPTION = (
    "Read one site's meter data and compute the program lenses' differences (loss = actual − reference); "
    "the diagnosis asks the business questions of them and investigates each with read-only tools; "
    "a person chooses what the formal report keeps"
)

PACK = Pack(
    id="energy-efficiency",
    version="0.1.0",
    description=_DESCRIPTION,
    entrypoints=[energy_candidates, energy_diagnosis, energy_diagnosis_report],
    agents=AGENTS,
    outputs=[CANDIDATE_RECORD, DIAGNOSIS, DIAGNOSIS_REPORT],
    start=start,
    frozen_inputs=FROZEN,
    # The domain functions the steps wrap still raise plain exceptions for what the data or an answer
    # lacks, so an item's error stays among the items' errors, as before the YAML was gone.
    map_failures="legacy",
)
