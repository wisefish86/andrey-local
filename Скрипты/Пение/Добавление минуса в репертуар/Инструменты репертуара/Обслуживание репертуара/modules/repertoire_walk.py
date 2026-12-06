"""Shared safe recursive walk for repertoire maintenance modules.

All stages traverse nested thematic folders; excluded folder names are
pruned at every depth, including the staging area and its descendants.
"""
from __future__ import annotations

import os
from pathlib import Path

INTERNAL_FOLDERS = frozenset({"+", "txt", "video", "лирика — бэкап"})


def excluded_names(cfg: dict, *, include_internal: bool = True) -> set[str]:
    names = {name.casefold() for name in cfg["excluded_folders"]}
    if include_internal:
        names.update(INTERNAL_FOLDERS)
    return names


def linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def walk_repertoire(root: Path, excluded: set[str]):
    """Yield (folder, filenames) recursively, excluding linked directories.

    Never follow symlinks/junctions. A matching excluded folder blocks its
    entire subtree, regardless of how deeply it is nested.
    """
    def walk_error(exc):
        raise exc

    for current, dirs, filenames in os.walk(root, followlinks=False, onerror=walk_error):
        folder = Path(current)
        dirs[:] = sorted((name for name in dirs
                          if name.casefold() not in excluded
                          and not linked(folder / name)), key=str.casefold)
        yield folder, filenames


def marked_mp3s(folder: Path, filenames: list[str], marker: str) -> list[Path]:
    return sorted(
        (folder / name for name in filenames
         if (folder / name).suffix.casefold() == ".mp3"
         and marker in name
         and (folder / name).is_file()
         and not linked(folder / name)),
        key=lambda p: p.name.casefold(),
    )
