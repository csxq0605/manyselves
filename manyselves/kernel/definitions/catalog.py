"""Capability registration and cross-capability workflow lookup."""

from dataclasses import dataclass
from pathlib import PurePath

from .models import CapabilityDefinition, DefinitionKind, WorkflowDefinition
from .registry import DefinitionRegistry


class CapabilityCatalogError(ValueError):
    """Raised when discovered capability definitions cannot share one catalog."""


@dataclass(frozen=True, slots=True)
class LoadedCapability:
    """One loaded capability bundle and its source definition file."""

    definition: CapabilityDefinition
    registry: DefinitionRegistry
    source: PurePath


class CapabilityCatalog:
    """Index capability bundles and resolve globally addressable workflows."""

    def __init__(self) -> None:
        self._capabilities: dict[str, LoadedCapability] = {}
        self._workflows: dict[str, tuple[LoadedCapability, WorkflowDefinition]] = {}

    def add(
        self,
        definition: CapabilityDefinition,
        registry: DefinitionRegistry,
        source: PurePath,
    ) -> LoadedCapability:
        if definition.id in self._capabilities:
            previous = self._capabilities[definition.id]
            raise CapabilityCatalogError(
                f"duplicate capability id: {definition.id}: "
                f"{previous.source} and {source}"
            )
        loaded = LoadedCapability(
            definition=definition,
            registry=registry,
            source=source,
        )
        workflows = tuple(registry.all(DefinitionKind.WORKFLOW))
        for workflow in workflows:
            if not isinstance(workflow, WorkflowDefinition):
                continue
            if workflow.id in self._workflows:
                owner, _previous = self._workflows[workflow.id]
                raise CapabilityCatalogError(
                    f"duplicate workflow id: {workflow.id}: "
                    f"{owner.definition.id} and {definition.id}"
                )
        self._capabilities[definition.id] = loaded
        for workflow in workflows:
            if isinstance(workflow, WorkflowDefinition):
                self._workflows[workflow.id] = (loaded, workflow)
        return loaded

    def all(self) -> tuple[LoadedCapability, ...]:
        return tuple(
            self._capabilities[capability_id]
            for capability_id in sorted(self._capabilities)
        )

    def require(self, capability_id: str) -> LoadedCapability:
        try:
            return self._capabilities[capability_id]
        except KeyError as exc:
            raise CapabilityCatalogError(
                f"unknown capability id: {capability_id}"
            ) from exc

    def require_workflow(
        self,
        workflow_id: str,
    ) -> tuple[LoadedCapability, WorkflowDefinition]:
        try:
            return self._workflows[workflow_id]
        except KeyError as exc:
            raise CapabilityCatalogError(
                f"unknown workflow id: {workflow_id}"
            ) from exc
