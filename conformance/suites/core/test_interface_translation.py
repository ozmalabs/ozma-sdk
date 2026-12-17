# SPDX-License-Identifier: MIT
import sys
import unittest
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools"))
from interface_translation import Unsupported, import_html, import_qt

HTML = (Path(__file__).resolve().parents[2] / "fixtures/interface-translation/level.html").read_bytes()
QT = (Path(__file__).resolve().parents[2] / "fixtures/interface-translation/level.ui").read_bytes()


class _Counter(HTMLParser):
    def __init__(self):
        super().__init__()
        self.labels = []
        self.inputs = []
        self.inside = False
    def handle_starttag(self, tag, attrs):
        self.inside = tag == "label"
        if tag == "input": self.inputs.append(dict(attrs))
    def handle_endtag(self, tag):
        if tag == "label": self.inside = False
    def handle_data(self, data):
        if self.inside: self.labels.append(data)


class InterfaceTranslation(unittest.TestCase):
    def test_html_unchanged_bytes_and_edited_output_independently_parses(self):
        form = import_html(HTML)
        self.assertEqual(form.export(), HTML)
        self.assertEqual((form.label, form.minimum, form.maximum, form.disabled), ("Level", "1", "9", False))
        form.edit(label="Output & <safe>", minimum="2", maximum="8", disabled=True)
        result = form.export()
        parser = _Counter(); parser.feed(result.decode())
        self.assertEqual("".join(parser.labels), "Output & <safe>")
        self.assertEqual(parser.inputs, [{"id": "level", "type": "number", "min": "2", "max": "8", "disabled": ""}])
        self.assertEqual(import_html(result).label, "Output & <safe>")

    def test_qt_unchanged_bytes_and_edited_output_independently_parses(self):
        form = import_qt(QT)
        self.assertEqual(form.export(), QT)
        form.edit(label="Output & <safe>", minimum="2", maximum="8", disabled=True)
        result = form.export()
        root = ET.fromstring(result)
        label = root.find(".//widget[@class='QLabel']/property[@name='text']/string")
        spin = root.find(".//widget[@class='QSpinBox']")
        self.assertEqual(label.text, "Output & <safe>")
        self.assertEqual(spin.findtext("property[@name='minimum']/number"), "2")
        self.assertEqual(spin.findtext("property[@name='maximum']/number"), "8")
        self.assertEqual(spin.findtext("property[@name='enabled']/bool"), "false")
        self.assertEqual(import_qt(result).label, "Output & <safe>")

    def test_qt_opaque_extension_survives_edit(self):
        extended = QT.replace(b"<resources/>", b'<resources/><vendor-extension token="opaque"><payload>keep</payload></vendor-extension>')
        form = import_qt(extended)
        form.edit(label="Changed")
        output = form.export()
        root = ET.fromstring(output)
        extension = root.find("vendor-extension")
        self.assertIsNotNone(extension)
        self.assertEqual(extension.get("token"), "opaque")
        self.assertEqual(extension.findtext("payload"), "keep")
        with self.assertRaises(Unsupported):
            import_qt(QT.replace(b"<connections/>", b"<connections><connection/></connections>"))

    def test_active_or_unbound_content_is_refused(self):
        with self.assertRaises(Unsupported):
            import_html(b'<form><script>alert(1)</script><label>x</label><input type="number"></form>')
        with self.assertRaises(Unsupported):
            import_html(b'<form><label onclick="run()">x</label><input type="number"></form>')
        with self.assertRaises(Unsupported):
            import_html(b'<form><label for="x">x</label><input id="x" type="number" onclick="run()"></form>')
        form = import_html(b'<form><label for="x">x</label><input id="x" type="number"></form>')
        with self.assertRaises(Unsupported):
            form.edit(on_click="run")
        with self.assertRaises(Unsupported):
            import_html(b'<form><label for="first">Level</label><input id="first" type="number"><input id="second" type="number"></form>')
        with self.assertRaises(Unsupported):
            import_html(b'<label for="level">Level</label><form><input id="level" type="number"></form>')
        with self.assertRaises(Unsupported):
            import_html(b'<form><label for="level">Level</label><input id="level" type="number"></form><form></form>')
        with self.assertRaises(Unsupported):
            import_html(b'<form><label for="level">Level</label><input id="level" type="number" min="9" max="1"></form>')
        active_qt = QT.replace(b"<resources/>", b"<resources/><connections><connection><sender>level</sender><signal>valueChanged(int)</signal><receiver>Form</receiver><slot>accept()</slot></connection></connections>")
        with self.assertRaises(Unsupported):
            import_qt(active_qt)
    def test_unsafe_numeric_edit_is_refused(self):
        form = import_html(HTML)
        form.edit(minimum='1" onclick="run()')
        with self.assertRaises(Unsupported):
            form.export()
        inverted = import_html(HTML)
        inverted.edit(minimum="10", maximum="2")
        with self.assertRaises(Unsupported):
            inverted.export()
