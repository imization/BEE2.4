"""Make :class:`srctools.filesys.RawFileSystem` lookups case-insensitive on Linux.

Background
----------
Source engine asset references are case-insensitive: a model referenced as
``models/props_map_editor/Thing.mdl`` is the same file as
``models/props_map_editor/thing.mdl``. Every other filesystem implementation in
srctools honours that (``ZipFileSystem`` and ``VPKFileSystem`` both key their
lookup tables on ``str.casefold()``), but ``RawFileSystem`` delegates straight
to :func:`os.path.isfile`, so it inherits the case sensitivity of the host OS.

On Windows that happens to be case-insensitive, so nobody noticed. On Linux it
is case-sensitive, so any asset whose reference casing differs from the casing
on disk fails to resolve. The autopacker treats an unresolvable file as "not
custom content" and silently skips it, so the asset never gets packed into the
BSP. The map then compiles and publishes "successfully", but anyone loading it
(including the author, once the game stops finding the loose files in their own
install) sees the placeholder ``ERROR`` model in place of puzzle components,
plus missing textures and sounds.

This is the bug documented in the BEEmod FAQ as "some files will not currently
be detected by the autopacker due to case sensitivity problems".

Why this lives here
-------------------
The fix is upstream in srctools as commit ``f341c34d`` ("Make RawFileSystem
case-insensitive even if the OS is case-sensitive", 2026-11-06), but it is not
in any *released* version: the newest release on PyPI is 2.7.0, which was
tagged 2026-05-01, seventeen commits before the fix. ``requirements.txt`` pins
a released srctools on purpose, so rather than depending on an unreleased git
revision we backport the upstream implementation here.

:func:`apply` is a no-op once the installed srctools carries the fix itself, so
this module can simply be deleted when ``requirements.txt`` is bumped to a
release that includes it.
"""
from __future__ import annotations

from pathlib import Path
import os

from srctools.filesys import RawFileSystem, RootEscapeError


__all__ = ['IS_CASE_SENSITIVE', 'apply']

#: Whether the current OS resolves paths case-sensitively.
IS_CASE_SENSITIVE = os.path.normcase('Aa') == 'Aa'


def _resolved_cache(fsys: RawFileSystem) -> dict[Path, Path]:
    """Fetch the per-filesystem resolution cache, creating it on demand.

    Upstream creates this in ``__init__``; we attach it lazily so that
    filesystems constructed before (or without) the patch still work.
    """
    try:
        return fsys._resolved  # type: ignore[attr-defined, no-any-return]
    except AttributeError:
        cache: dict[Path, Path] = {}
        fsys._resolved = cache  # type: ignore[attr-defined]
        return cache


def _resolve_case(fsys: RawFileSystem, path: Path) -> Path:
    """Search for a case-insensitively matching file at each level, recursively."""
    cache = _resolved_cache(fsys)
    try:
        resolved = cache[path]
    except KeyError:
        pass
    else:
        # A cached result can go stale if the file was since renamed/removed.
        if resolved.exists():
            return resolved
        del cache[path]

    # Resolve the parent first, so we can list it.
    parent = path.parent
    if parent == path:
        return path  # Base case, already at the root.
    parent = _resolve_case(fsys, parent)

    # Then look for a child which matches ignoring case.
    tail = path.name.casefold()
    try:
        for child in parent.iterdir():
            if child.name.casefold() == tail:
                cache[path] = child
                return child
    except (NotADirectoryError, FileNotFoundError, PermissionError):
        # A path component isn't a directory, doesn't exist, or we can't read
        # it. Fall through and let the caller raise the regular error.
        pass
    return path


def _patched_resolve_path(self: RawFileSystem, path: str) -> str:
    """Get the absolute path, matching on-disk casing if required."""
    abs_path = os.path.abspath(os.path.join(self.path, path))
    if self.constrain_path and not abs_path.startswith(self.path):
        raise RootEscapeError(self.path, path)
    if not IS_CASE_SENSITIVE or os.path.exists(abs_path):
        # Either the OS ignores casing, or we were handed the exact casing.
        return abs_path
    # Otherwise do the slow thing: walk the tree matching each component.
    return _resolve_case(self, Path(self.path, path)).as_posix()


def apply() -> bool:
    """Patch ``RawFileSystem`` to resolve paths case-insensitively.

    :return: ``True`` if the patch was applied, ``False`` if it was
        unnecessary - either the OS is already case-insensitive, or the
        installed srctools includes the upstream fix.
    """
    if not IS_CASE_SENSITIVE:
        return False
    if hasattr(RawFileSystem, '_resolve_case'):
        # Installed srctools already has the upstream fix.
        return False
    RawFileSystem._resolve_case = _resolve_case  # type: ignore[attr-defined]
    RawFileSystem._resolve_path = _patched_resolve_path  # type: ignore[method-assign]
    return True
