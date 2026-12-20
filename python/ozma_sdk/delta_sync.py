# SPDX-License-Identifier: MIT
"""OzmaDelta reconciliation for two trusted, quiescent local directory trees."""

import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import change_ir_storage


@dataclass(frozen=True)
class Endpoint:
    root: Path
    tier: str = 'hot'

    def __post_init__(self):
        root = Path(self.root).resolve(strict=True)
        if (
            not root.is_dir()
            or root == root.parent
            or not isinstance(self.tier, str)
            or not self.tier.strip()
        ):
            raise ValueError('expected a directory and storage tier')
        object.__setattr__(self, 'root', root)

    def placement(self):
        info = self.root.stat()
        return {
            'binding': self.root.as_uri(),
            'generation': f'{info.st_dev}:{info.st_ino}',
            'tier': self.tier,
            'access': 'online',
        }


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f'expected regular file: {path}')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    after = path.lstat()
    if (info.st_ino, info.st_size, info.st_ctime_ns) != (after.st_ino, after.st_size, after.st_ctime_ns):
        raise ValueError('file changed during scan')
    return digest, info.st_mtime_ns


def _raise(error):
    raise error


def _scan(endpoint):
    files, dirs = {}, set()
    for parent, children, names in os.walk(endpoint.root, onerror=_raise):
        for child in children:
            path = Path(parent) / child
            if path.is_symlink() or path.is_mount():
                raise ValueError('nested mounts and links require separate bindings')
            dirs.add(path.relative_to(endpoint.root).as_posix())
        for name in names:
            path = Path(parent) / name
            files[path.relative_to(endpoint.root).as_posix()] = _file(path)
    return files, dirs


def _copy(engine, source, staged, destination):
    if engine == 'local':
        shutil.copyfile(source, staged)
        return
    env = {k: v for k, v in os.environ.items() if not k.startswith(('RCLONE_', 'RSYNC_'))}
    if engine == 'rsync':
        if destination.exists():
            shutil.copyfile(destination, staged)
        args = ['rsync', '--no-whole-file', '--ignore-times', '--', source, staged]
    else:
        args = ['rclone', 'copyto', '--config', os.devnull, '--ignore-times', source, staged]
    subprocess.run(args, check=True, env=env, timeout=300, capture_output=True)


def _install(engine, source, dest, expected, previous):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / 'data'
        _copy(engine, source, staged, dest)
        if _file(staged)[0] != expected or _file(source)[0] != expected:
            raise ValueError('transfer verification failed')
        staged.chmod(0o600)
        if previous is None:
            os.link(staged, dest)
        else:
            if _file(dest)[0] != previous:
                raise ValueError('destination changed')
            os.replace(staged, dest)


