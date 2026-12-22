# SPDX-License-Identifier: MIT
"""Offline Snap byte import authenticated by an operator-pinned OpenPGP key."""
import argparse
import hashlib
import json
import sys
import os
from pathlib import Path
import re
import subprocess
import tempfile

from .ozmapack import Package
from .ozmapack_compat import _snap

MAX_BYTES = 8 * 1024**3
RESOURCE = 'compat:snap'


def _run(args, *, timeout=60):
    return subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=True, timeout=timeout,
                          env={'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LC_ALL': 'C'})


def _verify_signature(image, signature, keyring, fingerprint):
    if not re.fullmatch(r'(?:[0-9A-Fa-f]{40}|[0-9A-Fa-f]{64})', fingerprint):
        raise ValueError('invalid mandatory OpenPGP fingerprint')
    # gpgv accepts only the supplied isolated keyring; status output must identify
    # exactly the explicitly pinned signing key (primary or signing subkey).
    result = _run(['gpgv', '--status-fd=1', '--keyring', str(keyring.resolve(strict=True)),
                   str(signature.resolve(strict=True)), str(image.resolve(strict=True))])
    valid = [line.split() for line in result.stdout.decode('utf-8', 'replace').splitlines()
             if line.startswith('[GNUPG:] VALIDSIG ')]
    pin = fingerprint.upper()
    if len(valid) != 1 or len(valid[0]) < 3 or valid[0][2].upper() != pin:
        # VALIDSIG identifies the signing subkey and gives primary fingerprint last.
        if len(valid) != 1 or len(valid[0]) < 3 or valid[0][-1].upper() != pin:
            raise ValueError('OpenPGP signer fingerprint mismatch')


def _inspect(image, generation, *, allow_base=False):
    # Limit output before decompression, including for a signed but malformed image.
    limit = 262144
    with tempfile.TemporaryFile() as output:
        script = ('import os,resource,sys; resource.setrlimit(resource.RLIMIT_FSIZE,(262145,262145)); '
                  'os.execvp(sys.argv[1],sys.argv[1:])')
        subprocess.run([sys.executable, '-I', '-c', script, 'unsquashfs', '-strict-errors', '-processors',
                        '1', '-cat', str(image), 'meta/snap.yaml'], stdout=output, stdin=subprocess.DEVNULL,
                       timeout=120, check=True)
        output.seek(0)
        raw = output.read(limit + 1)
    if not raw or len(raw) > 262144 or b'\0' in raw:
        raise ValueError('invalid snap.yaml')
    try:
        name, doc = _snap(raw.decode('utf-8'), allow_base=allow_base)
    except (UnicodeError, ValueError) as exc:
        raise ValueError('invalid snap.yaml') from exc
    arch = doc.get('architectures')
    if isinstance(arch, str):
        arches = [arch]
    elif isinstance(arch, list) and all(isinstance(x, str) for x in arch):
        arches = arch
    else:
        raise ValueError('missing or invalid snap architecture')
    aliases = {'amd64': 'x86_64', 'arm64': 'aarch64', 'i386': 'i686', 'armhf': 'armv7l'}
    normalized = sorted(set(aliases.get(x, x) for x in arches))
    if normalized != ['all'] and (not normalized or any(x not in {'x86_64', 'aarch64', 'i686', 'armv7l'} for x in normalized)):
        raise ValueError('unsupported snap architecture')
    return dict(schema='org.ozma.compat-inventory/1', ecosystem='snap', source_name=name,
                generation=generation, metadata_sha256=hashlib.sha256(raw).hexdigest(),
                declarations={**doc, 'architecture': normalized}, disposition='inventory-only', grants=[])


def import_snap(source, signature, keyring, destination, *, fingerprint):
    """Authenticate and preserve a Snap byte-for-byte; never mount or execute it."""
    def verify(image):
        _verify_signature(image, Path(signature), Path(keyring), fingerprint)
        return {'signature_fingerprint': fingerprint.upper()}
    return _capture(source, destination, verify)


def import_store_snap(source, assertions, destination, *, expected_name, expected_snap_id, helper=None):
    from .ozmapack_assertions import verify_snap_assertions
    def verify(image):
        return {'store': verify_snap_assertions(image, assertions, expected_name=expected_name,
                                               expected_snap_id=expected_snap_id, helper=helper)}
    return _capture(source, destination, verify)

def import_store_base_snap(source, assertions, destination, *, expected_name, expected_snap_id, helper=None):
    """Authenticate and preserve a Store base Snap (not an application Snap)."""
    from .ozmapack_assertions import verify_snap_assertions
    def verify(image):
        return {'store': verify_snap_assertions(image, assertions, expected_name=expected_name,
                                               expected_snap_id=expected_snap_id, helper=helper)}
    return _capture(source, destination, verify, allow_base=True)


def _capture(source, destination, verify, *, allow_base=False):
    dest = Path(destination)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        image = Path(tmp).resolve() / 'snap'
        digest = hashlib.sha256()
        with Path(source).open('rb') as src, image.open('xb') as out:
            while chunk := src.read(1024 * 1024):
                if out.tell() + len(chunk) > MAX_BYTES:
                    raise ValueError('Snap too large')
                digest.update(chunk)
                out.write(chunk)
        provenance = verify(image)
        _run(['unsquashfs', '-s', str(image)], timeout=30)
        report = _inspect(image, None, allow_base=allow_base)
        doc = report['declarations']
        if allow_base and not set(doc['architecture']) & {'x86_64','all'}:
            raise ValueError('unsupported base architecture')
        from .ozmapack_snap_base import validated_commands, validated_chains
        commands = [] if allow_base else validated_commands(doc)
        chains = {} if allow_base else validated_chains(doc)
        environment = {}
        if chains:
            for app in doc['apps'].values():
                if isinstance(app.get('command'),str) and app['command'] in chains and 'environment' in app:
                    environment[app['command']] = app['environment']
        stage = Path(tmp) / 'snapshot'
        with Package.create(stage) as pack:
            with pack.workspace(expected=pack.head) as w, image.open('rb') as stream:
                w.put(RESOURCE, stream, kind='org.ozma.snap/1', metadata={
                    'guest_commands': commands if ('store' in provenance and not doc.get('base') and
                    set(doc['architecture']) & {'all', 'x86_64'}) else [],
                    'guest_chains': chains if ('store' in provenance and
                    set(doc['architecture']) & {'all', 'x86_64'}) else {},
                    'guest_environment': environment if 'store' in provenance else {},
                    'guest_base': doc['base'] if ('store' in provenance and
                    isinstance(doc.get('base'), str) and chains and
                    set(doc['architecture']) & {'all', 'x86_64'}) else None})
            report['generation'] = pack.head
        report['source_sha256'] = digest.hexdigest()
        if 'store' in provenance and provenance['store']['name'] != report['source_name']:
            raise ValueError('Snap metadata disagrees with Store declaration')
        report.update(provenance)
        os.link(stage, dest)
        return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path); parser.add_argument('signature', type=Path)
    parser.add_argument('keyring', type=Path); parser.add_argument('destination', type=Path)
    parser.add_argument('--fingerprint', required=True)
    print(json.dumps(import_snap(**vars(parser.parse_args())), sort_keys=True))
