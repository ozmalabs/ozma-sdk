# SPDX-License-Identifier: MIT
"""Local OzmaFS working copies, validated proposals and conditional publication."""

import copy
import hashlib
import json
import re
import shutil
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from .ozmafs import PinnedFile, namespace


class Authority(Protocol):
    """A trusted local binding. Preview and publish must apply the same deterministic rules."""

    recipe: str

    def init(self, path: Path, private_state: dict) -> None: ...
    def current(self, path: Path) -> tuple[int, dict]: ...
    def history(self, path: Path) -> list[tuple[int, dict]]: ...
    def propose(self, generation: int, base: dict, edited: dict, source: str) -> dict: ...
    def publish(
        self,
        path: Path,
        proposals: list[dict],
        *,
        preview: bool = False,
        expected_generation: int | None = None,
    ) -> tuple[int, dict]: ...


@dataclass(frozen=True)
class View:
    """A working-copy codec with optional read-only OzmaFS projection."""

    filename: str
    export: Callable[[Path, dict], dict]
    read: Callable[[Path, dict, dict], dict]
    pinned: Callable[[str, dict], Iterable[tuple[str, PinnedFile]]] | None = None
    legacy_metadata: Callable[[dict], dict] | None = None


def _encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) + '\n').encode()


def _digest(value):
    return hashlib.sha256(_encode(value)).hexdigest()


def _session(root, name):
    if not re.fullmatch('[A-Za-z0-9]{1,64}', name):
        raise ValueError('use a short alphanumeric session name')
    return root / 'sessions' / name


class Sessions:
    """Register one versioned domain and its working-copy views, without a global registry."""

    def __init__(self, recipe: str, store: Authority, views: Mapping[str, View], *, editable=()):
        if not recipe or store.recipe != recipe or not views:
            raise ValueError('expected matching store recipe and at least one view')
        names = set()
        for key, view in views.items():
            if not re.fullmatch('[A-Za-z0-9_-]+', key):
                raise ValueError('invalid view key')
            if (
                not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', view.filename)
                or view.filename.casefold() in names
            ):
                raise ValueError('invalid or duplicate workspace name')
            names.add(view.filename.casefold())
        self.recipe = recipe
        self.store = store
        self.views = MappingProxyType(dict(views))
        self.editable = tuple(editable)

    def init(self, root, private_state):
        root.mkdir(mode=0o700)
        try:
            self.store.init(root / 'authority.db', private_state)
            (root / 'scope').write_text(uuid.uuid4().urn)
            (root / 'sessions').mkdir()
        except BaseException:
            shutil.rmtree(root)
            raise

    def checkout(self, root, session):
        parent = _session(root, session)
        generation, state = self.store.current(root / 'authority.db')
        parent.mkdir(mode=0o700)
        try:
            work = parent / 'work'
            work.mkdir()
            metadata = {}
            for key, view in self.views.items():
                path = work / view.filename
                info = view.export(path, copy.deepcopy(state))
                if not isinstance(info, dict) or path.is_symlink() or not path.exists():
                    raise ValueError(f'invalid export for {key}')
                metadata[key] = {'filename': view.filename, 'metadata': info}
            manifest = {
                'scope': (root / 'scope').read_text(),
                'recipe': self.recipe,
                'generation': generation,
                'stateSha256': _digest(state),
                'editable': self.editable,
                'views': metadata,
            }
            (parent / 'manifest.json').write_bytes(_encode(manifest))
            return work
        except BaseException:
            shutil.rmtree(parent)
            raise

    def collect(self, root, selections):
        path_at = getattr(self.store, 'at', None)
        history = {} if path_at else dict(self.store.history(root / 'authority.db'))
        scope = (root / 'scope').read_text()
        proposals = []
        for selection in selections:
            session, _, source = selection.partition(':')
            parent = _session(root, session)
            if source not in self.views:
                raise ValueError('expected SESSION:registered_view')
            view = self.views[source]
            manifest = json.loads((parent / 'manifest.json').read_bytes())
            if not isinstance(manifest, dict) or 'scope' not in manifest:
                raise ValueError('invalid session manifest')
            generation = manifest.get('generation')
            if (
                manifest.get('scope') != scope
                or manifest.get('recipe') != self.recipe
                or type(generation) is not int
            ):
                raise ValueError('wrong scope, recipe or unavailable base')
            if generation not in history and path_at:
                history[generation] = path_at(root / 'authority.db', generation)
            if generation not in history or manifest.get('stateSha256') != _digest(history[generation]):
                raise ValueError('wrong scope, recipe or unavailable base')
            if 'views' not in manifest and view.legacy_metadata is not None:
                info = {'filename': view.filename, 'metadata': view.legacy_metadata(manifest)}
            elif isinstance(manifest.get('views'), dict):
                info = manifest['views'].get(source)
            else:
                raise ValueError('invalid view manifest')
            if (
                not isinstance(info, dict)
                or info.get('filename') != view.filename
                or not isinstance(info.get('metadata'), dict)
            ):
                raise ValueError('missing or incompatible view metadata')
            work = parent / 'work'
            path = work / view.filename
            if parent.is_symlink() or work.is_symlink() or path.is_symlink() or not path.exists():
                raise ValueError('invalid workspace path')
            base = history[generation]
            edited = view.read(path, copy.deepcopy(base), info['metadata'])
            proposal = self.store.propose(generation, copy.deepcopy(base), edited, source)
            if (
                not isinstance(proposal, dict)
                or set(proposal) != {'generation', 'base', 'source', 'changes'}
                or proposal['source'] != source
                or type(proposal['generation']) is not int
                or proposal['generation'] != generation
                or _encode(proposal['base']) != _encode(base)
            ):
                raise ValueError('proposal must reference the selected public base')
            proposals.append(proposal)
        if not proposals:
            raise ValueError('select at least one working copy')
        return proposals

    def candidate(self, root, selections, *, publish=False, expected=None):
        selections = list(selections)
        proposals = self.collect(root, selections)
        path = root / 'authority.db'
        generation, state = self.store.publish(path, proposals, preview=True)
        digest = _digest(
            [self.recipe, (root / 'scope').read_text(), generation, selections, proposals, state]
        )
        if expected is not None and digest != expected:
            raise ValueError('candidate changed; review the current preview')
        if publish:
            generation, state = self.store.publish(path, proposals, expected_generation=generation)
        return {'candidate': digest, 'generation': generation, 'state': state}

    def pinned_views(self, root, generation=None):
        path = root / 'authority.db'
        if generation is None:
            generation, state = self.store.current(path)
        else:
            revisions = dict(self.store.history(path))
            if type(generation) is not int or generation not in revisions:
                raise ValueError('unknown generation')
            state = revisions[generation]
        point = f'{(root / "scope").read_text()}:{generation}'
        entries = (
            entry
            for view in self.views.values()
            if view.pinned is not None
            for entry in view.pinned(point, copy.deepcopy(state))
        )
        return list(namespace(entries).items())
