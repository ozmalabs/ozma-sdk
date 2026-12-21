# SPDX-License-Identifier: MIT
"""Small, TLS-verified Kubernetes Deployment client with fenced scaling."""

import http.client
import json
import math
import re
import ssl
from urllib.parse import quote, urlsplit


class KubernetesError(Exception):
    """Kubernetes request failed or returned an invalid response."""


class Kubernetes:
    def __init__(self, endpoint, *, context=None, timeout=5):
        if type(endpoint) is not str:
            raise ValueError('invalid endpoint')
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != 'https'
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.path not in ('', '/')
        ):
            raise ValueError('endpoint must be an HTTPS origin')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('timeout must be positive')
        if context is not None and not isinstance(context, ssl.SSLContext):
            raise ValueError('context must be an SSLContext')
        self.host = parsed.hostname
        self.port = parsed.port or 443
        self.context = context or ssl.create_default_context(purpose=ssl.Purpose.SERVER_AUTH)
        if not self.context.check_hostname or self.context.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError('TLS context must require CA and hostname verification')
        self.timeout = timeout

    @staticmethod
    def _ident(value):
        return (
            type(value) is str
            and bool(re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?', value))
            and len(value) <= 253
        )

    def _request(self, method, path, body=None):
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=self.context)
        try:
            payload = None if body is None else json.dumps(body, separators=(',', ':')).encode()
            headers = {'Accept': 'application/json'}
            if payload is not None:
                headers['Content-Type'] = 'application/json-patch+json'
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            if response.status < 200 or response.status >= 300:
                raise KubernetesError(f'Kubernetes returned HTTP {response.status}')
            raw = response.read(1_048_577)
            if len(raw) > 1_048_576:
                raise KubernetesError('Kubernetes response exceeds limit')
            try:
                return json.loads(raw)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise KubernetesError('invalid Kubernetes JSON') from exc
        finally:
            conn.close()

    def read(self, namespace, name):
        if not self._ident(namespace) or not self._ident(name):
            raise ValueError('invalid namespace or deployment name')
        path = f'/apis/apps/v1/namespaces/{quote(namespace, safe="")}/deployments/{quote(name, safe="")}'
        value = self._request('GET', path)
        if (
            not isinstance(value, dict)
            or value.get('apiVersion') != 'apps/v1'
            or value.get('kind') != 'Deployment'
            or not isinstance(value.get('metadata'), dict)
            or value['metadata'].get('namespace') != namespace
            or value['metadata'].get('name') != name
        ):
            raise KubernetesError('deployment identity mismatch')
        return value

    def scale(self, namespace, name, *, uid, version, replicas, fence, before_patch=None):
        if not self._ident(namespace) or not self._ident(name):
            raise ValueError('invalid namespace or deployment name')
        if type(uid) is not str or not uid or type(version) is not str or not version:
            raise ValueError('uid and version must be nonempty strings')
        if (
            type(replicas) is not int
            or not 0 <= replicas <= 2147483647
            or type(fence) is not int
            or fence <= 0
        ):
            raise ValueError('replicas and fence must be nonnegative integers')
        deployment = self.read(namespace, name)
        metadata = deployment['metadata']
        if (
            metadata.get('uid') != uid
            or metadata.get('resourceVersion') != version
            or metadata.get('deletionTimestamp')
        ):
            raise KubernetesError('stale deployment identity or version')
        annotations = metadata.get('annotations', {})
        if not isinstance(annotations, dict):
            raise KubernetesError('invalid deployment annotations')
        previous = annotations.get('ozma.dev/fence')
        if 'ozma.dev/fence' in annotations and (
            type(previous) is not str or not re.fullmatch('[0-9]{1,20}', previous) or fence <= int(previous)
        ):
            raise KubernetesError('fence is not increasing')
        path = f'/apis/apps/v1/namespaces/{quote(namespace, safe="")}/deployments/{quote(name, safe="")}'
        patch = [
            {'op': 'test', 'path': '/metadata/uid', 'value': uid},
            {'op': 'test', 'path': '/metadata/resourceVersion', 'value': version},
            {'op': 'add', 'path': '/spec/replicas', 'value': replicas},
            {'op': 'add', 'path': '/metadata/annotations/ozma.dev~1fence', 'value': str(fence)},
        ]
        if 'annotations' not in metadata:
            patch.insert(-1, {'op': 'add', 'path': '/metadata/annotations', 'value': {}})
        elif previous is not None:
            patch.insert(
                2, {'op': 'test', 'path': '/metadata/annotations/ozma.dev~1fence', 'value': previous}
            )
        if before_patch is not None and before_patch() is not True:
            raise PermissionError('write guard declined')
        result = self._request('PATCH', path, patch)
        if (
            not isinstance(result, dict)
            or result.get('apiVersion') != 'apps/v1'
            or result.get('kind') != 'Deployment'
            or not isinstance(result.get('metadata'), dict)
            or result['metadata'].get('namespace') != namespace
            or result['metadata'].get('name') != name
            or result['metadata'].get('uid') != uid
        ):
            raise KubernetesError('deployment identity mismatch')
        spec = result.get('spec')
        applied = result['metadata'].get('annotations')
        if (
            not isinstance(spec, dict)
            or type(spec.get('replicas')) is not int
            or spec['replicas'] != replicas
            or not isinstance(applied, dict)
            or applied.get('ozma.dev/fence') != str(fence)
        ):
            raise KubernetesError('scale result did not preserve requested replicas and fence')
        return result
