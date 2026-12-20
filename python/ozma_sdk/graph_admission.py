# SPDX-License-Identifier: MIT
"""Optional publication checks for graph-authoritative code resources."""

import hashlib
import json

from . import ozmads_code_graph as graph
from .ozmads_objects import Approval, Contract


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError('duplicate field')
    return result


def z3_contract_gate(key, expected, *, rule, timeout_ms=1000):
    """Return a persisted proof contract and graph gate for an integer predicate."""
    from .graph_proof import verify

    method = 'z3-integer-equivalence'
    model = 'ozma:linear-integer-predicate/1'
    claim = f'for all mathematical integers n, {key} equals ({expected})'
    contract = Contract(rule, model, claim, (method,))

    def check(language, source):
        if language not in ('python', 'python3'):
            return False
        try:
            valid = verify(source.decode('utf-8'), expected, timeout_ms=timeout_ms)
        except (UnicodeDecodeError, ValueError):
            return False
        if not valid:
            return False
        evidence = hashlib.sha256(source + b'\0' + expected.encode('utf-8')).hexdigest()
        return Approval(method, claim, 'sha256:' + evidence, model=model)

    return contract, code_gate(key, check)


def code_gate(key, check):
    """Require one graph document and explicit approval of its selected byte projection."""

    def validate(candidate):
        if set(candidate) != {key}:
            return False
        try:
            doc = json.loads(candidate[key].decode('utf-8'), object_pairs_hook=_unique)
            tree = graph.current(doc)
            if doc['authority'] != 'graph':
                return False
            source = graph.project(tree)
        except (ValueError, KeyError, TypeError, AttributeError):
            return False
        return check(tree['language'], source)

    return validate
