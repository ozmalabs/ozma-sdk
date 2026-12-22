import base64
import hashlib

import pytest

from ozma_sdk import ozmapack_flatpak_remote as remote


def test_flathub_trust_pin_is_independent():
    assert remote.FLATHUB_URL == 'https://dl.flathub.org/repo/'
    assert len(remote.FLATHUB_KEY_SHA256) == 64


def test_rejects_origin_and_unpinned_commits_without_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('validation must precede network access')
    monkeypatch.setattr(remote, '_download', forbidden)
    with pytest.raises(ValueError, match='origin'):
        remote.resolve_remote(app_ref='app/org.example.App/x86_64/stable',
                              app_commit='a' * 64, url='https://attacker.invalid/repo/')
    with pytest.raises(ValueError, match='pinned application'):
        remote.resolve_remote(app_ref='app/org.example.App/x86_64/stable', app_commit='latest')


def test_remote_requires_pinned_key_and_signed_summary(monkeypatch, tmp_path):
    key = b'not the independently pinned upstream key'
    data = ('[Flatpak Repo]\nUrl=https://dl.flathub.org/repo/\nGPGKey=' +
            base64.b64encode(key).decode() + '\n').encode()
    monkeypatch.setattr(remote, '_download', lambda *args: data)
    with pytest.raises(ValueError, match='independent pin'):
        remote.resolve_remote(app_ref='app/org.example.App/x86_64/stable', app_commit='a' * 64)


def test_signed_summary_resolves_commit_without_install_or_execution(monkeypatch):
    key = b'trusted test key'
    monkeypatch.setattr(remote, 'FLATHUB_KEY_SHA256', hashlib.sha256(key).hexdigest())
    config = ('[Flatpak Repo]\nUrl=https://dl.flathub.org/repo/\nGPGKey=' +
              base64.b64encode(key).decode() + '\n').encode()
    def download(url,limit):
        if url.endswith('.flatpakrepo'):
            return config
        return b'app' if app_commit[:2]+'/'+app_commit[2:] in url else b'runtime'
    monkeypatch.setattr(remote, '_download', download)
    calls = []
    app_ref = 'app/org.example.App/x86_64/stable'
    app_commit = hashlib.sha256(b'app').hexdigest()
    runtime_ref = 'runtime/org.example.Runtime/x86_64/stable'
    runtime_commit = hashlib.sha256(b'runtime').hexdigest()

    def run(*args, env, **kwargs):
        calls.append(args)
        command = list(args)
        if 'refs' in command:
            return f'trusted:{app_ref}\t{app_commit}\ntrusted:{runtime_ref}\t{runtime_commit}'.encode()
        if 'init' in command:
            (remote.Path(args[0].split('=',1)[1])/'objects').mkdir(parents=True)
        if '--print-metadata-key=xa.ref' in command:
            if command[-1] == app_commit and command[0].startswith('--repo='):
                return repr(app_ref).encode()
            return repr(runtime_ref).encode()
        if '--print-metadata-key=xa.metadata' in command:
            return repr('[Application]\nname=org.example.App\nruntime=org.example.Runtime/x86_64/stable').encode()
        return b''

    monkeypatch.setattr(remote, '_run', run)
    result = remote.resolve_remote(app_ref=app_ref, app_commit=app_commit,
                                   runtime_commit=runtime_commit)
    assert result['runtime'] == dict(ref=runtime_ref, commit=runtime_commit)
    assert not any('install' in str(call) or 'checkout' in str(call) for call in calls)
    pulls = [call for call in calls if 'pull' in call]
    assert len(pulls)==2 and all('--commit-metadata-only' in call for call in pulls)
    assert any('--set=gpg-verify-summary=true' in call and '--set=gpg-verify=true' in call for call in calls)
