# SPDX-License-Identifier: MIT
"""Real Terraform apply with one disposable local directory and no external providers."""

import json
import os
import subprocess
import tempfile
from pathlib import Path

from ozma_sdk.delta_adoption import apply_provider
from ozma_sdk.delta_observer import Observer
from ozma_sdk.delta_provider import approved_apply
from ozma_sdk.delta_takeover import Takeover
from ozma_sdk.ozma_delta import DeploymentPolicy, Infrastructure
from ozma_sdk.terraform_plan import summarize

CONFIG = """resource "terraform_data" "workspace" {
  provisioner "local-exec" {
    command = "mkdir workspace"
  }
  provisioner "local-exec" {
    when = destroy
    command = "rmdir workspace"
  }
}
"""


def demo(*, leases=None):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / 'main.tf').write_text(CONFIG)
        resource = root / 'workspace'

        def terraform(*args):
            return subprocess.run(
                ['terraform', *args],
                cwd=root,
                timeout=60,
                capture_output=True,
                check=False,
                env={
                    'PATH': os.environ['PATH'],
                    'HOME': directory,
                    'CHECKPOINT_DISABLE': '1',
                    'TF_INPUT': '0',
                },
            )

        def observe():
            return {
                'local:workspace': 'directory'
                if resource.is_dir()
                else 'other'
                if resource.exists()
                else None
            }

        def execute(data):
            (root / 'approved.tfplan').write_bytes(data)
            return terraform('apply', '-no-color', 'approved.tfplan').returncode

        terraform('init', '-no-color').check_returncode()
        policy = DeploymentPolicy(
            'fixture/1',
            lambda op, actor, plan: actor == {'approve': 'reviewer', 'apply': 'operator'}[op],
            lambda plan, actual: actual == plan['desired'],
        )
        journal = Infrastructure(root / 'history.db', 'terraform:local:demo', policy=policy)
        if leases is not None:
            recipe = {
                'schema': 'org.ozma.delta-workflow/1',
                'run': 'fixture:' + directory,
                'nodes': {
                    'workspace': {
                        'scope': journal.scope,
                        'parents': [],
                        'forward': 'create',
                        'compensate': 'delete',
                    }
                },
            }
            worker = Takeover(recipe, leases, owner='operator', ttl_ns=30 * 10**9)

        def deploy(action, prior=None):
            flags = ['-destroy'] if action == 'delete' else []
            terraform('plan', *flags, '-no-color', '-out=saved.tfplan').check_returncode()
            shown = terraform('show', '-json', 'saved.tfplan')
            shown.check_returncode()
            summary = summarize(json.loads(shown.stdout))
            if summary['resources'] != {'terraform_data.workspace': [action]}:
                raise ValueError('unexpected fixture plan')
            artifact = (root / 'saved.tfplan').read_bytes()
            point = journal.plan(
                'fixture:workspace/1',
                artifact,
                {'local:workspace': None if prior else 'directory'},
                observe,
                compensates=prior,
            )
            approved = journal.approve(point, reviewer='reviewer')
            if leases is not None:
                receipts = []
                handler = approved_apply(
                    leases,
                    journal,
                    approved,
                    artifact,
                    actor='operator',
                    execute=execute,
                    observe=observe,
                    on_receipt=receipts.append,
                )

                def checked(scope, lease):
                    observed = apply_provider(
                        handler,
                        scope,
                        lease,
                        Observer(root / 'observations.db', scope),
                        observe,
                        {'local:workspace': None if prior else 'directory'},
                    )
                    return observed['status'] == 'matched'

                worker.run({action: checked}, compensate=prior is not None)
                return receipts[0]
            return journal.apply(approved, artifact, actor='operator', execute=execute, observe=observe)

        receipt = deploy('create')
        if receipt['exit'] != 0 or not receipt['converged']:
            raise RuntimeError(receipt)
        resource.rmdir()
        drift = journal.inspect(observe)
        resource.mkdir()
        restored = journal.inspect(observe)
        compensation = deploy('delete', receipt['attempt'])
        if compensation['exit'] != 0 or not compensation['verified']:
            raise RuntimeError(compensation)
        return {
            'apply': receipt,
            'later': drift,
            'restored': restored,
            'compensation': compensation,
            'history': journal.history(),
        }


if __name__ == '__main__':
    print(json.dumps(demo(), indent=2))
