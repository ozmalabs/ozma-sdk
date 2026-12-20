# SPDX-License-Identifier: MIT
"""Local incident -> approval -> fenced repair -> signed observation. No cloud access."""

import json
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from ozma_sdk.delta_evidence import attest, verify
from ozma_sdk.ozma_delta import (
    DeploymentPolicy,
    Infrastructure,
    Leases,
    Ledger,
    Operations,
)


def run(root):
    directory = root / 'cache'

    def read():
        return {'cache': 'directory' if directory.is_dir() else None}

    def authorize(operation, actor, plan):
        return (operation, actor) in {('approve', 'reviewer'), ('apply', 'operator')} and plan['desired'] == {
            'cache': 'directory'
        }

    policy = DeploymentPolicy('cache/1', authorize, lambda plan, actual: actual == plan['desired'])
    journal = Infrastructure(root / 'infra.db', 'demo:cache', policy=policy)
    ledger = Ledger(root / 'events.db')
    leases = Leases(root / 'leases.db')
    ops = Operations(ledger, leases, journal, obligation='exists/1', grace_ns=0, max_age_ns=60_000_000_000)
    requirement = ledger.append('document:runbook', 'decision', 'cache-required/1')
    incident = ops.observe(read(), satisfied=directory.is_dir(), parents=[requirement])
    artifact = b'create-cache-directory/1'
    proposal = ops.propose(incident, artifact, {'cache': 'directory'}, read)
    approval = journal.approve(proposal, reviewer='reviewer')
    lease = leases.acquire(journal.scope, 'operator', 30_000_000_000)

    def execute(data, fence):
        def create(current):
            if data != artifact or current != fence:
                raise ValueError('unexpected command or fence')
            directory.mkdir()
            return 0

        return leases.fenced(lease, create)

    try:
        result = ops.repair(
            incident, approval, artifact, lease=lease, actor='operator', execute=execute, observe=read
        )
    finally:
        leases.release(lease)
    final = ops.observe(read(), satisfied=directory.is_dir(), parents=[ops.project()])
    signer = Ed25519PrivateKey.generate()
    record = ledger.feed()[-1]
    signature = attest(record, signer)
    verify(record, signature, signer.public_key())
    if record['point'] != final or final not in ledger.impact(requirement) or not result['verified']:
        raise RuntimeError('incomplete causal history')
    return {
        'before': ops.status(at=incident),
        'after': ops.status(),
        'verified': result['verified'],
        'signed_point': final,
        'downstream': ledger.impact(requirement),
    }


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp)), indent=2))
