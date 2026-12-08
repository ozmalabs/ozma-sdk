# SPDX-License-Identifier: MIT
"""Offline reference evaluator and conformance tests for spatial presentation v1."""

from bisect import bisect_left
import copy
import json
import math
import os
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, ValidationError


ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / 'spec/schemas/display/spatial-presentation-v1.schema.json').read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
VECTORS_PATH = ROOT / 'conformance/golden/spatial-presentation-v1.json'
EPSILON = 1e-9


def load_json(text):
    def unique_members(pairs):
        record = {}
        for key, value in pairs:
            if key in record:
                raise ValueError('duplicate JSON member')
            record[key] = value
        return record

    def finite_number(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError('nonfinite JSON number')
        return value

    return json.loads(text, object_pairs_hook=unique_members,
                      parse_float=finite_number, parse_constant=finite_number)


def unit(vector):
    length = math.hypot(*vector)
    if not math.isfinite(length) or length < EPSILON:
        raise ValueError('axis and normals must have finite length of at least 1e-9')
    return tuple(component / length for component in vector)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def displacement(end, start):
    return tuple(x - y for x, y in zip(end, start))


def sample_gradient(position, origin, axis, offsets, colors):
    offset = dot(displacement(position, origin), axis)
    upper = bisect_left(offsets, offset)
    if upper == len(offsets):
        return colors[-1]
    if upper == 0 or offset == offsets[upper]:
        return colors[upper]
    lower = upper - 1
    fraction = (offset - offsets[lower]) / (offsets[upper] - offsets[lower])
    return [start + fraction * (end - start) for start, end in zip(colors[lower], colors[upper])]


def cone_weight(position, aim, normal, angle_deg):
    ray = displacement(aim, position)
    distance = math.hypot(*ray)
    if distance <= EPSILON:
        return 1.0
    v_x, v_y, v_z = direction = tuple(component / distance for component in ray)
    n_x, n_y, n_z = normal
    cross_length = math.hypot(n_y * v_z - n_z * v_y,
                              n_z * v_x - n_x * v_z,
                              n_x * v_y - n_y * v_x)
    theta = math.atan2(cross_length, dot(normal, direction))
    half_angle = math.radians(angle_deg)
    return 0.0 if theta >= half_angle else math.cos((math.pi / 2) * (theta / half_angle))


def evaluate(text):
    request = load_json(text)
    VALIDATOR.validate(request)
    effect = request['effect']
    axis = unit(effect['axis'])
    offsets = [stop['offset_mm'] for stop in effect['stops']]
    colors = [stop['rgb_linear'] for stop in effect['stops']]
    if any(left >= right for left, right in zip(offsets, offsets[1:])):
        raise ValueError('stop offsets must strictly increase')

    emitters = request['emitters']
    keys = [(emitter['target_id'], emitter['emitter_id']) for emitter in emitters]
    if len(keys) != len(set(keys)):
        raise ValueError('duplicate target/emitter pair')
    normals = {}
    for key, emitter in zip(keys, emitters):
        geometry = emitter['geometry']
        if geometry is not None and 'normal' in geometry:
            normals[key] = unit(geometry['normal'])

    response = effect['response']
    directional = response['kind'] == 'cosine_cone'
    results = []
    for key, emitter in zip(keys, emitters):
        result = {'target_id': key[0], 'emitter_id': key[1]}
        geometry = emitter['geometry']
        if geometry is None:
            result.update(status='unresolved', reason='geometry_unavailable')
        elif geometry['frame'] != effect['frame']:
            result.update(status='unresolved', reason='frame_mismatch')
        elif directional and (key not in normals or 'beam_half_angle_deg' not in geometry):
            result.update(status='unresolved', reason='beam_unavailable')
        else:
            position = geometry['position_mm']
            rgb = sample_gradient(position, effect['origin_mm'], axis, offsets, colors)
            weight = 1.0
            if directional:
                weight = cone_weight(position, response['aim_mm'], normals[key],
                                     geometry['beam_half_angle_deg'])
            result.update(status='sampled', rgb_linear=[component * weight for component in rgb])
        results.append(result)
    return results


def vector_case(effect, case):
    effect = effect | {'response': case.get('response', effect['response'])}
    emitters = []
    expected = []
    for sample in case['samples']:
        identity = {field: sample[field] for field in ('target_id', 'emitter_id')}
        geometry = None
        if sample['position_mm'] is not None:
            geometry = {'frame': sample.get('frame', effect['frame']),
                        'position_mm': sample['position_mm']}
            for field in ('normal', 'beam_half_angle_deg'):
                if field in sample:
                    geometry[field] = sample[field]
        emitters.append(identity | {'geometry': geometry})
        if 'reason' in sample:
            expected.append(identity | {'status': 'unresolved', 'reason': sample['reason']})
        else:
            expected.append(identity | {'status': 'sampled', 'rgb_linear': sample['rgb_linear']})
    request = {'schema': 'org.ozma.spatial-presentation/1', 'effect': effect,
               'geometry_revision': case['geometry_revision'], 'emitters': emitters}
    return request, expected


class SpatialPresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectors = load_json(VECTORS_PATH.read_text())

    def test_reference_vectors(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.assertEqual(self.vectors['schema'], 'org.ozma.spatial-presentation-vectors/1')
        for case in self.vectors['cases']:
            with self.subTest(case=case['name']):
                request, expected = vector_case(self.vectors['effect'], case)
                results = evaluate(json.dumps(request))
                self.assertEqual(len(results), len(expected))
                for result, want in zip(results, expected):
                    self.assert_sample(result, want)

    def assert_sample(self, result, expected):
        self.assertEqual(result.keys(), expected.keys())
        for key, want in expected.items():
            if key == 'rgb_linear':
                self.assertEqual(len(result[key]), 3)
                for channel, target in zip(result[key], want):
                    self.assertGreaterEqual(channel, 0)
                    self.assertLessEqual(channel, 1)
                    self.assertAlmostEqual(channel, target, delta=EPSILON)
            else:
                self.assertEqual(result[key], want)

    @unittest.skipUnless(os.getenv('OZMA_SPATIAL_RUNTIME_GEOMETRY'), 'optional runtime witness')
    def test_runtime_geometry_witness(self):
        placements = load_json(Path(os.environ['OZMA_SPATIAL_RUNTIME_GEOMETRY']).read_text())
        self.assertEqual(set(placements), {'placement-1', 'placement-2'})
        for revision, coordinates in placements.items():
            with self.subTest(revision=revision):
                case, = (case for case in self.vectors['cases']
                         if case['geometry_revision'] == revision)
                request, expected = vector_case(self.vectors['effect'], case)
                index, = (index for index, emitter in enumerate(request['emitters'])
                          if (emitter['target_id'], emitter['emitter_id']) == ('spatial', 'midair'))
                geometry = request['emitters'][index]['geometry']
                self.assertEqual(len(coordinates), 3)
                for actual, want in zip(coordinates, geometry['position_mm']):
                    self.assertAlmostEqual(actual, want, delta=EPSILON)
                geometry['position_mm'] = coordinates
                self.assert_sample(evaluate(json.dumps(request))[index], expected[index])

    def test_rejects_invalid_invocations(self):
        base, _ = vector_case(self.vectors['effect'], self.vectors['cases'][0])
        invalid = [
            ('unknown version', (), 'schema', 'org.ozma.spatial-presentation/2', ValidationError),
            ('unknown response', ('effect',), 'response', {'kind': 'vendor_shader'}, ValidationError),
            ('unknown units', ('effect',), 'units', 'inches', ValidationError),
            ('zero axis', ('effect',), 'axis', [0, 0, 0], ValueError),
            ('duplicate offsets', ('effect', 'stops', 1), 'offset_mm', -10, ValueError),
            ('decreasing offsets', ('effect', 'stops', 1), 'offset_mm', -20, ValueError),
            ('color above one', ('effect', 'stops', 1), 'rgb_linear', [0, 1.1, 1], ValidationError),
            ('position out of bounds', ('emitters', 0, 'geometry'), 'position_mm',
             [1000001, 0, 0], ValidationError),
            ('zero normal', ('emitters', 0, 'geometry'), 'normal', [0, 0, 0], ValueError),
            ('invalid angle', ('emitters', 0, 'geometry'), 'beam_half_angle_deg', 91, ValidationError),
            ('duplicate identity', ('emitters',), 1, base['emitters'][0], ValueError),
            ('too many emitters', (), 'emitters', [base['emitters'][0]] * 4097, ValidationError),
        ]
        for name, path, key, value, error in invalid:
            with self.subTest(case=name):
                request = copy.deepcopy(base)
                record = request
                for field in path:
                    record = record[field]
                record[key] = value
                with self.assertRaises(error):
                    evaluate(json.dumps(request))

    def test_rejects_ambiguous_json_and_nonfinite_values(self):
        for text in ['{"schema": "first", "schema": "second"}', '[NaN]', '[Infinity]', '[1e400]']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                evaluate(text)


if __name__ == '__main__':
    unittest.main()
