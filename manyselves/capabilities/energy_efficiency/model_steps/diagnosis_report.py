"""The formal report's model turns: the existing YAML tasks, word for word (migration phase M)."""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

from ..types import RewriteRequest, SectionRewrite


@model_step(task=LegacyTask("rewrite-diagnosis-section"))
def rewrite_section(request: RewriteRequest) -> SectionRewrite:
    """Write one section again under what a person chose."""


@model_step(task=LegacyTask("fix-diagnosis-section"))
def fix_section(request: RewriteRequest) -> SectionRewrite:
    """Correct a section written again once, in the conversation that wrote it."""
