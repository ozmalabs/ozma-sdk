# SPDX-License-Identifier: MIT
"""Bounded, inert reader/writer for a deliberately small HTML/Qt form subset."""
from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from html import escape
import re
import xml.etree.ElementTree as ET


class Unsupported(ValueError):
    pass


@dataclass
class Form:
    label: str
    minimum: str
    maximum: str
    disabled: bool
    source: bytes
    kind: str
    edits: dict[str, str | bool]

    def edit(self, **changes):
        allowed = {"label", "minimum", "maximum", "disabled"}
        if changes.keys() - allowed:
            raise Unsupported("unsupported edit")
        self.edits.update(changes)

    def export(self) -> bytes:
        if not self.edits:
            return self.source
        if self.kind == "html":
            return _edit_html(self.source, self.edits)
        return _edit_qt(self.source, self.edits)


class _FormParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.labels = []
        self.controls = []
        self.unsafe = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if any(name.lower().startswith("on") for name in attrs):
            raise Unsupported("HTML event handlers are not task bindings")
        if tag in {"script", "iframe", "object", "embed", "base"}:
            self.unsafe = True
        if tag == "label":
            self.stack.append("label")
        if tag == "input":
            if attrs.get("type", "text") not in {"text", "number", "checkbox", "range"}:
                raise Unsupported("unsupported HTML input type")
            self.controls.append(attrs)

    def handle_endtag(self, tag):
        if tag == "label" and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if self.stack and data.strip():
            self.labels.append(data.strip())


def _decode(source: bytes) -> str:
    if len(source) > 1_000_000 or b"\x00" in source:
        raise Unsupported("source exceeds bounded inert subset")
    try:
        return source.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Unsupported("source must be UTF-8") from exc


def import_html(source: bytes) -> Form:
    parser = _FormParser()
    parser.feed(_decode(source))
    parser.close()
    if parser.unsafe or len(parser.controls) != 1 or len(parser.labels) != 1:
        raise Unsupported("requires one labelled inert input")
    control = parser.controls[0]
    if control.get("onchange") or control.get("onclick") or control.get("formaction"):
        raise Unsupported("event handlers and alternate actions are unbound")
    if control.get("type", "text") not in {"number", "range"}:
        raise Unsupported("range edits require numeric input")
    return Form(parser.labels[0], control.get("min", ""), control.get("max", ""),
                "disabled" in control, source, "html", {})


def import_qt(source: bytes) -> Form:
    text = _decode(source)
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        raise Unsupported("DTD and entity declarations are not accepted")
    try:
        root = ET.fromstring(text, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    except ET.ParseError as exc:
        raise Unsupported("invalid Qt Designer XML") from exc
    if root.tag != "ui" or root.get("version") not in {"4.0", "4.1"}:
        raise Unsupported("unsupported Qt Designer version")
    if root.findall(".//connections/connection"):
        raise Unsupported("Qt signal connections are not task bindings")
    widgets = root.findall(".//widget[@class='QSpinBox']")
    if len(widgets) != 1:
        raise Unsupported("requires exactly one QSpinBox")
    widget = widgets[0]
    name = widget.get("name")
    if not name:
        raise Unsupported("unnamed Qt widget")
    parent = widget.getparent() if hasattr(widget, "getparent") else None
    labels = [e for e in root.findall(".//widget[@class='QLabel']")
              if e.findtext("property[@name='buddy']/cstring") == name]
    if len(labels) != 1:
        raise Unsupported("requires one buddy QLabel")
    return Form(labels[0].findtext("property[@name='text']/string", default=""),
                widget.findtext("property[@name='minimum']/number", default="0"),
                widget.findtext("property[@name='maximum']/number", default="99"),
                widget.findtext("property[@name='enabled']/bool", default="true") == "false",
                source, "qt", {})


def _escape_xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _edit_qt(source: bytes, edits: dict[str, str | bool]) -> bytes:
    text = _decode(source)
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.I):
        raise Unsupported("DTD and entity declarations are not accepted")
    try:
        root = ET.fromstring(text, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
    except ET.ParseError as exc:
        raise Unsupported("invalid Qt Designer XML") from exc
    widgets = root.findall(".//widget[@class='QSpinBox']")
    if len(widgets) != 1:
        raise Unsupported("ambiguous Qt widget")
    widget = widgets[0]
    labels = [e for e in root.findall(".//widget[@class='QLabel']")
              if e.findtext("property[@name='buddy']/cstring") == widget.get("name")]
    if len(labels) != 1:
        raise Unsupported("missing or ambiguous label buddy")
    targets = {"minimum": (widget, "minimum", "number"), "maximum": (widget, "maximum", "number"),
               "disabled": (widget, "enabled", "bool")}
    if "label" in edits:
        node = labels[0].find("property[@name='text']/string")
        if node is None: raise Unsupported("missing text property")
        node.text = str(edits["label"])
    for key, value in edits.items():
        if key == "label": continue
        target, prop, child = targets[key]
        node = target.find(f"property[@name='{prop}']/{child}")
        if node is None: raise Unsupported(f"missing {prop} property")
        node.text = str(not value).lower() if key == "disabled" else str(value)
    return ET.tostring(root, encoding="utf-8", xml_declaration=text.lstrip().startswith("<?xml"))


def _edit_html(source: bytes, edits: dict[str, str | bool]) -> bytes:
    text = _decode(source)
    # Refuse ambiguous markup instead of using a lossy serializer; replace only
    # the single declared label and the single numeric input's known attributes.
    if len(re.findall(r"<label\b", text, re.I)) != 1 or len(re.findall(r"<input\b", text, re.I)) != 1:
        raise Unsupported("ambiguous HTML form")
    if "label" in edits:
        text, count = re.subn(r"(?<=>)([^<>]*)(?=</label\s*>)",
                              lambda m: escape(str(edits["label"]), quote=False), text, count=1, flags=re.I)
        if count != 1: raise Unsupported("label markup cannot be edited losslessly")
    def mutate(match):
        tag = match.group(0)
        updates = {"min": edits.get("minimum"), "max": edits.get("maximum")}
        for attr, value in updates.items():
            if value is not None:
                if not re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", str(value)):
                    raise Unsupported(f"{attr} must be a numeric literal")
                pattern = rf"\s{attr}\s*=\s*(['\"])[^'\"]*\1"
                if re.search(pattern, tag, re.I):
                    tag = re.sub(pattern, f' {attr}="{value}"', tag, count=1, flags=re.I)
                else: tag = tag[:-1] + f' {attr}="{value}">'
        if "disabled" in edits:
            tag = re.sub(r"\sdisabled(?:\s*=\s*(['\"])[^'\"]*\1)?", "", tag, flags=re.I)
            if edits["disabled"]: tag = tag[:-1] + ' disabled="">'
        return tag
    return re.sub(r"<input\b[^>]*>", mutate, text, count=1, flags=re.I).encode("utf-8")
