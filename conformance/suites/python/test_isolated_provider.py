# SPDX-License-Identifier: MIT
import hashlib
import shutil
import unittest

from ozma_sdk.isolated_provider import load


@unittest.skipUnless(shutil.which('bwrap') and shutil.which('python3'), 'bubblewrap required')
class IsolatedProvider(unittest.TestCase):
    def test_edit(self):
        source = b"""from types import SimpleNamespace
def make():
    return SimpleNamespace(name='demo',limit=256,operations={'append':{'text':'string'}},inspect=lambda d:{},render=lambda d,o:(d+o[0]['text'].encode(),o,'updated'))"""
        item = load(source, hashlib.sha256(source).hexdigest())
        assert item.render(b'one', [{'op': 'append', 'text': 'two'}])[0] == b'onetwo'

    def test_bwrap_provider_and_isolation(self):
        source = b"""\nfrom types import SimpleNamespace\ndef inspect(data):\n    import os\n    return {"value": data.decode(), "home": os.path.exists("/root"), "env": sorted(os.environ)}\ndef make():\n    return SimpleNamespace(name="echo", limit=100, inspect=inspect, operations={}, render=None)\n"""
        provider = load(source, hashlib.sha256(source).hexdigest())
        self.assertEqual(provider.name, 'echo')
        self.assertEqual(provider.limit, 100)
        self.assertEqual(provider.operations, {})
        result = provider.inspect(b'hello')
        self.assertEqual(result['value'], 'hello')
        self.assertFalse(result['home'])
        self.assertEqual(result['env'], ['HOME', 'LC_CTYPE', 'PATH', 'PWD'])
        with self.assertRaises(ValueError):
            load(source, '0' * 64)


if __name__ == '__main__':
    unittest.main()
