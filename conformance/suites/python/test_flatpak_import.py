import shutil
import subprocess

import pytest

from ozma_sdk.ozmapack_flatpak import import_app


@pytest.mark.skipif(not all(shutil.which(tool) for tool in ('gpg', 'ostree', 'flatpak')),
                    reason='needs gpg, ostree and flatpak')
def test_signed_local_repository(tmp_path):
    home = tmp_path / 'gpg'
    home.mkdir(mode=0o700)

    def gpg(*args):
        return subprocess.check_output(['gpg', '--batch', '--homedir', home, *args])

    for signer in ('publisher', 'other'):
        gpg('--pinentry-mode', 'loopback', '--passphrase', '', '--quick-gen-key',
            signer, 'ed25519', 'sign', '1d')
        (tmp_path / signer).write_bytes(gpg('--export', signer))
    build = tmp_path / 'build'
    (build / 'files/bin').mkdir(parents=True)
    (build / 'export').mkdir()
    (build / 'metadata').write_text('[Application]\nname=org.example.Viewer\n'
                                    'runtime=org.example.Runtime/x86_64/stable\ncommand=viewer\n')
    (build / 'files/bin/viewer').write_bytes(b'fixture')
    repo = tmp_path / 'repo'
    ref = 'app/org.example.Viewer/x86_64/stable'
    subprocess.run(['flatpak', 'build-export', '--arch=x86_64', '--gpg-sign=publisher',
                    f'--gpg-homedir={home}', repo, build, 'stable'], check=True)
    commit = subprocess.check_output(['ostree', f'--repo={repo}', 'rev-parse', ref], text=True).strip()
    dest = tmp_path / 'app.pack'
    key = tmp_path / 'publisher'
    with pytest.raises(subprocess.CalledProcessError):
        import_app(repo, dest, ref=ref, commit=commit, keyring=tmp_path / 'other')
    with pytest.raises(ValueError, match='unexpected OSTree commit'):
        import_app(repo, dest, ref=ref, commit='0' * 64, keyring=key)
    assert not dest.exists()
    result = import_app(repo, dest, ref=ref, commit=commit, keyring=key)
    assert result['upstream']['commit'] == commit
    assert result['grants'] == [] and not result['upstream']['closure_verified']
    assert dest.exists()
    rejected = tmp_path / 'rejected.pack'
    for artifact in (repo / 'summary.sig',
                     repo / 'objects' / commit[:2] / (commit[2:] + '.commitmeta'),
                     next((repo / 'objects').glob('*/*.filez'))):
        original = artifact.read_bytes()
        artifact.write_bytes(b'corrupt')
        with pytest.raises(subprocess.CalledProcessError):
            import_app(repo, rejected, ref=ref, commit=commit, keyring=key)
        assert not rejected.exists()
        artifact.write_bytes(original)
