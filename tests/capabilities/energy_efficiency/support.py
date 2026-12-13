"""What the energy tests share: starting a candidates run as the pack does, and calling the Tools as the runtime does."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel

from manyselves.capabilities.energy_efficiency.domain.desk import ProbeDesk, as_desk_receipt, serve
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, run_dir
from manyselves.capabilities.energy_efficiency.start import start
from manyselves.capabilities.energy_efficiency.types import CandidatesRequest
from manyselves.runtime.durable import JournalEntry, StartContext


def start_candidates(workspace: Path, run_id: str, values: dict[str, Any]) -> None:
    """Start energy-candidates without the runtime: freeze the input folder and write the task's scope (``start.py``)."""

    ctx = StartContext(run_id=run_id, entry="energy-candidates", workspace=Path(workspace), run_dir=run_dir(workspace, run_id))
    start(ctx, CandidatesRequest.model_validate(values))


class Conversation:
    """The calls of one model conversation, numbered and counted as the runtime does, served as the Tools serve them."""

    def __init__(self, workspace: Path, run_id: str, limit: int = 8, conversation_id: str = "ask") -> None:
        self.desk, self.site, self.limit, self.conversation_id = ProbeDesk(), SiteData(workspace, run_id), limit, conversation_id
        self.entries: list[JournalEntry] = []

    def __call__(self, tool: str, request: BaseModel) -> dict[str, Any]:
        kept: list[Any] = []
        used = sum(1 for entry in self.entries if not entry.free)
        ctx = type("Call", (), {"receipt": f"R{len(self.entries) + 1}", "conversation_id": self.conversation_id, "history": list(self.entries),
                                "budget": type("Budget", (), {"limit": self.limit, "used": used})(), "keep": kept.append})()
        view, free = serve(self.desk, tool, self.site, request, ctx)
        self.entries.append(JournalEntry(receipt=ctx.receipt, seq=len(self.entries) + 1, tool=tool, arguments=request.model_dump(mode="json"),
                                         state="rejected" if free else "ok", result=view, free=free, conversation_id=self.conversation_id,
                                         detail=kept[0]))
        return view

    def kept(self) -> list[dict[str, Any]]:
        """The whole receipts the Tools kept with the journaled calls, in order."""

        return [as_desk_receipt(entry) for entry in self.entries]
