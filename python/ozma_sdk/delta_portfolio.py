# SPDX-License-Identifier: MIT
"""Read authorized immutable inputs in one snapshot; compute outside SQLite."""

from .delta_capacity import capacity
from .delta_project import schedule


def portfolio(projects, actor, baselines, team, team_point, *, at, rates, budget, unavailable=None):
    changes = projects.changes
    rows = []
    nodes = {}
    with changes._transaction(write=False) as db:

        def sequence(point):
            changes._allow(actor, 'reference', point)
            row = db.execute('SELECT seq FROM delta_ledger WHERE point=?', (point,)).fetchone()
            if not row:
                raise ValueError('unknown cutoff or pin')
            return row[0]

        cutoff = sequence(at)
        changes._allow(actor, 'read', team)
        roster = changes._get(db, team, team_point)
        if roster['kind'] != 'team' or sequence(team_point) > cutoff:
            raise ValueError('invalid team snapshot')
        for key, point in sorted(baselines.items()):
            project = projects._project(db, actor, key, point)
            if sequence(point) > cutoff:
                raise ValueError('future baseline')
            done = {
                n: p
                for n, p in db.execute(
                    'SELECT node,point FROM project_results JOIN delta_ledger USING(point) WHERE baseline=? AND seq<=?',
                    (point, cutoff),
                )
            }
            rows.append((key, point, project['value']['plan'], done))
    report = {}
    for key, point, plan, done in rows:
        report[key] = {'point': point, 'results': done, 'schedule': schedule(plan, list(done))}
        for n, spec in plan['nodes'].items():
            if n not in done:
                nodes[point + ':' + n] = {
                    **spec,
                    'parents': [point + ':' + p for p in spec['parents'] if p not in done],
                }
    if type(budget) is not int or budget < 0:
        raise ValueError('invalid budget')
    remaining = (
        capacity(
            {'title': 'Portfolio', 'nodes': nodes},
            roster['value'],
            rates=rates,
            budget=budget,
            unavailable=unavailable,
        )
        if nodes
        else {'cost': 0, 'duration': 0, 'dates': {}, 'over_budget': False, 'optimistic': 0, 'pessimistic': 0}
    )
    return {'at': at, 'team': team_point, 'projects': report, 'remaining': remaining}
