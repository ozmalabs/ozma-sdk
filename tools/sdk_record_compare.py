# SPDX-License-Identifier: MIT
"""Offline structural comparison of selected schema records and local ref targets."""
import math
import re
from urllib.parse import unquote

import sdk_graph as graph

FORMAT = 'org.ozma.sdk-record-compare/1'


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _escape_pointer_segment(value):
    return value.replace('~', '~0').replace('/', '~1')


def _validate_json(value, path=''):
    pending = [(value, path)]
    while pending:
        current, current_path = pending.pop()
        if current is None or type(current) in (bool, int, str):
            continue
        if type(current) is float:
            _require(math.isfinite(current), f'non-finite JSON number at {current_path or "/"}')
            continue
        if isinstance(current, list):
            pending.extend((child, f'{current_path}/{index}')
                           for index, child in enumerate(current))
            continue
        if isinstance(current, dict):
            for key, child in current.items():
                _require(isinstance(key, str), f'non-string JSON object key at {current_path or "/"}')
                pending.append((child, current_path + '/' + _escape_pointer_segment(key)))
            continue
        raise ValueError(f'non-JSON value at {current_path or "/"}')


def _local_pointer(reference):
    _require(isinstance(reference, str), 'reference value must be a string')
    _require(reference.startswith('#') and not re.search(r'[#\x00-\x20\x7f]|%(?![0-9a-fA-F]{2})', reference[1:]),
             f'external or unsupported reference: {reference!r}')
    fragment = unquote(reference[1:], errors='strict')
    _require(fragment == '' or fragment.startswith('/'),
             f'unsupported non-pointer reference: {reference!r}')
    return fragment


def _reachable_targets(document, selected_pointer):
    _require(isinstance(selected_pointer, str), 'selected pointer must be a string')
    selected = graph.pointer(document, selected_pointer)
    _require(isinstance(selected, dict), f'selected record must be a schema object: {selected_pointer}')
    targets = {selected_pointer: selected}
    pending = [selected_pointer]
    visited = {selected_pointer}
    while pending:
        current_pointer = pending.pop()
        current_schema = targets[current_pointer]
        try:
            references = list(graph.references(current_schema, current_pointer))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError(f'unsupported schema while resolving refs at {current_pointer}: {exc}') from exc
        for at, reference in references:
            target_pointer = _local_pointer(reference)
            try:
                target = graph.pointer(document, target_pointer)
            except (TypeError, ValueError) as exc:
                raise ValueError(f'unresolved local reference at {at}: {reference!r}') from exc
            _require(isinstance(target, (dict, bool)),
                     f'local reference does not target a schema: {reference!r}')
            if target_pointer not in visited:
                visited.add(target_pointer)
                targets[target_pointer] = target
                pending.append(target_pointer)
    return targets


def _child_path(path, key):
    return path + '/' + _escape_pointer_segment(key)


def _changed_paths(left, right, root=''):
    changed = set()
    pending = [(left, right, root)]
    while pending:
        before, after, path = pending.pop()
        if type(before) is not type(after):
            changed.add(path)
        elif isinstance(before, dict):
            keys = set(before) | set(after)
            for key in sorted(keys, reverse=True):
                child_path = _child_path(path, key)
                if key not in before or key not in after:
                    changed.add(child_path)
                else:
                    pending.append((before[key], after[key], child_path))
        elif isinstance(before, list):
            common = min(len(before), len(after))
            if len(before) != len(after):
                changed.add(path)
            for index in range(common - 1, -1, -1):
                pending.append((before[index], after[index], f'{path}/{index}'))
        elif before != after:
            changed.add(path)
    return changed


def compare_records(left_document, left_pointer, right_document, right_pointer):
    """Compare two schema records and their reachable same-document JSON Pointer refs.

    The result is structural evidence only; it does not make a compatibility determination.
    """
    _validate_json(left_document)
    _validate_json(right_document)
    left_targets = _reachable_targets(left_document, left_pointer)
    right_targets = _reachable_targets(right_document, right_pointer)
    left_root = left_targets[left_pointer]
    right_root = right_targets[right_pointer]
    changed = _changed_paths(left_root, right_root)

    # A selected root on one side can be a separate reachable target on the other.
    target_pointers = (set(left_targets) - {left_pointer}) | (set(right_targets) - {right_pointer})
    for pointer in sorted(target_pointers):
        if pointer not in left_targets or pointer not in right_targets:
            changed.add(pointer)
        else:
            changed.update(_changed_paths(left_targets[pointer], right_targets[pointer], pointer))

    return {
        'format': FORMAT,
        'left_pointer': left_pointer,
        'right_pointer': right_pointer,
        'left_reachable_targets': sorted(set(left_targets) - {left_pointer}),
        'right_reachable_targets': sorted(set(right_targets) - {right_pointer}),
        'changed_paths': sorted(changed),
    }
