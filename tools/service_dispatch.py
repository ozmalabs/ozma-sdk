# SPDX-License-Identifier: MIT
"""Reference semantics for service dispatch and a bounded systemd unit reader."""
import json
import re
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/core/service-dispatch-v1.schema.json'


class Unsupported(ValueError):
    """A native construct the reader cannot honour. Never dropped."""


def unique(rows, key, what):
    index = {}
    for row in rows:
        k = key(row)
        if k in index:
            raise ValueError(f'duplicate {what} {k}')
        index[k] = row
    return index


def verify(doc):
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(doc)
    units = unique(doc['units'], lambda u: u['id'], 'unit')
    templates = unique(doc['templates'], lambda t: (t['id'], t['revision']), 'template revision')
    dispatchers = unique(doc['dispatchers'], lambda d: d['id'], 'dispatcher')
    instances = unique(doc['instances'], lambda i: i['id'], 'instance')
    leases = unique(doc['leases'], lambda l: l['id'], 'lease')
    for template in doc['templates']:
        unique(template['resources'], lambda r: r['id'], f'resource in template {template["id"]}')
    for d in doc['dispatchers']:
        template = templates.get((d['template']['id'], d['template']['revision']))
        if template is None:
            raise ValueError(f'dispatcher {d["id"]} names an unknown template revision')
        if 'unit' in d and d['unit'] not in units:
            raise ValueError(f'dispatcher {d["id"]} names an unknown unit')
        accept = d['trigger'].get('accept')
        if (template['instanceKey'] == 'per-connection') != (accept == 'per-connection'):
            raise ValueError(f'dispatcher {d["id"]}: per-connection instances need a per-connection socket')
    running = {}
    for i in doc['instances']:
        d = dispatchers.get(i['dispatcher'])
        if d is None:
            raise ValueError(f'instance {i["id"]} names an unknown dispatcher')
        if i['template'] != d['template']:
            raise ValueError(f'instance {i["id"]}: template differs from its dispatcher')
        if (d['admission'] == 'ozma') != bool(i['admitted']):
            # An instance started by a host-native check carries no Ozma decision.
            raise ValueError(f'instance {i["id"]}: admitted decisions must match dispatcher admission')
        if 'retiredAt' in i and i['retiredAt'] < i['startedAt']:
            raise ValueError(f'instance {i["id"]} retires before it starts')
        template = templates[(i['template']['id'], i['template']['revision'])]
        resources = {r['id']: r for r in template['resources']}
        for b in i['bindings']:
            lease = leases.get(b['lease'])
            if b['resource'] not in resources or lease is None or lease['resource'] != b['resource'] \
                    or lease['template'] != i['template']:
                raise ValueError(f'instance {i["id"]}: binding {b["resource"]} has no matching lease')
            if i['id'] not in lease['holders']:
                raise ValueError(f'instance {i["id"]} is not a holder of lease {lease["id"]}')
        bound = [b['resource'] for b in i['bindings']]
        if i['state'] == 'running' and (len(bound) != len(set(bound)) or set(bound) != set(resources)):
            raise ValueError(f'instance {i["id"]}: a running instance binds each template resource once')
        if i['state'] == 'running':
            running.setdefault((i['template']['id'], i['template']['revision']), []).append(i)
    for key, rows in running.items():
        template = templates[key]
        keys = [i['key'] for i in rows]
        if len(keys) != len(set(keys)):
            raise ValueError(f'template {key[0]}: two running instances share a key')
        if template['instanceKey'] == 'singleton' and len(rows) > 1:
            raise ValueError(f'template {key[0]}: singleton has several running instances')
        limit = template.get('limits', {}).get('maxInstances')
        if limit is not None and len(rows) > limit:
            raise ValueError(f'template {key[0]}: more running instances than maxInstances')
    shared = set()
    for lease in doc['leases']:
        template = templates.get((lease['template']['id'], lease['template']['revision']))
        resource = template and {r['id']: r for r in template['resources']}.get(lease['resource'])
        if resource is None:
            raise ValueError(f'lease {lease["id"]} names an unknown resource')
        for holder in lease['holders']:
            i = instances.get(holder)
            if i is None or i['state'] != 'running' or not any(b['lease'] == lease['id'] for b in i['bindings']):
                raise ValueError(f'lease {lease["id"]}: holder {holder} is not a running bound instance')
        if resource['use'] == 'exclusive':
            if not isinstance(lease['scope'], str):
                raise ValueError(f'lease {lease["id"]}: exclusive lease scope must be an instance ID')
            if len(lease['holders']) > 1:
                raise ValueError(f'lease {lease["id"]}: exclusive resource has several holders')
            owner = instances.get(lease['scope'])
            if owner is None or owner['template'] != lease['template'] \
                    or (lease['holders'] and lease['scope'] != lease['holders'][0]):
                raise ValueError(f'lease {lease["id"]}: exclusive lease scope must be its holder')
        else:
            domain, scope = resource['shareWithin'], lease['scope']
            if domain == 'mesh' and isinstance(scope, str):
                scope_key = scope
            elif domain in {'session', 'principal'} and isinstance(scope, dict):
                scope_key = (scope['mesh'], scope['id'])
            else:
                raise ValueError(f'lease {lease["id"]}: invalid {domain} scope representation')
            claim = (lease['template']['id'], lease['template']['revision'], lease['resource'], scope_key)
            if claim in shared:
                raise ValueError(f'lease {lease["id"]}: duplicate shared claim in scope {lease["scope"]}')
            shared.add(claim)
            for holder in lease['holders']:
                if not within(instances[holder], resource['shareWithin'], lease['scope'], doc.get('hostMesh')):
                    raise ValueError(f'lease {lease["id"]}: holder {holder} is outside its '
                                     f'{resource["shareWithin"]} scope {lease["scope"]}')


