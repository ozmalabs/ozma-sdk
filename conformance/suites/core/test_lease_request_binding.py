# SPDX-License-Identifier: MIT
"""Independent strict reader/check for the Rust resource-lease request vector."""
import copy
import json
import math
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, ValidationError

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / 'conformance/golden/lease-request-binding-v1.json'


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON member: {key}')
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f'non-JSON numeric constant: {value}')


def _load_json(text):
    try:
        return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f'invalid emitted JSON: {exc}') from exc


def _check_json_value(value):
    pending = [value]
    while pending:
        current = pending.pop()
        if current is None or type(current) in (bool, int, str):
            continue
        if type(current) is float:
            if not math.isfinite(current):
                raise ValueError('emitted value contains a non-finite number')
            continue
        if isinstance(current, list):
            pending.extend(current)
            continue
        if isinstance(current, dict):
            if any(not isinstance(key, str) for key in current):
                raise ValueError('emitted object keys must be strings')
            pending.extend(current.values())
            continue
        raise ValueError(f'emitted value contains a non-JSON type: {type(current).__name__}')


def _strict_equal(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return (left.keys() == right.keys()
                and all(_strict_equal(left[key], right[key]) for key in left))
    if isinstance(left, list):
        return len(left) == len(right) and all(_strict_equal(a, b) for a, b in zip(left, right))
    return left == right


def check_emitted_request(actual, fixture_path=FIXTURE, root=ROOT):
    """Check emitted JSON text/bytes or a decoded JSON value against schema and fixed vector."""
    if isinstance(actual, (str, bytes, bytearray)):
        if not isinstance(actual, str):
            try:
                actual = bytes(actual).decode('utf-8')
            except UnicodeDecodeError as exc:
                raise ValueError('emitted JSON is not UTF-8') from exc
        value = _load_json(actual)
    else:
        value = actual
    _check_json_value(value)

    fixture = json.loads(Path(fixture_path).read_text(), object_pairs_hook=_unique_object)
    if (not isinstance(fixture, dict)
            or fixture.get('format') != 'org.ozma.lease-request-binding/1'):
        raise ValueError('invalid independent request vector fixture')
    schema_file = Path(root) / fixture['schema_path']
    schema_document = json.loads(schema_file.read_text(), object_pairs_hook=_unique_object)
    if fixture.get('schema_pointer') != '/$defs/request':
        raise ValueError('invalid request schema pointer')
    if 'request' not in schema_document.get('$defs', {}):
        raise ValueError('request schema definition is missing')
    validator = Draft202012Validator({'$defs': schema_document['$defs'], '$ref': '#/$defs/request'})
    try:
        validator.validate(value)
    except ValidationError as exc:
        raise ValueError(f'emitted request fails schema at {exc.json_path}: {exc.message}') from exc

    expected = fixture['expected']
    if not _strict_equal(value, expected):
        raise ValueError('emitted request does not match the independent expected vector')
    return True


class LeaseRequestBinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE.read_text(), object_pairs_hook=_unique_object)
        cls.expected = cls.fixture['expected']

    def test_independent_expected_vector_matches_request_definition(self):
        self.assertTrue(check_emitted_request(json.dumps(self.expected)))
        self.assertEqual(self.fixture['writer'], 'rust/ozma-interaction/examples/resource_lease.rs')
        self.assertEqual(self.fixture['schema_pointer'], '/$defs/request')

    def test_renamed_enum_and_range_mutations_fail(self):
        mutations = []
        renamed = copy.deepcopy(self.expected)
        request = renamed['request']
        request['requestID'] = request.pop('requestId')
        mutations.append(('rename', renamed))

        invalid_enum = copy.deepcopy(self.expected)
        invalid_enum['request']['minimumEnforcement'] = 'unsupported'
        mutations.append(('enum', invalid_enum))

        outside_range = copy.deepcopy(self.expected)
        outside_range['request']['ttlMs'] = 300001
        mutations.append(('range', outside_range))

        for name, value in mutations:
            with self.subTest(name=name), self.assertRaises(ValueError):
                check_emitted_request(value)

    def test_missing_and_empty_claim_receipt_are_distinct_failures(self):
        missing = copy.deepcopy(self.expected)
        del missing['request']['taskClaim']['claimReceipt']
        with self.assertRaisesRegex(ValueError, 'does not match the independent expected vector'):
            check_emitted_request(missing)

        empty = copy.deepcopy(self.expected)
        empty['request']['taskClaim']['claimReceipt'] = ''
        with self.assertRaisesRegex(ValueError, 'fails schema'):
            check_emitted_request(empty)

    def test_boolean_integer_alias_and_duplicate_members_are_rejected(self):
        boolean_alias = copy.deepcopy(self.expected)
        boolean_alias['expectedRevision'] = True
        with self.assertRaisesRegex(ValueError, 'fails schema'):
            check_emitted_request(boolean_alias)

        text = json.dumps(self.expected)
        needle = '"requestId": "b3-attempt-42-host-reservation"'
        self.assertIn(needle, text)
        duplicate = text.replace(needle, needle + ', "requestId": "duplicate"', 1)
        with self.assertRaisesRegex(ValueError, 'duplicate JSON member'):
            check_emitted_request(duplicate)

    def test_decoded_integer_boolean_mismatch_is_not_equal(self):
        # The equality primitive itself must not inherit Python's True == 1 behavior.
        self.assertFalse(_strict_equal({'value': True}, {'value': 1}))
        self.assertTrue(_strict_equal({'value': 1}, {'value': 1}))


if __name__ == '__main__':
    unittest.main()