class Sync:
    """Plan, then explicitly apply one reconciliation. Keep receipts outside both trees."""

    def __init__(self, left: Endpoint, right: Endpoint, *, engine='local'):
        if (
            left.root.is_relative_to(right.root)
            or right.root.is_relative_to(left.root)
            or left.root.samefile(right.root)
        ):
            raise ValueError('endpoints must be disjoint')
        if engine not in ('local', 'rsync', 'rclone'):
            raise ValueError('unsupported transfer engine')
        self.ends = (left, right)
        self.engine = engine

    def plan(self, mode='copy', *, baseline=None, modified_before_ns=None, retire=False):
        if mode not in ('copy', 'mirror', 'bisync', 'tier'):
            raise ValueError('unknown sync mode')
        if type(retire) is not bool or (mode != 'tier' and (retire or modified_before_ns is not None)):
            raise ValueError('retirement and age selection require tier mode')
        if mode == 'tier' and (type(modified_before_ns) is not int or self.ends[0].tier == self.ends[1].tier):
            raise ValueError('tier requires distinct tiers and an explicit cutoff')
        endpoints = [e.placement() for e in self.ends]
        (left, ld), (right, rd) = map(_scan, self.ends)
        if ld.intersection(right) or rd.intersection(left):
            raise ValueError('file/directory conflict')
        base = {}
        if baseline is not None:
            if (
                mode != 'bisync'
                or not isinstance(baseline, dict)
                or baseline.get('endpoints') != endpoints
                or not isinstance(baseline.get('files'), dict)
                or baseline.get('digest') != _digest([endpoints, baseline['files']])
            ):
                raise ValueError('wrong or damaged baseline')
            base = baseline['files']
        actions = []
        for name in sorted(left.keys() | right.keys()):
            a, modified = left.get(name, (None, None))
            b = right.get(name, (None, None))[0]
            if mode == 'tier':
                if a is None or modified >= modified_before_ns:
                    continue
                op = 'conflict' if b not in (None, a) else ('relocate' if retire else 'replicate')
                if a == b and not retire:
                    continue
            elif a == b:
                continue
            elif mode == 'bisync':
                old = base.get(name)
                if old == b:
                    op = 'to-right' if a else 'remove-right'
                elif old == a:
                    op = 'to-left' if b else 'remove-left'
                else:
                    op = 'conflict'
            elif a is None:
                if mode != 'mirror':
                    continue
                op = 'remove-right'
            else:
                op = 'to-right'
            actions.append({'path': name, 'op': op, 'left': a, 'right': b})
        request = {
            'mode': mode,
            'baseline': baseline,
            'modified_before_ns': modified_before_ns,
            'retire': retire,
        }
        return {
            'request': request,
            'endpoints': endpoints,
            'engine': self.engine,
            'actions': actions,
            'scan': _digest([left, right, sorted(ld), sorted(rd)]),
        }

    def apply(self, plan, *, allow_remove=False, allow_replace=False, select=None):
        fresh = self.plan(**plan['request'])
        if _digest(plan) != _digest(fresh):
            raise ValueError('stale or modified plan')
        actions = fresh['actions']
        for action in actions:
            op = action['op']
            if op == 'conflict':
                raise ValueError(f'unresolved conflict: {action["path"]}')
            if (op.startswith('remove-') or op == 'relocate') and allow_remove is not True:
                raise PermissionError('removal requires explicit approval')
            if op == 'relocate' and not callable(select):
                raise ValueError('relocation requires a selection callback')
            if op.startswith('to-') and action['left'] and action['right'] and allow_replace is not True:
                raise PermissionError('replacement requires explicit approval')
        receipt = {'plan': _digest(fresh), 'completed': [], 'histories': {}, 'status': 'partial'}
        try:
            # All transfers precede destructive cleanup. Never delegate pruning to a tool.
            for action in actions:
                name, op = action['path'], action['op']
                if op.startswith('remove-'):
                    continue
                src, dst = (1, 0) if op == 'to-left' else (0, 1)
                hashes = action['left'], action['right']
                paths = [e.root / name for e in self.ends]
                if hashes[src] != hashes[dst]:
                    _install(self.engine, paths[src], paths[dst], hashes[src], hashes[dst])
                    receipt['completed'].append([name, 'verified', dst])
                if op in ('replicate', 'relocate'):
                    if paths[src].samefile(paths[dst]):
                        raise ValueError('same inode does not establish another copy')
                    receipt['histories'][name] = _tier_history(fresh, action)
            for action in actions:
                name, op = action['path'], action['op']
                if op not in ('remove-left', 'remove-right', 'relocate'):
                    continue
                index = 1 if op == 'remove-right' else 0
                path = self.ends[index].root / name
                other = self.ends[1 - index].root / name
                expected = action['right' if index else 'left']
                if _file(path)[0] != expected:
                    raise ValueError('removal target changed')
                if op == 'relocate':
                    if _file(other)[0] != expected or path.samefile(other):
                        raise ValueError('independent tier copy required')
                    try:
                        evidence = select(name, expected, path, other)
                    except Exception as error:
                        raise ValueError('selection outcome unknown; reconcile before retry') from error
                    if not isinstance(evidence, str) or not evidence.strip():
                        raise ValueError('missing selection receipt')
                    receipt['completed'].append([name, 'selected', 1])
                    receipt['histories'][name] = _tier_history(fresh, action, evidence)
                    if _file(path)[0] != expected or _file(other)[0] != expected or path.samefile(other):
                        raise ValueError('copy changed during cutover')
                elif os.path.lexists(other):
                    raise ValueError('deletion precondition changed')
                path.unlink()
                receipt['completed'].append([name, 'removed', index])
                if op == 'relocate':
                    receipt['histories'][name] = _tier_history(fresh, action, evidence, removed=True)
            if fresh['request']['mode'] == 'bisync':
                a, b = [{k: v[0] for k, v in _scan(e)[0].items()} for e in self.ends]
                if a != b:
                    raise ValueError('trees diverged during synchronization')
                receipt['baseline'] = {
                    'endpoints': fresh['endpoints'],
                    'files': a,
                    'digest': _digest([fresh['endpoints'], a]),
                }
            elif self.plan(**fresh['request'])['actions']:
                raise ValueError('trees diverged during synchronization')
            receipt['status'] = 'fulfilled'
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            receipt['error'] = str(error)
        return receipt


