# SPDX-License-Identifier: MIT
"""Disposable two-provider deployment followed by separately authorized compensation."""

import json
import subprocess
import tempfile
from pathlib import Path

from ozma_sdk.delta_tools import Ansible, OpenTofu
from ozma_sdk.delta_workflow import Workflow
from ozma_sdk.infrastructure import DeploymentPolicy, Infrastructure

CONFIG = """resource "terraform_data" "cache" {
  provisioner "local-exec" {
    command = "mkdir cache"
  }
  provisioner "local-exec" {
    when = destroy
    command = "rmdir cache"
  }
}
"""


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'main.tf').write_text(CONFIG)

        def tofu(*args):
            subprocess.run(['tofu', *args], cwd=root, capture_output=True, check=True, timeout=60)

        tofu('init', '-input=false')
        policy = DeploymentPolicy(
            'local/1',
            lambda op, actor, plan: (op, actor) in {('approve', 'reviewer'), ('apply', 'operator')},
            lambda plan, actual: actual == plan['desired'],
        )
        attempts = {}
        trace = []

        def effect(node, undo):
            trace.append(('remove:' if undo else 'create:') + node)
            journal = Infrastructure(root / 'journal.db', node, policy=policy)
            if node == 'directory':
                tofu('plan', '-input=false', *(['-destroy'] if undo else []), '-out=plan')
                artifact = (root / 'plan').read_bytes()
                executor = OpenTofu(root)

                def observe():
                    return {node: 'present' if (root / 'cache').is_dir() else None}
            else:
                marker = root / 'cache' / 'configured'
                artifact = json.dumps(
                    [
                        {
                            'hosts': 'localhost',
                            'gather_facts': False,
                            'tasks': [
                                {
                                    'ansible.builtin.file': {
                                        'path': str(marker),
                                        'state': 'absent' if undo else 'touch',
                                    }
                                }
                            ],
                        }
                    ]
                ).encode()
                executor = Ansible(root)

                def observe():
                    return {node: 'present' if marker.is_file() else None}

            plan = journal.plan(
                'local:demo',
                artifact,
                {node: None if undo else 'present'},
                observe,
                compensates=attempts.get(node),
            )
            approval = journal.approve(plan, reviewer='reviewer')
            outcome = journal.apply(approval, artifact, actor='operator', execute=executor, observe=observe)
            if outcome['exit'] != 0 or not outcome['verified']:
                raise RuntimeError('effect requires reconciliation')
            attempts[node] = outcome['attempt']
            return True

        workflow = Workflow(root / 'workflow.db', 'demo', {'directory': [], 'marker': ['directory']})
        forward = workflow.run({name: lambda n=name: effect(n, False) for name in workflow.order})
        reverse = workflow.compensate({name: lambda n=name: effect(n, True) for name in workflow.order})
        return {'forward': forward, 'compensation': reverse, 'trace': trace}


if __name__ == '__main__':
    print(json.dumps(demo(), indent=2))
