# SPDX-License-Identifier: MIT
"""Negative tests for the release gates.

    python3 scripts/test_release_checks.py proto
    (cd typescript && python3 ../scripts/test_release_checks.py package <tgz>)

Each scenario runs in a scratch clone; the checkout is never modified.
"""
import importlib.util
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FLOOR = re.search(r'^release=(\S+)$', (ROOT / 'scripts/check-proto.sh').read_text(), re.M)[1]
# Scenarios cut the next pre-release; final_release cuts the release itself.
NEXT = re.sub(r'(\d+)$', lambda m: str(int(m[1]) + 1), FLOOR)
FINAL = FLOOR.split('-')[0]


def run(*args, cwd, check=True):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if check and result.returncode:
        raise AssertionError(f'{args} failed:\n{result.stdout}{result.stderr}')
    return result


class Clone:
    """A throwaway clone carrying the candidate copies of the check scripts."""

    def __init__(self, tmp):
        self.path = Path(tmp) / 'sdk'
        run('git', 'clone', '-q', '--shared', str(ROOT), str(self.path), cwd=tmp)
        run('git', 'checkout', '-q', 'HEAD', cwd=self.path)
        for script in ('check-proto.sh', 'check-ts-package.py'):
            (self.path / 'scripts' / script).write_bytes((ROOT / 'scripts' / script).read_bytes())
        self.commit('candidate checks')

    def edit(self, path, old, new):
        target = self.path / path
        text = target.read_text()
        if old not in text:
            raise AssertionError(f'{old!r} not in {path}')
        target.write_text(text.replace(old, new, 1))

    def version(self, tag):
        (self.path / 'VERSION').write_text(tag.removeprefix('v') + '\n')

    def commit(self, message, tag=None):
        run('git', 'add', '-A', cwd=self.path)
        run('git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid',
            'commit', '-q', '--allow-empty', '-m', message, cwd=self.path)
        if tag:
            run('git', 'tag', tag, cwd=self.path)

    def advance_floor(self, tag):
        self.edit('scripts/check-proto.sh', f'release={FLOOR}', f'release={tag}')
        with tempfile.TemporaryDirectory() as tree:
            run('git', 'archive', '-o', f'{tree}/p.tar', tag, 'spec/proto', cwd=self.path)
            run('tar', '-xf', 'p.tar', cwd=tree)
            (Path(tree) / 'buf.yaml').write_bytes((self.path / 'buf.yaml').read_bytes())
            run('buf', 'build', '--as-file-descriptor-set', '-o',
                str(self.path / 'spec/proto/baseline.bin'), cwd=tree)

    def check_proto(self):
        return run('bash', 'scripts/check-proto.sh', cwd=self.path, check=False)


def expect(result, *messages, ok=False):
    output = result.stdout + result.stderr
    if ok:
        if result.returncode:
            raise AssertionError(f'expected success:\n{output}')
        return
    if not result.returncode:
        raise AssertionError(f'expected failure: {messages}')
    for message in messages:
        if message not in output:
            raise AssertionError(f'missing {message!r} in:\n{output}')


NOTE = ('message NodeId {\n  string value = 1;\n}',
        'message NodeId {\n  string value = 1;\n  string note = 2;\n}')
CLIENT = ('message ClientId {\n  string value = 1;\n}', 'message ClientId {\n}')
PROTO = 'spec/proto/ozma/v1/ids.proto'


