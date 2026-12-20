# SPDX-License-Identifier: MIT
import errno
import copy
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import unittest

from ozma_sdk import ozmads_code_graph as code
from ozma_sdk.ozmafs_fuse import operations

ROOT = Path(__file__).resolve().parents[3]
mount = runpy.run_path(str(ROOT / 'examples/code-graph/mount.py'))
graph = ROOT / 'conformance/golden/code-graph-draft-1.json'
point = json.loads(graph.read_bytes())['head']


class Mount(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('OZMA_TEST_FUSE') == '1', 'opt-in Linux FUSE integration')
    def test_live_pinned_revisions(self):
        original = json.loads(graph.read_bytes())
        edited = copy.deepcopy(code.current(original))
        edited['nodes']['b']['data'] = 'Ly95'
        updated = code.append(original, edited, 'edit')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            doc = root / 'history.json'
            doc.write_text(json.dumps(updated))
            mounts = []
            try:
                for index, revision in enumerate([point, updated['head']]):
                    path = root / str(index)
                    path.mkdir()
                    proc = subprocess.Popen([sys.executable, ROOT / 'examples/code-graph/mount.py',
                                             path, '--graph', 'src/lib.rs', doc, revision])
                    mounts.append((path, proc))
                    for _ in range(100):
                        if path.is_mount() or proc.poll() is not None:
                            break
                        time.sleep(0.05)
                    self.assertTrue(path.is_mount())
                doc.unlink()
                for (path, _), expected in zip(mounts, [b'//x\r\n', b'//y\r\n']):
                    source = path / 'src/lib.rs'
                    self.assertEqual(source.read_bytes(), expected)
                    with self.assertRaises(OSError) as denied:
                        source.write_bytes(b'forbidden')
                    self.assertEqual(denied.exception.errno, errno.EROFS)
            finally:
                for path, proc in mounts:
                    if path.is_mount():
                        subprocess.run(['fusermount', '-u', path], check=True)
                    elif proc.poll() is None:
                        proc.terminate()
                    proc.wait(timeout=5)

    def test_read_only_and_exact_ranges(self):
        data = mount['snapshot']([('src/lib.rs', graph, point)], [])
        view = operations(data.items(), object, OSError)
        self.assertEqual(view.readdir('/', 0), ['.', '..', 'src'])
        self.assertEqual(view.read('/src/lib.rs', 4, 2, 0), b'x\r\n')
        self.assertEqual(view.read('/src/lib.rs', 10, 5, 0), b'')
        with self.assertRaises(OSError) as error:
            view.write('/src/lib.rs', b'y', 0, 0)
        self.assertEqual(error.exception.args[0], errno.EROFS)

    def test_bad_mappings(self):
        for name in ('/src/lib.rs', '../file', 'a//b', 'bad/./file'):
            with self.assertRaises(ValueError):
                mount['snapshot']([(name, graph, point)], [])
        with self.assertRaises(ValueError):
            mount['snapshot']([('src/lib.rs', graph, point)], [('src', graph)])
        with self.assertRaises(ValueError):
            mount['snapshot']([('code', graph, '0' * 64)], [])
