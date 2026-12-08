# SPDX-License-Identifier: MIT
"""Offline framing and transcript checker for mapping bootstrap v1.

Authentication, deadlines and admission remain the caller's responsibility.
"""

import struct


OFFER, SELECT, CONFIRM, READY, REJECT = range(1, 6)
HEADER = struct.Struct('>4sBBH')


def record(data):
    if len(data) < HEADER.size:
        raise ValueError('truncated bootstrap header')
    magic, version, kind, length = HEADER.unpack_from(data)
    if magic != b'OZMB' or version != 1:
        raise ValueError('invalid bootstrap marker or version')
    if length > 513:
        raise ValueError('bootstrap length exceeds 513')
    end = HEADER.size + length
    if len(data) < end:
        raise ValueError('truncated bootstrap payload')
    body = data[HEADER.size:end]
    if kind == OFFER:
        if not body or not 1 <= body[0] <= 16 or length != 1 + 32 * body[0]:
            raise ValueError('invalid offer count or length')
        keys = tuple(body[offset:offset + 32] for offset in range(1, length, 32))
        if len(set(keys)) != len(keys):
            raise ValueError('duplicate offer key')
        value = keys
    elif kind in (SELECT, CONFIRM, READY) and length == 1:
        value = body[0]
    elif kind == REJECT and length == 0:
        value = None
    else:
        raise ValueError('invalid bootstrap type or payload length')
    return kind, value, data[end:]


def transcript(records):
    """Check ordered complete control records and return selection and handoff bytes."""
    keys, selected = (), None
    sequence = (('initiator', OFFER), ('responder', SELECT),
                ('initiator', CONFIRM), ('responder', READY))
    entries = iter(records)
    for expected_direction, expected_kind in sequence:
        entry = next(entries, None)
        if entry is None:
            raise ValueError('incomplete bootstrap exchange')
        direction, data = entry
        kind, value, remaining = record(data)
        if direction != expected_direction or (kind != expected_kind and not (
                kind == REJECT and expected_kind != OFFER)):
            raise ValueError('unexpected bootstrap direction or type')
        if kind == READY:
            if value != selected:
                raise ValueError('ready index differs from selection')
            outcome = selected, remaining
            break
        if remaining:
            raise ValueError('data before ready')
        if kind == REJECT:
            outcome = None, b''
            break
        if kind == OFFER:
            keys = value
        elif kind == SELECT:
            if value >= len(keys):
                raise ValueError('selection outside offer')
            selected = value
        elif value != selected:
            raise ValueError('confirm index differs from selection')
    if next(entries, None) is not None:
        raise ValueError('bootstrap record after terminal record')
    return outcome