def proto_scenarios():
    def scenario(name, build):
        with tempfile.TemporaryDirectory(dir=os.environ.get('TMPDIR')) as tmp:
            clone = Clone(tmp)
            build(clone)
            print(f'ok {name}')

    def current(c):
        expect(c.check_proto(), ok=True)

    def floor_not_advanced(c):
        c.version(NEXT)
        c.edit(PROTO, *NOTE)
        c.commit('release', tag=NEXT)
        c.commit('later change')
        expect(c.check_proto(), f'compatibility floor {FLOOR} is not the previous release {NEXT}')

    def tag_mismatches_version(c):
        # Pin VERSION to the floor so the check holds while the next
        # snapshot is being prepared (VERSION already NEXT).
        c.version(FLOOR)
        c.commit('release', tag=NEXT)
        expect(c.check_proto(), f'tag {NEXT} does not match VERSION ({FLOOR})')

    def tag_with_advanced_floor_passes(c):
        c.version(NEXT)
        c.edit(PROTO, *NOTE)
        c.commit('release', tag=NEXT)
        c.advance_floor(NEXT)
        c.commit('advance floor')
        expect(c.check_proto(), ok=True)

    def later_field_disappears(c):
        # The floor still predates `note`; only the NEXT
        # snapshot can detect its removal.
        c.version(NEXT)
        c.edit(PROTO, *NOTE)
        c.commit('release', tag=NEXT)
        c.edit(PROTO, NOTE[1], NOTE[0])
        c.commit('drop note')
        expect(c.check_proto(), f'breaking change against release {NEXT}',
               'Previously present field "2" with name "note" on message "NodeId" was deleted')

    def earlier_floor_retained(c):
        # NEXT (tagged without CI) broke FLOOR. The candidate equals NEXT and
        # the floor is advanced, yet FLOOR must still be enforced.
        c.version(NEXT)
        c.edit(PROTO, *CLIENT)
        c.commit('release', tag=NEXT)
        c.advance_floor(NEXT)
        c.commit('advance floor')
        result = c.check_proto()
        expect(result, f'breaking change against release {FLOOR}',
               'with name "value" on message "ClientId" was deleted')
        if f'against release {NEXT}' in result.stderr or 'compatibility floor' in result.stderr:
            raise AssertionError(f'unexpected failure reason:\n{result.stderr}')

    def stale_baseline(c):
        c.version(NEXT)
        c.edit(PROTO, *NOTE)
        c.commit('release', tag=NEXT)
        c.edit('scripts/check-proto.sh', f'release={FLOOR}', f'release={NEXT}')
        c.commit('advance pin only')
        expect(c.check_proto(), f'baseline.bin is not built from {NEXT}')

    def final_release(c):
        # A release sorts after its pre-releases: cutting it passes, and the
        # next commit must advance the floor to it.
        if FINAL == FLOOR:
            return  # The floor is already a final release.
        c.version(FINAL)
        c.commit('release', tag=FINAL)
        expect(c.check_proto(), ok=True)
        c.version(re.sub(r'(\d+)$', lambda m: str(int(m[1]) + 1), FINAL))
        c.commit('next snapshot')
        expect(c.check_proto(), f'compatibility floor {FLOOR} is not the previous release {FINAL}')

    for case in (current, final_release, floor_not_advanced, tag_mismatches_version,
                 tag_with_advanced_floor_passes, later_field_disappears,
                 earlier_floor_retained, stale_baseline):
        scenario(case.__name__, case)


