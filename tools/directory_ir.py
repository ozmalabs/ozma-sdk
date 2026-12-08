# SPDX-License-Identifier: MIT
"""Import an offline directory capture or recover one exact source document."""
import argparse
import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

SCHEMA = Path(__file__).resolve().parents[1] / 'spec/schemas/core/directory-ir-v1.schema.json'
ID = 'org.ozma.directory-ir/1'
# Graph assignment target type -> (mode, subject).
INTUNE_TARGETS = {
    '#microsoft.graph.groupAssignmentTarget': ('include', 'group'),
    '#microsoft.graph.exclusionGroupAssignmentTarget': ('exclude', 'group'),
    '#microsoft.graph.allLicensedUsersAssignmentTarget': ('include', 'all-users'),
    '#microsoft.graph.allDevicesAssignmentTarget': ('include', 'all-devices'),
}
# Graph installIntent -> device-management install value.
INSTALL_INTENTS = {'required': 'required', 'available': 'available', 'uninstall': 'uninstall',
                   'availableWithoutEnrollment': 'available-without-enrollment'}
# Graph properties that hold a secret Graph returns masked or not at all.
SECRET_PROPERTIES = {'preSharedKey', 'sharedSecret', 'password'}


def intune_assignment(row, owner):
    """Interpret one Intune assignment row, or return a residual reason."""
    if not owner:
        return 'missing-assignment-owner'
    target = row.get('target')
    kind = INTUNE_TARGETS.get(target.get('@odata.type')) if isinstance(target, dict) else None
    if kind is None:
        # An unknown target type may narrow or widen scope; never guess.
        return 'unrecognised-assignment-target'
    mode, subject = kind
    if subject == 'group' and not target.get('groupId'):
        return 'missing-assignment-group'
    detail = {'mode': mode, 'subject': subject, 'to': target['groupId'] if subject == 'group' else subject}
    filter_type = target.get('deviceAndAppManagementAssignmentFilterType', 'none')
    if filter_type not in ('none', None):
        if filter_type not in ('include', 'exclude') or not target.get('deviceAndAppManagementAssignmentFilterId'):
            return 'unresolved-assignment-filter'
        detail['filter'] = {'id': target['deviceAndAppManagementAssignmentFilterId'], 'mode': filter_type}
    if 'intent' in row:
        if row['intent'] not in INSTALL_INTENTS:
            return 'unrecognised-install-intent'
        detail['install'] = INSTALL_INTENTS[row['intent']]
    for key in ('source', 'sourceId'):
        if row.get(key) is not None:
            detail[key] = row[key]
    return detail


INSTALL_TIME_TYPE = '#microsoft.graph.mobileAppInstallTimeSettings'
MAX_TIME = 9007199254740991


