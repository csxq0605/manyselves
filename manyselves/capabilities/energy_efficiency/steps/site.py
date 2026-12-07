"""The site as the Tools and the diagnosis's steps read it, kept in the Run's store by content.

The read-only Tools (``tools.py``) and the diagnosis's steps after its base
read the run's frozen inputs and normalized data.  ``snapshot_site`` keeps
those files by content once they are final for them (after the diagnosis's
base) and publishes them as ``site``.  What reads it reads them as a folder
of the Run's store (``site_data``), so what it answers depends on the
content it read, not on what is in the run's directory when it is called.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step

from ..domain.diagnosis_assume import PERSON_REGISTER
from ..domain.store import DATA_DIR, FROZEN_INPUTS, ORIGIN_FILE, SiteData
from ..types import Site

SITE = "site"
# The folders a Run keeps frozen when it is executed again (``pack.py``): the input folder and the register a person changed.
FROZEN = (FROZEN_INPUTS, PERSON_REGISTER)


def _kept(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for folder in (*FROZEN, DATA_DIR):
        for path in sorted((root / folder).rglob("*")):
            relative = path.relative_to(root)
            if path.is_file() and not any(part.startswith(".") for part in relative.parts) and path.suffix != ".tmp":
                files[relative.as_posix()] = path
    if (root / ORIGIN_FILE).is_file():
        files[ORIGIN_FILE] = root / ORIGIN_FILE
    return files


@step(id="snapshot-site", publishes=SITE, legacy_files=True)
def snapshot_site(ctx: StepContext) -> Site:
    """Keep the run's frozen inputs and normalized data by content, as the Tools and the steps after will read them."""

    return Site(run_id=ctx.run_id, files=ctx.keep_files(_kept(ctx.legacy.run_dir)))


def site_data(ctx: Any, *, notes: dict[str, Any] | None = None,
              deliver: Callable[[str, bytes], Any] | None = None) -> SiteData:
    """The published site as ``SiteData``: read from its folder, with ``notes`` over it; what it writes goes to ``deliver``."""

    site = ctx.read(SITE, Site)
    return SiteData(None, site.run_id, root=ctx.folder(site.files), notes=notes, deliver=deliver)
