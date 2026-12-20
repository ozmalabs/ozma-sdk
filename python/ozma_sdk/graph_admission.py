# SPDX-License-Identifier: MIT
"""Optional publication checks for graph-authoritative code resources."""

import json

from . import ozmads_code_graph as graph


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError('duplicate field')
    return result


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
