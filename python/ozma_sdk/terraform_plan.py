# SPDX-License-Identifier: MIT
"""Safely summarize Terraform plan JSON without exposing plan values."""

_SUPPORTED_ACTIONS = {
    ('no-op',),
    ('read',),
    ('create',),
    ('update',),
    ('delete',),
    ('delete', 'create'),
    ('create', 'delete'),
}


def summarize(plan):
    """Return resource actions and destructive addresses from Terraform show -json."""
    if not isinstance(plan, dict) or plan.get('format_version') not in ('1.0', '1.1', '1.2'):
        raise ValueError('unsupported Terraform plan format_version')
    if plan.get('errored', False) is not False or plan.get('complete', True) is not True:
        raise ValueError('errored or incomplete Terraform plan')
    if plan.get('deferred_changes'):
        raise ValueError('deferred Terraform plan changes are unsupported')

    changes = plan.get('resource_changes')
    if not isinstance(changes, list):
        raise TypeError('missing Terraform resource_changes')

    resources = {}
    destructive = []
    for change in changes:
        if not isinstance(change, dict):
            raise TypeError('invalid Terraform resource change')
        address = change.get('address')
        actions = change.get('change', {}).get('actions') if isinstance(change.get('change'), dict) else None
        if (
            type(address) is not str
            or not address
            or not isinstance(actions, list)
            or any(type(a) is not str for a in actions)
        ):
            raise ValueError('invalid Terraform resource change')
        actions = tuple(actions)
        if actions not in _SUPPORTED_ACTIONS:
            raise ValueError('unsupported Terraform action sequence')
        if address in resources:
            raise ValueError('duplicate Terraform resource address')
        resources[address] = list(actions)
        if 'delete' in actions:
            destructive.append(address)

    return {'resources': resources, 'destructive': sorted(destructive)}
