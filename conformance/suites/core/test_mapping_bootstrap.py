# SPDX-License-Identifier: MIT
import struct
import unittest


class MappingBootstrap(unittest.TestCase):
    def test_nonfirst_selection_and_record_boundary(self):
        first, second = bytes([0x11]) * 32, bytes([0x22]) * 32
        offer = bytes.fromhex('4f5a4d420101004102') + first + second
        magic, version, kind, length = struct.unpack('>4sBBH', offer[:8])
        self.assertEqual((magic, version, kind, length), (b'OZMB', 1, 1, 65))
        count = offer[8]
        self.assertEqual(length, 1 + count * 32)
        keys = [offer[i:i+32] for i in range(9, len(offer), 32)]
        index = next(i for i, key in enumerate(keys) if key == second)
        for kind, expected in [(2, '4f5a4d420102000101'), (3, '4f5a4d420103000101'),
                               (4, '4f5a4d420104000101')]:
            self.assertEqual(struct.pack('>4sBBHB', magic, version, kind, 1, index).hex(), expected)
        stream = bytes.fromhex(expected) + b'payload'
        self.assertEqual(stream[8 + int.from_bytes(stream[6:8], 'big'):], b'payload')
