# SPDX-License-Identifier: MIT
"""Verify an offline Flatpak application commit before inventory capture."""
import argparse
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .ozmapack_compat import capture
from .ozmapack import Package
from .ozmapack_backup import backup


def import_app(source, destination, *, ref, commit, keyring, keyring_sha256=None,
               runtime_commit=None, extension_commits=None):
    """The host supplies the approved full ref, commit and enrolled public keys."""
    if not re.fullmatch(r'app/[A-Za-z0-9_.-]+/[A-Za-z0-9_]+/[A-Za-z0-9_][A-Za-z0-9_.-]*', ref):
        raise ValueError('expected full Flatpak application ref')
    if not re.fullmatch(r'[0-9a-f]{64}', commit):
        raise ValueError('expected pinned OSTree commit')
    _, name, arch, _ = ref.split('/')
    source = Path(source).resolve(strict=True)
    destination = Path(destination)
    if destination.resolve().is_relative_to(source):
        raise ValueError('output inside source')
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        work = Path(tmp).resolve()
        repo = work / 'repo'
        tree = work / 'tree'
        with Path(keyring).open('rb') as keys:
            public = keys.read(4 * 1024 * 1024 + 1)
        if not public or len(public) > 4 * 1024 * 1024:
            raise ValueError('invalid enrollment')
        identity = hashlib.sha256(public).hexdigest()
        if keyring_sha256 is not None and identity != keyring_sha256:
            raise ValueError('enrolled keyring changed')
        (work / 'keys').write_bytes(public)
        env = dict(PATH=os.environ['PATH'], HOME=str(work), LC_ALL='C',
                   OSTREE_GPG_HOME=str(work / 'empty'))
        (work / 'empty').mkdir()

        def run(*args):
            return subprocess.run(['ostree', f'--repo={repo}', *args], check=True,
                                  stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                  env=env, timeout=180).stdout.strip()

        run('init', '--mode=bare-user-only')
        run('remote', 'add', '--set=gpg-verify=true', '--set=gpg-verify-summary=true',
            f'--gpg-import={work / "keys"}', 'enrolled', source.as_uri())
        run('pull', '--untrusted', '--bareuseronly-files', '--disable-static-deltas',
            'enrolled', ref)
        if run('rev-parse', f'enrolled:{ref}') != commit.encode():
            raise ValueError('unexpected OSTree commit')
        if run('show', '--print-metadata-key=xa.ref', commit) != repr(ref).encode():
            raise ValueError('signed Flatpak ref mismatch')
        run('checkout', '--user-mode', '--force-copy', commit, str(tree))
        if not (tree / 'files').is_dir() or (tree / 'files').is_symlink():
            raise ValueError('missing application tree')
        snapshot = work / 'snapshot'
        inventory = capture(tree, snapshot, 'flatpak', expected_name=name)
        runtime = inventory['declarations']['Application'].get('runtime', '')
        if not re.fullmatch(r'[A-Za-z0-9_.-]+/' + re.escape(arch) + r'/[A-Za-z0-9_.-]+', runtime):
            raise ValueError('missing or incompatible runtime declaration')
        if runtime_commit is not None:
            if not re.fullmatch(r'[0-9a-f]{64}', runtime_commit):
                raise ValueError('expected pinned runtime OSTree commit')
            runtime_ref = 'runtime/' + runtime
            run('pull', '--untrusted', '--bareuseronly-files', '--disable-static-deltas',
                'enrolled', runtime_ref)
            if run('rev-parse', f'enrolled:{runtime_ref}') != runtime_commit.encode():
                raise ValueError('unexpected OSTree runtime commit')
            if run('show', '--print-metadata-key=xa.ref', runtime_commit) != repr(runtime_ref).encode():
                raise ValueError('signed Flatpak runtime ref mismatch')
            runtime_tree = work / 'runtime'
            run('checkout', '--user-mode', '--force-copy', runtime_commit, str(runtime_tree))
            if not (runtime_tree / 'files').is_dir() or (runtime_tree / 'files').is_symlink():
                raise ValueError('missing runtime tree')
            runtime_snapshot = work / 'runtime.snapshot'
            backup(runtime_tree, runtime_snapshot)
            with Package.open(runtime_snapshot) as runtime_pack:
                runtime_pack.verify(expected=runtime_pack.head)
                metadata = runtime_pack.resolve('entry:metadata', at=runtime_pack.head)
                if metadata.kind != 'file' or not 0 < metadata.size <= 262144:
                    raise ValueError('invalid runtime metadata')
                cfg = configparser.ConfigParser(interpolation=None, delimiters=('=',), strict=True)
                cfg.optionxform = str
                cfg.read_string(metadata.read(0, metadata.size).decode('utf-8'))
                if (cfg.defaults() or 'Application' in cfg or 'Runtime' not in cfg or
                        cfg['Runtime'].get('name') != runtime.split('/')[0]):
                    raise ValueError('runtime identity mismatch')
                generation = runtime_pack.head
            with Package.open(snapshot, writable=True) as app_pack:
                with app_pack.workspace(expected=app_pack.head) as workspace, runtime_snapshot.open('rb') as stream:
                    workspace.put('compat:flatpak-runtime', stream, kind='org.ozma.ozmapack/1')
                inventory['generation'] = app_pack.head
                app_pack.verify(expected=app_pack.head)
            inventory['runtime_closure'] = dict(ref=runtime_ref, commit=runtime_commit, generation=generation)
        if extension_commits is not None:
            if not isinstance(extension_commits, dict):
                raise ValueError('extension_commits must be a mapping')
            declarations = {}
            extension_parents = {}
            owners = [(ref, inventory['declarations'])]
            if runtime_commit is not None:
                owners.append((runtime_ref, cfg))
            for owner, parser in owners:
                for section in parser:
                    match = re.fullmatch(r'Extension ([A-Za-z0-9_.-]+)', section)
                    if match:
                        branch = parser[section].get('version', owner.split('/')[-1])
                        declarations.setdefault((match.group(1), branch), set()).add(owner)
            if len(extension_commits) > 8:
                raise ValueError('too many pinned extensions')
            requested = {}
            for extension_ref, extension_commit in extension_commits.items():
                if not isinstance(extension_ref, str) or not isinstance(extension_commit, str):
                    raise ValueError('invalid extension pin')
                parts = extension_ref.split('/')
                if (len(parts) != 4 or parts[0] != 'runtime' or parts[2] != arch or
                        not re.fullmatch(r'[A-Za-z0-9_.-]+', parts[1]) or
                        not re.fullmatch(r'[A-Za-z0-9_.-]+', parts[3]) or
                        not re.fullmatch(r'[0-9a-f]{64}', extension_commit)):
                    raise ValueError('invalid extension ref or pin')
                ext_name = parts[1]
                if any(p[1] == ext_name for _,p in requested.values()):
                    raise ValueError('extension not declared by enrolled metadata')
                requested[extension_ref] = (extension_commit, parts)
            resolved = []
            visited = set()
            pending = list(requested)
            verified_metadata = dict((owner, parser) for owner, parser in owners)
            while pending:
                progress = False
                for extension_ref in pending[:]:
                    extension_commit, parts = requested[extension_ref]
                    ext_name, branch = parts[1], parts[3]
                    parents = declarations.get((ext_name, branch), set())
                    if (ext_name, branch) in extension_parents:
                        parents = {extension_parents[ext_name, branch]}
                    if not parents:
                        continue
                    if not parents.issubset(verified_metadata):
                        continue
                    pending.remove(extension_ref)
                    progress = True
                    if len(visited) >= 8:
                        raise ValueError('extension closure exceeds bounds')
                    visited.add(extension_ref)
                    run('pull', '--untrusted', '--bareuseronly-files', '--disable-static-deltas', 'enrolled', extension_ref)
                    if run('rev-parse', f'enrolled:{extension_ref}') != extension_commit.encode():
                        raise ValueError('unexpected OSTree extension commit')
                    if run('show', '--print-metadata-key=xa.ref', extension_commit) != repr(extension_ref).encode():
                        raise ValueError('signed Flatpak extension ref mismatch')
                    suffix = hashlib.sha256(extension_ref.encode()).hexdigest()
                    ext_tree = work / ('extension-' + suffix)
                    run('checkout', '--user-mode', '--force-copy', extension_commit, str(ext_tree))
                    if not (ext_tree / 'files').is_dir() or (ext_tree / 'files').is_symlink():
                        raise ValueError('missing extension tree')
                    ext_snapshot = work / ('extension-' + suffix + '.pack')
                    backup(ext_tree, ext_snapshot)
                    with Package.open(ext_snapshot) as pack:
                        pack.verify(expected=pack.head)
                        meta = pack.resolve('entry:metadata', at=pack.head)
                        if meta.kind != 'file' or not 0 < meta.size <= 262144:
                            raise ValueError('invalid extension metadata')
                        ext_cfg = configparser.ConfigParser(interpolation=None, delimiters=('=',), strict=True)
                        ext_cfg.optionxform = str
                        ext_cfg.read_string(meta.read(0, meta.size).decode('utf-8'))
                        if (ext_cfg.defaults() or 'Application' in ext_cfg or 'Runtime' not in ext_cfg or
                                ext_cfg['Runtime'].get('name') != ext_name or 'ExtensionOf' not in ext_cfg or
                                ext_cfg['ExtensionOf'].get('ref') not in parents):
                            raise ValueError('extension runtime identity mismatch')
                        generation = pack.head
                    verified_metadata[extension_ref] = ext_cfg
                    for section in ext_cfg:
                        match = re.fullmatch(r'Extension ([A-Za-z0-9_.-]+)', section)
                        if match:
                            child = match.group(1)
                            child_branch = ext_cfg[section].get('version', branch)
                            child_ref = f'runtime/{child}/{arch}/{child_branch}'
                            if child_ref in visited or (child,child_branch) in extension_parents or (child,child_branch) in declarations:
                                raise ValueError('cyclic or ambiguous extension dependency')
                            extension_parents[child, child_branch] = extension_ref
                            if child_ref not in requested:
                                raise ValueError('missing explicit pin for nested extension')
                    with Package.open(snapshot, writable=True) as app_pack:
                        with app_pack.workspace(expected=app_pack.head) as workspace, ext_snapshot.open('rb') as stream:
                            parent = ext_cfg['ExtensionOf']['ref']
                            section = verified_metadata[parent]['Extension ' + ext_name]
                            workspace.put('compat:flatpak-extension/' + ext_name, stream, kind='org.ozma.ozmapack/1',
                                          metadata={'directory':section.get('directory'), 'parent':parent})
                        app_pack.verify(expected=app_pack.head)
                        inventory['generation'] = app_pack.head
                    resolved.append(dict(ref=extension_ref, commit=extension_commit, generation=generation))
                if not progress:
                    raise ValueError('extension not declared by enrolled metadata')
            inventory['extension_closure'] = resolved
        inventory['upstream'] = dict(ref=ref, commit=commit,
                                     keyring_sha256=identity,
                                     runtime=runtime, closure_verified=runtime_commit is not None)
        os.link(snapshot, destination)
        return inventory


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--runtime-commit')
    for arg in ('ref', 'commit', 'keyring'):
        parser.add_argument('--' + arg, required=True)
    print(json.dumps(import_app(**vars(parser.parse_args())), sort_keys=True))
