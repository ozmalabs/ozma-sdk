# SPDX-License-Identifier: MIT
import pytest
from ozma_sdk.ocelot_data import Graph, Seed
from ozma_sdk.representations import Resource
from io import BytesIO


def test_streaming_aperture(monkeypatch):
    from ozma_sdk import ocelot_aperture as api

    monkeypatch.setattr(api, 'CHUNK', 7)
    raw = b'{"id":"s", "graph":{"next_id":2,"nodes":[{"id":0,"type":"A","attrs":{"text":"a\\"[,"}}, {"id":1,"type":"B"}], "edges":[{"src":0,"type":"x","tgt":1}]}}'
    with Seed.aperture(BytesIO(raw)) as view:
        assert view.page('graph.nodes', limit=1)['next'] == 1
        assert view.page('graph.nodes', budget=2)['items'][0]['omitted']
        assert view.read('graph.nodes', 0, 0, 4) == b'{"id'
        assert view.node(1, embedded=True)['type'] == 'B'
        out = BytesIO()
        view.render([{'op': 'set_attrs', 'id': 1, 'attrs': {'name': 'updated'}}], out, expected=view.revision)
        assert out.getvalue().startswith(raw.split(b'{"id":1')[0])
        assert Seed(out.getvalue()).data['graph']['nodes'][1]['attrs']['name'] == 'updated'
        with pytest.raises(ValueError):
            view.render([{'op': 'remove_node', 'id': 0}], out, expected=view.revision)
        with pytest.raises(ValueError):
            view.render([{'op': 'remove_node', 'id': 1}], out, expected='stale')


def append(section, item):
    return {'op': 'append', 'section': section, 'item': item}


def test_graph():
    base = Graph.create()
    graph = base.edit(
        [
            append('nodes', {'type': 'Concept', 'attrs': {}}),
            append('nodes', {'type': 'Evidence', 'attrs': {'origin': {'__nid__': 0}}}),
            append('edges', {'src': 1, 'type': 'supports', 'tgt': 0, 'attrs': {}}),
        ],
        expected=base.revision,
    )
    assert base.data['nodes'] == [] and graph.node(1)['type'] == 'Evidence'
    assert Resource('snapshot.ocgraph', graph.raw).graph() == graph.inspect()
    for op in [
        {'op': 'remove_node', 'id': 0},
        append('edges', graph.data['edges'][0]),
        append('nodes', {'id': True, 'type': 'Bad'}),
    ]:
        with pytest.raises(ValueError):
            graph.edit([op], expected=graph.revision)
    with pytest.raises(ValueError):
        graph.edit([{'op': 'set_attrs', 'id': 0, 'attrs': {}}], expected=base.revision)


def test_seed():
    seed = Seed.create('review', depends_on=['shape_vocabulary'])
    rule = {'name': 'a', 'match': [], 'effects': [], 'extension': {'v': True}}
    data = [
        append('nodes', {'type': 'Concept', 'local_id': 1, 'attrs': {'name': 'review'}}),
        append('edges', {'src': {'role': 'agent'}, 'type': 'has_concept', 'tgt': {'local': 1}}),
        append('rules', rule),
    ]
    raw, report = Resource('review.json', seed.raw, fmt='ocelot-seed').preview(data, expected=seed.revision)
    current = Seed(raw)
    assert report['new_sha256'] == current.revision
    after = current.edit(
        [{'op': 'replace', 'section': 'rules', 'index': 0, 'before': rule, 'item': {**rule, 'name': 'b'}}],
        expected=current.revision,
    )
    assert after.data['rules'][0]['extension'] == rule['extension']
    with pytest.raises(ValueError):
        after.edit(
            [{'op': 'remove', 'section': 'rules', 'index': 0, 'before': rule}], expected=after.revision
        )
    with pytest.raises(ValueError):
        Seed(b'{"id":"a","id":"b"}')
    with pytest.raises(ValueError):
        Seed.create('a', depends_on=['a'])
