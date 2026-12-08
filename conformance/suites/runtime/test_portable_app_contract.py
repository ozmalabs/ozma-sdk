# SPDX-License-Identifier: MIT
"""Schema conformance for the draft portable app envelope."""

import json
import runpy
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


SDK = Path(__file__).resolve().parents[3]
SCHEMA = json.loads(
    (SDK / "spec/schemas/runtime/portable-app-v1.schema.json").read_text(encoding="utf-8")
)
VECTORS = json.loads(
    (SDK / "conformance/golden/portable-app-runtime-v1.json").read_text(encoding="utf-8")
)
PORTABLE = runpy.run_path(str(SDK / "tools/validate-portable-app.py"))


class PortableAppSchemaConformance(unittest.TestCase):
    def test_schema_is_valid(self):
        Draft202012Validator.check_schema(SCHEMA)

    def validate_document(self, document):
        return PORTABLE["validate"](document)

    def test_shared_vectors(self):
        for vector in VECTORS:
            with self.subTest(vector=vector["name"]):
                errors = self.validate_document(vector["document"])
                actual = "invalid" if errors else "valid"
                self.assertEqual(vector["expected"], actual, [str(error) for error in errors])

    def test_invalid_context_and_result_shapes(self):
        request = {
            "schema": "org.ozma.portable-app/1",
            "request_id": "req-1",
            "operation": "settings.get",
            "key": "theme",
            "context": {
                "app_id": "org.example.app",
                "package_digest": "sha256:" + "a" * 64,
                "instance_id": "inst-1",
                "session_id": "session-1",
                "contract_version": "1",
                "granted_capabilities": ["org.ozma.app.settings.private"],
            },
        }
        # Schema validates envelope shape. Authorization is a host semantic gate,
        # so the schema permits a well-formed context without the grant.
        request["context"]["granted_capabilities"] = []
        self.assertFalse(self.validate_document(request))
        mismatch = dict(request, operation="shell.exec")
        self.assertTrue(self.validate_document(mismatch))
        queued_with_revision = {
            "schema": "org.ozma.portable-app/1",
            "request_id": "req-1",
            "status": "accepted",
            "revision": 4,
        }
        self.assertTrue(self.validate_document(queued_with_revision))
        for status in ('accepted', 'queued'):
            result = dict(queued_with_revision, status=status, value=None)
            del result['revision']
            self.assertTrue(self.validate_document(result))
        request['context']['package_digest'] += '\n'
        self.assertTrue(self.validate_document(request))

    def test_duplicate_capability_ids_are_rejected(self):
        manifest = next(v["document"] for v in VECTORS if "duplicate capability ID" in v["name"])
        self.assertTrue(self.validate_document(manifest))

    def test_required_logging_and_uncertain_denial(self):
        manifest = next(v['document'] for v in VECTORS if 'logging' in v['document'] and v['expected'] == 'valid')
        validator = Draft202012Validator({'$defs': SCHEMA['$defs'], '$ref': '#/$defs/manifest'})
        invalid = dict(manifest)
        del invalid['logging']
        errors = list(validator.iter_errors(invalid))
        self.assertEqual([(e.validator, list(e.path)) for e in errors], [('required', [])])
        Draft202012Validator({'$defs': SCHEMA['$defs'], '$ref': '#/$defs/denial'}).validate(
            {'code': 'outcome_uncertain', 'retryable': False})

    def test_loader_rejects_duplicate_keys_and_nonfinite_numbers(self):
        from tempfile import NamedTemporaryFile

        for source, reason in (('{"a":1,"a":2}', 'duplicate JSON key'),
                               ('{"value":NaN}', 'non-finite JSON number'),
                               ('{"value":1e999}', 'finite floating-point range')):
            with self.subTest(source=source), NamedTemporaryFile(mode="w", encoding="utf-8") as f:
                f.write(source)
                f.flush()
                with self.assertRaisesRegex(ValueError, reason):
                    PORTABLE["load"](f.name)

if __name__ == "__main__":
    unittest.main()
