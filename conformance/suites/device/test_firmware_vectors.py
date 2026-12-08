# SPDX-License-Identifier: MIT
import copy
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[3]


def validator(name, component=None):
    schema = json.loads((ROOT / f'spec/schemas/device/{name}-v1.schema.json').read_text())
    if component:
        schema = {'$defs': schema['$defs'], '$ref': f'#/$defs/{component}'}
    return Draft202012Validator(schema)


def golden(name):
    return json.loads((ROOT / f'conformance/golden/device-{name}-v1.json').read_text())


class FirmwareVectors(unittest.TestCase):
    def test_adoption_path_wire_shape(self):
        path = json.loads((ROOT / 'conformance/golden/adoption-switch-path.json').read_text())
        check = validator('adoption-path')
        check.validate(path)
        repeated = path['effects'] + path['effects'][:1]
        self.assert_schema_error(check, path | {'effects': repeated}, 'uniqueItems', ['effects'])

    def test_provenance_device_spec(self):
        validator('ir').validate(golden('firmware-provenance'))

    def test_manifest_shape_and_target(self):
        manifest_schema = validator('firmware-manifest')
        for case in golden('firmware-manifest')['cases']:
            with self.subTest(case=case['id']):
                manifest = case['manifest']
                manifest_schema.validate(manifest)
                # Equality between distant fields is a Core admission requirement.
                self.assertEqual(manifest['target'] == manifest['hal']['target'], case['expected'] == 'accept')
                missing = copy.deepcopy(manifest)
                del missing['hal']
                errors = list(manifest_schema.iter_errors(missing))
                self.assertTrue(any(e.validator == 'required' and list(e.path) == [] for e in errors), errors)

    def test_hal_requests_and_results(self):
        hal_schema = validator('device-hal-request')
        for case in golden('hal-request')['cases']:
            with self.subTest(case=case['id']):
                request = case['request']
                if case['expected'] == 'accept':
                    hal_schema.validate(request)
                    hal_schema.validate(case['result'])
                else:
                    nested = [error for outer in hal_schema.iter_errors(request) for error in outer.context]
                    if case['id'] == 'capability-operation-mismatch':
                        self.assertTrue(any(e.validator == 'const' and list(e.path) == ['capability']
                                            for e in nested), nested)
                    else:
                        self.assertTrue(any(e.validator == 'oneOf' and list(e.path) == ['operation']
                                            for e in nested), nested)

    def test_can_payload_lengths_and_brs(self):
        for name, component, send, id_field in (
            ('device-hal-request', 'can_send', {'kind': 'can_send', 'identifier': 1, 'extended': True}, 'identifier'),
            ('ir', 'step', {'op': 'can_send', 'bus': 'can0', 'id': 1}, 'id'),
        ):
            check = validator(name, component)
            send = send | {'fd': True, 'brs': False, 'data': [0] * 12}
            for fd, sizes in ((False, (0, 8)), (True, (0, 8, 12, 16, 20, 24, 32, 48, 64))):
                for size in sizes:
                    check.validate(send | {'fd': fd, 'data': [0] * size})
            for change, keyword, field in (
                ({'data': [0] * 9}, 'anyOf', 'data'), ({'data': [0] * 13}, 'anyOf', 'data'),
                ({'data': [0] * 65}, 'anyOf', 'data'), ({'fd': False, 'data': [0] * 9}, 'maxItems', 'data'),
                ({'fd': False, 'brs': True, 'data': []}, 'const', 'brs'),
                ({id_field: 1 << 29}, 'maximum', id_field),
            ):
                with self.subTest(schema=name, change=change):
                    self.assert_schema_error(check, send | change, keyword, [field])

    def assert_schema_error(self, validator, value, keyword, path):
        def flatten(errors):
            for error in errors:
                yield error.validator, list(error.absolute_path)
                yield from flatten(error.context)
        self.assertIn((keyword, path), list(flatten(validator.iter_errors(value))))

    def test_can_id_formats_and_receive_limits(self):
        send = validator('device-hal-request', 'can_send')
        frame = {'kind': 'can_send', 'identifier': 0x7ff, 'extended': False, 'data': [],
                 'fd': False, 'brs': False}
        send.validate(frame)
        send.validate(frame | {'extended': True, 'identifier': 0x1fffffff})
        self.assert_schema_error(send, frame | {'identifier': 0x800}, 'maximum', ['identifier'])
        del frame['extended']
        self.assert_schema_error(send, frame, 'required', [])

        can_filter = {'id': 0x7ff, 'mask': 0x7ff, 'extended': False}
        for check, value in (
            (validator('device-hal-request', 'can_receive'),
             can_filter | {'kind': 'can_receive', 'fd': True, 'length': 64}),
            (validator('ir', 'can_filter'), can_filter),
        ):
            check.validate(value)
            check.validate(value | {'extended': True, 'id': 0x1fffffff, 'mask': 0x1fffffff})
            for field in ('id', 'mask'):
                self.assert_schema_error(check, value | {field: 0x800}, 'maximum', [field])

        for name, component, receive in (
            ('device-hal-request', 'can_receive', can_filter | {'kind': 'can_receive', 'fd': True}),
            ('ir', 'step', {'op': 'can_receive', 'bus': 'can0', 'filter': can_filter,
                            'timeout_ms': 10, 'into': 'frame', 'fd': True}),
        ):
            check = validator(name, component)
            check.validate(receive | {'length': 64})
            self.assert_schema_error(check, receive | {'length': 65}, 'maximum', ['length'])
            self.assert_schema_error(check, receive | {'length': 0}, 'minimum', ['length'])

    def test_capability_is_bound_to_every_operation_kind(self):
        request = validator('device-hal-request', 'request')
        cases = [
            ('i2c.write', 'i2c_write', dict(address=4, data=[1])),
            ('i2c.read', 'i2c_read', dict(address=4, length=1)),
            ('i2c.transfer', 'i2c_write_read', dict(address=4, write=[1], read_length=1)),
            ('spi.transfer', 'spi_transfer', dict(write=[1], read_length=1, mode=0, speed_hz=100)),
            ('uart.write', 'uart_write', dict(data=[1])),
            ('uart.read', 'uart_read', dict(length=1)),
            ('uart.read', 'uart_read_frame', dict(sync_prefix=[1], frame_length=2, max_scan_bytes=4)),
            ('gpio.write', 'gpio_write', dict(value=True)),
            ('gpio.read', 'gpio_read', {}),
            ('gpio.pulse', 'gpio_pulse', dict(value=True, duration_ms=5)),
            ('adc.read', 'adc_read', dict(samples=1)),
            ('pwm.write', 'pwm_write', dict(frequency_hz=100, duty_permille=50)),
            ('can.send', 'can_send', dict(identifier=1, data=[], fd=False, brs=False, extended=False)),
            ('can.receive', 'can_receive', dict(id=1, mask=0x7ff, fd=False, length=8, extended=False)),
            ('onewire.temperature.read', 'onewire_read_temperature', dict(rom_id='sensor')),
            ('typec.read', 'typec_read', dict(field='connected')),
            ('time.delay', 'delay', dict(duration_ms=5)),
        ]
        for capability, kind, fields in cases:
            with self.subTest(kind=kind):
                value = dict(abi_version=1, binding_id='binding', deadline_ms=10,
                             operation=dict(kind=kind, **fields), capability=capability)
                request.validate(value)
                self.assert_schema_error(request, value | {'capability': 'unrelated'}, 'const', ['capability'])
        request_fields = dict(abi_version=1, binding_id='binding', deadline_ms=10,
                              operation=dict(kind='gpio_read'), capability='gpio.read')
        for field in request_fields:
            value = {key: val for key, val in request_fields.items() if key != field}
            errors = [(e.validator, e.message) for e in request.iter_errors(value)]
            self.assertIn(('required', f"'{field}' is a required property"), errors)
