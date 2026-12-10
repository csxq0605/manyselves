from pathlib import Path

_CANONICAL_TOP_DIRS = ("Inputs", "Knowledge", "Templates", "Work", "Outputs")
_INTERNAL_METADATA_DIRS = (".manyselves", ".checkpoints")


def suggest_canonical_path(path: str) -> str | None:
    p = Path(path)
    parts = list(p.parts)
    if not parts:
        return None

    # Historical prefix hint only; do not auto-correct.
    if parts and parts[0].lower() == "project":
        trimmed = Path(*parts[1:]).as_posix() if len(parts) > 1 else ""
        if trimmed:
            return trimmed
        return None

    first = parts[0]
    for canonical in _CANONICAL_TOP_DIRS:
        if first.lower() == canonical.lower() and first != canonical:
            rest = Path(*parts[1:]).as_posix() if len(parts) > 1 else ""
            return f"{canonical}/{rest}" if rest else canonical
    return None


def is_internal_metadata_path(file_path: Path, workspace: Path) -> bool:
    try:
        rel = file_path.relative_to(workspace)
    except ValueError:
        return False
    return rel.parts and rel.parts[0] in _INTERNAL_METADATA_DIRS


def is_internal_metadata_rel(rel_posix: str) -> bool:
    return rel_posix in _INTERNAL_METADATA_DIRS or rel_posix.startswith(".manyselves/") or rel_posix.startswith(".checkpoints/")


def resolve_and_validate_path(path: str, workspace: Path) -> Path:
    path_obj = Path(path)
    if path_obj.is_absolute():
        raise ValueError(f"Absolute paths are not allowed: {path}. Please use paths relative to the workspace.")

    if ".." in path_obj.parts:
        raise ValueError(f"Path traversal with '..' is not allowed: {path}")

    resolved = (workspace / path_obj).resolve()

    try:
        resolved.relative_to(workspace)
    except ValueError:
        raise ValueError(f"Resolved path is outside workspace: {resolved}")

    return resolved
