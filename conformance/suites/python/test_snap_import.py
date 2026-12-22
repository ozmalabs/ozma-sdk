import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from ozma_sdk.ozmapack_snap import import_snap, import_store_snap
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_guest import stage


@pytest.mark.skipif(not os.getenv('OZMA_STORE_FIXTURE'), reason='requires downloaded hello-world_29 and snapd helper')
def test_store_import(tmp_path):
    base = Path(os.environ['OZMA_STORE_FIXTURE'])
    source, bundle = base.with_suffix('.snap'), base.with_suffix('.assert')
    pins = dict(expected_name='hello-world', expected_snap_id='buPKUD3TKqCOgLEjjHx5kSiCpIs5cMuQ')
    result = import_store_snap(source, bundle, tmp_path / 'good', **pins)
    assert result['store']['revision'] == 29 and result['grants'] == []
    assert stage(tmp_path / 'good', result['generation'], tmp_path / 'guest', 'snap', 'bin/echo') == '/tmp/snap/bin/echo'
    assert (tmp_path / 'guest/image.snap').read_bytes() == source.read_bytes()
    with pytest.raises(ValueError, match='undeclared'):
        stage(tmp_path / 'good', result['generation'], tmp_path / 'missing', 'snap', 'bin/missing')
    changed = tmp_path / 'changed'
    changed.write_bytes(source.read_bytes() + b'!')
    for image, expected in [(changed, pins), (source, dict(pins, expected_name='other'))]:
        with pytest.raises(ValueError):
            import_store_snap(image, bundle, tmp_path / 'bad', **expected)
        assert not (tmp_path / 'bad').exists()


@pytest.mark.skipif(not all(shutil.which(x) for x in ('gpg', 'gpgv', 'mksquashfs', 'unsquashfs')),
                    reason='needs OpenPGP and squashfs tools')
def test_authenticated_snap_import(tmp_path):
    home = tmp_path / 'gnupg'; home.mkdir(mode=0o700)
    subprocess.run(['gpg', '--homedir', str(home), '--batch', '--passphrase', '',
                    '--quick-generate-key', 'Snap test <snap@example.test>', 'ed25519', 'sign', '0'], check=True)
    listing = subprocess.check_output(['gpg', '--homedir', str(home), '--with-colons', '--fingerprint'])
    fingerprint = next(line.split(':')[9] for line in listing.decode().splitlines() if line.startswith('fpr:'))
    pub = tmp_path / 'pub.gpg'; ring = tmp_path / 'ring.gpg'
    with pub.open('wb') as f:
        subprocess.run(['gpg', '--homedir', str(home), '--export', fingerprint], stdout=f, check=True)
    subprocess.run(['gpg', '--no-default-keyring', '--keyring', str(ring), '--import', str(pub)], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    root = tmp_path / 'root'; (root / 'meta').mkdir(parents=True)
    (root / 'meta/snap.yaml').write_text('name: sample\narchitectures: [amd64]\napps:\n  app:\n    command: bin/app\n')
    source = tmp_path / 'sample.snap'
    subprocess.run(['mksquashfs', str(root), str(source), '-quiet', '-no-progress', '-processors', '1'], check=True)
    sig = tmp_path / 'sample.snap.sig'
    subprocess.run(['gpg', '--homedir', str(home), '--batch', '--detach-sign', '--output', str(sig), str(source)], check=True)
    out = tmp_path / 'out.pack'
    with pytest.raises(ValueError, match='fingerprint'):
        import_snap(source, sig, ring, out, fingerprint='0' * 40)
    assert not out.exists()
    result = import_snap(source, sig, ring, out, fingerprint=fingerprint)
    assert result['source_name'] == 'sample'
    assert result['declarations']['architecture'] == ['x86_64']
    assert result['grants'] == []
    assert result['source_sha256'] == hashlib.sha256(source.read_bytes()).hexdigest()
    with Package.open(out) as pack:
        pack.verify(expected=result['generation'])
        entry = pack.resolve('compat:snap', at=result['generation'])
        assert entry.read(0, entry.size) == source.read_bytes()
    source.write_bytes(source.read_bytes() + b'changed')
    with pytest.raises(subprocess.CalledProcessError):
        import_snap(source, sig, ring, tmp_path / 'changed.pack', fingerprint=fingerprint)
    assert not (tmp_path / 'changed.pack').exists()
