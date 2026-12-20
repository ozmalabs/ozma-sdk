# SPDX-License-Identifier: MIT
"""Optional OzmaDelta fidelity schedules. Evaluate declarations, never infer availability."""

SCHEMA = 'org.ozma.delta-fidelity/1'
_SUBJECT = {'provider', 'generation', 'scope', 'mapping', 'point', 'representation', 'boundary'}
_LEVELS = ('exact', 'equivalent', 'partial', 'summary', 'none')


def _time(value):
    if type(value) is not int or not 0 <= value < 2**53:
        raise ValueError('expected nonnegative Unix seconds')
    return value


def _subject(subject):
    if (not isinstance(subject, dict) or set(subject) != _SUBJECT
            or any(not isinstance(v, str) or not v.strip() for v in subject.values())):
        raise ValueError('invalid fidelity subject')


def validate(schedule):
    if (not isinstance(schedule, dict) or set(schedule) != {'schema', 'subject', 'windows'}
            or schedule['schema'] != SCHEMA or not isinstance(schedule['windows'], list)):
        raise ValueError('invalid fidelity schedule')
    _subject(schedule['subject'])
    previous = 0
    for window in schedule['windows']:
        if (not isinstance(window, dict) or set(window) != {'from', 'until', 'level', 'requires'}
                or window['level'] not in _LEVELS):
            raise ValueError('invalid fidelity window')
        start = _time(window['from'])
        end = window['until']
        if previous is None or start < previous or (end is not None and _time(end) <= start):
            raise ValueError('unordered, overlapping or empty fidelity window')
        required = window['requires']
        if (not isinstance(required, list) or any(not isinstance(v, str) or not v.strip() for v in required)
                or len(set(required)) != len(required)):
            raise ValueError('invalid fidelity prerequisites')
        previous = end


def declared_at(schedule, *, subject, at, available=()):
    """Report the declared level and unmet requirements for one scoped subject at a given time."""
    _subject(subject)
    _time(at)
    if schedule is None:
        return {'level': 'unknown', 'missing': []}
    validate(schedule)
    if schedule['subject'] != subject:
        raise ValueError('fidelity subject mismatch')
    for window in schedule['windows']:
        if window['from'] <= at and (window['until'] is None or at < window['until']):
            if isinstance(available, (str, bytes)):
                raise TypeError('expected a collection of prerequisite identities')
            missing = sorted(set(window['requires']).difference(available))
            return {'level': window['level'], 'missing': missing}
    return {'level': 'unknown', 'missing': []}
