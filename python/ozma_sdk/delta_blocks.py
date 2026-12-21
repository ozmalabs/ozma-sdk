# SPDX-License-Identifier: MIT
"""Stable-ID block insertion, movement, and deletion."""

import copy

from . import delta_structure


def ids(state):
    """Return every block and table-cell ID in a valid document."""
    delta_structure.validate(state)
    result = set()
    for block in state['blocks']:
        result.add(block['id'])
        if block['kind'] == 'table':
            result.update(cell['id'] for row in block['rows'] for cell in row)
    return result


def rearrange(state, operations):
    """Apply strict block insert/move/delete operations atomically."""
    delta_structure.validate(state)
    if type(operations) is not list:
        raise ValueError('operations must be a list')
    result = copy.deepcopy(state)
    blocks = result['blocks']
    used = set()
    inserted_ids = set()
    changed = False

    def locate(block_id):
        for index, block in enumerate(blocks):
            if block['id'] == block_id:
                return index
        return None

    for operation in operations:
        if type(operation) is not dict:
            raise ValueError('invalid operation')
        kind = operation.get('op')
        expected = {
            'insert': {'op', 'block', 'before'},
            'move': {'op', 'id', 'before'},
            'delete': {'op', 'id'},
        }
        if kind not in expected or set(operation) != expected[kind]:
            raise ValueError('invalid operation shape')
        if kind == 'insert':
            block = operation['block']
            # Validate the new block with the existing document schema.
            probe = {'resource_id': state['resource_id'], 'revision': state['revision'], 'blocks': [block]}
            delta_structure.validate(probe)
            new_ids = ids(probe)
            if new_ids & (ids(state) | inserted_ids):
                raise ValueError('ID reuse')
            before = operation['before']
            if before is not None and (type(before) is not str or locate(before) is None):
                raise ValueError('missing insertion anchor')
            index = len(blocks) if before is None else locate(before)
            blocks.insert(index, copy.deepcopy(block))
            inserted_ids.update(new_ids)
            changed = True
            continue
        target = operation['id']
        if type(target) is not str or target in used:
            raise ValueError('duplicate or invalid operation target')
        used.add(target)
        index = locate(target)
        if index is None:
            raise ValueError('missing block')
        if kind == 'delete':
            del blocks[index]
            changed = True
            continue
        before = operation['before']
        if before is not None and (type(before) is not str or locate(before) is None or before == target):
            raise ValueError('invalid move anchor')
        block = blocks.pop(index)
        destination = len(blocks) if before is None else locate(before)
        blocks.insert(destination, block)
        changed = True

    if not changed or blocks == state['blocks']:
        raise ValueError('no-op')
    result['revision'] += 1
    delta_structure.validate(result)
    return result
