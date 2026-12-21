# SPDX-License-Identifier: MIT
import sqlite3

from ozma_sdk.delta_edits import EditLog
from ozma_sdk.edit_analysis import analyze


def test_receipts_are_aggregated_and_filtered_without_paths(tmp_path):
    path = tmp_path / 'edits.db'
    log = EditLog(path, authorize=lambda *_: True, admit=lambda *_: True)
    ref = {'path': 'secret/draft.md', 'before': 'a', 'after': 'b', 'project_id': 'p1', 'work_id': 'w1'}
    attempt = log.prepare('author', 'rule', ref)
    receipt = log.finish(attempt['execution'], ref['path'], 'b', status='returned')
    result = analyze(path, through=receipt['delta_point'])
    assert result['aggregate']['count'] == 1
    assert result['aggregate']['determinations'] == {'matched': 1}
    assert result['aggregate']['projects'] == {'p1': 1}
    assert result['aggregate']['works'] == {'w1': 1}
    assert result['trace'][0]['point'] == receipt['delta_point']
    assert result['trace'][0]['resource_id'] == receipt['resource_id']
    assert 'path' not in result['trace'][0]
    assert 'secret/draft.md' not in repr(result)
    assert analyze(path, resource_id='not-this-resource')['aggregate']['count'] == 0


def test_read_only_and_unknown_cutoff(tmp_path):
    path = tmp_path / 'empty.db'
    db = sqlite3.connect(path)
    db.execute('CREATE TABLE delta_ledger(point TEXT,scope TEXT,kind TEXT,ref TEXT,parents TEXT,seq INTEGER)')
    db.commit()
    db.close()
    assert analyze(path, through='unknown')['aggregate']['count'] == 0
    with sqlite3.connect(path) as db:
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='edit_pending'").fetchone()
