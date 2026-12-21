# SPDX-License-Identifier: MIT
import pytest
from ozma_sdk.delta_ledger import Ledger
from ozma_sdk.representation_ids import Representations, plan


def test_identity_persistence_and_conditional_events(tmp_path):
    path = tmp_path / 'ledger.sqlite'
    ledger = Ledger(path)
    reps = Representations(ledger, 'files')
    ident = reps.bind('resource', 'a.txt', 'text/plain')
    assert reps.list('resource') == [
        {'id': ident, 'path': 'a.txt', 'format': 'text/plain', 'resource_id': 'resource'}
    ]
    with pytest.raises(ValueError):
        reps.bind('resource', 'a.txt', 'text/plain')
    reps.move('a.txt', 'b.txt', ident)
    with pytest.raises(ValueError):
        reps.move('a.txt', 'c.txt', ident)
    restarted = Representations(Ledger(path), 'files')
    assert restarted.list('resource')[0]['path'] == 'b.txt'
    restarted.retire('b.txt', ident)
    assert restarted.list('resource') == []
    events = Ledger(path).feed()
    scoped = [event for event in events if event['scope'] == 'files']
    assert [event['kind'] for event in scoped] == [
        'representation.bind',
        'representation.move',
        'representation.retire',
    ]
    assert scoped[1]['parents'] == [scoped[0]['point']]
    assert scoped[2]['parents'] == [scoped[1]['point']]


def test_plan_conservative_inode_matching():
    previous = {'old': [1, 2, 'x'], 'copy': [1, 3, 'x'], 'gone': [1, 4, 'z']}
    current = {'new': [1, 2, 'x'], 'copy': [1, 3, 'x'], 'added': [1, 5, 'x']}
    assert plan(previous, current) == {
        'moves': {'old': 'new'},
        'missing': ['gone'],
        'added': ['added'],
        'ambiguous': [],
    }
    assert plan({'a': [1, 2, 'x'], 'b': [1, 2, 'x']}, {'c': [1, 2, 'x']})['ambiguous'] == ['a', 'b', 'c']
