# SPDX-License-Identifier: MIT
import pytest
from ozma_sdk.reasoning import History, request


class Fake:
    pin = 'test-transport'

    def evaluate(self, graph):
        return {'findings': [{'subject': 'test', 'premises': ['src', 'test'], 'kind': 'recheck'}]}


def test_reopen_invalidation_and_stale_head(tmp_path):
    nodes = [{'id': k, 'revision': '1', 'kind': 'File'} for k in ('src', 'test', 'unrelated')]

    def graph():
        return request(nodes, [['test', 'tests_module', 'src']], ['src'])

    def open_log():
        return History(tmp_path / 'history.db', 'investigation')

    first = open_log().run(Fake(), graph())
    assert open_log().run(Fake(), graph()) == first
    nodes[2]['revision'] = '2'
    second = open_log().run(Fake(), graph())
    assert first['points'] == second['points'] and not second['superseded']
    nodes[0]['revision'] = '2'
    with pytest.raises(ValueError, match='stale'):
        open_log().run(Fake(), graph(), expected=first['point'])
    last = open_log().run(Fake(), graph(), expected=second['point'])
    assert set(last['superseded']) == set(first['points'])
    assert open_log().latest(first['point']) == first
    assert open_log().latest() == last
    missing = open_log().invalidate('missing', expected=last['point'])
    assert not missing['points'] and missing['superseded']
    assert open_log().run(Fake(), graph())['points'] != last['points']


def test_invalid_premises():
    with pytest.raises(ValueError):
        request([], [], ['missing'])


def test_policy_projection():
    from ozma_sdk.reasoning import document_request

    raw = b'Policy R: age <= 900 s\nSetting C: age = 1800 s\nProposal P: age = 900 s\n'
    graph, refs = document_request('manual.md', raw)
    assert graph['edges'] == [['C', 'constrained_by', 'R'], ['P', 'alternative_for', 'R']]
    assert refs['P']['index'] == 2
    for broken in (raw + raw, raw.replace(b'<=', b'='), raw.replace(b'C: age', b'C: size')):
        with pytest.raises(ValueError):
            document_request('manual.md', broken)
