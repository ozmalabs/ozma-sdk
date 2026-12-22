# SPDX-License-Identifier: MIT
"""Verified Snap base image admission helpers.

API for guest integration: ``stage_base_snap(pack_path, generation, root, *,
expected_name, expected_snap_id, assertions, helper=None)`` verifies a Store-pinned
base and extracts it into a new root using a separate, unprivileged extraction
step. This module never extracts or executes image contents on the host.
"""
from pathlib import Path
import re
import tempfile

from .ozmapack import Package

_SAFE_COMPONENT = re.compile(r"[A-Za-z0-9_.+@-]{1,255}\Z")
_FORBIDDEN = {'hooks', 'layout', 'plugs', 'slots', 'environment', 'assumes',
              'epoch', 'system-usernames', 'components'}


def _simple_path(value):
    return (isinstance(value, str) and len(value) <= 1024 and value.count('/') <= 32
            and all(part not in ('.', '..') and _SAFE_COMPONENT.fullmatch(part)
                    for part in value.split('/')))


def validated_commands(doc):
    """Return the small command subset safe for guest launch, or none."""
    if (not isinstance(doc, dict) or doc.get('confinement', 'strict') != 'strict'
            or any(key in doc for key in _FORBIDDEN) or 'base' in doc):
        return []
    apps = doc.get('apps')
    if not isinstance(apps, dict):
        return []
    commands = set()
    for app in apps.values():
        if not isinstance(app, dict) or set(app) != {'command'}:
            return []
        command = app.get('command')
        if not _simple_path(command) or not command.startswith('bin/'):
            return []
        commands.add(command)
    return sorted(commands)


def _chain_path(item):
    return _simple_path(item) and (item.startswith('bin/') or item == 'snap/command-chain/snapcraft-runner')

def validated_chains(doc):
    """Return command -> chain for strict, non-privileged app command chains."""
    if (not isinstance(doc, dict) or doc.get('confinement', 'strict') != 'strict'
            or any(k in doc for k in _FORBIDDEN - {'assumes', 'confinement'})
            or doc.get('assumes', []) not in ([], ['command-chain'])):
        return {}
    base = doc.get('base')
    if not isinstance(base, str) or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', base):
        return {}
    apps = doc.get('apps')
    if not isinstance(apps, dict) or not apps:
        return {}
    result = {}
    for app in apps.values():
        if not isinstance(app, dict) or set(app) - {'command-chain', 'command', 'environment'}:
            return {}
        if 'environment' in app:
            # Private per-app environment makes only that alternate entry point
            # ineligible; no environment is ever carried into the guest.
            continue
        if set(app) != {'command-chain', 'command'}:
            return {}
        chain, command = app['command-chain'], app['command']
        if (not isinstance(chain, list) or not chain or len(chain) > 16
                or any(not _chain_path(x) for x in chain)
                or not _simple_path(command) or not command.startswith('bin/')):
            return {}
        if command in result:
            return {}
        result[command] = list(chain)
    return result


def stage_extended(pack_path, generation, root, command, *, base=None):
    """Stage bounded Snap bytes and return a guest argv; does no host extraction.

    ``base`` is either None or a dict of keyword arguments for ``stage_base_snap``.
    Both images are capped at 128 MiB here, independent of import size limits.
    """
    from .ozmapack import Package
    if not _simple_path(command) or not command.startswith('bin/'):
        raise ValueError('invalid guest command')
    if base is not None and not isinstance(base, dict):
        raise ValueError('base must be a stage_base_snap argument dictionary')
    root = Path(root)
    if root.exists() or root.is_symlink() or not root.parent.is_dir():
        raise ValueError('expected new guest staging root')
    with Package.open(pack_path) as pack:
        pack.verify(expected=generation)
        image = pack.resolve('compat:snap', at=generation)
        if image.kind != 'org.ozma.snap/1' or not 0 < image.size <= 128 * 1024**2:
            raise ValueError('Snap image exceeds extended guest staging bounds')
        metadata = image.metadata
        chains = metadata.get('guest_chains')
        if not isinstance(chains, dict) or command not in chains:
            raise ValueError('command is not an admitted guest chain')
        chain = chains[command]
        if (not isinstance(chain, list) or not chain or len(chain) > 16
                or any(not _chain_path(x) for x in chain)):
            raise ValueError('invalid admitted command chain')
        pinned_base = metadata.get('guest_base')
        if not isinstance(pinned_base, str):
            raise ValueError('missing pinned base identity')
        if base is None or base.get('expected_name') != pinned_base:
            raise ValueError('base identity does not match imported pins')
        if not isinstance(base.get('expected_snap_id'), str) or not re.fullmatch(r'[A-Za-z0-9]{32}', base['expected_snap_id']):
            raise ValueError('base Snap ID pin is required')
        base_args = dict(base)
        base_pack = base_args.pop('pack_path', None)
        base_generation = base_args.pop('generation', None)
        if base_pack is None or not base_generation or set(base_args) - {'expected_name', 'expected_snap_id', 'assertions', 'helper'} or 'assertions' not in base_args:
            raise ValueError('invalid stage_base_snap arguments')
        with Package.open(base_pack) as bp:
            bp.verify(expected=base_generation)
            bi = bp.resolve('compat:snap', at=base_generation)
            if bi.kind != 'org.ozma.snap/1' or not 0 < bi.size <= 128 * 1024**2:
                raise ValueError('base Snap exceeds extended staging bounds')
        from .ozmapack_backup import _publish_directory
        with tempfile.TemporaryDirectory(dir=root.parent) as work:
            tree = Path(work) / 'guest'
            tree.mkdir(mode=0o700)
            stage_base_snap(base_pack, base_generation, tree / 'base', **base_args)
            target = tree / 'image.snap'
            image.restore(target)
            target.chmod(0o444)
            _publish_directory(tree, root)
    # argv uses the established guest mount path, not host staging paths.
    return ['/tmp/snap/' + item for item in chain] + ['/tmp/snap/' + command]


def stage_base_snap(pack_path, generation, root, *, expected_name, expected_snap_id,
                    assertions, helper=None):
    """Copy verified Store base bytes to a new root; extraction is guest-owned."""
    from .ozmapack_assertions import verify_snap_assertions
    root = Path(root)
    if root.exists() or root.is_symlink():
        raise ValueError('expected a new base staging root')
    with tempfile.TemporaryDirectory(dir=root.parent) as work, Package.open(pack_path) as pack:
        pack.verify(expected=generation)
        image = pack.resolve('compat:snap', at=generation)
        if image.kind != 'org.ozma.snap/1' or not 0 < image.size <= 128 * 1024**2:
            raise ValueError('invalid staged Snap image')
        staged = Path(work) / 'base.snap'
        image.restore(staged)
        verified = verify_snap_assertions(staged, assertions, expected_name=expected_name,
                                          expected_snap_id=expected_snap_id, helper=helper)
        if verified['name'] not in {'core', 'core18', 'core20', 'core22', 'core24'}:
            raise ValueError('Store-pinned image is not an approved base Snap')
        root.mkdir(mode=0o700, parents=False)
        target = root / 'base.snap'
        staged.rename(target)
        target.chmod(0o444)
        return {'generation': generation, 'store': verified, 'image': str(target)}
