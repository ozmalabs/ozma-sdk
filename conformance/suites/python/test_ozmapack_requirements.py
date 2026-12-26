# SPDX-License-Identifier: MIT
from dataclasses import replace

import pytest

from ozma_sdk import Package
from ozma_sdk.ozmapack import PAGE
from ozma_sdk.ozmapack_dependencies import Pin
from ozma_sdk.ozmapack_requirements import Request, Requirement, project


@pytest.mark.parametrize('alignment', [None, 4096])
def test_all_blocks_can_still_omit_references(tmp_path, alignment):
    path = tmp_path / 'shared.ozma'
    with Package.create(path, alignment=alignment) as p:
        with p.workspace(expected=p.head) as w:
            table = w.put('table', b'A' * PAGE + b'B', layout='paged')
            preview = w.put('preview', b'A' * PAGE)
            w.put('unlisted', b'A' * PAGE)
        first = p.head
        with p.workspace(expected=p.head) as w:
            archived = w.clone('table', p.resolve('table'), rep='archive')
            w.retire('preview')
    with Package.open(path) as p:
        p.db.execute('PRAGMA query_only=ON')
        a = Pin(first, 'table', 'native', table)
        b = Pin(first, 'preview', 'native', preview)
        c = Pin(p.head, 'table', 'archive', archived)
        requests = [
            Request(a, Requirement('table/v1', (('X', 'Y'),), (('ram', 'allow'),), ('A', 'B'))),
            Request(b, Requirement('retained/v1', (('Y', 'X'),), (('ram', 'deny'),), ('B', 'C'))),
            Request(c, Requirement('archive/v1', (('site',),), (), ('A', 'C'))),
            Request(a, None),
        ]
        full = project(p, p.id, requests, scopes=('ram', 'peer'))
        narrow = project(p, p.id, requests[:1], scopes=('ram', 'peer'))
        assert narrow['blocks'].keys() == full['blocks'].keys()
        leaf = p.resolve('unlisted').root
        assert all(row['pin']['resource'] != 'unlisted' for row in full['pins'])
        assert narrow['blocks'][leaf]['cache']['ram']['selected_view'] == 'all_selected_allow'
        for report in (full, narrow):
            assert report['authority'] == 'none' and report['coverage'] == 'supplied requests only'
        row = full['blocks'][leaf]
        assert row['root_for'] == [1] and row['references'] == (0, 1, 2, 3)
        assert row['survival_unspecified'] == [3]
        assert row['survival'] == [dict(simultaneous_losses=('X', 'Y'), requested_by=[0, 1]),
                                   dict(simultaneous_losses=('site',), requested_by=[2])]
        assert row['cache']['ram'] == dict(allow=[0], deny=[1], unspecified=[2, 3],
                                           disagreement=True, selected_view='deny_present')
        assert row['cache']['peer']['selected_view'] == 'incomplete'
        assert row['incompatible_durable_restrictions']
        assert not full['blocks'][full['pins'][0]['root']]['incompatible_durable_restrictions']
        for invalid in ([], requests * 33, requests[:1] * 2,
                        [Request(a, Requirement('bad', (('X', 'X'),), ()))],
                        [Request(a, Requirement('bad', (), (('ram', 'maybe'),)))],
                        [Request(a, Requirement('bad', (), (('ram', 'allow'), ('ram', 'deny'))))],
                        [Request(replace(a, revision='0' * 64), None)]):
            with pytest.raises(ValueError):
                project(p, p.id, invalid, scopes=('ram',))
