# SPDX-License-Identifier: MIT
"""Resolve pinned Flatpak commits from an explicitly trusted HTTPS remote.

This module verifies repository summary signatures before resolving refs. It
does not install, check out, or execute an application or runtime.
"""
import argparse
import ast
import base64
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request


# Independently pinned Flathub repository signing key. Never learn this pin
# from flathub.flatpakrepo (or any other object fetched during qualification).
FLATHUB_URL = 'https://dl.flathub.org/repo/'
FLATHUB_KEY_SHA256 = '8bdc20abc4e19c0796460beb5bfe0e7aa4138716999e19c6f2dbdd78cc41aeaa'
MAX_CONFIG = 64 * 1024
MAX_KEY = 64 * 1024
MAX_OBJECT = 2 * 1024 * 1024


def _download(url, limit):
    request = urllib.request.Request(url, headers={'User-Agent': 'OzmaPack Flatpak qualifier'})
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.geturl() != url:
            raise ValueError('unexpected repository redirect')
        length = response.headers.get('Content-Length')
        if length and int(length) > limit:
            raise ValueError('remote object exceeds download limit')
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError('remote object exceeds download limit')
    return data


def _run(*args, env, timeout=45):
    return subprocess.run(['ostree', *args], check=True, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                          env=env, timeout=timeout).stdout.strip()


def _runtime_ref(repo,app_ref,app_commit,env):
    metadata = _run(f'--repo={repo}', 'show', '--print-metadata-key=xa.metadata',app_commit,env=env)
    app = configparser.ConfigParser(interpolation=None,strict=True,delimiters=('=',))
    app.read_string(ast.literal_eval(metadata.decode()))
    runtime = app.get('Application','runtime',fallback='')
    if (app.defaults() or app.get('Application','name',fallback='') != app_ref.split('/')[1] or
            not re.fullmatch(r'[A-Za-z0-9_.-]+/'+re.escape(app_ref.split('/')[2])+r'/[A-Za-z0-9_.-]+',runtime)):
        raise ValueError('application has no signed runtime declaration')
    return 'runtime/' + runtime


def verify_local_payloads(source, *, app_ref, app_commit, runtime_commit, keyring, keyring_sha256):
    """Read an existing local OSTree repository into a fresh verification repo.

    Requires operator-approved pins and local disk space for both trees. No
    freshness claim, checkout, deployment, host permissions or app execution.
    """
    if (not re.fullmatch(r'app/[A-Za-z0-9_.-]+/[A-Za-z0-9_]+/[A-Za-z0-9_.-]+',app_ref)
            or not all(re.fullmatch('[a-f0-9]{64}',v) for v in (app_commit,runtime_commit,keyring_sha256))):
        raise ValueError('require full ref, both commit pins and keyring digest')
    source = Path(source).resolve(strict=True)
    if not source.is_dir():
        raise ValueError('expected local repository')
    with Path(keyring).open('rb') as stream:
        key = stream.read(MAX_KEY+1)
    if not 0<len(key)<=MAX_KEY or hashlib.sha256(key).hexdigest()!=keyring_sha256:
        raise ValueError('keyring pin mismatch')
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        env = dict(PATH=os.environ['PATH'], HOME=str(root), LC_ALL='C')
        repo = root/'repo'
        key_file = root/'key.gpg'
        key_file.write_bytes(key)
        _run(f'--repo={repo}','init','--mode=archive',env=env)
        _run(f'--repo={repo}','remote','add','--set=gpg-verify=true',f'--gpg-import={key_file}',
             'local',source.as_uri(),env=env)
        def pull(ref,pin):
            _run(f'--repo={repo}','pull-local','--remote=local','--gpg-verify','--untrusted',
                 '--bareuseronly-files',str(source),pin,env=env,timeout=600)
            if (repo/'state'/f'{pin}.commitpartial').exists():
                raise ValueError('incomplete OSTree payload')
            if _run(f'--repo={repo}','show','--print-metadata-key=xa.ref',pin,env=env).decode()!=repr(ref):
                raise ValueError('signed ref mismatch')
        pull(app_ref,app_commit)
        runtime_ref = _runtime_ref(repo,app_ref,app_commit,env)
        pull(runtime_ref,runtime_commit)
        _run(f'--repo={repo}','fsck','--quiet',env=env,timeout=600)
        return dict(app=dict(ref=app_ref,commit=app_commit),runtime=dict(ref=runtime_ref,commit=runtime_commit),
                    keyring_sha256=keyring_sha256,payloads_verified=True)


