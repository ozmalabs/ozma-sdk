import json
import unittest

from ozma_sdk import inference_routing as routing


class Routing(unittest.TestCase):
    def test_catalog(self):
        row = dict(id='chat', label='Chat', model='local/chat')
        raw = json.dumps(dict(schema=routing.SCHEMA, profiles=[row])).encode()
        item = routing.profiles(raw)['chat']
        self.assertEqual(item['revision'], routing.validate_profile(dict(row, label='New'))['revision'])
        for invalid in [raw.replace(b'"chat"', b'"chat", "id":"other"'), raw + b' ' * 32768,
                        json.dumps(dict(schema=routing.SCHEMA, profiles=[row, row])).encode()]:
            with self.assertRaises(ValueError):
                routing.profiles(invalid)

    def test_selection(self):
        config = routing.setup(default='local/chat', roles={'worker': 'local/code'}, routes={'design': 'other/plan'})
        rev = config['revision']
        self.assertEqual(routing.resolve(config, 'planner', revision=rev, route='design')['model'], 'other/plan')
        self.assertEqual(routing.resolve(config, 'worker', revision=rev)['model'], 'local/code')
        self.assertEqual(routing.resolve(config, 'reviewer', revision=rev)['model'], 'local/chat')
        for role, args in [('worker', {'route': 'design'}), ('planner', {'route': 'unknown'}),
                           ('other', {}), ('planner', {'available': []})]:
            with self.assertRaises(ValueError):
                routing.resolve(config, role, revision=rev, **args)
        config['routes']['design'] = 'other/new'
        with self.assertRaises(ValueError):
            routing.resolve(config, 'planner', revision=rev)
