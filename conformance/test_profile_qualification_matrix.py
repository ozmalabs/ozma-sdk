import hashlib
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "conformance/golden/profile-qualification-matrix-q1.json"
VERDICTS = {"pass", "fail", "not_run", "unknown", "not_applicable"}
ROW_FIELDS = {
    "profile", "owner", "maturity", "dependencies", "supported_operations", "equality", "language",
    "schema", "prose", "fixture", "provider", "qualification", "evidence", "skip_reason", "expires", "identities",
}


def _has_evidence(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return any(_has_evidence(item) for item in value)
    if isinstance(value, dict):
        return any(_has_evidence(item) for item in value.values())
    return False


def validate(matrix):
    if matrix.get("suite") != "org.ozma.profile-qualification-matrix/1" or matrix.get("revision") != "Q1":
        raise ValueError("unexpected matrix identity")
    if matrix.get("verdicts") != sorted(VERDICTS):
        raise ValueError("verdict list must be deterministic")
    source = matrix.get("source", {})
    if not source.get("commit") or not isinstance(source.get("commit_status"), str) or not source["commit_status"].strip():
        raise ValueError("source revision/status must be explicit")
    if not isinstance(matrix.get("run_environment"), dict):
        raise ValueError("run environment is required")
    rows = matrix.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("rows must be a nonempty table")
    ids = [row.get("profile") for row in rows]
    if any(not isinstance(value, str) or not value for value in ids) or len(ids) != len(set(ids)):
        raise ValueError("profile IDs must be nonempty and unique")
    for row in rows:
        missing = ROW_FIELDS - row.keys()
        if missing:
            raise ValueError(f"{row.get('profile')}: missing fields {sorted(missing)}")
        if row["maturity"] not in {"draft", "stable", "deprecated", "unknown"}:
            raise ValueError(f"{row['profile']}: invalid maturity")
        for field in ("dependencies", "supported_operations", "evidence"):
            if not isinstance(row[field], list):
                raise ValueError(f"{row['profile']}: {field} must be a list")
        if not row["supported_operations"] or not row["equality"] or not row["language"]:
            raise ValueError(f"{row['profile']}: supported_operations/equality/language must be explicit")
        for field in ("schema", "fixture"):
            entry = row[field]
            if not isinstance(entry, dict) or "path" not in entry or "sha256" not in entry:
                raise ValueError(f"{row['profile']}: {field} path and digest are required")
            path, digest = entry["path"], entry["sha256"]
            if path is None:
                if digest is not None or row["qualification"][field] != "unknown":
                    raise ValueError(f"{row['profile']}: missing {field} must have null digest and unknown verdict")
            else:
                file = ROOT / path
                if not file.is_file():
                    raise ValueError(f"{row['profile']}: missing {field} file {path}")
                actual = hashlib.sha256(file.read_bytes()).hexdigest()
                if digest != actual:
                    raise ValueError(f"{row['profile']}: {field} sha256 mismatch")
        prose = row["prose"]
        if not isinstance(prose, dict) or prose.get("status") not in {"present", "unknown"} or "path" not in prose:
            raise ValueError(f"{row['profile']}: invalid prose declaration")
        if prose["path"] is None:
            if prose["status"] != "unknown":
                raise ValueError(f"{row['profile']}: missing prose path must be unknown")
        elif not (ROOT / prose["path"]).is_file():
            raise ValueError(f"{row['profile']}: missing prose file {prose['path']}")
        provider = row["provider"]
        if provider.get("status") not in {"unknown", "unrun", "evidenced"} or "evidence" not in provider:
            raise ValueError(f"{row['profile']}: invalid provider evidence state")
        qualification = row["qualification"]
        if set(qualification) != {"schema", "fixture", "native", "fault"} or any(v not in VERDICTS for v in qualification.values()):
            raise ValueError(f"{row['profile']}: qualification must separate valid schema/fixture/native/fault verdicts")
        if qualification["native"] == "pass":
            if provider["status"] != "evidenced":
                raise ValueError(f"{row['profile']}: native pass requires provider evidence")
            if not _has_evidence(provider["evidence"]):
                raise ValueError(f"{row['profile']}: native pass requires nonempty provider evidence")
        if qualification["schema"] == "pass" and row["schema"]["path"] is None:
            raise ValueError(f"{row['profile']}: schema pass requires schema path")
        if qualification["fixture"] == "pass" and row["fixture"]["path"] is None:
            raise ValueError(f"{row['profile']}: fixture pass requires fixture path")
        for evidence in row["evidence"]:
            if not evidence.get("command") or not evidence.get("result") or "observed_at_utc" not in evidence or not evidence.get("environment"):
                raise ValueError(f"{row['profile']}: evidence requires exact command/result/time/environment")
            if not evidence.get("evidence_scope"):
                raise ValueError(f"{row['profile']}: evidence scope is required")
        if not isinstance(row["skip_reason"], str) or not row["skip_reason"] or "expires" not in row:
            raise ValueError(f"{row['profile']}: skip reason and expiry are explicit, including unknown")
        if set(row["identities"]) != {"correlation", "trace", "receipt", "replay"}:
            raise ValueError(f"{row['profile']}: identity kinds must remain distinct")


class ProfileQualificationMatrixTest(unittest.TestCase):
    def test_seed_matrix_has_valid_fields_digests_and_explicit_verdicts(self):
        matrix = json.loads(MATRIX.read_text())
        validate(matrix)
        self.assertEqual(len(matrix["rows"]), len({r["profile"] for r in matrix["rows"]}))
        self.assertTrue(all(set(row["qualification"]) == {"schema", "fixture", "native", "fault"} for row in matrix["rows"]))

    def test_native_pass_cannot_be_claimed_without_provider_evidence(self):
        matrix = json.loads(MATRIX.read_text())
        row = dict(matrix["rows"][0])
        row["qualification"] = dict(row["qualification"], native="pass")
        with self.assertRaisesRegex(ValueError, "provider evidence"):
            validate(dict(matrix, rows=[row]))

    def test_native_pass_rejects_missing_empty_or_whitespace_provider_evidence(self):
        matrix = json.loads(MATRIX.read_text())
        for evidence in (None, "", " \t\n", [], {}, True, 1, [None, " "], {"path": "\t"}):
            with self.subTest(evidence=evidence):
                row = dict(matrix["rows"][0])
                row["provider"] = {"status": "evidenced", "evidence": evidence}
                row["qualification"] = dict(row["qualification"], native="pass")
                with self.assertRaisesRegex(ValueError, "nonempty provider evidence"):
                    validate(dict(matrix, rows=[row]))

    def test_native_pass_preserves_nonempty_provider_evidence_formats(self):
        matrix = json.loads(MATRIX.read_text())
        for evidence in (
            "provider-report.json",
            ["provider-report.json", "sha256:" + "a" * 64],
            {"path": "provider-report.json", "sha256": "a" * 64},
        ):
            with self.subTest(evidence=evidence):
                row = dict(matrix["rows"][0])
                row["provider"] = {"status": "evidenced", "evidence": evidence}
                row["qualification"] = dict(row["qualification"], native="pass")
                validate(dict(matrix, rows=[row]))

    def test_unknown_fixture_path_cannot_be_marked_pass(self):
        matrix = json.loads(MATRIX.read_text())
        row = dict(matrix["rows"][0])
        row["fixture"] = {"path": None, "sha256": None}
        with self.assertRaisesRegex(ValueError, "unknown verdict"):
            validate(dict(matrix, rows=[row]))

    def test_changed_source_digest_is_rejected(self):
        matrix = json.loads(MATRIX.read_text())
        row = dict(matrix["rows"][0])
        row["schema"] = dict(row["schema"], sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
            validate(dict(matrix, rows=[row]))

    def test_changed_fixture_digest_is_rejected_independently(self):
        matrix = json.loads(MATRIX.read_text())
        row = dict(matrix["rows"][0])
        row["fixture"] = dict(row["fixture"], sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "fixture sha256 mismatch"):
            validate(dict(matrix, rows=[row]))


if __name__ == "__main__":
    unittest.main()
