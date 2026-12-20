# SPDX-License-Identifier: MIT
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from ozma_sdk import change_ir, change_ir_git as git

GOLDEN = Path(__file__).resolve().parents[2] / 'golden'


class ChangeIR(unittest.TestCase):
    def test_code_and_git_vectors(self):
        graph = json.loads((GOLDEN / 'code-graph-draft-1.json').read_bytes())
        change = change_ir.from_code(graph, scope='test:source')
        self.assertEqual(change['changes'][graph['head']]['parents'], [])
        change['changes'][graph['head']]['parents'].append(graph['head'])
        with self.assertRaisesRegex(ValueError, 'cyclic'):
            change_ir.validate(change)
        change_ir.validate(json.loads((GOLDEN / 'change-ir-draft-1.json').read_bytes()))

    @unittest.skipUnless(shutil.which('git') and os.name == 'posix', 'requires Git on POSIX')
    def test_native_roundtrip(self):
        for fmt in ('sha1', 'sha256'):
            with self.subTest(fmt=fmt), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                repo = root / 'original'
                repo.mkdir()
                def run(*args):
                    return git._git(repo, '-c', 'user.name=Author', '-c', 'user.email=a@example.org', *args)
                run('init', '--template=', '-b', 'main', '--object-format=' + fmt)
                (repo / 'lib.rs').write_bytes(b'//x\r\n')
                (repo / 'run').write_bytes(b'#!/bin/sh\n')
                (repo / 'run').chmod(0o755)
                (repo / 'link').symlink_to('lib.rs')
                (repo / os.fsdecode(b'raw-\xff')).write_bytes(b'\0\xff\n\n')
                run('add', '.')
                run('commit', '-m', 'base')
                first = run('rev-parse', 'HEAD')
                run('checkout', '-b', 'topic')
                (repo / 'topic').write_bytes(b'topic')
                run('add', '.')
                run('commit', '-m', 'topic')
                run('checkout', 'main')
                run('update-index', '--add', '--cacheinfo', '160000', first, 'external')
                run('commit', '-m', 'gitlink')
                run('merge', '--no-ff', '-m', 'ordered merge', 'topic')
                run('tag', '-a', 'release', '-m', 'tag message')
                run('symbolic-ref', 'refs/remotes/origin/HEAD', 'refs/heads/main')
                run('pack-refs', '--all')
                for detached in (False, True):
                    if detached:
                        run('checkout', '--detach', 'main')
                    data = json.loads(json.dumps(git.capture(repo, scope='test:repo'), sort_keys=True))
                    oid = fmt + ':' + run('rev-parse', 'HEAD').decode()
                    parents = run('show', '-s', '--format=%P', 'HEAD').decode().split()
                    self.assertEqual(data['changes'][oid]['parents'], [fmt + ':' + p for p in parents])
                    graph = json.loads((GOLDEN / 'code-graph-draft-1.json').read_bytes())
                    link = git.bind_code(data, oid, b'lib.rs', graph, graph['head'])
                    self.assertEqual(link['blob'], fmt + ':' + run('rev-parse', 'HEAD:lib.rs').decode())
                    self.assertEqual(git.read_file(data, oid, b'raw-\xff'), b'\0\xff\n\n')
                    with self.assertRaises(ValueError):
                        git.read_file(data, oid, b'link')
                    dest = root / str(detached)
                    git.restore(data, dest)
                    self.assertEqual(git.capture(dest, scope='test:repo'), data)
                    with self.assertRaises(FileExistsError):
                        git.restore(data, dest)
                    wrong = copy.deepcopy(data)
                    wrong['changes'][oid]['parents'].reverse()
                    with self.assertRaises(ValueError):
                        change_ir.validate(wrong)
                    data['native']['objects'][oid]['bodyBase64'] = ''
                    with self.assertRaises(ValueError):
                        change_ir.validate(data)