def resolve_remote(*, app_ref, app_commit, runtime_commit=None, url=FLATHUB_URL):
    """Verify Flathub summary and return pinned application/runtime identities."""
    if url != FLATHUB_URL:
        raise ValueError('only the explicitly pinned Flathub HTTPS origin is allowed')
    if not re.fullmatch(r'app/[A-Za-z0-9_.-]+/[A-Za-z0-9_]+/[A-Za-z0-9_.-]+', app_ref):
        raise ValueError('expected full Flatpak application ref')
    if not re.fullmatch(r'[0-9a-f]{64}', app_commit):
        raise ValueError('expected pinned application OSTree commit')
    if runtime_commit is not None and not re.fullmatch(r'[0-9a-f]{64}', runtime_commit):
        raise ValueError('expected pinned runtime OSTree commit')
    if not os.environ.get('PATH'):
        raise ValueError('PATH is required to invoke ostree')
    config_bytes = _download(FLATHUB_URL + 'flathub.flatpakrepo', MAX_CONFIG)
    cfg = configparser.ConfigParser(interpolation=None, strict=True)
    cfg.read_string(config_bytes.decode('utf-8'))
    if cfg.get('Flatpak Repo', 'Url', fallback='').rstrip('/') + '/' != FLATHUB_URL:
        raise ValueError('unexpected Flathub repository URL')
    key = base64.b64decode(cfg.get('Flatpak Repo', 'GPGKey', fallback=''), validate=True)
    if not key or len(key) > MAX_KEY or hashlib.sha256(key).hexdigest() != FLATHUB_KEY_SHA256:
        raise ValueError('Flathub signing key does not match independent pin')
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        key_file = root / 'key.gpg'
        key_file.write_bytes(key)
        repo = root / 'repo'
        env = dict(PATH=os.environ['PATH'], HOME=str(root), LC_ALL='C')
        _run(f'--repo={repo}', 'init', '--mode=bare-user-only', env=env)
        _run(f'--repo={repo}', 'remote', 'add', '--set=gpg-verify=true',
             '--set=gpg-verify-summary=true', f'--gpg-import={key_file}', 'trusted',
             FLATHUB_URL, env=env)
        refs = _run(f'--repo={repo}','remote','refs','--revision','trusted',env=env).decode().splitlines()
        cache = root/'objects-cache'
        _run(f'--repo={cache}','init','--mode=archive',env=env)
        _run(f'--repo={repo}','remote','add','--set=gpg-verify=true',f'--gpg-import={key_file}',
             'cache',cache.as_uri(),env=env)

        def verify(ref,pin):
            if refs.count(f'trusted:{ref}\t{pin}') != 1:
                raise ValueError('unexpected signed summary commit')
            for suffix in ('commit','commitmeta'):
                path = f'objects/{pin[:2]}/{pin[2:]}.{suffix}'
                data = _download(FLATHUB_URL+path,MAX_OBJECT)
                if suffix=='commit' and hashlib.sha256(data).hexdigest()!=pin:
                    raise ValueError('commit digest mismatch')
                (cache/path).parent.mkdir(exist_ok=True)
                (cache/path).write_bytes(data)
            # OSTree verifies the detached signature on import. `show` alone
            # can exit successfully even when the signature is missing.
            _run(f'--repo={repo}','pull','--commit-metadata-only','--untrusted',
                 '--disable-static-deltas','cache',pin,env=env)
            if _run(f'--repo={repo}','show','--print-metadata-key=xa.ref',pin,env=env).decode()!=repr(ref):
                raise ValueError('signed ref mismatch')

        verify(app_ref,app_commit)
        result = dict(origin=FLATHUB_URL, keyring_sha256=FLATHUB_KEY_SHA256,
                      app=dict(ref=app_ref, commit=app_commit))
        runtime_ref = _runtime_ref(repo,app_ref,app_commit,env)
        if runtime_commit is not None:
            verify(runtime_ref,runtime_commit)
        result['runtime'] = dict(ref=runtime_ref, commit=runtime_commit)
        result['payloads_verified'] = False
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app-ref', required=True)
    parser.add_argument('--app-commit', required=True)
    parser.add_argument('--runtime-commit')
    print(json.dumps(resolve_remote(**vars(parser.parse_args())), sort_keys=True))
