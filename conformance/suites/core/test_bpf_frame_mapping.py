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
        cases = {
            'trailing octets': VECTOR + b'\x00',
            'truncated': VECTOR[:-1],
            'unknown ABI': VECTOR[:5] + b'\x02' + VECTOR[6:],
            'unknown carrier': VECTOR[:6] + b'\x03' + VECTOR[7:],
            'unknown suite': VECTOR[:8] + b'\x02' + VECTOR[9:],
            'frame over datagram MTU': VECTOR[:14] + b'\x04\xb1' + VECTOR[16:],
            'zero flows': VECTOR[:10] + b'\x00\x00' + VECTOR[12:],
            'retention above window': VECTOR[:18] + b'\x00\x41' + VECTOR[20:],
            'retention one-way': VECTOR[:7] + b'\x01' + VECTOR[8:],
            'timeout without retention': VECTOR[:18] + b'\x00\x00' + VECTOR[20:],
            'retention without timeout': VECTOR[:20] + b'\x00\x00' + VECTOR[22:],
            'too many retransmissions': VECTOR[:22] + b'\x10' + VECTOR[23:],
            'retransmissions without retention': VECTOR[:18] + b'\x00\x00\x00\x00\x03' + VECTOR[23:],
            'frame below header plus tag': VECTOR[:14] + b'\x00\x15' + VECTOR[16:],
            'zero stream frame': VECTOR[:6] + b'\x02' + VECTOR[7:12] + b'\x00\x00\x00\x00' + VECTOR[16:],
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
        stream = VECTOR[:6] + b'\x02' + VECTOR[7:12] + b'\x00\x00' + VECTOR[14:]
        parse(stream)
        with self.assertRaises(ValueError):
            parse(VECTOR[:6] + b'\x02' + VECTOR[7:])
        no_length = stream[:template] + bytes.fromhex('020304') + stream[template + 4:]
        with self.assertRaises(ValueError):
            parse(no_length)


if __name__ == '__main__':
    unittest.main()
