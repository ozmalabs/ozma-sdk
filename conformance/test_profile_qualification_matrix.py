import hashlib
import json
import re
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
    source = matrix.get("source")
    if not isinstance(source, dict):
        raise ValueError("source must be an object")
    if (not isinstance(source.get("repository"), str) or not source["repository"].strip()
            or not isinstance(source.get("commit_status"), str) or not source["commit_status"].strip()):
        raise ValueError("source repository/status must be nonblank strings")
    if not isinstance(source.get("commit"), str) or not re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", source["commit"]):
        raise ValueError("source commit must be a full 40- or 64-digit hexadecimal object ID")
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
        if provider["status"] == "evidenced" and not _has_evidence(provider["evidence"]):
            if row["qualification"].get("native") == "pass":
                raise ValueError(f"{row['profile']}: native pass requires nonempty provider evidence")
            raise ValueError(f"{row['profile']}: evidenced provider requires nonempty evidence")
        qualification = row["qualification"]
        if set(qualification) != {"schema", "fixture", "native", "fault"} or any(v not in VERDICTS for v in qualification.values()):
            raise ValueError(f"{row['profile']}: qualification must separate valid schema/fixture/native/fault verdicts")
        if qualification["native"] == "pass":
            if provider["status"] != "evidenced":
                raise ValueError(f"{row['profile']}: native pass requires provider evidence")
        if qualification["schema"] == "pass" and row["schema"]["path"] is None:
            raise ValueError(f"{row['profile']}: schema pass requires schema path")
        if qualification["fixture"] == "pass" and row["fixture"]["path"] is None:
            raise ValueError(f"{row['profile']}: fixture pass requires fixture path")
        for evidence in row["evidence"]:
            if not isinstance(evidence, dict):
                raise ValueError(f"{row['profile']}: evidence record must be an object")
            for field in ("command", "result", "observed_at_utc", "environment", "evidence_scope"):
                value = evidence.get(field)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{row['profile']}: evidence {field} must be a nonblank string")
        if qualification["fault"] == "pass" and not row["evidence"]:
            raise ValueError(f"{row['profile']}: fault pass requires row evidence")
        for field in ("skip_reason", "expires"):
            if not isinstance(row[field], str) or not row[field].strip():
                raise ValueError(f"{row['profile']}: {field} must be a nonblank string, including explicit unknown")
        identities = row["identities"]
        identity_kinds = {"correlation", "trace", "receipt", "replay"}
        if not isinstance(identities, dict) or set(identities) != identity_kinds:
            raise ValueError(f"{row['profile']}: identity kinds must remain distinct")
        names = []
        for kind, value in identities.items():
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{row['profile']}: identity {kind} must be null or a nonblank string")
            # The seed uses this placeholder for several absent identities.
            if value.strip() != "not exercised":
                names.append(value.strip())
        if len(names) != len(set(names)):
            raise ValueError(f"{row['profile']}: identity field names must be distinct")


