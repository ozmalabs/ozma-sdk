# SPDX-License-Identifier: MIT
"""Stable-ID evaluation and anchors for typed delta sheets."""

from .delta_calc import evaluate
from .delta_sheet import Sheet
from .delta_xlsx import dependencies


def _tables(state):
    from .delta_structure import validate

    validate(state)
    return {block['id'] for block in state['blocks'] if block['kind'] == 'table'}


def calculate(state, bindings):
    """Evaluate explicitly typed formulas across bound tables."""
    tables = _tables(state)
    if type(bindings) is not dict or set(bindings) != tables:
        raise ValueError('bindings must cover every table exactly')
    values, deps = {}, {}
    for table_id, binding in bindings.items():
        if type(binding) is not dict or set(binding) != {'types', 'formulas'}:
            raise ValueError('invalid table binding')
        types, formulas = binding['types'], binding['formulas']
        sheet = Sheet(state, table_id)
        if type(types) is not dict or type(formulas) is not dict:
            raise ValueError('types and formulas must be dicts')
        # Ensure formula text is explicit and unambiguous.
        for address, formula in formulas.items():
            if type(address) is not str or address != address.upper() or type(formula) is not str:
                raise ValueError('invalid formula binding')
            row, col = Sheet._address(address)
            grid = sheet.values()
            if row >= len(grid) or col >= len(grid[0]) or grid[row][col] not in ('', formula):
                raise ValueError('ambiguous formula text')
        local_deps = dependencies(sheet, formulas)
        evaluated = evaluate(sheet, types, formulas)
        values.update(evaluated)
        deps.update(local_deps)
    return {'values': values, 'dependencies': deps}


def cell_anchor(state, table_id, address):
    """Capture a cell's stable identity as an anchor."""
    sheet = Sheet(state, table_id)
    return {'resource_id': state['resource_id'], 'table_id': table_id, 'cell_id': sheet.target(address)}


def resolve(state, anchor):
    """Resolve an anchor to the cell's current text."""
    from .delta_structure import targets

    if (
        type(anchor) is not dict
        or set(anchor) != {'resource_id', 'table_id', 'cell_id'}
        or anchor['resource_id'] != state['resource_id']
    ):
        raise ValueError('invalid cell anchor')
    if type(anchor['table_id']) is not str or anchor['table_id'] not in _tables(state):
        raise ValueError('unknown table')
    block = next(b for b in state['blocks'] if b['id'] == anchor['table_id'])
    cell_ids = {cell['id'] for row in block['rows'] for cell in row}
    if type(anchor['cell_id']) is not str or anchor['cell_id'] not in cell_ids:
        raise ValueError('unknown cell')
    return targets(state)[anchor['cell_id']]
