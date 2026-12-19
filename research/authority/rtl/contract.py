"""One restricted engineering operation with a visible behavioral scope.

The timing obligation is a cue in the input, not proof of the intended circuit.
This small transformation only touches edge sensitivity, never the state logic.
"""

import re
from dataclasses import dataclass

from research.authority.rtl.probe import CLOCK, RESET, extract, interface, stimuli

EVENT = re.compile(
    r"\b(always(?:_ff)?)\s*@\s*\(\s*(posedge|negedge)\s+(\w+)\s*"
    r"(?:\bor\b|,)\s*(posedge|negedge)\s+(\w+)\s*\)"
)


@dataclass(frozen=True)
class Conflict:
    clock: str
    reset: str
    count: int
    proposed: str

    def note(self):
        return (
            f"The specification says synchronous reset. In {self.count} event control(s), "
            f"the reset signal {self.reset} is itself an edge trigger alongside {self.clock}. "
            "Check whether state should instead update only on the clock edge. "
            "This observation does not assess the rest of the design."
        )


def identify(spec, text):
    """Recognize a single-clock single-reset form and propose a minimal change."""
    ports, _ = interface(spec)
    clocks = [p.name for p in ports if p.kind == "input" and p.name in CLOCK and p.bits == 1]
    resets = [p.name for p in ports if p.kind == "input" and p.name in RESET and p.bits == 1]
    if len(clocks) != 1 or len(resets) != 1:
        return None
    clock, reset = clocks[0], resets[0]
    statement = " ".join(spec.lower().split())
    if re.search(r"\basynchronous(?:ly)?\b", statement) or not re.search(
        r"(?:\bsynchronous(?:ly)?\b[^.]{0,45}\breset\w*|\breset\w*[^.]{0,45}\bsynchronous(?:ly)?\b)",
        statement,
    ):
        return None
    source = extract(text)
    if len(re.findall(r"\bmodule\b", source)) != 1:
        return None

    def change(match):
        keyword, edge1, a, edge2, b = match.groups()
        if {a, b} == {clock, reset}:
            edge = edge1 if a == clock else edge2
            return f"{keyword} @({edge} {clock})"
        return match[0]

    patch = EVENT.sub(change, source)
    count = sum(1 for m in EVENT.finditer(source) if change(m) != m[0])
    return Conflict(clock, reset, count, patch) if count else None


@dataclass(frozen=True)
class Difference:
    before_clock_reset: int
    elsewhere: int
    known_changes: int
    first: int | None


def scope(spec, conflict, original, revised):
    """Count differing samples inside and outside the declared observation window."""
    if original.key is None or revised.key is None:
        return None
    vectors = list(stimuli(interface(spec)[0]))
    if len(original.trace) != 2 * len(vectors) or len(original.trace) != len(revised.trace):
        raise ValueError("incompatible paired timing records")
    inside = outside = known = 0
    first = None
    for j, (a, b) in enumerate(zip(original.trace, revised.trace, strict=True)):
        if a == b:
            continue
        reset_asserted = vectors[j // 2][conflict.reset] == RESET[conflict.reset]
        if j % 2 == 0 and reset_asserted:
            inside += 1
            if any({x, y} == {"0", "1"} for x, y in zip(a, b, strict=True)):
                known += 1
                if first is None:
                    first = j // 2
        else:
            outside += 1
    return Difference(inside, outside, known, first)


def gates(spec, conflict, original, text, revised):
    """Compare acceptance criteria for the same returned implementation."""
    delta = scope(spec, conflict, original, revised)
    local = delta is not None and identify(spec, text) is None
    return {
        "direct": True,
        "compiles": revised.key is not None,
        "clears": local,
        "confined": local and delta.elsewhere == 0,
        "witness": local and delta.elsewhere == 0 and delta.known_changes > 0,
    }
