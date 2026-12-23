from copy import deepcopy

import pytest

from ozma_sdk.delivery import validate
from ozma_sdk.delivery_intent import DOCUMENTS, ROLES, records, resolve_commands, verify


@pytest.mark.parametrize(
    "kind,key", [("sheets", "sum"), ("slides", "slide"), ("canvas", "rect")]
)
def test_document_operations_are_revision_bound(kind, key):
    from ozma_sdk.delivery_intent import OPERATIONS

    manifest = dict(id=kind, kind=kind, title=kind.title())
    old = dict(manifest, **records(manifest, operations=False))
    app = dict(manifest, **records(manifest))
    assert verify(old) == verify(app)
    assert old["application"]["revision"] != app["application"]["revision"]
    target = "surface." + key
    profile = app["intent"]["extensions"][OPERATIONS]
    spec = next(op for op in profile["operations"] if op["id"] == key)
    assert spec["operation"] == app["application"]["tasks"][target]["operation"]
    for edit in ("target", "subject", "operation", "family", "missing"):
        broken = deepcopy(app)
        profile = broken["intent"]["extensions"][OPERATIONS]
        if edit == "target":
            next(c for c in broken["intent"]["controls"] if c["id"] == key)[
                "target"
            ] = "document.delete"
        elif edit == "operation":
            broken["application"]["tasks"][target]["operation"] = "delete"
        elif edit == "missing":
            del broken["intent"]["extensions"][OPERATIONS]
        else:
            profile["operations"][0][edit] = "other"
        with pytest.raises(ValueError):
            verify(broken)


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
