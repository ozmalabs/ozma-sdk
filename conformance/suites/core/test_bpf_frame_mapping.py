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


class BpfFrameMapping(unittest.TestCase):
    def test_descriptor_vector(self):
        mapping = parse(VECTOR)
        self.assertEqual(mapping['key'].hex(),
                         'fa9d73a7bece321d303840edf8fc2511b5cd318b243241f40a5997e5fed5b6a5')
        self.assertIn(mapping['key'].hex(), PROSE)
        self.assertEqual(mapping['template'], [('sequence', 4), ('length', 2)])
        self.assertEqual((mapping['contract'], mapping['revision']), ('org.ozma.example-edge/1', 1))
        self.assertEqual(mapping['object'], b'\x7fELF')

    def test_key_schedule_vector(self):
        key, seed = flow_keys(bytes(range(32)), parse(VECTOR)['key'], 1, 0)
        self.assertEqual(key.hex(), '1ae3848867bb2c3573698a409b3b1734a33d4dfcc63a19bed4e24d897a487ab6')
        self.assertEqual(seed.hex(), 'dc609fc97da0120161a926162cfe685b')
        self.assertNotEqual(flow_keys(bytes(range(32)), parse(VECTOR)['key'], 2, 0)[0], key)

    def test_rejects_rather_than_ignores(self):
        template = VECTOR.index(bytes.fromhex('03030404'))
        cases = {
            'trailing octets': VECTOR + b'\x00',
            'truncated': VECTOR[:-1],
            'unknown ABI': VECTOR[:5] + b'\x02' + VECTOR[6:],
            'unknown carrier': VECTOR[:6] + b'\x03' + VECTOR[7:],
            'unknown suite': VECTOR[:8] + b'\x02' + VECTOR[9:],
            'frame over datagram MTU': VECTOR[:14] + b'\x04\xb1' + VECTOR[16:],
            'zero flows': VECTOR[:10] + b'\x00\x00' + VECTOR[12:],
            'no sequence item': VECTOR[:template] + bytes.fromhex('0104') + VECTOR[template + 4:],
            'repeated item': VECTOR[:template] + bytes.fromhex('0503040404') + VECTOR[template + 4:],
            'unknown item': VECTOR[:template] + bytes.fromhex('03030405') + VECTOR[template + 4:],
            'bad sequence width': VECTOR[:template] + bytes.fromhex('03030304') + VECTOR[template + 4:],
        }
        for name, octets in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                parse(octets)

    def test_stream_carrier_needs_length(self):
        template = VECTOR.index(bytes.fromhex('03030404'))
        stream = VECTOR[:6] + b'\x02' + VECTOR[7:]
        parse(stream)
        no_length = stream[:template] + bytes.fromhex('020304') + stream[template + 4:]
        with self.assertRaises(ValueError):
            parse(no_length)


if __name__ == '__main__':
    unittest.main()
