import shutil
import subprocess

import pytest

from ozma_sdk.ozmapack_flatpak import import_app
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_guest import stage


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
                                    'runtime=org.example.Runtime/x86_64/stable\ncommand=viewer\n'
                                    '\n[Extension org.example.Extension]\ndirectory=extensions/example\n')
    (build / 'files/bin/viewer').write_bytes(b'fixture')
    (build / 'files/bin/viewer').chmod(0o755)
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
    with pytest.raises(subprocess.CalledProcessError):
        import_app(repo, tmp_path / 'bad-runtime.pack', ref=ref, commit=commit,
                   keyring=key, runtime_commit='0' * 64)
    assert not (tmp_path / 'bad-runtime.pack').exists()
    runtime = tmp_path / 'runtime'
    (runtime / 'files').mkdir(parents=True)
    (runtime / 'export').mkdir()
    (runtime / 'usr/bin').mkdir(parents=True)
    (runtime / 'usr/bin/tool').write_bytes(b'runtime')
    (runtime / 'metadata').write_text('[Runtime]\nname=org.example.Runtime\n')
    subprocess.run(['flatpak', 'build-export', '--runtime', '--arch=x86_64', '--gpg-sign=publisher',
                    f'--gpg-homedir={home}', repo, runtime, 'stable'], check=True)
    runtime_ref = 'runtime/org.example.Runtime/x86_64/stable'
    pin = subprocess.check_output(['ostree', f'--repo={repo}', 'rev-parse', runtime_ref], text=True).strip()
    import hashlib
    from ozma_sdk.ozmapack_flatpak_remote import verify_local_payloads
    pins = dict(app_ref=ref,app_commit=commit,runtime_commit=pin,keyring=key,
                keyring_sha256=hashlib.sha256(key.read_bytes()).hexdigest())
    assert verify_local_payloads(repo,**pins)['payloads_verified']
    with pytest.raises(ValueError,match='keyring pin'):
        verify_local_payloads(repo,**dict(pins,keyring_sha256='0'*64))
    with pytest.raises(ValueError,match='signed ref'):
        verify_local_payloads(repo,**dict(pins,app_ref=ref.replace('Viewer','Other')))
    with pytest.raises(ValueError, match='unexpected OSTree runtime'):
        import_app(repo, tmp_path / 'wrong.pack', ref=ref, commit=commit, keyring=key, runtime_commit='0'*64)
    combined = tmp_path / 'combined.pack'
    report = import_app(repo, combined, ref=ref, commit=commit, keyring=key, runtime_commit=pin)
    assert report['upstream']['closure_verified']
    root = tmp_path / 'guest'
    assert stage(combined, report['generation'], root, 'flatpak', 'bin/viewer') == '/app/bin/viewer'
    assert (root / 'usr/bin/tool').read_bytes() == b'runtime'
    assert (root / 'app/bin/viewer').read_bytes() == b'fixture'
    with pytest.raises(ValueError, match='undeclared'):
        stage(combined, report['generation'], tmp_path / 'missing', 'flatpak', 'bin/other')
    with Package.open(combined) as pack:
        item = pack.resolve('compat:flatpak-runtime', at=report['generation'])
        nested = tmp_path / 'nested.pack'
        nested.write_bytes(item.read(0, item.size))
    with Package.open(nested) as pack:
        assert pack.resolve('entry:files/bin/tool', at=report['runtime_closure']['generation']).read(0, 7) == b'runtime'
    extension = tmp_path / 'extension'
    (extension / 'files/extensions/example').mkdir(parents=True)
    (extension / 'export').mkdir()
    (extension / 'usr').mkdir()
    (extension / 'files/data').write_bytes(b'extension')
    (extension / 'metadata').write_text(f'[Runtime]\nname=org.example.Extension\n[ExtensionOf]\nref={ref}\n'
                                        '\n[Extension org.example.Nested]\ndirectory=extensions/nested\n')
    subprocess.run(['flatpak', 'build-export', '--runtime', '--arch=x86_64', '--gpg-sign=publisher',
                    f'--gpg-homedir={home}', repo, extension, 'stable'], check=True)
    extension_ref = 'runtime/org.example.Extension/x86_64/stable'
    extension_pin = subprocess.check_output(['ostree', f'--repo={repo}', 'rev-parse', extension_ref], text=True).strip()
    nested_extension = tmp_path / 'nested-extension'
    (nested_extension / 'files').mkdir(parents=True)
    (nested_extension / 'files/payload').write_bytes(b'nested')
    (nested_extension / 'export').mkdir()
    (nested_extension / 'metadata').write_text('[Runtime]\nname=org.example.Nested\n'
                                               f'[ExtensionOf]\nref={extension_ref}\n')
    subprocess.run(['flatpak', 'build-export', '--runtime', '--arch=x86_64', '--gpg-sign=publisher',
                    f'--gpg-homedir={home}', repo, nested_extension, 'stable'], check=True)
    nested_ref = 'runtime/org.example.Nested/x86_64/stable'
    nested_pin = subprocess.check_output(['ostree', f'--repo={repo}', 'rev-parse', nested_ref], text=True).strip()
    with pytest.raises(ValueError, match='missing explicit pin'):
        import_app(repo, tmp_path / 'missing-child.pack', ref=ref, commit=commit, keyring=key,
                   runtime_commit=pin, extension_commits={extension_ref: extension_pin})
    with pytest.raises(ValueError, match='not declared'):
        import_app(repo, tmp_path / 'undeclared.pack', ref=ref, commit=commit, keyring=key,
                   runtime_commit=pin, extension_commits={'runtime/org.unknown.Extension/x86_64/stable': extension_pin})
    with pytest.raises(ValueError, match='unexpected OSTree extension'):
        import_app(repo, tmp_path / 'wrong-extension.pack', ref=ref, commit=commit, keyring=key,
                   runtime_commit=pin, extension_commits={extension_ref: '0' * 64})
    extended = tmp_path / 'extended.pack'
    extended_report = import_app(repo, extended, ref=ref, commit=commit, keyring=key,
                                 runtime_commit=pin, extension_commits={nested_ref: nested_pin,
                                                                       extension_ref: extension_pin})
    assert extended_report['extension_closure'][0]['commit'] == extension_pin
    projected = tmp_path / 'with-extension'
    stage(extended, extended_report['generation'], projected, 'flatpak', 'bin/viewer',
          extensions=['org.example.Extension'])
    assert (projected / 'app/extensions/example/data').read_bytes() == b'extension'
    nested_projected = tmp_path / 'with-nested'
    stage(extended, extended_report['generation'], nested_projected, 'flatpak', 'bin/viewer',
          extensions=['org.example.Nested'])
    assert (nested_projected / 'app/extensions/nested/payload').read_bytes() == b'nested'
    with Package.open(extended) as pack:
        assert pack.head == extended_report['generation']
        item = pack.resolve('compat:flatpak-extension/org.example.Extension', at=pack.head)
        nested.write_bytes(item.read(0, item.size))
    with Package.open(nested) as pack:
        assert pack.resolve('entry:files/data', at=pack.head).read(0, 9) == b'extension'
    assert dest.exists()
    rejected = tmp_path / 'rejected.pack'
    for artifact in (repo / 'summary.sig',
                     repo / 'objects' / commit[:2] / (commit[2:] + '.commitmeta'),
                     repo / 'objects' / pin[:2] / (pin[2:] + '.commitmeta'),
                     repo / 'objects' / extension_pin[:2] / (extension_pin[2:] + '.commitmeta'),
                     repo / 'objects' / nested_pin[:2] / (nested_pin[2:] + '.commitmeta'),
                     next((repo / 'objects').glob('*/*.filez'))):
        original = artifact.read_bytes()
        artifact.write_bytes(b'corrupt')
        with pytest.raises(subprocess.CalledProcessError):
            import_app(repo, rejected, ref=ref, commit=commit, keyring=key, runtime_commit=pin,
                       extension_commits={extension_ref: extension_pin, nested_ref: nested_pin})
        assert not rejected.exists()
        artifact.write_bytes(original)
