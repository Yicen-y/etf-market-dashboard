"""Locate archived evidence within the current data root, including legacy paths."""
import hashlib
from pathlib import Path, PurePosixPath, PureWindowsPath

from .snapshot import resolve_file


def evidence_path(data_root: Path, stored_path: str) -> Path:
    root = Path(data_root).resolve()
    if not isinstance(stored_path, str) or not stored_path:
        raise ValueError("empty evidence path")
    text = stored_path.replace("\\", "/")
    if not text:
        raise ValueError("empty evidence path")
    path = Path(text)
    if path.is_absolute() and path.resolve().is_relative_to(root):
        return resolve_file(root, path.resolve().relative_to(root).as_posix())
    if PurePosixPath(text).is_absolute() or PureWindowsPath(text).is_absolute():
        # Old Windows and WSL archives stored their entire machine path.
        # Always resolve their archive suffix under the new data root.
        parts = PurePosixPath(text).parts
        for marker in ("verification", "raw", "source_events"):
            if marker in parts:
                return resolve_file(root, "/".join(parts[parts.index(marker):]))
        raise ValueError("legacy evidence path has no data-root archive suffix")
    return resolve_file(root, text)


def relative_evidence_path(data_root: Path, path: Path) -> str:
    return evidence_path(data_root, str(path)).relative_to(Path(data_root).resolve()).as_posix()


def evidence_matches(data_root: Path, stored_path: str, digest: str) -> bool:
    try:
        path = evidence_path(data_root, stored_path)
        return path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest
    except (OSError, ValueError, TypeError):
        return False
