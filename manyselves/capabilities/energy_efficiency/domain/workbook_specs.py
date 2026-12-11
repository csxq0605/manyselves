from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml


@lru_cache(maxsize=1)
def load_workbook_specs() -> dict[str, Any]:
    return yaml.safe_load(Path(__file__).with_name("workbook_specs.yaml").read_text(encoding="utf-8"))
