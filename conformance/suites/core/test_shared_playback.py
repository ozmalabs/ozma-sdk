# SPDX-License-Identifier: MIT
"""Exercise the handoff boundary of the shared-library reference example."""
import json
from datetime import datetime
import hashlib
from pathlib import Path
import tempfile
import unittest


import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from profile_reference import can_switch

def grant_is_active(grant, principal_scope, permission, at):
    start = datetime.fromisoformat(grant['validFrom'].replace('Z', '+00:00'))
    end = datetime.fromisoformat(grant['validUntil'].replace('Z', '+00:00'))
    instant = datetime.fromisoformat(at.replace('Z', '+00:00'))
    return (grant['principalScope'] == principal_scope
            and permission in grant['permissions'] and start <= instant < end)


class SharedPlayback(unittest.TestCase):
    def test_upgrade_after_seek_and_wake(self):
        path = Path(__file__).resolve().parents[2] / 'golden/shared-media-library.json'
        example = json.loads(path.read_text())
        pref = example['playbackPreference']
        offers = {offer['representation']: offer for offer in example['offers']}
        grants = {grant['id']: grant for grant in example['grants']}
        self.assertEqual(offers[pref['startWith']]['state'], 'ready')
        archive = offers[pref['upgradeWhenReady']]
        observation = example['handoffObservation']
        target_grant = grants[observation['targetGrantId']]
        handoff = dict(
            authorized=grant_is_active(
                target_grant, example['share']['principalScope'], 'playback.read',
                '2026-12-07T12:05:01.420Z',
            ),
            seek_generation=observation['seekGeneration'],
            prepared_generation=observation['preparedGeneration'],
            pause_ms=observation['pauseMs'],
            same_session=observation['sessionId'] == example['playbackObservation']['sessionId'],
            current_grant_active=True,
            target_grant_id=observation['targetGrantId'],
            position_ms=observation['positionMs'],
            target_position_ms=observation['targetPositionMs'],
            required_tracks_preserved=set(pref['requiredAudioTrackIds']).issubset(
                set(archive['audioTrackIds'])
            ) and set(pref['requiredSubtitleTrackIds']).issubset(
                set(archive['subtitleTrackIds'])
            ),
        )
        self.assertFalse(can_switch(pref, archive, **handoff))
        ready = dict(archive, state='ready')
        self.assertEqual(observation['result'], 'committed')
        self.assertTrue(can_switch(pref, ready, **handoff))
        for change in [
            dict(prepared_generation=1), dict(authorized=False),
            dict(pause_ms=pref['maxInterruptionMs'] + 1),
            dict(same_session=False), dict(current_grant_active=False),
            dict(target_grant_id='grant:other-viewer'),
            dict(target_position_ms=observation['positionMs'] + 1),
            dict(required_tracks_preserved=False),
        ]:
            self.assertFalse(can_switch(pref, ready, **(handoff | change)))
        self.assertFalse(can_switch(pref, dict(ready, edition='other-cut'), **handoff))

    def test_shared_cache_readback_capacity_grants_startup_and_eviction(self):
        path = Path(__file__).resolve().parents[2] / 'golden/shared-media-library.json'
        example = json.loads(path.read_text())
        cache = example['cache']
        capacity = cache['capacity']
        entry = cache['residentEntry']
        offers = {offer['representation']: offer for offer in example['offers']}

        self.assertTrue(example['share']['mediaByteCacheAllowed'])
        self.assertEqual(example['share']['offlineGrantId'], 'grant:family:offline-catalog')
        self.assertEqual(entry['grantId'], offers[entry['representation']]['grantId'])
        self.assertEqual(entry['edition'], offers[entry['representation']]['edition'])
        self.assertEqual(entry['residency'], 'readback-verified')
        grants = {grant['id']: grant for grant in example['grants']}
        self.assertTrue(grant_is_active(
            grants[example['share']['offlineGrantId']],
            example['share']['principalScope'], 'offline.catalog', entry['observedAt'],
        ))
        self.assertTrue(grant_is_active(
            grants[entry['grantId']], example['share']['principalScope'],
            'cache.read', entry['observedAt'],
        ))
        payload = entry['payload'].encode()
        self.assertEqual(len(payload), entry['sizeBytes'])
        self.assertEqual(hashlib.sha256(payload).hexdigest(), entry['sha256'])
        self.assertEqual(
            capacity['usedBytes'] + capacity['reservedBytes'] + capacity['freeBytes'],
            capacity['capacityBytes'],
        )
        self.assertLessEqual(
            capacity['usedBytes'] + capacity['reservedBytes'],
            capacity['capacityBytes'] - capacity['minimumFreeBytes'],
        )

        with tempfile.TemporaryDirectory() as temporary:
            resident_path = Path(temporary) / entry['relativePath']
            resident_path.parent.mkdir(parents=True)
            resident_path.write_bytes(payload)
            actual = resident_path.read_bytes()
            self.assertEqual(len(actual), entry['sizeBytes'])
            self.assertEqual(hashlib.sha256(actual).hexdigest(), entry['sha256'])

            eviction = cache['evictionTrace']
            self.assertEqual(eviction[0]['result'], 'deferred')
            self.assertEqual(eviction[0]['activeReaders'], 1)
            with resident_path.open('rb') as active_reader:
                self.assertEqual(active_reader.read(), payload)
                self.assertTrue(resident_path.exists())

            self.assertEqual(eviction[1]['result'], 'committed')
            self.assertEqual(eviction[1]['activeReaders'], 0)
            completed = eviction[2]
            self.assertEqual(completed['result'], 'completed')
            self.assertTrue(completed['offerWithdrawn'])
            resident_path.unlink()
            self.assertFalse(resident_path.exists())
            self.assertEqual(completed['capacityReleasedBytes'], entry['sizeBytes'])
            self.assertEqual(capacity['usedBytes'] - completed['capacityReleasedBytes'], 0)

        playback = example['playbackObservation']
        started_at = datetime.fromisoformat(playback['requestedAt'].replace('Z', '+00:00'))
        first_frame = datetime.fromisoformat(playback['firstFrameAt'].replace('Z', '+00:00'))
        self.assertEqual((first_frame - started_at).total_seconds() * 1000,
                         playback['observedStartupMs'])
        activation = example['activationObservation']
        activation_requested = datetime.fromisoformat(
            activation['requestedAt'].replace('Z', '+00:00')
        )
        ready_at = datetime.fromisoformat(activation['readyAt'].replace('Z', '+00:00'))
        self.assertEqual((ready_at - activation_requested).total_seconds() * 1000,
                         activation['observedStartupMs'])
        target = example['playbackPreference']['upgradeWhenReady']
        self.assertEqual(offers[target]['state'], 'activatable')
        self.assertGreaterEqual(activation['observedStartupMs'],
                                activation['estimatedSecondsToFirstBytes'] * 1000)