def within(instance, domain, scope, host_mesh):
    """Whether an instance's Ozma admission places it in a sharing domain.

    Session and principal sharing need Ozma evidence. A host-native instance
    carries no admitted decision, so it can share only within the mesh.
    """
    if domain == 'mesh':
        if not instance['admitted']:
            return host_mesh == scope
        return all(a['principal']['mesh'] == scope for a in instance['admitted'])
    field = 'session' if domain == 'session' else 'principal'
    return bool(instance['admitted']) and all(
        a.get(field) == scope for a in instance['admitted'])


# Keys this reader maps. Anything else, including drop-ins and specifiers,
# is refused rather than ignored.
UNIT_KEYS = {
    'Unit': {'Description', 'Documentation', 'Requires', 'After', 'Before', 'Wants'},
    'Socket': {'ListenStream', 'ListenDatagram', 'ListenSequentialPacket', 'Accept'},
    'Service': {'Type', 'ExecStart', 'User', 'Group', 'Restart', 'StandardInput'},
    'Install': {'WantedBy', 'RequiredBy', 'Also'},
}
LIST_KEYS = {'Documentation', 'Requires', 'After', 'Before', 'Wants', 'ListenStream',
             'ListenDatagram', 'ListenSequentialPacket', 'WantedBy', 'RequiredBy', 'Also'}


def unit_observation(data):
    """Map a systemd unit file onto {section: {key: value}}, or refuse."""
    sections, current, unsupported = {}, None, []
    for number, line in enumerate(data.decode('utf-8').split('\n'), 1):
        if '\r' in line or '\0' in line:
            raise Unsupported(f'line {number}: CR or NUL line delimiter')
        text = line.strip(' \t')
        if not text or text[0] in '#;':
            continue
        if line.endswith('\\'):
            unsupported.append(f'line {number}: continuation')
        elif text.startswith('[') and text.endswith(']'):
            current = text[1:-1]
            if current not in UNIT_KEYS or current in sections:
                unsupported.append(f'line {number}: {text}')
            sections.setdefault(current, {})
        else:
            key, eq, value = text.partition('=')
            key, value = key.strip(' \t'), value.strip(' \t')
            if not eq or current not in UNIT_KEYS or key not in UNIT_KEYS[current] or '%' in value:
                unsupported.append(f'line {number}: {text}')
            elif key in LIST_KEYS:
                # An empty assignment resets the list, as in systemd.
                sections[current][key] = sections[current].get(key, []) + re.split(r'[ \t]+', value) if value else []
            elif key in sections[current]:
                unsupported.append(f'line {number}: repeated scalar {key}')
            else:
                sections[current][key] = value
    if unsupported:
        raise Unsupported('; '.join(unsupported))
    return sections


TEXT_OBSERVERS = {'systemd-unit/1': unit_observation}
