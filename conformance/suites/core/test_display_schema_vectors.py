# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import re
import unittest

from jsonschema import Draft202012Validator


SPEC = Path(__file__).resolve().parents[3] / 'spec'


def display_schema(name, component=None):
    schema = json.loads((SPEC / f'schemas/display/{name}.schema.json').read_text())
    if component:
        schema = {'$defs': schema['$defs'], '$ref': f'#/$defs/{component}'}
    return Draft202012Validator(schema)


class DisplaySchemaVectors(unittest.TestCase):
    def test_published_manifest_example(self):
        source = (SPEC / 'prose/display-platform/publishing.md').read_text()
        example, = re.findall(r'```json\n(\{.*?\})\n```', source.split('## Example manifest', 1)[1], re.S)
        display_schema('asset-pack-v1').validate(json.loads(example))

    def test_executable_assets_require_a_sandbox(self):
        asset = {'id': 'script', 'path': 'test.js', 'mime': 'text/javascript',
                 'sha256': 'a' * 64, 'kind': 'image', 'executable': True}
        for name, component in [('asset-pack-v1', 'AssetRef'), ('source-v1', 'AssetRef'),
                                ('font-v1', 'FontAssetRef'), ('ir-v1', 'AssetRef'),
                                ('ir-v1', 'FontAssetRef')]:
            with self.subTest(name=name):
                validator = display_schema(name, component)
                validator.validate(asset | {'sandbox': 'iframe'})
                for value, keyword, path in [(asset, 'required', []),
                                              (asset | {'sandbox': 'none'}, 'enum', ['sandbox'])]:
                    errors = list(validator.iter_errors(value))
                    self.assertEqual([(e.validator, list(e.path)) for e in errors], [(keyword, path)])
                script = {k: v for k, v in (asset | {'kind': 'script'}).items() if k != 'executable'}
                validator.validate(script | {'sandbox': 'wasm'})
                for value, keyword, path in [(script, 'required', []),
                                              (script | {'sandbox': 'none'}, 'enum', ['sandbox'])]:
                    errors = list(validator.iter_errors(value))
                    self.assertEqual([(e.validator, list(e.path)) for e in errors], [(keyword, path)])

    def test_union_cannot_accept_a_script_under_another_document_type(self):
        script = {'id': 'script', 'path': 'x.js', 'mime': 'text/javascript', 'sha256': 'a' * 64,
                  'kind': 'script', 'sandbox': 'none'}
        font = script | {'target': 'lvgl', 'formats': ['ttf']}
        pack = {'id': 'scripts', 'type': 'widget_pack', 'name': 'Scripts', 'version': '1.0',
                'schema': 'org.ozma.display/1', 'license': 'MIT', 'assets': [script], 'mode': 'full'}
        source = {'format': 'svg', 'source_hash': 'a' * 64, 'source_format': 'svg', 'lossless': True,
                  'original': script}
        for name, document, field in [('font-v1', font, None), ('asset-pack-v1', pack, 'assets'),
                                      ('source-v1', source, 'original')]:
            with self.subTest(name=name):
                validator = display_schema(name)
                errors = list(validator.iter_errors(document))
                self.assertIn(('enum', 'sandbox'),
                              [(error.validator, error.path[-1]) for error in errors if error.path])
                valid = script | {'sandbox': 'iframe'}
                validator.validate(document | ({field: [valid] if field == 'assets' else valid}
                                               if field else valid))

    def test_display_profiles(self):
        vectors = [
            ('application-graph-v1', None, {'schema': 'org.ozma.application-graph/1', 'revision': 0,
                                            'nodes': [{'id': 'editor', 'kind': 'application', 'name': 'Editor'}]},
             'nodes', [], 'minItems', ['nodes']),
            ('physical-scene-v1', None, {'viewport': {'x': 0, 'y': 0, 'width': 800, 'height': 600},
                                         'nodes': []}, 'viewport', {'x': 0, 'y': 0, 'width': -1, 'height': 600},
             'minimum', ['viewport', 'width']),
            ('remote-ui-ir-v2', 'RemoteIrNode', {'id': 'heading', 'kind': 'text'}, 'id', 42, 'type', ['id']),
            ('report-v1', None, {'direction': 'export', 'source_format': 'svg', 'target_format': 'png',
                                 'translator': 'sample', 'translator_version': '1', 'fidelity': 'visual_only'},
             'fidelity', 'unknown', 'enum', ['fidelity']),
            ('source-v1', 'SourceCaptureReport', {'source_format': 'svg', 'source_hash': 'a' * 64,
                                                   'lossless': True}, 'lossless', False, 'const', ['lossless']),
            ('vibe-v1', 'CoherenceReport', {'score': 0.5}, 'score', 100, 'maximum', ['score']),
            ('font-v1', 'FontIntent', {'role': 'code', 'classification': 'mono'},
             'role', 'invented', 'enum', ['role']),
        ]
        for name, component, good, field, bad, keyword, path in vectors:
            with self.subTest(name=name):
                validator = display_schema(name, component)
                validator.validate(good)
                errors = list(validator.iter_errors(good | {field: bad}))
                self.assertIn((keyword, path), [(e.validator, list(e.path)) for e in errors])
