"""Stand-ins for running workflows in tests without a model Provider."""

from .scripted_loop import ScriptedLoop

__all__ = ["ScriptedLoop"]