def load_package_check():
    spec = importlib.util.spec_from_file_location('check_ts_package', ROOT / 'scripts/check-ts-package.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rewrite(source, target, change):
    with tarfile.open(source) as old, tarfile.open(target, 'w:gz') as new:
        for member in old.getmembers():
            data = old.extractfile(member).read()
            data = change(member, data)
            if data is not None:
                member.size = len(data)
                new.addfile(member, io.BytesIO(data))
        if change(None, None) is not None:
            extra = tarfile.TarInfo('package/dist/extra.js')
            extra.size = 1
            new.addfile(extra, io.BytesIO(b'x'))


def expect_error(action, pattern):
    try:
        action()
    except ValueError as error:
        if not re.search(pattern, str(error)):
            raise AssertionError(f'unexpected error {error!r}') from error
        return
    raise AssertionError(f'expected rejection matching {pattern!r}')


def package_scenarios(tgz):
    check = load_package_check()

    def verify(path):
        with tarfile.open(path) as archive:
            check.verify(archive)

    verify(tgz)
    print('ok packed archive matches sources')
    with tempfile.TemporaryDirectory() as tmp:
        tampered = Path(tmp) / 'tampered.tgz'
        rewrite(tgz, tampered, lambda m, d: None if m is None else
                d + b'\n' if m.name == 'package/dist/index.js' else d)
        expect_error(lambda: verify(tampered), r'packaged bytes differ: dist/index\.js')
        print('ok modified dist rejected')

        rewrite(tgz, tampered, lambda m, d: None if m is None else
                d + b'\n' if m.name == 'package/src/gen/ozma/v1/ids_pb.ts' else d)
        expect_error(lambda: verify(tampered), r'packaged bytes differ: src/gen/ozma/v1/ids_pb\.ts')
        print('ok modified generated source rejected')

        rewrite(tgz, tampered, lambda m, d: b'' if m is None else d)
        expect_error(lambda: verify(tampered), 'unexpected or missing package files')
        print('ok extra file rejected')

        rewrite(tgz, tampered, lambda m, d: None if m is None else
                None if m.name == 'package/src/index.ts' else d)
        expect_error(lambda: verify(tampered), 'unexpected or missing package files')
        print('ok missing source rejected')

    expect_error(lambda: check.check_provenance({'version': '0.1.0-dev.8'}),
                 r'package version 0\.1\.0-dev\.8 is not SDK VERSION')
    print('ok stale package version rejected')

    # Bindings regenerated after the snapshot tag without advancing VERSION.
    with tempfile.TemporaryDirectory() as tmp:
        clone = Clone(tmp)
        clone.version(FLOOR)  # A tagged snapshot, also during release preparation.
        clone.edit('typescript/src/gen/ozma/v1/ids_pb.ts', '\n', '\n// changed\n')
        clone.commit('regenerate')
        here = os.getcwd()
        os.chdir(clone.path / 'typescript')
        try:
            version = (clone.path / 'VERSION').read_text().strip()
            expect_error(lambda: check.check_provenance({'version': version}),
                         rf'bindings differ from v{re.escape(version)}; advance VERSION')
        finally:
            os.chdir(here)
    print('ok bindings changed after tag rejected')

    with tempfile.TemporaryDirectory() as tmp:
        clone = Clone(tmp)
        clone.version(FLOOR)
        clone.edit('typescript/package.json', '"@bufbuild/protobuf": "^', '"@bufbuild/protobuf": ">=')
        clone.commit('widen dependency')
        version = (clone.path / 'VERSION').read_text().strip()
        in_clone(clone.path, lambda: expect_error(lambda: check.check_provenance({'version': version}),
                                                  r'(?s)bindings differ from v.*typescript/package\.json'))
    print('ok package manifest changed after tag rejected')

    version = (ROOT / 'VERSION').read_text().strip()
    with tempfile.TemporaryDirectory() as tmp:
        shallow = Path(tmp) / 'shallow'
        run('git', 'clone', '-q', '--depth', '1', ROOT.as_uri(), str(shallow), cwd=tmp)
        in_clone(shallow, lambda: expect_error(lambda: check.check_provenance({'version': version}),
                                               'needs a full clone'))
        run('git', 'fetch', '-q', '--unshallow', '--no-tags', cwd=shallow)
        run('git', 'tag', '-d', *run('git', 'tag', cwd=shallow).stdout.split(), cwd=shallow, check=False)
        in_clone(shallow, lambda: expect_error(lambda: check.check_provenance({'version': version}),
                                               'no release tags fetched'))
    print('ok shallow or tagless clone rejected')


def in_clone(path, action):
    here = os.getcwd()
    os.chdir(path / 'typescript')
    try:
        action()
    finally:
        os.chdir(here)


if __name__ == '__main__':
    if sys.argv[1:2] == ['proto']:
        proto_scenarios()
    elif sys.argv[1:2] == ['package'] and len(sys.argv) == 3:
        package_scenarios(sys.argv[2])
    else:
        sys.exit(__doc__)
