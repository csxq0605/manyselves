"""Capability-owned project and reference research runtime primitives."""

from .project_evidence import ProjectEvidenceIndex, project_evidence_locator
from .reference_library import (
    KnowledgeNamespace,
    ReferenceDocument,
    ReferenceHit,
    ReferenceLibrary,
)

__all__ = [
    "KnowledgeNamespace",
    "ProjectEvidenceIndex",
    "ReferenceDocument",
    "ReferenceHit",
    "ReferenceLibrary",
    "project_evidence_locator",
]
