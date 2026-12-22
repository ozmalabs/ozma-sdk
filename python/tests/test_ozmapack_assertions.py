# SPDX-License-Identifier: MIT
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ozma_sdk.ozmapack_assertions import verify_snap_assertions


class AssertionVerifierTests(unittest.TestCase):
    def test_missing_helper_fails_closed(self):
        with TemporaryDirectory() as directory:
            snap = Path(directory) / "test.snap"
            bundle = Path(directory) / "assertions"
            snap.write_bytes(b"not a snap")
            bundle.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                verify_snap_assertions(snap, bundle, expected_name="bare", expected_snap_id="fixture", helper=Path(directory) / "missing")

    def test_missing_input_fails_closed(self):
        with self.assertRaises(ValueError):
            verify_snap_assertions("missing.snap", "missing.assertions", expected_name="bare", expected_snap_id="fixture", helper="/bin/false")


if __name__ == "__main__":
    unittest.main()
