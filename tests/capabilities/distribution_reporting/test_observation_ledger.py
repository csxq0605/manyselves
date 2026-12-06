"""A routed source observation is judged once, by the subsection the ownership rules name."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from manyselves.capabilities.distribution_reporting.runtime.models.agentic import (
    ObservationAssessment,
    PartAssessment,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    EvidenceItem,
    SourceLocation,
)
from manyselves.capabilities.distribution_reporting.runtime.observation_ledger import (
    build_observation_ledger,
)
from tests.capabilities.distribution_reporting.support import write_facts as _write_facts


def _load_row(evidence_id: str, module_id: str, submodule_id: str, row: int) -> EvidenceItem:
    return EvidenceItem(
        id=evidence_id, subject=f"1#配电房/G{row}", fact="运行电流=120A；变压器容量=630kVA",
        value=19.0, unit="%", needs_confirmation=True,
        module_id=module_id, submodule_id=submodule_id,
        source=SourceLocation(file_id="s4-4", path=Path("Inputs/S4-4.xlsx"), sheet="负荷",
                              cell=f"C{row}:E{row}", row=row, column="C"),
    )


def _items() -> list[EvidenceItem]:
    # Mapper order: 2.4.4 first (infrared reading), then the 2.2.2.1 copy.
    return [
        _load_row("E-0001", "2.4", "2.4.4", 5),
        _load_row("E-0002", "2.2", "2.2.2.1", 5),
        _load_row("E-0003", "2.4", "2.4.4", 6),
        _load_row("E-0004", "2.2", "2.2.2.1", 6),
    ]


def test_ownership_rules_pick_the_owner_over_mapper_order(tmp_path):
    # Heating belongs to 2.2.2.1 (低压配电设备发热情况) although the mapper lists 2.4.4 first.
    _write_facts(tmp_path, _items())
    ledger = build_observation_ledger(tmp_path, "facts")
    assert [group.observation_id for group in ledger.groups] == ["O-0001", "O-0002"]
    assert ledger.groups[0].owner.evidence_id == "E-0002"
    assert [route.evidence_id for route in ledger.groups[0].references] == ["E-0001"]
    assert ledger.groups[0].exact_routed_copy
    assert ledger.owner_for_reference("E-0001").submodule_id == "2.2.2.1"
    assert ledger.owner_for_reference("E-0002") is None


def test_unlisted_route_sets_fall_back_to_the_first_mapper_route(tmp_path):
    items = [
        _load_row("E-0001", "2.3", "2.3.1", 5),
        _load_row("E-0002", "2.4", "2.4.2.4", 5),
    ]
    _write_facts(tmp_path, items)
    ledger = build_observation_ledger(tmp_path, "facts")
    assert ledger.groups[0].owner.evidence_id == "E-0001"


def _module(part_id: str, records: list[dict], narrative: str = "") -> SimpleNamespace:
    # The checks read only assessments and prose; a full ModuleSubmission adds nothing here.
    return SimpleNamespace(
        assessments={part_id: PartAssessment(records=[
            ObservationAssessment.model_validate(record) for record in records
        ])},
        submodule_narratives={part_id: narrative},
    )


