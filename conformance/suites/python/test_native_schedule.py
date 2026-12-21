import json
import os
import subprocess
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path

from ozma_sdk.ozmaqueue import OzmaQueue
from ozma_sdk.ozmaqueue_schedule import OzmaQueueSchedule


BINARY = os.environ.get("OZMA_NATIVE_SCHEDULE")


@unittest.skipUnless(BINARY, "OZMA_NATIVE_SCHEDULE binary is not configured")
class NativeScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.tmp.name) / "schedule.db")
        self.assertEqual(self._invoke("", init=True)["status"], 200)
        self.now = time.time_ns() - 1_000_000_000
        self.queue = OzmaQueue(self.path)
        self.schedule = OzmaQueueSchedule(self.queue)

    def tearDown(self):
        self.tmp.cleanup()

    def _invoke(self, operation, args=None, init=False):
        command = [BINARY, self.path]
        if init:
            command.append("--init")
            payload = ""
        else:
            payload = json.dumps({"operation": operation, "args": args or {}})
        result = subprocess.run(command, input=payload, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        response = json.loads(result.stdout) if result.stdout.strip() else None
        if response is not None:
            self.assertEqual(response["status"], 200)
        return response

    def _create(self, schedule_id, **kwargs):
        args = {
            "id": schedule_id,
            "channel": "native",
            "body": list(b"x"),
            "interval_ns": 86400_000_000_000,
        }
        args.update(kwargs)
        return args

    def test_unicode_occurrence_identity_is_shared(self):
        sid = "日程-🦊"
        self._invoke("create", self._create(sid))
        self.assertEqual(self.schedule.tick(), 1)
        result = self._invoke("tick", {})
        self.assertEqual(result["body"]["enqueued"], 0)
        occurrence = OzmaQueueSchedule.occurrence_id(sid, 0)
        self.assertEqual(
            occurrence,
            "schedule-" + __import__("hashlib").sha256(sid.encode()).hexdigest() + "-0",
        )
        self.assertEqual(self.queue.counts("native").get("ready"), 1)
        self.assertEqual(self.queue.claim("native").message_id, occurrence)

    def test_python_created_schedule_native_pause_resume(self):
        sid = "python-created"
        self.schedule.create(sid, "native", b"x", 86400_000_000_000, start_ns=self.now)
        self._invoke("pause", {"id": sid})
        self.assertEqual(self._invoke("tick", {})["body"]["enqueued"], 0)
        self._invoke("resume", {"id": sid})
        self.assertEqual(self._invoke("tick", {})["body"]["enqueued"], 1)
        self.assertEqual(self.schedule.tick(), 0)
        self.assertEqual(self.queue.counts("native").get("ready"), 1)
        self.assertEqual(
            self.queue.claim("native").message_id,
            OzmaQueueSchedule.occurrence_id(sid, 0),
        )

    def test_concurrent_python_and_native_ticks(self):
        for i in range(20):
            self.schedule.create(
                "c%02d" % i, "native", b"x", 86400_000_000_000, start_ns=self.now
            )
        with ExitStack() as stack:
            processes = [
                stack.enter_context(subprocess.Popen(
                    [BINARY, self.path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
                ))
                for _ in range(4)
            ]
            for p in processes:
                p.stdin.write(json.dumps({"operation": "tick", "args": {}}))
                p.stdin.close()
            python_count = self.schedule.tick()
            native_count = 0
            for p in processes:
                self.assertEqual(p.wait(timeout=5), 0)
                response = json.load(p.stdout)
                self.assertEqual(response['status'], 200)
                native_count += response["body"]["enqueued"]
        self.assertEqual(python_count + native_count, 20)
        self.assertEqual(self.queue.counts("native").get("ready"), 20)

    def test_missed_grace_and_occurrence_hash(self):
        sid = "missed-日"
        interval = 86400_000_000_000
        anchor = self.now - 2 * interval - 3_600_000_000_000
        self.schedule.create(sid, "native", b"x", interval, start_ns=anchor, grace_ns=0)
        result = self._invoke("tick", {})
        self.assertEqual(result["body"]["enqueued"], 0)
        self.assertEqual(result["body"]["skipped"], 1)
        self.assertEqual(
            OzmaQueueSchedule.occurrence_id(sid, 0),
            "schedule-"
            + __import__("hashlib").sha256(sid.encode("utf8")).hexdigest()
            + "-0",
        )


if __name__ == "__main__":
    unittest.main()
