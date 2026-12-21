import tempfile
import unittest
from pathlib import Path

from ozma_sdk.ozmaqueue import OzmaQueue
from ozma_sdk.ozmaqueue_schedule import OzmaQueueSchedule


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "q.db")
        self.now = 100
        self.q = OzmaQueue(self.path, clock=lambda: self.now)
        self.s = OzmaQueueSchedule(self.q)

    def tearDown(self):
        self.tmp.cleanup()

    def test_restart_and_occurrence_identity(self):
        self.s.create("daily", "c", b"x", 10, start_ns=100)
        self.assertEqual(self.s.tick(), 1)
        self.now = 100
        self.s = OzmaQueueSchedule(OzmaQueue(self.path, clock=lambda: self.now))
        self.assertEqual(self.s.tick(), 0)

    def test_missed_overlap_pause_cancel(self):
        self.s.create("s", "c", b"x", 10, start_ns=95, grace_ns=0)
        self.assertEqual(self.s.tick(), 0)
        self.s.create("ok", "d", b"x", 10, start_ns=100)
        self.s.pause("ok")
        self.assertEqual(self.s.tick(), 0)
        self.s.resume("ok")
        self.assertEqual(self.s.tick(), 1)
        self.s.cancel("ok")
        self.now = 110
        self.assertEqual(self.s.tick(), 0)

    def test_single_flight_after_skipped_intervals(self):
        self.s.create("s", "c", b"x", 10, start_ns=100)
        self.assertEqual(self.s.tick(), 1)
        self.now = 200
        self.assertEqual(self.s.tick(), 0)
        with self.q._tx() as db:
            self.assertEqual(
                db.execute(
                    "SELECT tick FROM ozma_schedule_ticks WHERE schedule_id=?", ("s",)
                ).fetchone()[0],
                0,
            )
        self.assertEqual(self.q.counts("c").get("ready"), 1)

    def test_concurrent_ticks(self):
        self.s.create("s", "c", b"x", 10, start_ns=100)
        self.assertEqual(self.s.tick(), 1)
        self.assertEqual(self.s.tick(), 0)


if __name__ == "__main__":
    unittest.main()
