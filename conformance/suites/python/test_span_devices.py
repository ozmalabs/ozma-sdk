# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


ROOT = Path(__file__).resolve().parents[3]


def schema(name):
    document = json.loads((ROOT / f'spec/schemas/core/{name}-v1.schema.json').read_text())
    Draft202012Validator.check_schema(document)
    return document


class DeviceShapes(unittest.TestCase):
    def setUp(self):
        base = schema('span')
        registry = Registry().with_resource(base['$id'], Resource.from_contents(base))
        self.hardware = Draft202012Validator(schema('span-hardware'), registry=registry)
        self.gauge = Draft202012Validator(schema('span-resource'), registry=registry)
        self.event = json.loads((ROOT / 'conformance/golden/span-v1-positive.json').read_text())

    def test_counter(self):
        row = dict(schema='org.ozma.span.hardware/1', device='host', port='nic', pool='uplink',
                   observation=dict(self.event, purpose='transport'), layer='netdev', flow='receive',
                   clock='host', counter_epoch='boot', monotonic_ns='0', uncertainty_ns='0',
                   bytes=str(2**64 - 1), capacity_bps=None)
        self.hardware.validate(row)
        self.hardware.validate(dict(row, bytes='0', capacity_bps='1000000000'))
        for change in [dict(bytes=str(2**64)), dict(capacity_bps='0'), dict(flow='both'),
                       dict(observation=self.event), dict(port='bad/name'), dict(extra='private')]:
            self.assertFalse(self.hardware.is_valid(row | change))

    def test_gauges(self):
        row = dict(schema='org.ozma.span.resource/1', observation=dict(self.event, purpose='observation'),
                   device='gpu0', metric='temperature', unit='Cel', value='-10.5', window_ns=None)
        self.gauge.validate(row)
        for metric, unit in [('gpu.memory_busy', '%'), ('cpu.busy', '%'), ('gpu.busy', '%'),
                             ('memory.available', 'By'), ('power.draw', 'W')]:
            self.gauge.validate(dict(row, metric=metric, unit=unit, value='1', window_ns='1000'))
        for change in [dict(window_ns='0'), dict(value='NaN'), dict(unit='W'), dict(observation=self.event),
                       dict(metric='memory.available', unit='By', value='1.1')]:
            self.assertFalse(self.gauge.is_valid(row | change))
