# SPDX-License-Identifier: MIT
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools'))
from mapping_bootstrap import record, transcript


class MappingBootstrap(unittest.TestCase):
    exchange = [
        ('initiator', bytes.fromhex('4f5a4d420101004102' + '11' * 32 + '22' * 32)),
        ('responder', bytes.fromhex('4f5a4d420102000101')),
        ('initiator', bytes.fromhex('4f5a4d420103000101')),
        ('responder', bytes.fromhex('4f5a4d420104000101')),
    ]

    def test_negotiation_and_handoff(self):
        self.assertEqual(transcript(self.exchange), (1, b''))
        ready = self.exchange[-1][1]
        self.assertEqual(transcript(self.exchange[:-1] + [('responder', ready + b'OZMBpayload')]),
                         (1, b'OZMBpayload'))
        self.assertEqual(transcript(self.exchange[:1] + [('responder', bytes.fromhex('4f5a4d4201050000'))]),
                         (None, b''))

    def test_record_rejection(self):
        for value, reason in [
            ('4f5a4d4201010202', 'length exceeds'),
            ('4f5a4d420101000100', 'offer count'),
            ('4f5a4d420101000111', 'offer count'),
            ('4f5a4d420101004102' + '11' * 64, 'duplicate offer'),
            ('4f5a4d420105000100', 'type or payload'),
            ('4f5a4d4201030001', 'truncated bootstrap payload'),
        ]:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, reason):
                record(bytes.fromhex(value))

    def test_turns_and_selection(self):
        for index, direction, value, reason in [
            (1, 'initiator', '4f5a4d420102000101', 'direction or type'),
            (1, 'responder', '4f5a4d420104000101', 'direction or type'),
            (1, 'responder', '4f5a4d420102000102', 'outside offer'),
            (2, 'initiator', '4f5a4d420103000100', 'confirm index'),
            (3, 'initiator', '4f5a4d4201050000', 'direction or type'),
            (0, 'initiator', '4f5a4d4201050000', 'direction or type'),
            (1, 'responder', '4f5a4d42010200010100', 'data before ready'),
            (3, 'responder', '4f5a4d420104000100', 'ready index'),
        ]:
            exchange = self.exchange.copy()
            exchange[index] = (direction, bytes.fromhex(value))
            with self.subTest(index=index, value=value), self.assertRaisesRegex(ValueError, reason):
                transcript(exchange)

    def test_terminal_records_end_exchange(self):
        reject = ('responder', bytes.fromhex('4f5a4d4201050000'))
        for exchange in (self.exchange, self.exchange[:1] + [reject]):
            with self.assertRaisesRegex(ValueError, 'record after terminal'):
                transcript(exchange + [reject])
