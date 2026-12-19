# SPDX-License-Identifier: MIT
import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import sdk_codec_layout as codec_layout


class SDKCodecLayoutTests(unittest.TestCase):
    HEADER = ROOT / 'spec/abi/ozma_codec_v1.h'

    @staticmethod
    def _copy_header(directory, contents):
        path = Path(directory) / 'ozma_codec_v1.h'
        path.write_text(contents)
        return path

    @staticmethod
    def _record(index, name):
        return next(record for record in index['records'] if record['name'] == name)

    def test_real_header_layouts_are_complete_target_bound_and_deterministic(self):
        expected_digest = hashlib.sha256(self.HEADER.read_bytes()).hexdigest()
        indexes = {}
        for target in ('bpfel', 'x86_64-linux-gnu'):
            index = codec_layout.index_header(self.HEADER, target)
            indexes[target] = index
            self.assertEqual(index['header_sha256'], expected_digest)
            self.assertEqual(index['target'], target)
            self.assertEqual({record['name'] for record in index['records']}, set(codec_layout.RECORD_FIELDS))
            self.assertEqual(codec_layout.index_header(self.HEADER, target), index)
            encode = self._record(index, 'ozma_encode_ctx')
            self.assertEqual((encode['size'], encode['alignment']), (32, 8))
            encode_fields = {field['name']: field for field in encode['fields']}
            self.assertEqual(encode_fields['len']['type'], 'ozma_u32')
            self.assertEqual(encode_fields['len']['offset'], 16)
            self.assertEqual(encode_fields['stream']['offset'], 20)
        self.assertEqual(codec_layout.diff_layouts(indexes['bpfel'], indexes['bpfel'])['changes'], [])
        with self.assertRaisesRegex(ValueError, 'different codec ABI targets'):
            codec_layout.diff_layouts(indexes['bpfel'], indexes['x86_64-linux-gnu'])

    def test_saved_index_rejects_invalid_alignment_and_colliding_offsets(self):
        original = codec_layout.index_header(self.HEADER, 'bpfel')
        for alignment in (3, 64):
            changed = copy.deepcopy(original)
            changed['records'][0]['alignment'] = alignment
            with self.assertRaisesRegex(ValueError, 'size or alignment'):
                codec_layout.diff_layouts(original, changed)
        changed = copy.deepcopy(original)
        changed['records'][0]['fields'][1]['offset'] = 0
        with self.assertRaisesRegex(ValueError, 'ambiguous codec ABI offset'):
            codec_layout.diff_layouts(original, changed)

    def test_len_stream_swap_is_reported_by_name_and_offset(self):
        original = self.HEADER.read_text()
        before_text = 'ozma_u32 len;\n\tozma_u32 stream;'
        swapped_text = 'ozma_u32 stream;\n\tozma_u32 len;'
        self.assertIn(before_text, original)
        changed = original.replace(before_text, swapped_text, 1)
        with tempfile.TemporaryDirectory() as directory:
            changed_header = self._copy_header(directory, changed)
            before = codec_layout.index_header(self.HEADER, 'bpfel')
            after = codec_layout.index_header(changed_header, 'bpfel')
        diff = codec_layout.diff_layouts(before, after)
        encode_changes = [item for item in diff['changes'] if item['record'] == 'ozma_encode_ctx']
        self.assertTrue(any(item['kind'] == 'field_offset_changed' and item['field'] == 'len'
                            for item in encode_changes))
        self.assertTrue(any(item['kind'] == 'field_offset_changed' and item['field'] == 'stream'
                            for item in encode_changes))
        self.assertTrue(any(item['kind'] == 'field_name_at_offset_changed'
                            for item in encode_changes))
        self.assertTrue(diff['header_digest_changed'])

    def test_aligned_encode_context_change_is_detected(self):
        original = self.HEADER.read_text()
        old = 'struct ozma_encode_ctx {'
        self.assertIn(old, original)
        changed = original.replace(old, 'struct __attribute__((aligned(16))) ozma_encode_ctx {', 1)
        with tempfile.TemporaryDirectory() as directory:
            changed_header = self._copy_header(directory, changed)
            before = codec_layout.index_header(self.HEADER, 'bpfel')
            after = codec_layout.index_header(changed_header, 'bpfel')
        self.assertEqual(self._record(after, 'ozma_encode_ctx')['size'], 32)
        self.assertEqual(self._record(after, 'ozma_encode_ctx')['alignment'], 16)
        diff = codec_layout.diff_layouts(before, after)
        self.assertIn('alignment_changed', [item['kind'] for item in diff['changes']])

    def test_missing_fields_incomplete_dumps_and_unsupported_targets_reject(self):
        original = self.HEADER.read_text()
        self.assertIn('\tozma_u32 stream;', original)
        changed = original.replace('\tozma_u32 stream;', '', 1)
        with tempfile.TemporaryDirectory() as directory:
            changed_header = self._copy_header(directory, changed)
            with self.assertRaisesRegex(ValueError, 'incomplete layout fields'):
                codec_layout.index_header(changed_header, 'bpfel')

        with self.assertRaisesRegex(ValueError, 'unsupported codec ABI target'):
            codec_layout.index_header(self.HEADER, 'arm64-unknown-linux-gnu')
        with self.assertRaisesRegex(ValueError, 'incomplete codec ABI layouts'):
            codec_layout._parse_layout_dump(
                '*** Dumping AST Record Layout\n 0 | struct ozma_encode_ctx\n'
                ' 0 |   ozma_u8 mode\n   | [sizeof=1, align=1]\n',
                'bpfel', '0' * 64)


if __name__ == '__main__':
    unittest.main()
