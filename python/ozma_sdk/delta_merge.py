# SPDX-License-Identifier: MIT
"""Conservative rebasing for stable-ID block operations."""

from . import delta_blocks, delta_structure
from .coauthor import Conflict


def rebase_blocks(base, current, operations):
    """Apply operations to current when their original structural intent survives."""
    try:
        delta_structure.validate(base)
        delta_structure.validate(current)
        if base['resource_id'] != current['resource_id'] or current['revision'] < base['revision']:
            raise Conflict('resource changed')
        delta_blocks.rearrange(base, operations)  # Validate intent against its original state.
    except Conflict:
        raise
    except (TypeError, ValueError, KeyError) as error:
        raise Conflict('invalid or stale block operations') from error

    old = {block['id']: block for block in base['blocks']}
    new = {block['id']: block for block in current['blocks']}
    old_order = [block['id'] for block in base['blocks']]
    new_order = [block['id'] for block in current['blocks']]

    def gap(order, anchor):
        index = len(order) if anchor is None else order.index(anchor)
        return order[index - 1] if index else None

    for operation in operations:
        kind = operation['op']
        if kind != 'insert':
            target = operation['id']
            if (
                target not in old
                or target not in new
                or old[target] != new[target]
                or gap(old_order, target) != gap(new_order, target)
            ):
                raise Conflict('changed or deleted operation target')
        if kind != 'delete':
            anchor = operation['before']
            if anchor is not None and (anchor not in old or anchor not in new):
                raise Conflict('missing destination anchor')
            if gap(old_order, anchor) != gap(new_order, anchor):
                raise Conflict('changed destination gap')
    try:
        return delta_blocks.rearrange(current, operations)
    except (TypeError, ValueError, KeyError) as error:
        raise Conflict('stale or ambiguous block operation') from error
