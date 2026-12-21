import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.delta_index import Index
from ozma_sdk.delta_ledger import Ledger


class IndexTests(unittest.TestCase):
    def test_index_restart_visibility_privacy_and_truncation(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tmp_path = Path(tmp.name)
        source_path = tmp_path / 'ledger.db'
        ledger = Ledger(source_path)
        p1 = ledger.append('public', 'change', {'status': 'open', 'secret': 'payload'})
        hidden = ledger.append('hidden', 'change', {'status': 'closed', 'secret': 'hidden'})
        p3 = ledger.append('public', 'review', {'status': 'done', 'secret': 'payload'})
        index_path = tmp_path / 'index.db'
        index = Index(index_path, {'public'})
        index.refresh(ledger)
        assert index.counts(p1) == {
            'scope': {'public': 1},
            'kind': {'change': 1},
            'status': {'open': 1},
            'total': 1,
        }
        index = Index(index_path, {'public'})
        index.refresh(ledger)
        assert index.counts(p3) == {
            'scope': {'public': 2},
            'kind': {'change': 1, 'review': 1},
            'status': {'open': 1, 'done': 1},
            'total': 2,
        }
        self.assertNotIn(hidden.encode(), index_path.read_bytes())
        self.assertNotIn(b'payload', index_path.read_bytes())
        with self.assertRaises(ValueError):
            Index(index_path, {'hidden'})
        with self.assertRaises(ValueError):
            index.counts(hidden)

        short = Ledger(tmp_path / 'short.db')
        short.append('public', 'change', {'status': 'open', 'secret': 'payload'})
        with self.assertRaises(ValueError):
            index.refresh(short)
