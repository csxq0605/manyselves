"""Action and definition ids -> the source line that wrote them."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..errors import Site


@dataclass
class SourceMap:
    actions: dict[tuple[str, str], Site] = field(default_factory=dict)
    definitions: dict[tuple[str, str], Site] = field(default_factory=dict)

    def locate(self, text: str, workflow: str | None = None) -> Site | None:
        """The source of the longest action or definition id named in a kernel error."""

        candidates: list[tuple[int, Site]] = []
        for (owner, action_id), site in self.actions.items():
            if workflow is not None and owner != workflow:
                continue
            if _names(text, action_id):
                candidates.append((len(action_id), site))
        for (_kind, definition_id), site in self.definitions.items():
            if _names(text, definition_id):
                candidates.append((len(definition_id), site))
        if not candidates:
            return None
        return max(candidates, key=lambda candidate: candidate[0])[1]

    def as_json(self, root: Any = None) -> dict[str, Any]:
        return {
            "actions": {f"{owner}#{action}": site.relative(root) for (owner, action), site in self.actions.items()},
            "definitions": {f"{kind}:{name}": site.relative(root) for (kind, name), site in self.definitions.items()},
        }


def _names(text: str, identifier: str) -> bool:
    return re.search(rf"(?<![\w-]){re.escape(identifier)}(?![\w-])", text) is not None


__all__ = ["SourceMap"]
