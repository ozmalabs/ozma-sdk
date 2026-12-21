# SPDX-License-Identifier: MIT
import json
import unittest
from datetime import UTC, datetime
from unittest.mock import Mock

from ozma_sdk.delta_webhook import GraphWebhook


class WebhookTests(unittest.TestCase):
    def setUp(self):
        self.drive = Mock()
        self.drive.drive_id = 'drive'
        self.changes = Mock()
        self.changes.notify.return_value = True
        self.webhook = GraphWebhook(self.drive, 'https://example.test/notify', 'client-state-123456')

    def test_create_renew_delete(self):
        expiration = '2027-01-01T00:00:00Z'
        body = json.dumps({'id': 'sub_1', 'expirationDateTime': expiration}).encode()
        self.drive._request.return_value = (201, {}, body)
        subscription = self.webhook.create(expiration)
        self.assertEqual(subscription['id'], 'sub_1')
        self.assertEqual(subscription['expirationDateTime'], datetime(2027, 1, 1, tzinfo=UTC))
        request = json.loads(self.drive._request.call_args.kwargs['data'])
        self.assertEqual(request['resource'], 'drives/drive/root')
        self.assertEqual(request['changeType'], 'updated')
        self.assertEqual(request['clientState'], 'client-state-123456')
        self.drive._request.return_value = (200, {}, body)
        self.webhook.renew(subscription, expiration)
        self.assertEqual(self.drive._request.call_args.args[1], 'PATCH')
        self.drive._request.return_value = (204, {}, b'')
        self.webhook.delete(subscription)
        self.assertEqual(self.drive._request.call_args.args[1], 'DELETE')

    def test_notification_checks_all_fields_before_waking(self):
        notice = {
            'subscriptionId': 'sub_1',
            'changeType': 'updated',
            'resource': 'drives/drive/root',
            'clientState': 'client-state-123456',
        }
        self.assertTrue(
            self.webhook.receive({'value': [dict(notice, resource='wrong'), notice]}, self.changes)
        )
        self.changes.notify.assert_called_once_with('sub_1', 'client-state-123456')
        self.changes.notify.reset_mock()
        self.assertFalse(self.webhook.receive({'value': [dict(notice, clientState='wrong')]}, self.changes))
        self.changes.notify.assert_not_called()

    def test_invalid_subscription_response_rejected(self):
        self.drive._request.return_value = (201, {}, b'{"id":"bad/id","expirationDateTime":"bad"}')
        with self.assertRaises(ValueError):
            self.webhook.create('2027-01-01T00:00:00Z')


if __name__ == '__main__':
    unittest.main()
