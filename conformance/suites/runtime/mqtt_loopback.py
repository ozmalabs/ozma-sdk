# SPDX-License-Identifier: MIT
"""Opt-in MQTT 5 transport checks against a private Mosquitto process."""

import os
from pathlib import Path
from queue import Queue
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest

from paho.mqtt import client as mqtt
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.properties import Properties
from paho.mqtt.subscribeoptions import SubscribeOptions


HOST = '127.0.0.1'
TIMEOUT = 5


class Peer:
    def __init__(self, client_id):
        self.client_id = client_id
        self.connection = Queue()
        self.subscriptions = Queue()
        self.messages = Queue()
        callback_api = getattr(mqtt, 'CallbackAPIVersion', None)
        options = {'callback_api_version': callback_api.VERSION2} if callback_api else {}
        self.client = mqtt.Client(client_id=client_id, protocol=mqtt.MQTTv5, **options)
        self.client.on_connect = self.on_connect
        self.client.on_subscribe = self.on_subscribe
        self.client.on_message = self.on_message

    def on_connect(self, client, userdata, flags, reason, properties):
        present = flags['session present'] if isinstance(flags, dict) else flags.session_present
        self.connection.put((reason, bool(present)))

    def on_subscribe(self, client, userdata, packet_id, reasons, properties):
        self.subscriptions.put((packet_id, reasons))

    def on_message(self, client, userdata, message):
        self.messages.put((message.topic, message.payload, message.qos, message.retain))

    def close(self):
        self.client.disconnect()
        self.client.loop_stop()


class MqttLoopback(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(prefix='ozma-mqtt-loopback-')
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        # Mosquitto requires an explicit port; fail if another process claims it
        # before the private listener starts. No client connects before startup.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as candidate:
            candidate.bind((HOST, 0))
            self.port = candidate.getsockname()[1]
        config = root / 'mosquitto.conf'
        config.write_text(f'listener {self.port} {HOST}\nallow_anonymous true\n'
                          'persistence false\nlog_dest stdout\nlog_type all\n', encoding='ascii')
        self.log = root / 'broker.log'
        with self.log.open('wb') as output:
            self.broker = subprocess.Popen(
                [os.getenv('MOSQUITTO', 'mosquitto'), '-c', str(config)],
                stdin=subprocess.DEVNULL, stdout=output, stderr=output,
            )
        self.addCleanup(self.stop_broker)
        self.wait_for_log(' running')

    def wait_for_log(self, text):
        deadline = monotonic() + TIMEOUT
        while monotonic() < deadline and self.broker.poll() is None:
            if text in self.log.read_text(encoding='utf-8'):
                return
            sleep(0.01)
        self.fail(f'Broker did not log {text!r}:\n{self.log.read_text(encoding="utf-8")}')

    def stop_broker(self):
        self.broker.terminate()
        try:
            self.broker.wait(TIMEOUT)
        except subprocess.TimeoutExpired:
            self.broker.kill()
            self.broker.wait()

    def connect(self, client_id, *, clean_start=True, expiry=0, present=False):
        peer = Peer(client_id)
        self.addCleanup(peer.close)
        properties = Properties(PacketTypes.CONNECT)
        properties.SessionExpiryInterval = expiry
        peer.client.connect(HOST, self.port, clean_start=clean_start, properties=properties)
        peer.client.loop_start()
        reason, session_present = peer.connection.get(timeout=TIMEOUT)
        self.assertEqual(reason, 0)
        self.assertEqual(session_present, present)
        return peer

    def disconnect(self, peer):
        peer.close()
        self.wait_for_log(f'Client {peer.client_id} disconnected.')

    def subscribe(self, peer, topic, *, rap=True, rh=2):
        result, packet_id = peer.client.subscribe(topic, options=SubscribeOptions(
            qos=1, retainAsPublished=rap, retainHandling=rh))
        self.assertEqual(result, mqtt.MQTT_ERR_SUCCESS)
        acknowledged_id, reasons = peer.subscriptions.get(timeout=TIMEOUT)
        self.assertEqual(acknowledged_id, packet_id)
        self.assertEqual(reasons, [1])

    def publish(self, peer, topic, payload, *, retain=False):
        info = peer.client.publish(topic, payload, qos=1, retain=retain)
        self.assertEqual(info.rc, mqtt.MQTT_ERR_SUCCESS)
        info.wait_for_publish(timeout=TIMEOUT)
        self.assertTrue(info.is_published(), f'No QoS 1 PUBACK for {topic!r}')

    def receive(self, peer, topic, payload, *, retain=False):
        self.assertEqual(peer.messages.get(timeout=TIMEOUT), (topic, payload, 1, retain))

    def test_retain_handling_and_visibility(self):
        publisher = self.connect('publisher')
        topic = 'ozma-test/retain'
        self.publish(publisher, topic, b'retained-before-subscribe', retain=True)

        control = self.connect('retain-control')
        self.subscribe(control, topic, rh=0)
        self.receive(control, topic, b'retained-before-subscribe', retain=True)

        strict = self.connect('retain-visible')
        self.subscribe(strict, topic, rap=True, rh=2)
        clears_flag = self.connect('retain-cleared')
        self.subscribe(clears_flag, topic, rap=False, rh=2)
        self.publish(publisher, topic, b'live-retained', retain=True)
        # The first delivery also proves RH=2 skipped the earlier retained value.
        self.receive(strict, topic, b'live-retained', retain=True)
        self.receive(clears_flag, topic, b'live-retained')
        self.publish(publisher, topic, b'live-nonretained')
        self.receive(strict, topic, b'live-nonretained')

    def test_puback_does_not_require_delivery(self):
        publisher = self.connect('publisher')
        topic = 'ozma-test/ack'
        # No subscriber exists at all when the broker acknowledges this publish.
        self.publish(publisher, topic, b'no-subscriber')
        self.wait_for_log('Sending PUBACK to publisher (m1, rc16)')
        subscriber = self.connect('subscriber')
        self.subscribe(subscriber, topic)
        self.publish(publisher, topic, b'delivered')
        self.receive(subscriber, topic, b'delivered')

    def test_clean_session_does_not_replay_offline_qos1(self):
        publisher = self.connect('publisher')
        topic = 'ozma-test/session'
        clean = self.connect('clean')
        persistent = self.connect('persistent', expiry=60)
        self.subscribe(clean, topic)
        self.subscribe(persistent, topic)
        self.disconnect(clean)
        self.disconnect(persistent)
        self.publish(publisher, topic, b'offline')

        persistent = self.connect('persistent', clean_start=False, expiry=60, present=True)
        self.receive(persistent, topic, b'offline')
        # Reusing the same ID with Clean Start=false is a stronger probe: even
        # an attempt to resume cannot recover the former zero-expiry session.
        clean = self.connect('clean', clean_start=False, present=False)
        self.subscribe(clean, topic)
        self.publish(publisher, topic, b'after-reconnect')
        self.receive(clean, topic, b'after-reconnect')


if __name__ == '__main__':
    unittest.main()
