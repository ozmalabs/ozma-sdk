# SPDX-License-Identifier: MIT
import pytest
from ozma_sdk.delta_edits import EditLog, history


def test_recovery(tmp_path):
    path = tmp_path / 'edits.db'

    def log():
        return EditLog(path, authorize=lambda *_: True, admit=lambda *_: True)

    store = log()
    ref = {'path': 'draft.md', 'before': 'a', 'after': 'b'}
    attempt = store.prepare('author', 'rule', ref)
    assert history(path, 'draft.md')['pending'] == [attempt['execution']]
    with pytest.raises(ValueError, match='pending'):
        log().prepare('author', 'rule', ref)
    result = log().finish(attempt['execution'], 'draft.md', 'b', status='reconciled')
    assert result['verified']
    store.locations.move('draft.md', 'new.md', result['resource_id'])
    assert history(path, 'new.md')['history'][0]['point'] == result['delta_point']
    store.locations.retire('new.md', result['resource_id'])
    store.locations.bind('new.md')
    assert not history(path, 'new.md')['history']
    assert history(path, 'new.md', resource_id=result['resource_id'])['history']
