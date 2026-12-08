# SPDX-License-Identifier: MIT
"""Reference checks for the experimental C1 Session Plan draft."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator, FormatChecker


SCHEMA = json.loads((Path(__file__).resolve().parents[1]
                     / 'spec/schemas/core/session-plan-draft-1.schema.json').read_text())
NANOS_PER_SECOND = 1_000_000_000
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
TIMESTAMP = re.compile(r'([0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2})'
                       r'(?:\.([0-9]{1,9}))?([Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])')
FORMATS = FormatChecker()


def validate_record(record, component='plan'):
    """Validate the structure of a plan or one of its named JSON records."""
    Draft202012Validator({'$defs': SCHEMA['$defs'], '$ref': f'#/$defs/{component}'},
                         format_checker=FORMATS).validate(record)


def timestamp(value):
    """Compare ordinary RFC 3339 timestamps without rounding fractions."""
    parts = TIMESTAMP.fullmatch(value)
    if parts is None:
        raise ValueError(f'Invalid C1 timestamp: {value!r}')
    seconds, fraction, offset = parts.groups()
    at = datetime.fromisoformat(seconds.upper() + ('+00:00' if offset.upper() == 'Z' else offset))
    elapsed = at - EPOCH
    nanos = int((fraction or '').ljust(9, '0'))
    return (elapsed.days * 86400 + elapsed.seconds) * NANOS_PER_SECOND + nanos


@FORMATS.checks('date-time', raises=ValueError)
def check_timestamp(value):
    if isinstance(value, str):
        timestamp(value)
    return True


def evidence_problem(evidence, scope, now):
    if evidence['scope'] != scope or not evidence['source'].strip():
        return 'Missing evidence from the required scope and source.'
    if evidence['status'] != 'complete':
        return f"Observation is {evidence['status']}."
    age = now - timestamp(evidence['observed_at'])
    if age < 0:
        return 'Observation is dated in the future.'
    if age > evidence['max_age_seconds'] * NANOS_PER_SECOND:
        return 'Observation is stale.'
    return None


def residual(requirement, reason, recourse):
    return {'requirement': requirement, 'reason': reason, 'recourse': recourse}


def index_by_id(records, kind):
    by_id = {record['id']: record for record in records}
    if len(by_id) != len(records):
        raise ValueError(f'Duplicate {kind} ID.')
    return by_id


def plan_alternative(plan, alternative_id):
    validate_record(plan)
    scope = plan['scope']
    if plan['observation']['scope'] != scope:
        raise ValueError('Plan observation is out of scope.')
    if timestamp(plan['valid_from']) >= timestamp(plan['expires_at']):
        raise ValueError('Plan validity interval is empty or reversed.')
    index_by_id(plan['requirements'], 'requirement')
    alternatives = index_by_id(plan['alternatives'], 'alternative')
    has_control = 'control' in plan['required_grants']
    for alternative in alternatives.values():
        interaction = alternative.get('interaction')
        if alternative['target']['scope'] != scope or (interaction and interaction['resource']['scope'] != scope):
            raise ValueError('Alternative target or interaction is out of scope.')
        if (interaction is not None) != has_control:
            raise ValueError('Alternative interaction must match the presence of control permission.')
    if alternative_id not in alternatives:
        raise ValueError('Alternative was not in the plan.')
    return alternatives[alternative_id]


def unique_model_candidate(observation, *, now):
    """Return (single model ID or None, residuals), independently of admission."""
    validate_record(observation, 'model_observation')
    reason = evidence_problem(observation['evidence'], observation['resource']['scope'], timestamp(now))
    candidates = set(observation['candidates'])
    if reason is None and len(candidates) == 1:
        candidate = candidates.pop()
        if candidate.strip():
            return candidate, []
    return None, [residual('model_identity', reason or 'Model match is missing or ambiguous.',
                           'Obtain an observation that distinguishes the applicable models.')]


def provider_problem(finding, now):
    reason = evidence_problem(finding['evidence'], finding['target']['scope'], now)
    if reason:
        return reason
    if not finding['finding']['provider_id'].strip():
        return 'Missing bound provider identity.'
    if finding['finding']['status'] == 'unsupported':
        return 'Bound provider does not support the required capability.'
    return None


def check_candidate(admission, *, approved_alternative_id, request_id, target, route_id, interaction,
                    observation, capabilities, session_permissions, grants, now):
    """Check one accepted plan against trusted approval and current target facts.

    The caller uses the approved immutable plan, derives session_permissions
    from the actual SessionSpec, and supplies the proposed target-local grant.
    An empty result does not admit a session or issue a grant.
    """
    validate_record(admission, 'admission')
    validate_record(target, 'resource')
    if interaction is not None:
        validate_record(interaction, 'interaction')
    validate_record(observation, 'evidence')
    validate_record(session_permissions, 'permissions')
    validate_record(grants, 'permissions')
    capabilities = list(capabilities)
    for finding in capabilities:
        validate_record(finding, 'capability_observation')

    plan = admission['plan']
    alternative = plan_alternative(plan, admission['alternative_id'])
    now = timestamp(now)
    results = []

    def plan_residual(reason):
        results.append(residual('plan', reason, 'Refresh and approve a new plan.'))

    if admission['alternative_id'] != approved_alternative_id:
        plan_residual('Alternative was not approved.')
    if plan['request_id'] != request_id:
        plan_residual('Plan belongs to a different request.')
    if (alternative['target'], alternative['route_id'], alternative.get('interaction')) != (target, route_id, interaction):
        plan_residual('Target, route, or interaction binding changed.')
    if not timestamp(plan['valid_from']) <= now < timestamp(plan['expires_at']):
        plan_residual('Plan is outside its validity period.')
    planned = plan['observation']
    scope = plan['scope']
    reason = evidence_problem(planned, scope, now) or evidence_problem(observation, scope, now)
    if reason:
        plan_residual(reason)
    elif (planned['source'], planned['revision']) != (observation['source'], observation.get('revision')):
        plan_residual('Observation source or revision changed.')

    required = set(plan['required_grants'])
    if set(session_permissions) != required:
        results.append(residual('session_permissions', 'Session request does not match the approved permissions.',
                                'Rebuild the session request from the approved plan or replan.'))
    for permission in SCHEMA['$defs']['permissions']['items']['enum']:
        if permission in required and permission not in grants:
            results.append(residual(permission, 'Target-local policy has not granted this permission.',
                                    'Request approval at the target or approve a plan with narrower permissions.'))
    for permission in SCHEMA['$defs']['permissions']['items']['enum']:
        if permission in grants and permission not in required:
            results.append(residual(permission, 'Target-local grant exceeds the approved permissions.',
                                    'Narrow the grant to the approved plan permissions.'))

    for requirement in plan['requirements']:
        findings = [finding for finding in capabilities if finding['target'] == alternative['target']
                    and finding['capability'] == requirement['capability']]
        reason = (provider_problem(findings[0], now) if len(findings) == 1 else
                  'Missing or conflicting provider evidence for this capability.')
        if reason:
            results.append(residual(requirement['id'], reason,
                                    'Verify a supporting provider or approve another plan that meets the requirement.'))
    return results


def verification_residuals(feedback, *, plan, admitted_alternative_id, session_id, admitted_at, now):
    """Check correlated effect observations; lifecycle and receipts give no effect credit."""
    validate_record(feedback, 'feedback')
    alternative = plan_alternative(plan, admitted_alternative_id)
    if (feedback['request_id'], feedback['plan_id'], feedback['alternative_id'], feedback['session_id']) != (
            plan['request_id'], plan['plan_id'], admitted_alternative_id, session_id):
        raise ValueError('Feedback does not match the admitted session and plan.')
    requirements = [requirement['id'] for requirement in plan['requirements']]
    outcomes = {item['requirement']: item['outcome'] for item in feedback['outcomes']}
    if len(outcomes) != len(feedback['outcomes']) or not outcomes.keys() <= set(requirements):
        raise ValueError('Unknown or duplicate outcome requirement.')
    admitted_at = timestamp(admitted_at)
    now = timestamp(now)
    results = []
    for requirement in requirements:
        outcome = outcomes.get(requirement)
        if outcome is None:
            reason = 'Missing effect evidence.'
        elif outcome['status'] == 'acknowledged':
            reason = 'Command acknowledged without effect evidence.'
        elif timestamp(outcome['evidence']['observed_at']) < admitted_at:
            reason = 'Effect evidence predates admission.'
        else:
            reason = evidence_problem(outcome['evidence'], alternative['target']['scope'], now)
        if reason:
            results.append(residual(requirement, reason,
                                    'Probe the effect on the selected alternative and admitted session.'))
    return results
