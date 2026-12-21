# SPDX-License-Identifier: MIT
import threading
import unittest
from unittest.mock import Mock

from ozma_sdk.delta_controller import Observer
from ozma_sdk.delta_kube import WatchExpired


class ObserverTests(unittest.TestCase):
    def test_expired_version_refresh(self):
        floor = Mock()
        floor.ops.status.side_effect = [
            {'status': status, 'facts': {'version': str(i)}}
            for i, status in enumerate(['pending', 'violated', 'healthy'])
        ]

        def watch(*args, **kwargs):
            self.assertEqual(kwargs['version'], '0')
            yield {'type': 'BOOKMARK'}
            yield {'type': 'MODIFIED'}
            raise WatchExpired('expired')

        floor.client.watch = watch
        transitions = []
        Observer(floor, lambda s: transitions.append(s['status'])).cycle(threading.Event())
        self.assertEqual(transitions, ['pending', 'violated', 'healthy'])
        floor.apply.assert_not_called()
