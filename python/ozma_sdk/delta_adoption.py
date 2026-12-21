# SPDX-License-Identifier: MIT
"""Host bindings for native mutation and independent readback."""

import hashlib

from . import inventory_store, ozmads_code_graph
from .delta_ledger import _json


def snapshot(domain, revision, state):
    return {
        'domain': domain,
        'revision': revision,
        'digest': hashlib.sha256(_json(state).encode()).hexdigest(),
    }


def document(doc, actor):
    state = doc.snapshot(actor)
    return snapshot('document', state['revision'], state)


def code(graph):
    state = ozmads_code_graph.current(graph)
    return snapshot('code', graph['head'], state)


def inventory(path):
    generation, state = inventory_store.current(path)
    return snapshot('inventory', generation, state)


def infrastructure(observer, read, expected):
    observation = observer.sample(read, expected)
    if observation['status'] == 'unknown':
        raise ValueError('no provider observation')
    return {
        **snapshot('infrastructure', observation['sequence'], observation),
        'status': observation['status'],
        'scope': observation['scope'],
    }


def observe(ledger, scope, attempt, reader, *args):
    facts = reader(*args)
    return ledger.append(scope, 'native-observation/1', facts, parents=[attempt])


def accept_document(doc, reviewer, proposal):
    decision = doc.review(reviewer, proposal, True)
    facts = document(doc, reviewer)
    if facts['revision'] != decision['revision']:
        raise RuntimeError('document changed after review')
    return facts


def publish_inventory(path, generation, proposals):
    published, state = inventory_store.publish(path, proposals, expected_generation=generation)
    facts = inventory(path)
    if facts != snapshot('inventory', published, state):
        raise RuntimeError('inventory changed after publication')
    return facts


def publish_graph(read, compare_and_swap, expected, tree, admit):
    """The host owns storage, admission and atomic conditional publication."""
    from copy import deepcopy

    doc = deepcopy(read())
    ozmads_code_graph.current(doc, expected)
    candidate = ozmads_code_graph.append(doc, deepcopy(tree), 'project')
    if admit(deepcopy(candidate)) is not True or compare_and_swap(expected, deepcopy(candidate)) is not True:
        raise ValueError('graph publication refused')
    facts = code(read())
    if facts != code(candidate):
        raise RuntimeError('graph changed after publication')
    return facts


def apply_provider(perform, scope, lease, observer, read, expected):
    """Use a host-bound approved_apply or deployment_scale operation."""
    if perform(scope, lease) is not True:
        raise RuntimeError('provider operation incomplete')
    return infrastructure(observer, read, expected)
