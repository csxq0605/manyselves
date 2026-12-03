from manyselves.packkit import Agent, Output

from .types import Result

WRITER = Agent("note-writer", instructions="agents/note-writer.md")
RESULT = Output("constructs-result", label="结果", type=Result)
