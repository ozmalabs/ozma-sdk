# SPDX-License-Identifier: MIT
"""Trusted host adapters for Infrastructure.apply executor callbacks.

These adapters execute trusted, already-approved artifacts on the host. They
are not sandboxes and do not make untrusted plans or playbooks safe.
"""

import subprocess
import tempfile
from pathlib import Path


class OpenTofu:
    """Apply a saved OpenTofu plan artifact from a trusted host directory."""

    def __init__(self, directory, *, binary='tofu', timeout=60):
        self.directory = Path(directory)
        self.binary = binary
        self.timeout = timeout

    def __call__(self, artifact):
        with tempfile.NamedTemporaryFile(prefix='.ozma-plan-', dir=self.directory, delete=False) as plan:
            path = Path(plan.name)
            try:
                plan.write(artifact)
                plan.flush()
                return subprocess.run(
                    [self.binary, 'apply', '-input=false', '-no-color', str(path)],
                    cwd=self.directory,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=self.timeout,
                    check=False,
                ).returncode
            finally:
                path.unlink(missing_ok=True)


class Ansible:
    """Run an approved Ansible playbook on localhost from trusted bytes."""

    def __init__(self, directory, *, binary='ansible-playbook', timeout=60):
        self.directory = Path(directory)
        self.binary = binary
        self.timeout = timeout

    def __call__(self, artifact):
        with tempfile.NamedTemporaryFile(
            prefix='.ozma-playbook-', suffix='.yml', dir=self.directory, delete=False
        ) as playbook:
            path = Path(playbook.name)
            try:
                playbook.write(artifact)
                playbook.flush()
                return subprocess.run(
                    [self.binary, str(path), '-i', 'localhost,', '-c', 'local', '--limit', 'localhost'],
                    cwd=self.directory,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=self.timeout,
                    check=False,
                ).returncode
            finally:
                path.unlink(missing_ok=True)
