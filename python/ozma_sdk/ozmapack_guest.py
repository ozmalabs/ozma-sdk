# SPDX-License-Identifier: MIT
"""Inert projection for host-approved development guests. No host execution."""
from pathlib import Path
import re
import tempfile

from .ozmapack import Package
from .ozmapack_backup import _publish_directory
from .ozmapack_compat import inspect

MAX_BYTES = 64 * 1024 * 1024


def _path(value):
    if (not isinstance(value, str) or len(value) > 1024 or value.count('/') > 32 or
            any(not re.fullmatch(r'[A-Za-z0-9_.+@-]{1,255}', part) or part in ('.', '..')
                for part in value.split('/'))):
        raise ValueError('unsafe guest path')
    return value


def stage(pack_path, generation, root, ecosystem, command, *, extensions=()):
    """Project an exact pack head into a new directory owned by the caller.

    The caller must independently approve the importer result and executable.
    Only files/ from the app, direct runtime and explicitly selected signed
    extensions are eligible. Snap extraction
    is deferred to an unprivileged guest process.
    """
    if ecosystem not in ('flatpak', 'snap') or not generation:
        raise ValueError('expected ecosystem and generation')
    command = _path(command)
    if (not isinstance(extensions, (list, tuple)) or len(extensions) > 8 or
            any(not isinstance(n, str) or not re.fullmatch(r'[A-Za-z0-9_.-]+', n) for n in extensions)
            or len(set(extensions)) != len(extensions) or (extensions and ecosystem != 'flatpak')):
        raise ValueError('invalid extension selection')
    root = Path(root)
    if root.exists() or root.is_symlink():
        raise ValueError('expected a new empty guest root')
    total = count = 0
    seen_paths = set()

    def project(pack, base):
        nonlocal total, count
        for item in pack.resources(at=pack.head):
            if not item.resource_id.startswith('entry:files/'):
                continue
            count += 1
            total += item.size
            if count > 8192 or total > MAX_BYTES or item.representation_id != 'native':
                raise ValueError('guest projection outside bounds')
            dest = base / _path(item.resource_id[len('entry:files/'):])
            relative = dest.relative_to(tree).as_posix()
            if relative in seen_paths:
                raise ValueError('overlapping guest projection')
            seen_paths.add(relative)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if item.kind == 'directory':
                dest.mkdir(exist_ok=False)
            elif item.kind == 'file':
                mode = item.metadata.get('mode', 0o644)
                if type(mode) is not int or not 0 <= mode <= 0o777:
                    raise ValueError('unsafe guest mode')
                if dest.exists() or dest.is_symlink():
                    raise ValueError('overlapping guest projection')
                item.restore(dest)
                dest.chmod(0o755 if mode & 0o111 else 0o644)
            else:
                raise ValueError('unsupported guest entry')

    with tempfile.TemporaryDirectory(dir=root.parent) as work, Package.open(pack_path) as pack:
        pack.verify(expected=generation)
        tree = Path(work) / 'projection'
        tree.mkdir(mode=0o700)
        if ecosystem == 'snap':
            image = pack.resolve('compat:snap', at=generation)
            if image.kind != 'org.ozma.snap/1' or not 0 < image.size <= MAX_BYTES:
                raise ValueError('invalid guest Snap')
            allowed = image.metadata.get('guest_commands')
            if not isinstance(allowed, list) or command not in allowed:
                raise ValueError('undeclared or unsupported guest Snap command')
            image.restore(tree / 'image.snap')
            (tree / 'image.snap').chmod(0o444)
            executable = '/tmp/snap/' + command
        else:
            project(pack, tree / 'app')
            declarations = inspect(pack, generation, 'flatpak')['declarations']
            app = declarations['Application']
            if (command != 'bin/' + app.get('command', '') or
                    not re.fullmatch(r'[A-Za-z0-9_.-]+/x86_64/[A-Za-z0-9_.-]+', app.get('runtime', ''))):
                raise ValueError('undeclared or incompatible Flatpak command')
            nested = pack.resolve('compat:flatpak-runtime', at=generation)
            if nested.kind != 'org.ozma.ozmapack/1' or not 0 < nested.size <= MAX_BYTES:
                raise ValueError('invalid guest runtime')
            path = Path(work) / 'runtime.pack'
            nested.restore(path)
            with Package.open(path) as runtime:
                runtime.verify(expected=runtime.head)
                project(runtime, tree / 'usr')
            # Each extension needs an explicit app-owned directory in the signed
            # metadata. Never overlay existing files, libraries or launchers.
            for index, name in enumerate(extensions):
                item = pack.resolve('compat:flatpak-extension/' + name, at=generation)
                section = declarations.get('Extension ' + name, {})
                directory = section.get('directory',item.metadata.get('directory'))
                directory = _path(directory)
                if not directory.startswith('extensions/'):
                    raise ValueError('unsupported extension destination')
                if directory.endswith('/') or directory == 'extensions':
                    raise ValueError('invalid extension destination')
                destination = tree / 'app' / directory
                destination.mkdir(parents=True, exist_ok=False)
                if item.kind != 'org.ozma.ozmapack/1' or not 0 < item.size <= MAX_BYTES:
                    raise ValueError('invalid guest extension')
                extension = Path(work) / f'extension-{index}.pack'
                item.restore(extension)
                with Package.open(extension) as bundle:
                    bundle.verify(expected=bundle.head)
                    before = count
                    project(bundle, destination)
                    if count == before:
                        raise ValueError('empty Flatpak extension')
            executable = '/app/' + command
            entry = tree / executable[1:]
            if not entry.is_file() or not entry.stat().st_mode & 0o111 or not (tree / 'usr').is_dir():
                raise ValueError('missing executable or runtime')
        _publish_directory(tree, root)
        return executable
