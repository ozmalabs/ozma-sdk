# SPDX-License-Identifier: MIT
"""Opt-in isolated control-plane integration; never reads kubeconfig or contacts a configured service."""

import hashlib
import http.client
import json
import os
import runpy
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from ozma_sdk.delta_archive import dump
from ozma_sdk.delta_checkpoints import checkpoint
from ozma_sdk.delta_dispatch import Dispatch
from ozma_sdk.delta_etcd import EtcdLeases
from ozma_sdk.delta_fenced import FencedConfig
from ozma_sdk.delta_history import counts, project_run
from ozma_sdk.delta_kube import Kubernetes, KubernetesError
from ozma_sdk.delta_observer import Observer
from ozma_sdk.delta_provider import FencedBlob, deployment_scale
from ozma_sdk.delta_restore import restore
from ozma_sdk.delta_rollout import ReplicaFloor
from ozma_sdk.delta_scheduler import Schedule
from ozma_sdk.delta_takeover import Takeover
from ozma_sdk.ozma_delta import DeploymentPolicy, Infrastructure, Ledger, Operations


def endpoints(count):
    sockets = []
    try:
        for _ in range(count):
            sock = socket.socket()
            sockets.append(sock)
            sock.bind(('127.0.0.1', 0))
        return [s.getsockname()[1] for s in sockets]
    finally:
        for sock in sockets:
            sock.close()


