# SPDX-License-Identifier: MIT
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from bpf_frame_mapping import flow_keys, parse

PROSE = (ROOT / 'spec/prose/protocol/bpf-frame-mapping-v1.md').read_text()
VECTOR = bytes.fromhex(''.join(re.search(r'```\n(4f5a4246.*?)```', PROSE, re.S).group(1).split()))


def FLOWS(count):
    template = VECTOR.index(bytes.fromhex('03030404'))
    return (VECTOR[:10] + count.to_bytes(2, 'big') + VECTOR[12:template]
            + bytes.fromhex('050201030404') + VECTOR[template + 4:])


def STREAM(window=1, retention=0, timeout=0, retransmissions=0):
    return (VECTOR[:6] + b'\x02' + VECTOR[7:12] + b'\x00\x00' + VECTOR[14:16]
            + window.to_bytes(2, 'big') + retention.to_bytes(2, 'big')
            + timeout.to_bytes(2, 'big') + bytes([retransmissions]) + VECTOR[23:])


class BpfFrameMapping(unittest.TestCase):
    def test_descriptor_vector(self):
        mapping = parse(VECTOR)
        self.assertEqual(mapping['key'].hex(),
                         'ad911d65a833f0ac5a074684d6b0644d73b97d976d69d1e42e6d5d35f925d864')
        self.assertIn(mapping['key'].hex(), PROSE)
        self.assertEqual(mapping['template'], [('sequence', 4), ('length', 2)])
        self.assertEqual((mapping['contract'], mapping['revision']), ('org.ozma.example-edge/1', 1))
        self.assertEqual(mapping['object'], b'\x7fELF')
        self.assertEqual((mapping['retention'], mapping['timeout_ms'], mapping['retransmissions']), (32, 20, 3))

    def test_key_schedule_vector(self):
        key, seed = flow_keys(bytes(range(32)), parse(VECTOR)['key'], 1, 0)
        self.assertEqual(key.hex(), 'b874ee570d05abf9d8df9281331228e487da4fff4652ecbc1aaa91a434998841')
        self.assertEqual(seed.hex(), '4c67269e2a35a87bcebba022a0b4d4ef')
        self.assertNotEqual(flow_keys(bytes(range(32)), parse(VECTOR)['key'], 2, 0)[0], key)

    def test_rejects_rather_than_ignores(self):
        template = VECTOR.index(bytes.fromhex('03030404'))
        cases = [
            ('trailing octets', VECTOR + b'\x00',
             'trailing octets'),
            ('truncated', VECTOR[:-1],
             'truncated descriptor'),
            ('unknown ABI', VECTOR[:5] + b'\x02' + VECTOR[6:],
             'unknown format, ABI, suite or key schedule'),
            ('unknown carrier', VECTOR[:6] + b'\x03' + VECTOR[7:],
             'unknown carrier class or direction'),
            ('unknown suite', VECTOR[:8] + b'\x02' + VECTOR[9:],
             'unknown format, ABI, suite or key schedule'),
            ('frame over datagram MTU', VECTOR[:14] + b'\x04\xb1' + VECTOR[16:],
             'maximum frame exceeds datagram MTU'),
            ('zero flows', VECTOR[:10] + b'\x00\x00' + VECTOR[12:],
             'flow count or replay window out of range'),
            ('retention above window', VECTOR[:18] + b'\x00\x41' + VECTOR[20:],
             'retention limit exceeds replay window'),
            ('retention one-way', VECTOR[:7] + b'\x01' + VECTOR[8:],
             'retention needs direction 03 and a timeout'),
            ('timeout without retention', VECTOR[:18] + b'\x00\x00' + VECTOR[20:],
             'timeout or retransmissions without retention'),
            ('retention without timeout', VECTOR[:20] + b'\x00\x00' + VECTOR[22:],
             'retention needs direction 03 and a timeout'),
            ('too many retransmissions', VECTOR[:22] + b'\x10' + VECTOR[23:],
             'too many retransmissions'),
            ('zero instruction slots', VECTOR[:31] + b'\x00\x00\x00\x00' + VECTOR[35:],
             'instruction slots out of range'),
            ('reassembly below frame', VECTOR[:23] + b'\x00\x00\x04\xaf' + VECTOR[27:],
             'reassembly below maximum frame'),
            ('flows exceed 1-octet item', FLOWS(300),
             'flow count exceeds 1-octet flow item'),
            ('retransmissions without retention', VECTOR[:18] + b'\x00\x00\x00\x00\x03' + VECTOR[23:],
             'timeout or retransmissions without retention'),
            ('frame below header plus tag', VECTOR[:14] + b'\x00\x15' + VECTOR[16:],
             'maximum frame below header plus tag'),
            ('zero stream frame', VECTOR[:6] + b'\x02' + VECTOR[7:12] + b'\x00\x00\x00\x00' + VECTOR[16:],
             'stream carrier needs MTU 0, window 1 and no retention'),
            ('no sequence item', VECTOR[:template] + bytes.fromhex('0104') + VECTOR[template + 4:],
             'template needs one sequence item and no repeats'),
            ('repeated item', VECTOR[:template] + bytes.fromhex('0503040404') + VECTOR[template + 4:],
             'unknown template item'),
            ('unknown item', VECTOR[:template] + bytes.fromhex('03030405') + VECTOR[template + 4:],
             'unknown template item'),
            ('bad sequence width', VECTOR[:template] + bytes.fromhex('03030304') + VECTOR[template + 4:],
             'bad item width'),
        ]
        for name, octets, reason in cases:
            with self.subTest(name), self.assertRaisesRegex(ValueError, reason):
                parse(octets)

    def test_flow_item_width(self):
        self.assertEqual(parse(FLOWS(256))['flows'], 256)

    def test_stream_carrier(self):
        template = VECTOR.index(bytes.fromhex('03030404'))
        parse(STREAM())
        for name, octets, reason in [
            ('datagram MTU', VECTOR[:6] + b'\x02' + VECTOR[7:],
             'needs MTU 0, window 1 and no retention'),
            ('replay window', STREAM(window=64),
             'needs MTU 0, window 1 and no retention'),
            ('retention', STREAM(window=64, retention=32, timeout=20, retransmissions=3),
             'needs MTU 0, window 1 and no retention'),
            ('no length item', STREAM()[:template] + bytes.fromhex('020304') + STREAM()[template + 4:],
             'needs a length item'),
        ]:
            with self.subTest(name), self.assertRaisesRegex(ValueError, reason):
                parse(octets)


if __name__ == '__main__':
    unittest.main()