class ProfileQualificationMatrixTest(unittest.TestCase):
    def test_seed_matrix_has_valid_fields_digests_and_explicit_verdicts(self):
        matrix = json.loads(MATRIX.read_text())
        validate(matrix)
        self.assertEqual(len(matrix["rows"]), len({r["profile"] for r in matrix["rows"]}))
        self.assertTrue(all(set(row["qualification"]) == {"schema", "fixture", "native", "fault"} for row in matrix["rows"]))

    def test_source_requires_repository_status_and_full_hex_commit(self):
        for invalid_source in (None, [], "source"):
            with self.subTest(source=invalid_source):
                matrix = json.loads(MATRIX.read_text())
                matrix["source"] = invalid_source
                with self.assertRaisesRegex(ValueError, "source must be an object"):
                    validate(matrix)

        for field in ("repository", "commit_status"):
            for value in (None, "", " \t\n", 1, {}):
                with self.subTest(field=field, value=value):
                    matrix = json.loads(MATRIX.read_text())
                    matrix["source"][field] = value
                    with self.assertRaisesRegex(ValueError, "source repository/status must be nonblank strings"):
                        validate(matrix)

        for commit in (None, 1, "", "a" * 39, "a" * 41, "g" * 40, "a" * 63, "a" * 65):
            with self.subTest(commit=commit):
                matrix = json.loads(MATRIX.read_text())
                matrix["source"]["commit"] = commit
                with self.assertRaisesRegex(ValueError, "full 40- or 64-digit hexadecimal"):
                    validate(matrix)

        for commit in ("a" * 40, "A" * 40, "b" * 64):
            with self.subTest(valid_commit=commit):
                matrix = json.loads(MATRIX.read_text())
                matrix["source"]["commit"] = commit
                validate(matrix)

    def test_skip_reason_and_expiry_require_nonblank_strings(self):
        for field in ("skip_reason", "expires"):
            for mode, value in (("missing", None), ("null", None), ("blank", ""),
                                ("whitespace", " \t\n"), ("integer", 1), ("boolean", False),
                                ("object", {})):
                with self.subTest(field=field, mode=mode):
                    matrix = json.loads(MATRIX.read_text())
                    row = matrix["rows"][0]
                    if mode == "missing":
                        del row[field]
                        with self.assertRaisesRegex(ValueError, "missing fields"):
                            validate(matrix)
                    else:
                        row[field] = value
                        with self.assertRaisesRegex(ValueError, f"{field} must be a nonblank string"):
                            validate(matrix)

    def test_explicit_unknown_skip_reason_and_expiry_remain_valid(self):
        matrix = json.loads(MATRIX.read_text())
        row = matrix["rows"][0]
        row["skip_reason"] = "unknown"
        row["expires"] = "unknown"
        validate(matrix)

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

    def test_evidenced_provider_requires_evidence_independent_of_native_verdict(self):
        for evidence in (None, "", " \t", [], {}, False, 0):
            with self.subTest(evidence=evidence):
                matrix = json.loads(MATRIX.read_text())
                row = matrix["rows"][0]
                row["provider"] = {"status": "evidenced", "evidence": evidence}
                self.assertNotEqual(row["qualification"]["native"], "pass")
                with self.assertRaisesRegex(ValueError, "evidenced provider requires nonempty evidence"):
                    validate(matrix)

    def test_fault_pass_requires_nonempty_row_evidence(self):
        matrix = json.loads(MATRIX.read_text())
        row = matrix["rows"][0]
        row["evidence"] = []
        row["qualification"] = dict(row["qualification"], fault="pass")
        with self.assertRaisesRegex(ValueError, "fault pass requires row evidence"):
            validate(matrix)

        matrix = json.loads(MATRIX.read_text())
        row = matrix["rows"][0]
        row["qualification"] = dict(row["qualification"], fault="pass")
        validate(matrix)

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

    def test_evidence_required_fields_reject_blank_and_nonstring_values(self):
        required = ("command", "result", "observed_at_utc", "environment", "evidence_scope")
        for field in required:
            for value in (None, "", " \t\n", 0, False, {}):
                with self.subTest(field=field, value=value):
                    matrix = json.loads(MATRIX.read_text())
                    row = next(item for item in matrix["rows"] if item["evidence"])
                    record = dict(row["evidence"][0])
                    record[field] = value
                    row["evidence"] = [record]
                    with self.assertRaisesRegex(ValueError, f"evidence {field} must be a nonblank string"):
                        validate(matrix)

    def test_evidence_records_must_be_objects(self):
        for record in (None, "command", 1, True, [], ["command"]):
            with self.subTest(record=record):
                matrix = json.loads(MATRIX.read_text())
                row = next(item for item in matrix["rows"] if item["evidence"])
                row["evidence"] = [record]
                with self.assertRaisesRegex(ValueError, "evidence record must be an object"):
                    validate(matrix)

    def test_explicit_unknown_evidence_strings_remain_valid(self):
        matrix = json.loads(MATRIX.read_text())
        row = next(item for item in matrix["rows"] if item["evidence"])
        row["evidence"] = [{field: "unknown" for field in (
            "command", "result", "observed_at_utc", "environment", "evidence_scope") }]
        validate(matrix)

    def test_identity_object_requires_exact_kinds_and_valid_values(self):
        for identities in (
            None,
            [],
            {"correlation": None, "trace": None, "receipt": None},
            {"correlation": None, "trace": None, "receipt": None, "replay": None, "extra": None},
        ):
            with self.subTest(identities=identities):
                matrix = json.loads(MATRIX.read_text())
                matrix["rows"][0]["identities"] = identities
                with self.assertRaisesRegex(ValueError, "identity kinds"):
                    validate(matrix)

        for value in ("", " \t", 0, False, [], {}):
            with self.subTest(identity_value=value):
                matrix = json.loads(MATRIX.read_text())
                matrix["rows"][0]["identities"]["correlation"] = value
                with self.assertRaisesRegex(ValueError, "identity correlation must be null or a nonblank string"):
                    validate(matrix)

    def test_identity_names_are_distinct_and_nulls_can_repeat(self):
        matrix = json.loads(MATRIX.read_text())
        row = matrix["rows"][0]
        for name in ("request_id", "request-id", "request.id", "_id"):
            with self.subTest(name=name):
                row["identities"] = {"correlation": name, "trace": name,
                                     "receipt": None, "replay": None}
                with self.assertRaisesRegex(ValueError, "identity field names must be distinct"):
                    validate(matrix)

        row["identities"] = {"correlation": None, "trace": None, "receipt": None, "replay": None}
        validate(matrix)

    def test_repeated_descriptive_identity_annotations_are_not_field_name_collisions(self):
        matrix = json.loads(MATRIX.read_text())
        row = matrix["rows"][0]
        row["identities"] = {"correlation": "not exercised", "trace": None,
                             "receipt": "not exercised", "replay": None}
        validate(matrix)


if __name__ == "__main__":
    unittest.main()
