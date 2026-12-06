# SPDX-License-Identifier: MIT
import re
import unittest
from pathlib import Path


class ReferenceLinks(unittest.TestCase):
    def test_local_heading_links(self):
        prose = Path(__file__).resolve().parents[3] / 'spec/prose'
        for folder in ('core', 'profiles'):
            for source in (prose / folder).glob('*.md'):
                for path, fragment in re.findall(r'\]\(([^(): #]*)#([^() ]+)\)', source.read_text()):
                    target = source.parent / path if path else source
                    headings = re.findall(r'^#{1,6} (.+)$', target.read_text(), re.MULTILINE)
                    anchors = {re.sub(r'[^\w -]', '', h.lower()).replace(' ', '-') for h in headings}
                    self.assertIn(fragment, anchors, f'{source.name}: {path}#{fragment}')
