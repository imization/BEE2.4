"""Test the case-insensitivity backport for srctools' RawFileSystem.

Source asset references are case-insensitive. If :class:`RawFileSystem` fails
to resolve an asset because the reference's casing differs from the casing on
disk, the autopacker silently skips the file and published maps show the
placeholder ERROR model. See :mod:`srctools_case_fix`.
"""
from pathlib import Path
import os

from srctools.filesys import FileSystemChain, RawFileSystem, RootEscapeError
import pytest

import srctools_case_fix


# Captured at import, before any test applies the patch, so that the
# "is the bug real" test below can't be invalidated by test ordering.
_UPSTREAM_HAS_FIX = hasattr(RawFileSystem, '_resolve_case')
_UNPATCHED_RESOLVE_PATH = RawFileSystem._resolve_path


# The patch only changes behaviour on a case-sensitive OS; on Windows/macOS the
# OS already does this for us and apply() deliberately no-ops.
requires_case_sensitive = pytest.mark.skipif(
    not srctools_case_fix.IS_CASE_SENSITIVE,
    reason='OS is already case-insensitive',
)


@pytest.fixture
def game_dir(tmp_path: Path) -> Path:
    """A folder of assets stored with mixed casing, as BEE2 exports them."""
    (tmp_path / 'models' / 'props_map_editor').mkdir(parents=True)
    (tmp_path / 'models' / 'props_map_editor' / 'bee2_Pedestal.mdl').write_bytes(b'IDST')
    (tmp_path / 'materials' / 'BEE2' / 'clean').mkdir(parents=True)
    (tmp_path / 'materials' / 'BEE2' / 'clean' / 'Panel_Edge.vmt').write_text('{}')
    return tmp_path


@pytest.fixture
def patched() -> None:
    """Ensure the patch is applied."""
    srctools_case_fix.apply()


@pytest.mark.parametrize('lookup', [
    'models/props_map_editor/bee2_pedestal.mdl',
    'MODELS/PROPS_MAP_EDITOR/BEE2_PEDESTAL.MDL',
    'models/PROPS_map_editor/bee2_pedestal.MDL',
    'materials/bee2/clean/panel_edge.vmt',
    'materials/BEE2/CLEAN/panel_edge.vmt',
])
def test_lookup_ignores_casing(game_dir: Path, patched: None, lookup: str) -> None:
    """Assets resolve regardless of the casing used to reference them."""
    fsys = RawFileSystem(game_dir)
    assert lookup in fsys, f'{lookup} did not resolve'
    with fsys[lookup].open_bin() as f:
        assert f.read(1), 'file resolved but read empty'


@pytest.mark.parametrize('lookup', [
    'models/props_map_editor/bee2_Pedestal.mdl',
])
def test_exact_casing_still_works(game_dir: Path, patched: None, lookup: str) -> None:
    """The fast path for correctly-cased lookups is unaffected."""
    fsys = RawFileSystem(game_dir)
    assert lookup in fsys


def test_missing_files_still_missing(game_dir: Path, patched: None) -> None:
    """Files which genuinely do not exist must still raise, at every level."""
    fsys = RawFileSystem(game_dir)
    for lookup in [
        'models/props_map_editor/not_here.mdl',
        'models/no_such_folder/thing.mdl',
        'no_such_root/thing.mdl',
        # A file used as a directory component.
        'materials/BEE2/clean/Panel_Edge.vmt/nested.vmt',
    ]:
        assert lookup not in fsys, f'{lookup} unexpectedly resolved'
        with pytest.raises(FileNotFoundError):
            fsys[lookup].open_bin()


def test_chain_lookup(game_dir: Path, patched: None) -> None:
    """Lookups through a FileSystemChain are also case-insensitive.

    This is the form the compiler actually uses - the chain of mounted game
    filesystems that PackList resolves assets against. Note that separator
    normalisation (Valve's formats use ``\\``) happens here in the chain and in
    ``PackList.unify_path``, not in RawFileSystem, so backslash-separated
    references are only valid at this layer.
    """
    fsys = FileSystemChain(RawFileSystem(game_dir))
    for lookup in [
        'models/props_map_editor/bee2_pedestal.mdl',
        'materials/bee2/clean/panel_edge.vmt',
        'materials\\bee2\\clean\\panel_edge.vmt',
    ]:
        assert fsys[lookup].path, f'{lookup} did not resolve'


def test_root_escape_still_blocked(game_dir: Path, patched: None) -> None:
    """Case resolution must not become a way to escape the root."""
    fsys = RawFileSystem(game_dir / 'models', constrain_path=True)
    with pytest.raises(RootEscapeError):
        fsys['../materials/bee2/clean/panel_edge.vmt'].open_bin()


@requires_case_sensitive
def test_bug_is_real_without_the_patch(game_dir: Path) -> None:
    """Confirm the unpatched behaviour this module exists to fix.

    Guards against the patch silently becoming a no-op: if a future srctools
    bump fixes this upstream, this test is skipped and srctools_case_fix can be
    deleted.
    """
    if _UPSTREAM_HAS_FIX:
        pytest.skip('installed srctools has the upstream fix')
    fsys = RawFileSystem(game_dir)
    resolved = _UNPATCHED_RESOLVE_PATH(fsys, 'models/props_map_editor/bee2_pedestal.mdl')
    assert not os.path.isfile(resolved), (
        'expected the unpatched lookup to fail on a case-sensitive OS'
    )


@requires_case_sensitive
def test_apply_is_idempotent(game_dir: Path) -> None:
    """Applying twice must not break lookups or recurse."""
    srctools_case_fix.apply()
    srctools_case_fix.apply()
    fsys = RawFileSystem(game_dir)
    assert 'models/props_map_editor/bee2_pedestal.mdl' in fsys
