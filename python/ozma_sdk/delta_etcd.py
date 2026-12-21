# SPDX-License-Identifier: MIT
"""etcd v3 HTTP-gateway leases with revision-based fencing."""

import base64
import json
import math
import secrets
import ssl
import time
import urllib.error
import urllib.request
from contextlib import suppress
from urllib.parse import urlsplit

from .delta_lease import Lease


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class EtcdLeases:
    """Leases implemented using etcd's v3 JSON gateway.

    ``endpoint`` may be one HTTPS gateway URL (or explicit HTTP loopback) or
    an ordered sequence. ``context`` is an optional SSLContext; its normal
    hostname and CA checks are preserved.
    """

    def __init__(self, endpoint, *, context=None, prefix='/ozma/leases/', timeout=5):
        if isinstance(endpoint, str):
            endpoints = (endpoint,)
        else:
            endpoints = tuple(endpoint)
        if not endpoints:
            raise ValueError('at least one endpoint is required')
        for endpoint_item in endpoints:
            parsed_item = urlsplit(endpoint_item)
            if (
                parsed_item.scheme not in ('https', 'http')
                or not parsed_item.hostname
                or parsed_item.username
                or parsed_item.password
                or (
                    parsed_item.scheme == 'http'
                    and parsed_item.hostname not in ('localhost', '127.0.0.1', '::1')
                )
                or parsed_item.query
                or parsed_item.fragment
            ):
                raise ValueError(
                    'endpoint must be a secure HTTP(S) URL without credentials, query or fragment'
                )
        parsed = urlsplit(endpoints[0])
        if any(urlsplit(item).scheme != parsed.scheme for item in endpoints):
            raise ValueError('endpoint schemes must agree')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('timeout must be positive')
        if type(prefix) is not str or not prefix.startswith('/'):
            raise ValueError('prefix must be an absolute path')
        self.endpoints = tuple(item.rstrip('/') for item in endpoints)
        self.endpoint = self.endpoints[0]
        self.context = context or ssl.create_default_context()
        if parsed.scheme == 'https' and (
            not self.context.check_hostname or self.context.verify_mode != ssl.CERT_REQUIRED
        ):
            raise ValueError('TLS hostname and CA verification are required')
        self.timeout = timeout
        self.prefix = prefix.rstrip('/') + '/'
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect, urllib.request.HTTPSHandler(context=self.context)
        )

    @staticmethod
    def _b64(value):
        return base64.b64encode(value.encode()).decode()

    @staticmethod
    def _unb64(value):
        return base64.b64decode(value).decode()

    def _post(self, path, payload):
        data = json.dumps(payload, separators=(',', ':')).encode()
        safe = path in ('/v3/kv/range', '/v3/lease/keepalive')
        last_error = None
        for endpoint in self.endpoints if safe else self.endpoints[:1]:
            request = urllib.request.Request(
                endpoint + path, data=data, headers={'Content-Type': 'application/json'}, method='POST'
            )
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    if path == '/v3/lease/keepalive':
                        body = response.readline(1_048_577)
                    else:
                        body = response.read(1_048_577)
                    if len(body) > 1_048_576:
                        raise ValueError('etcd response too large')
                result = json.loads(body)
                if not isinstance(result, dict) or 'error' in result:
                    raise RuntimeError('etcd request failed')
                return result
            except urllib.error.HTTPError as exc:
                exc.close()
                raise RuntimeError(f'etcd HTTP error {exc.code}') from exc
            except OSError as exc:
                last_error = exc
                # Do not retry an ambiguous keepalive after a timeout or protocol error.
                reason = getattr(exc, 'reason', exc)
                if (
                    not safe
                    or isinstance(reason, ssl.SSLError)
                    or (path == '/v3/lease/keepalive' and not isinstance(reason, ConnectionRefusedError))
                ):
                    raise
        raise last_error

    def _key(self, scope):
        if type(scope) is not str or not scope.strip():
            raise ValueError('expected scope and owner')
        return self._b64(self.prefix + scope)

    def acquire(self, scope, owner, ttl_ns):
        if type(owner) is not str or not owner.strip() or type(ttl_ns) is not int or ttl_ns <= 0:
            raise ValueError('expected nonempty owner and positive ttl_ns')
        key = self._key(scope)
        ttl = max(1, (ttl_ns + 999_999_999) // 1_000_000_000)
        started = time.time_ns()
        grant = self._post('/v3/lease/grant', {'TTL': str(ttl)})
        lease_id = int(grant['ID'])
        if not lease_id or int(grant['TTL']) <= 0:
            raise RuntimeError('invalid lease grant')
        try:
            return self._claim(scope, owner, key, lease_id, started + int(grant['TTL']) * 1_000_000_000)
        except Exception:
            # Even an ambiguous transaction belongs to this fresh grant only.
            with suppress(OSError, RuntimeError, ValueError):
                self._post('/v3/lease/revoke', {'ID': str(lease_id)})
            raise

    def _claim(self, scope, owner, key, lease_id, expires):
        token = f'{lease_id}:' + secrets.token_hex(32)
        value = json.dumps({'owner': owner, 'token': token}, separators=(',', ':'))
        result = self._post(
            '/v3/kv/txn',
            {
                'compare': [{'key': key, 'target': 'VERSION', 'version': '0'}],
                'success': [{'request_put': {'key': key, 'value': self._b64(value), 'lease': str(lease_id)}}],
                'failure': [],
            },
        )
        if result.get('succeeded') is not True:
            raise ValueError('scope already has an active lease')
        fence = int(result.get('header', {}).get('revision', 0))
        if fence <= 0:
            raise RuntimeError('etcd txn response missing revision')
        if time.time_ns() >= expires:
            raise ValueError('grant expired during acquisition')
        return Lease(scope, owner, fence, expires, token)

    def check(self, lease):
        result = self._post('/v3/kv/range', {'key': self._key(lease.scope)})
        kvs = result.get('kvs', [])
        if not kvs:
            raise ValueError('lease is stale or expired')
        kv = kvs[0]
        try:
            data = json.loads(self._unb64(kv['value']))
            valid = (
                isinstance(data, dict)
                and data.get('owner') == lease.owner
                and data.get('token') == lease.token
                and int(kv['create_revision']) == lease.fence
                and int(kv['mod_revision']) == lease.fence
                and str(kv['lease']) == lease.token.partition(':')[0]
            )
        except (KeyError, ValueError, TypeError, json.JSONDecodeError):
            valid = False
        if not valid or time.time_ns() >= lease.expires_ns:
            raise ValueError('lease is stale or expired')
        return True

    def release(self, lease):
        key = self._key(lease.scope)
        value = json.dumps({'owner': lease.owner, 'token': lease.token}, separators=(',', ':'))
        result = self._post(
            '/v3/kv/txn',
            {
                'compare': [
                    {'key': key, 'target': 'CREATE', 'create_revision': str(lease.fence)},
                    {'key': key, 'target': 'VALUE', 'value': self._b64(value)},
                    {'key': key, 'target': 'MOD', 'mod_revision': str(lease.fence)},
                ],
                'success': [{'request_delete_range': {'key': key}}],
                'failure': [],
            },
        )
        if result.get('succeeded') is not True:
            raise ValueError('lease is stale or expired')

    def renew(self, lease, ttl_ns):
        if type(ttl_ns) is not int or ttl_ns <= 0:
            raise ValueError('expected positive ttl_ns')
        self.check(lease)
        lease_id = lease.token.partition(':')[0]
        try:
            lease_id_int = int(lease_id)
        except ValueError as exc:
            raise ValueError('invalid lease token') from exc
        if lease_id_int <= 0:
            raise ValueError('invalid lease token')
        started = time.time_ns()
        frame = self._post('/v3/lease/keepalive', {'ID': str(lease_id_int)})
        result = frame.get('result', frame)
        if str(result.get('ID')) != lease_id:
            raise ValueError('keepalive grant mismatch')
        granted_ttl = int(result.get('TTL', 0))
        if granted_ttl <= 0:
            raise ValueError('lease is stale or expired')
        expires = started + granted_ttl * 1_000_000_000
        renewed = Lease(lease.scope, lease.owner, lease.fence, expires, lease.token)
        self.check(renewed)
        if renewed.expires_ns - time.time_ns() < ttl_ns:
            raise ValueError('etcd lease TTL cannot satisfy requested ttl_ns')
        return renewed
