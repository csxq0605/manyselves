"""Distribution reporting: the safety consulting report of a distribution room's inspection tables.

The capability is a pack (``pack.py``), written in Python and prompt
files.  The package does not import its pack, so editing a flow does not
change the code digest of every program step.
"""

from pathlib import Path

CAPABILITY_ROOT = Path(__file__).resolve().parent


__all__ = ["CAPABILITY_ROOT"]