def graph_time(value, local):
    """Graph DateTimeOffset -> Unix milliseconds, or raise for anything not exact.

    With `local` (Intune useLocalTime) the value is device wall-clock time: its
    date and time fields are encoded as if UTC. A nonzero offset then has no
    defined meaning, so it is refused rather than applied.
    """
    if not isinstance(value, str):
        raise ValueError('expected a timestamp')
    head, dot, tail = value.partition('.')
    if dot:
        digits = len(tail) - len(tail.lstrip('0123456789'))
        if not digits or tail[3:digits].strip('0'):
            raise ValueError('sub-millisecond precision')
        tail = tail[:min(digits, 6)] + tail[digits:]
    instant = datetime.fromisoformat(head + dot + tail)
    if instant.tzinfo is None:
        raise ValueError('timestamp without offset')
    if local:
        if instant.utcoffset():
            raise ValueError('wall-clock time with a nonzero offset')
        instant = instant.replace(tzinfo=timezone.utc)
    ms = (instant - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(milliseconds=1)
    if not 0 <= ms <= MAX_TIME:
        raise ValueError('timestamp out of range')
    return ms


def assignment_settings(settings, detail):
    """Project install-time settings into `detail`; return whether nothing else remains."""
    if settings is None:
        return True
    if not isinstance(settings, dict):
        return False
    if settings.get('@odata.type') is not None:
        if not isinstance(settings['@odata.type'], str):
            return False
        detail['settingsType'] = settings['@odata.type']
    rest = {k: v for k, v in settings.items() if k != '@odata.type' and v is not None}
    window = rest.pop('installTimeSettings', None)
    if window is not None:
        if (not isinstance(window, dict)
                or set(window) - {'@odata.type', 'useLocalTime', 'startDateTime', 'deadlineDateTime'}
                or window.get('@odata.type') not in (None, INSTALL_TIME_TYPE)):
            return False
        local = window.get('useLocalTime')
        if not isinstance(local, bool):
            # Without the flag the timestamps cannot be classed as instants or wall-clock times.
            return False
        try:
            projected = {key: graph_time(window[name], local) for key, name in
                         (('startAt', 'startDateTime'), ('deadlineAt', 'deadlineDateTime'))
                         if window.get(name) is not None}
        except ValueError:
            return False
        if projected.get('deadlineAt', MAX_TIME) < projected.get('startAt', 0):
            return False
        detail.update(projected, useLocalTime=local)
    return not rest


def secret_values(value, at=''):
    """JSON pointers of values Graph does not export in clear."""
    if isinstance(value, list):
        for i, item in enumerate(value):
            yield from secret_values(item, f'{at}/{i}')
        return
    if not isinstance(value, dict):
        return
    if value.get('isEncrypted') or value.get('secretReferenceValueId') or (
            value.get('@odata.type') == '#microsoft.graph.deviceManagementConfigurationSecretSettingValue'
            and value.get('valueState') != 'notEncrypted'):
        yield at + '/value'
    for key, item in value.items():
        if key in SECRET_PROPERTIES and item is not None:
            yield f'{at}/{key}'
        else:
            yield from secret_values(item, f'{at}/{key.replace("~", "~0").replace("/", "~1")}')


def ldif_entries(data):
    """Unfold LDIF content records; never fetch external attribute URLs."""
    unfolded = data.replace(b'\r\n', b'\n').replace(b'\n ', b'')
    for block in unfolded.split(b'\n\n'):
        attrs = {}
        for line in block.split(b'\n'):
            if not line or line.startswith(b'#') or line == b'version: 1':
                continue
            key, colon, rest = line.partition(b':')
            if not colon:
                raise ValueError('invalid LDIF attribute')
            key = key.decode('ascii').lower()
            if key == 'changetype':
                raise ValueError('expected a content export, not a change record')
            if rest.startswith(b'<'):
                value = {'externalUrl': rest[1:].lstrip(b' ').decode('utf-8')}
            elif rest.startswith(b':'):
                value = base64.b64decode(rest[1:].lstrip(b' '), validate=True)
            else:
                value = rest.lstrip(b' ')
            attrs.setdefault(key, []).append(value)
        if attrs:
            if len(attrs.get('dn', [])) != 1:
                raise ValueError('LDIF content record requires exactly one DN')
            yield attrs


def projection(documents):
    nodes, edges, residuals = [], [], []
    for doc in documents:
        data = base64.b64decode(doc['bytes'], validate=True)
        if hashlib.sha256(data).hexdigest() != doc['sha256']:
            raise ValueError('source digest mismatch')
        kind, scope = doc['kind'], doc['scope']
        def ref(name):
            return [kind, scope, name]

        if kind == 'graph':
            page = json.loads(data)
            if not isinstance(page, dict) or not isinstance(page.get('value'), list):
                raise ValueError('Graph capture requires a JSON collection page')
            if ('@odata.deltaLink' in page or any(marker in str(page.get(key, '')).lower()
                    for key in ('@odata.context', '@odata.nextLink')
                    for marker in ('/delta', '$delta', '%24delta'))):
                raise ValueError('delta pages require a base snapshot')
            rows = page['value']
        else:
            rows = ldif_entries(data)
        for i, row in enumerate(rows):
            origin = {'document': doc['name'], 'index': i}
            def edge(subject, relation, target):
                edges.append({'from': ref(subject), 'relation': relation, 'to': ref(target), **origin})

            if kind == 'graph':
                if not isinstance(row, dict):
                    raise ValueError('expected a Graph entity object')
                if '@removed' in row or any(key.endswith('@delta') for key in row):
                    raise ValueError('delta rows cannot be imported as snapshot entities')
                # Some configuration collections have no id; retain them in the
                # original page rather than inventing a cross-document identity.
                if 'id' not in row:
                    residuals.append(dict(origin, reason='missing-source-id'))
                    continue
                name = row['id']
                required = {
                    'roleAssignments': ('principalId', 'roleDefinitionId'),
                    'roleEligibilitySchedules': ('principalId', 'roleDefinitionId'),
                    'appRoleAssignments': ('principalId', 'resourceId'),
                    'oauth2PermissionGrants': ('clientId', 'resourceId'),
                }
                if not all(isinstance(row.get(key), str) and row[key]
                           for key in ('id', *required.get(doc['collection'], ()))):
                    raise ValueError('invalid Graph entity identity or relationship operand')
                if doc['collection'] == 'members':
                    edge(doc['owner'], 'direct-member', name)
                elif doc['collection'] in ('roleAssignments', 'roleEligibilitySchedules'):
                    selector = {key: row[key] for key in ('directoryScopeId', 'appScopeId') if key in row}
                    if not any(isinstance(v, str) and v for v in selector.values()):
                        residuals.append(dict(origin, reason='missing-role-scope'))
                    else:
                        relation = 'assigned-role' if doc['collection'] == 'roleAssignments' else 'eligible-role'
                        edge(row['principalId'], relation, row['roleDefinitionId'])
                        edges[-1]['roleScope'] = selector
                elif doc['collection'] == 'appRoleAssignments':
                    edge(row['principalId'], 'app-role-on-resource', row['resourceId'])
                elif doc['collection'] == 'oauth2PermissionGrants':
                    edge(row['clientId'], 'delegated-consent-on-resource', row['resourceId'])
                elif doc['collection'] == 'intuneAssignments':
                    detail = intune_assignment(row, doc.get('owner'))
                    if isinstance(detail, str):
                        residuals.append(dict(origin, reason=detail))
                    else:
                        to = detail.pop('to')
                        edge(doc['owner'], 'assignment-' + detail['mode'], to)
                        edges[-1]['assignment'] = detail
                        if not assignment_settings(row.get('settings'), detail):
                            # Restart grace, notifications and similar stay in the source row.
                            residuals.append(dict(origin, reason='uninterpreted-assignment-settings',
                                                  attribute='settings'))
                for pointer in secret_values(row):
                    residuals.append(dict(origin, reason='non-exportable-secret', attribute=pointer))
            else:
                for attr in row:
                    if ';' in attr:
                        residuals.append(dict(origin, reason='uninterpreted-attribute-options', attribute=attr))
                external = [attr for attr, values in row.items() if any(isinstance(v, dict) for v in values)]
                for attr in external:
                    residuals.append(dict(origin, reason='unresolved-external-value', attribute=attr))
                if set(external) & {'dn', 'member', 'objectclass', 'trustpartner', 'trustdirection', 'trustattributes'}:
                    # Do not derive identity or authority edges from unresolved operands.
                    continue
                name, = [value.decode() for value in row['dn']]
                for member in row.get('member', []):
                    edge(name, 'direct-member', member.decode())
                if b'trusteddomain' in [value.lower() for value in row.get('objectclass', [])]:
                    # Direction is relative to the local domain; this edge locates
                    # the partner record, not a derived grant or reciprocal trust.
                    for partner in row.get('trustpartner', []):
                        directions, attributes = row.get('trustdirection', []), row.get('trustattributes', [])
                        if len(directions) != 1 or len(attributes) != 1:
                            raise ValueError('LDIF trust requires one direction and one attribute value')
                        direction, = directions
                        flags, = attributes
                        edge(name, 'trust-partner-name', partner.decode())
                        edges[-1]['trust'] = dict(localDomain=doc['owner'], partner=partner.decode(),
                                                  direction=int(direction), attributes=int(flags))
            # Preserve typed graph fields and multivalued binary LDAP fields
            # for consumers that need more than the selected relationship edges.
            attributes = row if kind == 'graph' else {
                attr: [v if isinstance(v, dict) else base64.b64encode(v).decode('ascii') for v in values]
                for attr, values in row.items()
            }
            nodes.append({'ref': ref(name), 'attributes': attributes, **origin})
    return nodes, edges, residuals


def verify_shape(ir):
    try:
        Draft202012Validator(json.loads(SCHEMA.read_text())).validate(ir)
    except ValidationError as error:
        raise ValueError(f'invalid directory capture: {error.message}') from error

def verify(ir):
    verify_shape(ir)
    names = [doc['name'] for doc in ir['documents']]
    if len(names) != len(set(names)):
        raise ValueError('duplicate source document name')
    expected = projection(ir['documents'])
    if json.dumps(expected, sort_keys=True, allow_nan=False) != json.dumps(
            (ir['nodes'], ir['edges'], ir['residuals']), sort_keys=True, allow_nan=False):
        raise ValueError('directory projection differs from captured records')


def ingest(manifest, directory):
    docs = []
    if not isinstance(manifest, dict) or not isinstance(manifest.get('documents'), list):
        raise ValueError('invalid directory capture manifest')
    for source in manifest['documents']:
        if not isinstance(source, dict) or not isinstance(source.get('file'), str) or not source['file']:
            raise ValueError('capture source requires a file path')
        path = (directory / source['file']).resolve()
        if not path.is_relative_to(directory.resolve()):
            raise ValueError('source file outside capture directory')
        data = path.read_bytes()
        meta = {key: value for key, value in source.items() if key != 'file'}
        docs.append(dict(meta, bytes=base64.b64encode(data).decode(), sha256=hashlib.sha256(data).hexdigest()))
    ir = dict(schema=ID, documents=docs, nodes=[], edges=[], residuals=[])
    ir.update({key: manifest[key] for key in ('snapshot', 'inventory', 'gaps') if key in manifest})
    verify_shape(ir)
    ir['nodes'], ir['edges'], ir['residuals'] = projection(docs)
    verify(ir)
    return ir


def recover(ir, name):
    verify(ir)
    for doc in ir['documents']:
        if doc['name'] == name:
            return base64.b64decode(doc['bytes'], validate=True)
    raise ValueError('unknown document name')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for cmd in ('import', 'export'):
        sub = commands.add_parser(cmd)
        sub.add_argument('input', type=Path)
        sub.add_argument('output', type=Path)
        if cmd == 'export':
            sub.add_argument('--document', required=True)
    args = parser.parse_args()
    record = json.loads(args.input.read_text())
    if args.command == 'import':
        args.output.write_text(json.dumps(ingest(record, args.input.parent), indent=2) + '\n')
    else:
        args.output.write_bytes(recover(record, args.document))
