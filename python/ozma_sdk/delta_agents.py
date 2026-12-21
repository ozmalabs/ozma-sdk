# SPDX-License-Identifier: MIT
"""Local operator-owned worktrees and detached OMP sessions with durable receipts."""

import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path


def git(repo, *args):
    return subprocess.check_output(['git', '-C', str(repo), *args], text=True).strip()


def _write(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


class Agents:
    """Use a private state directory and trusted prompts. One operator per root."""

    def __init__(self, repo, root, model='9router/cx/gpt-6-luna'):
        self.repo = Path(repo).resolve()
        self.root = Path(root).resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.model = model

    def directory(self, attempt):
        return self.root / hashlib.sha256(attempt.encode()).hexdigest()

    def launch(self, attempt, base, prompt, *, resume=None):
        import fcntl

        with (self.root / 'lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return self._launch(attempt, base, prompt, resume)

    def _launch(self, attempt, base, prompt, resume):
        path = self.directory(attempt)
        if git(self.repo, 'rev-parse', '--verify', '--end-of-options', base + '^{commit}') != base:
            raise ValueError('full base commit required')
        spec = {
            'attempt': attempt,
            'base': base,
            'prompt': prompt,
            'model': self.model,
            'resume': resume,
            'repo': str(self.repo),
        }
        if path.exists():
            if self.status(attempt)['spec'] != spec:
                raise ValueError('attempt already bound')
            return self.status(attempt)
        if sum(p.is_dir() and not (p / 'receipt.json').exists() for p in self.root.iterdir()) >= 3:
            raise RuntimeError('worker slots full')
        session = 'oz-' + uuid.uuid4().hex
        identity = str(uuid.uuid4())
        tree = path / 'tree'
        sessions = path / 'sessions'
        if resume:
            prior = self.status(resume)
            if (
                not prior['receipt']
                or prior['spec']['base'] != base
                or prior['spec']['repo'] != str(self.repo)
            ):
                raise ValueError('incompatible continuation')
            tree = Path(prior['tree'])
            sessions = Path(prior['sessions'])
            identity = prior['identity']
            for record in self.root.glob('*/job.json'):
                other = json.loads(record.read_text())
                if other['spec']['resume'] == resume:
                    raise ValueError('session already continued')
        path.mkdir()
        _write(
            path / 'job.json',
            {
                'spec': spec,
                'session': session,
                'identity': identity,
                'tree': str(tree),
                'sessions': str(sessions),
            },
        )
        if not resume:
            git(self.repo, 'worktree', 'add', '--detach', str(tree), base)
        self._start(path, session, tree)
        return self.status(attempt)

    def _start(self, path, session, tree):
        subprocess.run(
            [
                'tmux',
                'new-session',
                '-d',
                '-s',
                session,
                '-c',
                str(tree),
                sys.executable,
                str(Path(__file__).resolve()),
                str(path),
            ],
            check=True,
        )

    def recover_unstarted(self, attempt):
        """Operator-only recovery of a failed launch, before the worker opened its log."""
        job = self.status(attempt)
        path = self.directory(attempt)
        tree = Path(job['tree'])
        if job['receipt'] or (path / 'output').exists():
            raise ValueError('already started; inspect worktree')
        if not tree.exists() and not job['spec']['resume']:
            git(self.repo, 'worktree', 'add', '--detach', str(tree), job['spec']['base'])
        if git(tree, 'rev-parse', 'HEAD') != job['spec']['base']:
            raise ValueError('base changed')
        self._start(path, job['session'], tree)

    def status(self, attempt):
        path = self.directory(attempt)
        if path.is_symlink() or any(
            (path / name).is_symlink() for name in ('job.json', 'receipt.json', 'output')
        ):
            raise ValueError('invalid job path')
        job = json.loads((path / 'job.json').read_text())
        if (
            job['spec']['attempt'] != attempt
            or job['spec']['repo'] != str(self.repo)
            or str(uuid.UUID(job['identity'])) != job['identity']
        ):
            raise ValueError('wrong worker identity')
        for key in ('tree', 'sessions'):
            location = Path(job[key])
            if location.resolve() != location or location.parent.parent != self.root or location.name != key:
                raise ValueError('unexpected worker location')
        receipt = path / 'receipt.json'
        result = json.loads(receipt.read_text()) if receipt.exists() else None
        if (
            result is not None
            and hashlib.sha256((path / 'output').read_bytes()).hexdigest() != result['output']
        ):
            raise ValueError('worker output changed')
        return {**job, 'receipt': result}

    def collect(self, attempt, timeout=300):
        job = self.status(attempt)
        if job['receipt'] is None:
            subprocess.run(['tmux', 'wait-for', job['session'] + '-done'], timeout=timeout, check=True)
        result = self.status(attempt)
        if result['receipt'] is None:
            raise RuntimeError('uncertain execution; reconcile manually')
        return result


def _worker(path):
    import time

    job = json.loads((path / 'job.json').read_text())
    spec = job['spec']
    model = spec['model']
    cmd = [
        'omp',
        '--model',
        model,
        '--smol',
        model,
        '--slow',
        model,
        '--plan',
        model,
        '--no-title',
        '--no-prewalk',
        '--no-lsp',
        '--thinking',
        'medium',
        '--session-dir',
        job['sessions'],
        '--resume' if spec['resume'] else '--session-id',
        job['identity'],
        '-p',
        spec['prompt'],
    ]
    start = time.time_ns()
    try:
        with (path / 'output').open('xb') as log:
            code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=False).returncode
        output = (path / 'output').read_bytes()
        _write(
            path / 'receipt.json',
            {
                'exit': code,
                'provider_error': b'[Error]' in output,
                'start': start,
                'end': time.time_ns(),
                'output': hashlib.sha256(output).hexdigest(),
                'head': git(job['tree'], 'rev-parse', 'HEAD'),
                'changes': git(job['tree'], 'status', '--porcelain'),
            },
        )
    finally:
        subprocess.run(['tmux', 'wait-for', '-S', job['session'] + '-done'], check=True)


if __name__ == '__main__':
    _worker(Path(sys.argv[1]))