@unittest.skipUnless(
    os.getenv('OZMA_TEST_CONTROL_PLANE') == '1' and shutil.which('etcd'), 'opt-in local etcd'
)
class ControlPlane(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def start(self, name, args):
        log = self.root / (name + '.log')
        with log.open('wb') as output:
            proc = subprocess.Popen(
                args,
                cwd=self.root,
                env={'PATH': os.environ['PATH'], 'HOME': str(self.root)},
                stdout=output,
                stderr=subprocess.STDOUT,
            )

        def stop():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

        self.addCleanup(stop)
        return proc, log

    def ready(self, proc, log, port, context=None):
        deadline = time.monotonic() + 30
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                client = (
                    http.client.HTTPSConnection('127.0.0.1', port, context=context, timeout=1)
                    if context
                    else http.client.HTTPConnection('127.0.0.1', port, timeout=1)
                )
                with closing(client):
                    client.request('GET', '/readyz' if context else '/health')
                    if client.getresponse().status == 200:
                        return
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.1)
        self.fail(log.read_text()[-1600:])

    def cluster(self, n):
        ports = endpoints(2 * n)
        peers = [f'http://127.0.0.1:{p}' for p in ports[n:]]
        nodes = [f'http://127.0.0.1:{p}' for p in ports[:n]]
        members = ','.join(f'm{i}={p}' for i, p in enumerate(peers))
        processes = []
        for i, node in enumerate(nodes):
            processes.append(
                self.start(
                    f'm{i}',
                    [
                        'etcd',
                        '--name',
                        f'm{i}',
                        '--data-dir',
                        f'data{i}',
                        '--listen-client-urls',
                        node,
                        '--advertise-client-urls',
                        node,
                        '--listen-peer-urls',
                        peers[i],
                        '--initial-advertise-peer-urls',
                        peers[i],
                        '--initial-cluster',
                        members,
                    ],
                )
            )
        for i, (proc, log) in enumerate(processes):
            self.ready(proc, log, ports[i])
        return nodes, processes

    @unittest.skipUnless(hasattr(signal, 'SIGSTOP'), 'requires process suspension')
    def test_minority_cannot_confirm_write(self):
        nodes, processes = self.cluster(3)
        leases = EtcdLeases(nodes[0])
        grant = leases.acquire('partition', 'before', 30 * 10**9)
        target = FencedConfig(leases, 'partition')
        version = target.apply(0, {'phase': 'initial'}, grant)
        minority = FencedConfig(EtcdLeases(nodes[0], timeout=0.6), 'partition')
        try:
            for proc, _ in processes[1:]:
                proc.send_signal(signal.SIGSTOP)
            with self.assertRaises((OSError, RuntimeError)):
                minority.apply(version, {'phase': 'uncertain'}, grant)
        finally:
            for proc, _ in processes[1:]:
                proc.send_signal(signal.SIGCONT)
        # A timed-out request may commit after healing. Retire its grant first.
        leases.release(grant)
        successor = EtcdLeases(nodes[2])
        fresh = successor.acquire('partition', 'after', 10 * 10**9)
        recovered = FencedConfig(successor, 'partition')
        observed, body = recovered.observe()
        self.assertIn(body['phase'], ('initial', 'uncertain'))
        with self.assertRaises(ValueError):
            target.apply(observed, {'phase': 'late'}, grant)
        final = recovered.apply(observed, {'phase': 'verified'}, fresh)
        self.assertEqual(target.observe(), (final, {'phase': 'verified'}))
        successor.release(fresh)

    def test_isolated_restore(self):
        recipe = {
            'schema': 'org.ozma.delta-workflow/1',
            'run': 'restore',
            'nodes': {'a': {'scope': 'config', 'parents': [], 'forward': 'apply', 'compensate': 'undo'}},
        }
        nodes, procs = self.cluster(1)
        source = Takeover(recipe, EtcdLeases(nodes[0]), owner='original', ttl_ns=10**10)

        def lost(*_):
            raise TimeoutError

        with self.assertRaises(TimeoutError):
            source.run({'apply': lost})
        checkpoint(source)
        archive = dump(source)
        digest = hashlib.sha256(archive).hexdigest()
        procs[0][0].terminate()
        procs[0][0].wait(10)
        self.root = self.root / 'replacement'
        self.root.mkdir()
        nodes, _ = self.cluster(1)
        destination = Takeover(recipe, EtcdLeases(nodes[0]), owner='new', ttl_ns=10**10)
        self.assertEqual(restore(destination, archive, digest)['nodes']['a'], 'running')
        with self.assertRaises(ValueError):
            restore(destination, archive, digest)
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            destination.run({'apply': self.fail})
        destination.reconcile('a', True, evidence='operator:checked')
        destination.run({'apply': self.fail})
        self.assertEqual(len(destination.status()['audit']), 2)

    def test_quorum(self):
        nodes, processes = self.cluster(3)
        clients = [EtcdLeases(url) for url in nodes]

        def contender(i):
            try:
                return clients[i].acquire('demo', f'client{i}', 30_000_000_000)
            except ValueError:
                return None

        with ThreadPoolExecutor(3) as pool:
            winners = [item for item in pool.map(contender, range(3)) if item]
        self.assertEqual(len(winners), 1)
        old = winners[0]
        processes[0][0].terminate()
        processes[0][0].wait(10)
        fallback = EtcdLeases(nodes)
        old = fallback.renew(old, 5_000_000_000)
        self.assertEqual(old.fence, winners[0].fence)
        self.assertGreater(old.expires_ns, winners[0].expires_ns)
        clients[1].check(old)
        clients[2].release(old)
        new = clients[1].acquire('demo', 'next', 30_000_000_000)
        self.assertGreater(new.fence, old.fence)
        with self.assertRaises(ValueError):
            clients[2].release(old)
        clients[2].check(new)
        with self.assertRaises(ValueError):
            clients[2].release(replace(new, token='wrong'))
        clients[1].release(new)
        short = clients[1].acquire('demo', 'old', 1_000_000_000)
        deadline = time.monotonic() + 15
        # Local expiry is conservative. Wait for the quorum to remove the leased key.
        while time.monotonic() < deadline:
            try:
                fresh = clients[2].acquire('demo', 'new', 10_000_000_000)
                break
            except ValueError as error:
                self.assertIn('active lease', str(error))
                time.sleep(0.2)
        else:
            self.fail('lease did not expire')
        with self.assertRaises(ValueError):
            clients[2].check(short)
        self.assertGreater(fresh.fence, short.fence)
        config = FencedConfig(clients[2], 'demo')
        with self.assertRaises(ValueError):
            config.apply(0, {'replicas': 0}, short)
        version = config.apply(0, {'replicas': 2}, fresh)
        with self.assertRaises(ValueError):
            config.apply(0, {'replicas': 3}, fresh)
        self.assertEqual(config.observe(), (version, {'replicas': 2}))
        with self.assertRaises(ValueError):
            clients[1].release(short)
        clients[2].release(fresh)
        recipe = {
            'schema': 'org.ozma.delta-workflow/1',
            'run': 'quorum',
            'nodes': {
                'a': {'scope': 'storage', 'parents': [], 'forward': 'create', 'compensate': 'remove'},
                'b': {'scope': 'database', 'parents': ['a'], 'forward': 'start', 'compensate': 'stop'},
            },
        }

        def worker(i):
            return Dispatch(
                self.root / 'dispatch', recipe, clients[i], owner=f'worker-{i}', ttl_ns=30_000_000_000
            )

        seen = []

        def invoke(scope, lease):
            self.assertTrue(clients[2].check(lease))
            seen.append(scope)
            return True

        handlers = {'create': invoke, 'start': invoke}
        worker(1).run(handlers)
        worker(2).run(handlers)
        worker(2).compensate({'remove': invoke, 'stop': invoke})
        self.assertEqual(seen, ['storage', 'database', 'database', 'storage'])
        first = Takeover(recipe, clients[1], owner='one', ttl_ns=10**10)
        self.assertEqual(checkpoint(first), 0)
        second = Takeover(recipe, clients[2], owner='two', ttl_ns=10**10)

        def interrupt(scope, lease):
            with self.assertRaises(ValueError):
                second.run(handlers)
            raise TimeoutError('lost response')

        with self.assertRaises(TimeoutError):
            first.run({'create': interrupt, 'start': self.fail})
        self.assertEqual(second.status()['nodes']['a'], 'running')
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            second.run(handlers)
        second.reconcile('a', True, evidence='fixture:observed-resource-a')
        self.assertEqual(second.run({'create': self.fail, 'start': invoke})['nodes']['b'], 'succeeded')
        audit = second.status()['audit']
        self.assertEqual(checkpoint(second, limit=3), 3)
        self.assertEqual(first.status()['audit'], audit)
        self.assertEqual(list(first.journal.history(4, after=2)), audit[2:])
        blob = FencedBlob(self.root / 'blob', clients[1])
        grant = clients[2].acquire('blob', 'writer', 10**10)
        self.assertEqual(blob.put('blob', 0, b'bytes', grant)[0], 1)
        with self.assertRaises(ValueError):
            blob.put('blob', 1, b'replay', grant)
        self.assertEqual(blob.read('blob'), (1, b'bytes'))
        clients[2].release(grant)
        old_owner = clients[1].acquire(first.scope, 'old', 10**10)
        rev, state = first.journal.read()
        stale_target = clients[1].acquire('storage', 'old', 10**10)
        clients[1].release(stale_target)
        replacement = clients[2].acquire('storage', 'replacement', 10**10)
        with self.assertRaises(ValueError):
            first.journal.commit(rev, state, old_owner, target=stale_target)
        self.assertEqual(second.journal.read(), (rev, state))
        clients[2].release(replacement)
        clients[1].release(old_owner)
        with self.assertRaises(ValueError):
            first.journal.commit(rev, state, old_owner)
        blocker = clients[1].acquire('database', 'blocker', 10**10)
        with self.assertRaisesRegex(ValueError, 'active lease'):
            second.run({'remove': self.fail, 'stop': self.fail}, compensate=True)
        clients[1].release(blocker)
        with self.assertRaisesRegex(ValueError, 'forward execution closed'):
            first.run(handlers)
        failed = second.run({'remove': self.fail, 'stop': lambda *_: False}, compensate=True)
        self.assertEqual(failed['nodes'], {'a': 'succeeded', 'b': 'compensation_failed'})
        second.run({'remove': invoke, 'stop': invoke}, compensate=True)
        self.assertEqual(first.status()['nodes'], {'a': 'compensated', 'b': 'compensated'})
        self.assertEqual(first.journal.read()[1]['audit'], [])
        self.assertEqual(first.status()['audit'][1]['evidence'], 'fixture:observed-resource-a')
        slow = Takeover({**recipe, 'run': 'slow'}, clients[1], owner='slow', ttl_ns=2_000_000_000)

        def write(scope, lease):
            time.sleep(2.4)
            target = FencedConfig(clients[2], scope)
            target.apply(0, {'enabled': True}, lease)
            return True

        self.assertEqual(slow.run({'create': write, 'start': invoke})['nodes']['b'], 'succeeded')

        crash = {
            'schema': recipe['schema'],
            'run': 'crash',
            'nodes': {
                'publish': {'scope': 'fixture-config', 'parents': [], 'forward': 'put', 'compensate': 'undo'}
            },
        }
        script = """
import sys, os, json
from ozma_sdk.delta_takeover import Takeover
from ozma_sdk.delta_etcd import EtcdLeases
from ozma_sdk.delta_fenced import FencedConfig
leases=EtcdLeases(sys.argv[1])
def publish(scope,lease):
    FencedConfig(leases,scope).apply(0,{'enabled':True},lease)
    os._exit(71)
Takeover(json.loads(sys.argv[2]),leases,owner='child',ttl_ns=10**9).run({'put':publish})
"""
        proc = subprocess.run(
            [sys.executable, '-c', script, clients[1].endpoint, json.dumps(crash)], timeout=20, check=False
        )
        self.assertEqual(proc.returncode, 71)
        successor = Takeover(crash, clients[2], owner='replacement', ttl_ns=10**10)
        self.assertEqual(successor.status()['nodes']['publish'], 'running')
        target = FencedConfig(clients[2], 'fixture-config')
        observed, config = target.observe()
        self.assertEqual(config, {'enabled': True})
        deadline = time.monotonic() + 15
        while True:
            try:
                successor.reconcile('publish', True, evidence=f'etcd:{observed}')
                break
            except ValueError as exc:
                if 'active lease' not in str(exc) or time.monotonic() > deadline:
                    raise
                time.sleep(0.2)
        successor.run({'put': self.fail})
        ledger = Ledger(self.root / 'history')
        point = project_run(successor, ledger)
        self.assertEqual(counts(ledger, point)[(successor.scope, 'workflow-transition/1', 'succeeded')], 1)
        self.assertEqual(target.observe(), (observed, config))
        if shutil.which('terraform'):
            demo = Path(__file__).resolve().parents[3] / 'examples/infrastructure/run.py'
            outcome = runpy.run_path(str(demo))['demo'](leases=clients[2])
            self.assertTrue(outcome['apply']['verified'])
            self.assertFalse(outcome['later']['converged'])
            self.assertTrue(outcome['compensation']['verified'])

    def identity(self):
        def openssl(*args):
            subprocess.run(['openssl', *args], cwd=self.root, capture_output=True, check=True, timeout=15)

        openssl(
            'req',
            '-x509',
            '-newkey',
            'rsa:2048',
            '-nodes',
            '-days',
            '1',
            '-subj',
            '/CN=demo-ca',
            '-keyout',
            'ca.key',
            '-out',
            'ca.pem',
        )
        for name, subject in [('server', '/CN=localhost'), ('test', '/CN=fixture/O=system:masters')]:
            openssl(
                'req',
                '-newkey',
                'rsa:2048',
                '-nodes',
                '-keyout',
                name + '.key',
                '-out',
                name + '.csr',
                '-subj',
                subject,
            )
            (self.root / 'ext').write_text(
                'subjectAltName=IP:127.0.0.1\nextendedKeyUsage=serverAuth\n'
                if name == 'server'
                else 'extendedKeyUsage=clientAuth\n'
            )
            openssl(
                'x509',
                '-req',
                '-in',
                name + '.csr',
                '-CA',
                'ca.pem',
                '-CAkey',
                'ca.key',
                '-CAcreateserial',
                '-days',
                '1',
                '-out',
                name + '.pem',
                '-extfile',
                'ext',
            )
        context = ssl.create_default_context(cafile=self.root / 'ca.pem')
        context.load_cert_chain(self.root / 'test.pem', self.root / 'test.key')
        return context

    @unittest.skipUnless(
        shutil.which('kube-apiserver') and shutil.which('openssl'), 'requires Kubernetes API and OpenSSL'
    )
    def test_scale(self):
        nodes, _ = self.cluster(1)
        context = self.identity()
        port = endpoints(1)[0]
        proc, log = self.start(
            'api',
            [
                'kube-apiserver',
                '--bind-address=127.0.0.1',
                '--advertise-address=127.0.0.1',
                f'--secure-port={port}',
                f'--etcd-servers={nodes[0]}',
                '--service-cluster-ip-range=10.96.0.0/24',
                '--anonymous-auth=false',
                '--authorization-mode=RBAC',
                '--client-ca-file=ca.pem',
                '--tls-cert-file=server.pem',
                '--tls-private-key-file=server.key',
                '--service-account-key-file=server.key',
                '--service-account-signing-key-file=server.key',
                '--service-account-issuer=https://fixture.invalid',
                '--cert-dir=certs',
                '--audit-log-path=-',
                '--allow-privileged=false',
            ],
        )
        self.ready(proc, log, port, context)

        def fixture(method, path, obj):
            with closing(
                http.client.HTTPSConnection('127.0.0.1', port, context=context, timeout=8)
            ) as client:
                client.request(
                    method, path, body=json.dumps(obj), headers={'Content-Type': 'application/json'}
                )
                response = client.getresponse()
                data = json.loads(response.read())
                self.assertIn(response.status, (200, 201), data.get('message'))
                return data

        path = '/apis/apps/v1/namespaces/default/deployments'
        labels = {'app': 'test'}
        obj = fixture(
            'POST',
            path,
            {
                'apiVersion': 'apps/v1',
                'kind': 'Deployment',
                'metadata': {'name': 'api'},
                'spec': {
                    'replicas': 1,
                    'selector': {'matchLabels': labels},
                    'template': {
                        'metadata': {'labels': labels},
                        'spec': {'containers': [{'name': 'api', 'image': 'fixture.invalid/no-runtime'}]},
                    },
                },
            },
        )
        uid = obj['metadata']['uid']
        client = Kubernetes(f'https://127.0.0.1:{port}', context=context)
        policy = DeploymentPolicy(
            'scale/1',
            lambda op, actor, plan: (op, actor) in {('approve', 'alice'), ('apply', 'bob')},
            lambda plan, actual: actual == plan['desired'],
        )
        journal = Infrastructure(self.root / 'journal', uid, policy=policy)
        leases = EtcdLeases(nodes[0])
        ops = Operations(
            Ledger(self.root / 'ledger'),
            leases,
            journal,
            obligation='floor/2',
            grace_ns=0,
            max_age_ns=60_000_000_000,
        )
        target = ReplicaFloor(ops, client, 'default', 'api', uid, 2)
        target.sample()
        self.assertEqual(ops.status()['status'], 'unknown')

        def available(deployment, n):
            deployment['status'] = {
                'observedGeneration': deployment['metadata']['generation'],
                'availableReplicas': n,
                'replicas': n,
                'readyReplicas': n,
            }
            return fixture('PUT', path + '/api/status', deployment)

        prior = available(obj, 1)
        with closing(
            client.watch('default', 'api', version=obj['metadata']['resourceVersion'], timeout_seconds=5)
        ) as stream:
            changed = next(event for event in stream if event['type'] == 'MODIFIED')
            self.assertEqual(
                changed['object']['metadata']['resourceVersion'], prior['metadata']['resourceVersion']
            )
        schedule = Schedule(self.root / 'jobs')
        schedule.register('sample', 10**9)
        self.assertTrue(schedule.run_due({'sample': target.sample}, lease_ns=10**10)['sample'])
        point = ops.status()['point']
        proposal = target.propose(point)
        approval = journal.approve(proposal, reviewer='alice')
        with self.assertRaisesRegex(ValueError, 'already proposed'):
            target.propose(point)
        lease = leases.acquire(uid, 'bob', 30_000_000_000)
        result = target.apply(point, approval, actor='bob', lease=lease)
        self.assertTrue(result['converged'])
        current = client.read('default', 'api')
        self.assertEqual(current['spec']['replicas'], 2)
        self.assertEqual(current['metadata']['annotations']['ozma.dev/fence'], str(lease.fence))
        for version, fence in [
            (prior['metadata']['resourceVersion'], lease.fence + 1),
            (current['metadata']['resourceVersion'], lease.fence),
        ]:
            with self.assertRaises(KubernetesError):
                client.scale('default', 'api', uid=uid, version=version, replicas=3, fence=fence)
        target.sample()
        self.assertEqual(ops.status()['status'], 'unknown')
        available(current, 2)
        final = target.sample()
        self.assertIn(final, ops.ledger.impact(ops.project()))
        self.assertEqual(ops.status()['status'], 'healthy')
        leases.release(lease)
        recipe = {
            'schema': 'org.ozma.delta-workflow/1',
            'run': 'api-scale',
            'nodes': {'scale': {'scope': uid, 'parents': [], 'forward': 'up', 'compensate': 'down'}},
        }
        coordinator = Takeover(recipe, leases, owner='trusted-fixture', ttl_ns=10**10)

        def handler(n):
            metadata = client.read('default', 'api')['metadata']
            return deployment_scale(
                leases, client, 'default', 'api', uid=uid, version=metadata['resourceVersion'], replicas=n
            )

        coordinator.run({'up': handler(3)})
        monitor = Observer(self.root / 'observation', 'deployment')

        def observe():
            return {'replicas': client.read('default', 'api')['spec']['replicas']}

        self.assertEqual(monitor.sample(observe, {'replicas': 2})['status'], 'drifted')
        self.assertEqual(client.read('default', 'api')['spec']['replicas'], 3)
        coordinator.run({'down': handler(2)}, compensate=True)
        self.assertEqual(monitor.sample(observe, {'replicas': 2})['status'], 'matched')
        self.assertEqual(len(monitor.project(ops.ledger)), 2)
        self.assertEqual(client.read('default', 'api')['spec']['replicas'], 2)