def _tier_history(plan, action, selection=None, *, removed=False):
    source, target = plan['endpoints']
    copies = {'left': source}
    if action['right']:
        copies['right'] = target
    request = _digest([plan['scan'], action, source, target])
    events = [
        {
            'id': 'intent',
            'request': request,
            'step': 'requested',
            'evidence': request,
            'source': 'left',
            'target': 'right',
            'goal': action['op'],
            'placement': target,
        }
    ]
    if not action['right']:
        events.append({'id': 'copy', 'request': request, 'step': 'copy-verified', 'evidence': action['left']})
    if selection:
        events.append(
            {'id': 'cutover', 'request': request, 'step': 'pointer-switched', 'evidence': selection}
        )
    if removed:
        events.append(
            {'id': 'retired', 'request': request, 'step': 'source-removed', 'evidence': request + ':unlink'}
        )
    return change_ir_storage.capture_copies(
        scope=source['binding'] + '/' + action['path'],
        revision='sha256:' + action['left'],
        copies=copies,
        selected='left',
        events=events,
    )


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('left', type=Path)
    parser.add_argument('right', type=Path)
    parser.add_argument('--engine', choices=('local', 'rsync', 'rclone'), default='local')
    parser.add_argument('--left-tier', default='hot')
    parser.add_argument('--right-tier', default='hot')
    commands = parser.add_subparsers(dest='command', required=True)
    plan = commands.add_parser('plan')
    plan.add_argument('mode', choices=('copy', 'mirror', 'bisync', 'tier'))
    plan.add_argument('--previous-receipt', type=Path)
    plan.add_argument('--modified-before-ns', type=int)
    apply = commands.add_parser('apply')
    apply.add_argument('reviewed_plan', type=Path)
    apply.add_argument('--allow-replace', action='store_true')
    apply.add_argument('--allow-remove', action='store_true')
    args = parser.parse_args()
    try:
        sync = Sync(
            Endpoint(args.left, args.left_tier), Endpoint(args.right, args.right_tier), engine=args.engine
        )
        if args.command == 'plan':
            baseline = None
            if args.previous_receipt:
                prior = json.loads(args.previous_receipt.read_bytes())
                if prior.get('status') != 'fulfilled' or not isinstance(prior.get('baseline'), dict):
                    raise ValueError('expected a completed bisync receipt')
                baseline = prior['baseline']
            result = sync.plan(args.mode, baseline=baseline, modified_before_ns=args.modified_before_ns)
        else:
            result = sync.apply(
                json.loads(args.reviewed_plan.read_bytes()),
                allow_replace=args.allow_replace,
                allow_remove=args.allow_remove,
            )
        print(json.dumps(result, indent=2))
        if result.get('status') == 'partial':
            raise SystemExit(1)
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
