# SPDX-License-Identifier: MIT
"""SharePoint drive access through Microsoft Graph."""

import json
import math
import re
import ssl
import urllib.error
import urllib.request
from urllib.parse import quote, urljoin, urlsplit

_MAX_RESPONSE = 1024 * 1024
_GRAPH = 'https://graph.microsoft.com/v1.0'


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GraphDrive:
    """Read and conditionally replace existing files in a Graph drive."""

    def __init__(self, drive_id, token_provider, *, context=None, timeout=15):
        if type(drive_id) is not str or not re.fullmatch(r'[A-Za-z0-9!_-]+', drive_id):
            raise ValueError('drive_id must be a nonempty string')
        if not callable(token_provider):
            raise TypeError('token_provider must be callable')
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('timeout must be positive')
        self.drive_id = drive_id
        self.token_provider = token_provider
        self.timeout = timeout
        self.context = context or ssl.create_default_context()
        if not self.context.check_hostname or self.context.verify_mode != ssl.CERT_REQUIRED:
            raise ValueError('TLS hostname and CA verification are required')
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirect,
            urllib.request.HTTPSHandler(context=self.context),
        )

    @staticmethod
    def _etag(headers):
        etag = headers.get('ETag')
        if type(etag) is not str or not re.fullmatch(r'"[!#-~]+"', etag):
            raise ValueError('Graph returned an invalid item etag')
        return etag

    def _url(self, item, suffix=''):
        if type(item) is not str or not re.fullmatch(r'[A-Za-z0-9!_-]+', item):
            raise ValueError('item must be a nonempty string')
        return f'{_GRAPH}/drives/{quote(self.drive_id, safe="")}/items/{quote(item, safe="")}{suffix}'

    def _request(self, url, method, *, authorized=True, data=None, etag=None):
        headers = {'Accept': 'application/json'}
        if authorized:
            token = self.token_provider()
            if type(token) is not str or not re.fullmatch('[!-~]+', token):
                raise ValueError('token provider returned an invalid token')
            headers['Authorization'] = 'Bearer ' + token
        if data is not None:
            headers['Content-Type'] = (
                'application/json' if method in ('POST', 'PATCH') else 'application/octet-stream'
            )
        if etag is not None:
            headers['If-Match'] = etag
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                body = response.read(_MAX_RESPONSE + 1)
                if len(body) > _MAX_RESPONSE:
                    raise ValueError('Graph response exceeds size limit')
                return response.status, response.headers, body
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 302 and authorized and method == 'GET' and url.endswith('/content'):
                return 302, exc.headers, b''
            if exc.code == 412:
                raise ValueError('SharePoint item changed') from None
            raise ValueError('Microsoft Graph request failed') from None
        except (urllib.error.URLError, OSError):
            raise ValueError('Microsoft Graph request failed') from None

    def _metadata(self, item):
        status, headers, body = self._request(self._url(item), 'GET')
        if status != 200:
            raise ValueError('Microsoft Graph request failed')
        return self._identity(item, headers, body)

    def _identity(self, item, headers, body):
        try:
            metadata = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise ValueError('Graph returned invalid item metadata') from None
        if type(metadata) is not dict or metadata.get('id') != item:
            raise ValueError('Graph item identity mismatch')
        return self._etag({'ETag': metadata.get('eTag', headers.get('ETag'))})

    def download(self, item):
        before = self._metadata(item)
        status, headers, body = self._request(self._url(item, '/content'), 'GET')
        if status in (301, 302, 303, 307, 308):
            location = headers.get('Location')
            target = urljoin(self._url(item, '/content'), location or '')
            parsed = urlsplit(target)
            host = (parsed.hostname or '').lower()
            if (
                parsed.scheme != 'https'
                or not host.endswith(('.sharepoint.com', '.1drv.com'))
                or parsed.username
                or parsed.password
                or parsed.port not in (None, 443)
            ):
                raise ValueError('Graph returned an invalid content redirect')
            status, _, body = self._request(target, 'GET', authorized=False)
        if status != 200:
            raise ValueError('Microsoft Graph request failed')
        after = self._metadata(item)
        if before != after:
            raise ValueError('SharePoint item changed during download')
        return before, body

    def upload(self, item, etag, data):
        self._etag({'ETag': etag})
        if type(data) is not bytes or len(data) > _MAX_RESPONSE:
            raise ValueError('expected bounded content bytes')
        if self._metadata(item) != etag:
            raise ValueError('SharePoint item changed')
        status, headers, body = self._request(self._url(item, '/content'), 'PUT', data=data, etag=etag)
        if status != 200:
            raise ValueError('Microsoft Graph request failed')
        return self._identity(item, headers, body)
