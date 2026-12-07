# SPDX-License-Identifier: MIT
"""Reference case: videos in one snapshot, excluding members of an album."""
import unittest


def search(snapshot, can_query_membership, lookup, *, enumeration_complete):
    if not can_query_membership:
        return {'status': 'denied'}
    hits = []
    complete = enumeration_complete
    for revision in snapshot:
        member = lookup(revision)
        if member is None:
            complete = False
        elif member is False:
            hits.append(revision)
    return {'hits': hits, 'complete': complete}


class StorageQuery(unittest.TestCase):
    def test_unavailable_partial_and_complete(self):
        snapshot = ['video@1', 'video@2']
        for membership, expected in [
            ({}, {'hits': [], 'complete': False}),
            ({'video@1': False}, {'hits': ['video@1'], 'complete': False}),
            ({'video@1': False, 'video@2': True}, {'hits': ['video@1'], 'complete': True}),
        ]:
            with self.subTest(membership=membership):
                self.assertEqual(search(snapshot, True, membership.get, enumeration_complete=True), expected)

    def test_verified_hits_do_not_complete_a_partial_enumeration(self):
        for snapshot in ([], ['video@1']):
            self.assertEqual(search(snapshot, True, lambda _: False, enumeration_complete=False),
                             {'hits': snapshot, 'complete': False})

    def test_denied_predicate_never_queries_provider(self):
        self.assertEqual(search(['video@1'], False, self.fail, enumeration_complete=True), {'status': 'denied'})
