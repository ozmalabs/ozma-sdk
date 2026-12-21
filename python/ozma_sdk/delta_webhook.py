# SPDX-License-Identifier: MIT
"""Microsoft Graph drive change-notification subscription management."""

import json
import re
from datetime import UTC, datetime
from urllib.parse import quote, urlsplit

_GRAPH = 'https://graph.microsoft.com/v1.0'


class GraphWebhook:
    """Manage a root-drive subscription and validate notifications as wake hints."""

    def __init__(self, drive, callback, client_state):
        if not hasattr(drive, 'drive_id') or not callable(getattr(drive, '_request', None)):
            raise TypeError('drive must be a GraphDrive')
        if (
            type(callback) is not str
            or not callback.startswith('https://')
            or not urlsplit(callback).hostname
            or urlsplit(callback).username
            or urlsplit(callback).fragment
        ):
            raise ValueError('callback must be an HTTPS notification URL')
        if type(client_state) is not str or not re.fullmatch(r'[A-Za-z0-9_-]{16,128}', client_state):
            raise ValueError('client_state must be 16-128 URL-safe characters')
        self.drive = drive
        self.callback = callback
        self._client_state = client_state
        self.resource = f'drives/{quote(drive.drive_id, safe="")}/root'

    @staticmethod
    def _subscription(body):
        try:
            data = json.loads(body)
            ident, expiration = data['id'], data['expirationDateTime']
            parsed = datetime.fromisoformat(expiration)
            if type(ident) is not str or not re.fullmatch(r'[A-Za-z0-9_-]+', ident):
                raise ValueError
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                raise ValueError
            return {'id': ident, 'expirationDateTime': parsed.astimezone(UTC)}
        except (ValueError, TypeError, KeyError, AttributeError):
            raise ValueError('Graph returned an invalid subscription') from None

    def create(self, expiration):
        if isinstance(expiration, datetime):
            if expiration.tzinfo is None or expiration.utcoffset() is None:
                raise ValueError('expiration must be timezone-aware')
            expiration = expiration.astimezone(UTC).isoformat().replace('+00:00', 'Z')
        if type(expiration) is not str:
            raise ValueError('expiration must be an ISO-8601 string')
        data = json.dumps(
            {
                'changeType': 'updated',
                'notificationUrl': self.callback,
                'resource': self.resource,
                'expirationDateTime': expiration,
                'clientState': self._client_state,
            }
        ).encode()
        status, _, body = self.drive._request(_GRAPH + '/subscriptions', 'POST', data=data)
        if status != 201:
            raise ValueError('subscription creation failed')
        return self._subscription(body)

    def renew(self, subscription, expiration):
        ident = self._identity(subscription)
        if isinstance(expiration, datetime):
            if expiration.tzinfo is None or expiration.utcoffset() is None:
                raise ValueError('expiration must be timezone-aware')
            expiration = expiration.astimezone(UTC).isoformat().replace('+00:00', 'Z')
        if type(expiration) is not str:
            raise ValueError('expiration must be an ISO-8601 string')
        data = json.dumps({'expirationDateTime': expiration}).encode()
        status, _, body = self.drive._request(
            _GRAPH + '/subscriptions/' + quote(ident, safe=''), 'PATCH', data=data
        )
        renewed = self._subscription(body)
        if status != 200 or renewed['id'] != ident:
            raise ValueError('subscription renewal mismatch')
        return renewed

    @staticmethod
    def _identity(subscription):
        if (
            type(subscription) is dict
            and type(subscription.get('id')) is str
            and re.fullmatch(r'[A-Za-z0-9_-]+', subscription['id'])
        ):
            return subscription['id']
        raise ValueError('invalid subscription identity')

    def delete(self, subscription):
        ident = self._identity(subscription)
        if self.drive._request(_GRAPH + '/subscriptions/' + quote(ident, safe=''), 'DELETE')[0] != 204:
            raise ValueError('subscription deletion failed')

    def receive(self, payload, changes):
        try:
            notifications = payload.get('value') if type(payload) is dict else None
            if type(notifications) is not list:
                return False
            accepted = False
            for notice in notifications:
                if (
                    type(notice) is not dict
                    or not notice.get('subscriptionId')
                    or notice.get('changeType') != 'updated'
                    or notice.get('resource') != self.resource
                    or notice.get('clientState') != self._client_state
                ):
                    continue
                accepted = changes.notify(notice['subscriptionId'], notice['clientState']) or accepted
            return accepted
        except (AttributeError, TypeError):
            return False
