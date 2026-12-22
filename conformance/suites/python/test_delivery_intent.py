from copy import deepcopy

import pytest

from ozma_sdk.delivery import validate
from ozma_sdk.delivery_intent import ROLES, records, verify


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
