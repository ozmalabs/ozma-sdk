# SPDX-License-Identifier: MIT
"""Isolated shared demo project for enrolled grid participants."""

from ozma_sdk.ozma_delta import Changes, Ledger, Projects


def project_request(root, registry, actor, body):
    if body['action'] not in ('read', 'edit', 'review'):
        raise ValueError('unknown project operation')

    def allowed(person, action, scope, key):
        if action == 'create':
            return False
        return registry.authorize(
            'example:sheet', person, {'submit': 'edit', 'propose': 'edit'}.get(action, action)
        )

    ledger = Ledger(root / 'project.db')
    changes = Changes(ledger, 'demo', authorize=allowed, admit=lambda a, k, t, old, v: t == 'project')
    projects = Projects(changes, verify=lambda *_: False)
    with changes._transaction() as db:
        try:
            changes._get(db, 'plan')
        except KeyError:
            rule = changes._new(
                db,
                'demo',
                'rules',
                'policy',
                {'reviewers': ['Alice', 'Bob', 'Carol'], 'quorum': 1},
                policy='rules',
            )
            pins = {}
            nodes = {}
            for key in ('prepare', 'publish'):
                pins[key] = changes._new(
                    db, 'demo', key, 'request', {'outcome': key, 'contract': 'demo'}, [rule], policy='rules'
                )
                nodes[key] = {
                    'duration': 1,
                    'parents': [] if key == 'prepare' else ['prepare'],
                    'assignee': 'Alice',
                    'capability': 'edit',
                }
            changes._new(
                db,
                'demo',
                'plan',
                'project',
                {'plan': {'title': 'Delivery', 'nodes': nodes}, 'pins': pins},
                [rule],
                policy='rules',
            )
    if body['action'] == 'edit':
        return changes.propose(
            actor, body['id'], body['target'], body['base'], body['title'], body['desired']
        )
    if body['action'] == 'review':
        return changes.review(actor, body['id'], body['base'], body['accept'])
    with changes._transaction(write=False) as db:
        ids = [
            r[0]
            for r in db.execute(
                'SELECT DISTINCT id FROM resource_versions WHERE scope=? ORDER BY id', ('demo',)
            )
        ]
    items = []
    for key in ids:
        item = changes.read(actor, key)
        if item.get('status') == 'open':
            items.append({**item, 'diff': changes.diff(actor, key, point=item['point'])})
    plan = changes.read(actor, 'plan')
    view = projects.view(actor, 'plan', point=plan['point'])
    return {
        'items': [plan, *items],
        'chart': view['gantt'],
        'columns': view['board']['columns'],
        'results': view['results'],
        'history': [
            {'version': r['version'], 'actor': r['actor'], 'title': r['value']['plan']['title']}
            for r in changes.history(actor, 'plan')
        ],
    }
