from copy import deepcopy

import pytest

from ozma_sdk.delivery import validate
from ozma_sdk.delivery_intent import DOCUMENTS, ROLES, records, resolve_commands, verify


@pytest.mark.parametrize('kind', sorted(DOCUMENTS))
def test_command_groups_are_bound_to_the_application_revision(kind):
    app = dict(id=kind, kind=kind, title=kind.title())
    old = records(app, legacy=True)
    assert resolve_commands({**app, **old}) == []
    app.update(records(app))
    assert app['application']['revision'] != old['application']['revision']
    groups = resolve_commands(app)
    commands = [c for g in groups for c in g['commands']]
    ids = [c['id'] for c in commands]
    assert len(set(ids)) == len(ids)
    assert ids[:2] == ['new', 'commit']
    assert ('bold' in ids) == (kind == 'writer')
    assert [c['id'] for c in commands if c['confirmation']] == ['delete']
    broken = deepcopy(app)
    broken['application']['tasks']['document.delete']['confirmation'] = False
    with pytest.raises(ValueError):
        validate(broken)
    broken = deepcopy(app)
    broken['intent']['groups'][0]['members'].append('delete')
    with pytest.raises(ValueError):
        validate(broken)
    broken = deepcopy(app)
    broken['intent']['extensions']['org.ozma.command-bar/1']['labels']['delete'] = 'Save'
    with pytest.raises(ValueError):
        validate(broken)


@pytest.mark.parametrize('kind', ROLES)
def test_pinned_delivery_tasks(kind):
    app = dict(id=kind, kind=kind, title=kind.title())
    app.update(records(app))
    validate(app)
    assert verify(app) == (ROLES[kind], 'overview' if kind == 'admin' else 'state.read')
    for key, value in [('title', 'Changed'), ('id', 'other'), ('intent', None)]:
        with pytest.raises(ValueError):
            validate({**app, key: value})
    for field, value in [('operation', 'execute'), ('permissions', []), ('confirmation', True)]:
        broken = deepcopy(app)
        broken['application']['tasks']['inspect'][field] = value
        with pytest.raises(ValueError):
            validate(broken)
    app['intent']['rules'].append({'strength': 'must'})
    with pytest.raises(ValueError):
        validate(app)
