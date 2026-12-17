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
        for key, value in changes.items():
            if key == "disabled" and type(value) is not bool:
                raise Unsupported("disabled edit must be boolean")
            if key != "disabled" and not isinstance(value, str):
                raise Unsupported(f"{key} edit must be text")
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
        self.label_targets = []
        self.controls = []
        self.form_depth = 0
        self.form_count = 0
        self.label_depth = 0
        self.unsafe = False

    def handle_starttag(self, tag, attrs):
        names = [name.lower() for name, _ in attrs]
        if len(names) != len(set(names)):
            raise Unsupported("duplicate HTML attributes")
        attrs = dict(attrs)
        if tag not in {"html", "head", "body", "form", "label", "input", "meta", "title"}:
            raise Unsupported(f"unsupported HTML element: {tag}")
        allowed = {"html": set(), "head": set(), "body": set(), "form": set(),
                   "label": {"for"}, "input": {"type", "min", "max", "value", "disabled", "name", "id"},
                   "meta": {"charset"}, "title": set()}
        if set(names) - allowed[tag]:
            raise Unsupported(f"unsupported {tag} attributes")
        if any(name.lower().startswith("on") for name in attrs):
            raise Unsupported("HTML event handlers are not task bindings")
        if tag == "label":
            if self.label_depth:
                raise Unsupported("nested labels are unsupported")
            if not self.form_depth:
                raise Unsupported("labels outside a form are unsupported")
            self.label_depth = 1
            self.stack.append(attrs.get("for"))
        if tag == "form":
            if self.form_depth:
                raise Unsupported("nested forms are unsupported")
            self.form_depth = 1
            self.form_count += 1
            if any(name in attrs for name in ("action", "method", "target", "name")):
                raise Unsupported("form submission semantics are unbound")
        if tag == "input":
            if not self.form_depth:
                raise Unsupported("controls outside a form are unsupported")
            if any(name in attrs for name in ("form", "formaction", "formmethod", "formtarget")):
                raise Unsupported("external form binding is unbound")
            if attrs.get("type", "text") not in {"text", "number", "checkbox", "range"}:
                raise Unsupported("unsupported HTML input type")
            self.controls.append(attrs)

    def handle_endtag(self, tag):
        if tag == "label" and self.stack:
            self.label_targets.append(self.stack.pop())
            self.label_depth = 0
        if tag == "form":
            if not self.form_depth:
                raise Unsupported("unmatched form close")
            self.form_depth = 0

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
    if parser.unsafe or parser.form_depth or parser.label_depth or parser.form_count != 1 or len(parser.label_targets) != 1 or len(parser.controls) != 1 or len(parser.labels) != 1:
        raise Unsupported("requires one labelled inert input in exactly one closed form")
    control = parser.controls[0]
    if control.get("type", "text") not in {"number", "range"}:
        raise Unsupported("range edits require numeric input")
    target = parser.label_targets[0] if parser.label_targets else None
    if target != control.get("id") or not target:
        raise Unsupported("label must explicitly identify the numeric control")
    for attr in ("min", "max", "value"):
        if attr in control and not re.fullmatch(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?", control[attr]):
            raise Unsupported(f"invalid numeric {attr}")
    if "min" in control and "max" in control and float(control["min"]) > float(control["max"]):
        raise Unsupported("inverted numeric range")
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
    labels = [e for e in root.findall(".//widget[@class='QLabel']")
              if e.findtext("property[@name='buddy']/cstring") == name]
    if len(labels) != 1:
        raise Unsupported("requires one buddy QLabel")
    minimum = widget.findtext("property[@name='minimum']/number", default="0")
    maximum = widget.findtext("property[@name='maximum']/number", default="99")
    if not re.fullmatch(r"-?(?:0|[1-9][0-9]*)", minimum) or not re.fullmatch(r"-?(?:0|[1-9][0-9]*)", maximum):
        raise Unsupported("QSpinBox range must be integer values")
    return Form(labels[0].findtext("property[@name='text']/string", default=""),
                minimum,
                maximum,
                widget.findtext("property[@name='enabled']/bool", default="true") == "false",
                source, "qt", {})


def _edit_qt(source: bytes, edits: dict[str, str | bool]) -> bytes:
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
        raise Unsupported("ambiguous Qt widget")
    widget = widgets[0]
    if not widget.get("name"):
        raise Unsupported("unnamed Qt widget")
    labels = [e for e in root.findall(".//widget[@class='QLabel']")
              if e.findtext("property[@name='buddy']/cstring") == widget.get("name")]
    if len(labels) != 1:
        raise Unsupported("missing or ambiguous label buddy")
    current_min = int(widget.findtext("property[@name='minimum']/number", default="0"))
    current_max = int(widget.findtext("property[@name='maximum']/number", default="99"))
    new_min = int(edits.get("minimum", current_min)) if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", str(edits.get("minimum", current_min))) else None
    new_max = int(edits.get("maximum", current_max)) if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", str(edits.get("maximum", current_max))) else None
    if new_min is None or new_max is None or new_min > new_max:
        raise Unsupported("invalid or inverted QSpinBox range")
    targets = {"minimum": (widget, "minimum", "number"), "maximum": (widget, "maximum", "number"),
               "disabled": (widget, "enabled", "bool")}
    if "label" in edits:
        node = labels[0].find("property[@name='text']/string")
        if node is None: raise Unsupported("missing text property")
        node.text = str(edits["label"])
    for key, value in edits.items():
        if key == "label": continue
        if key == "disabled" and type(value) is not bool:
            raise Unsupported("disabled edit must be boolean")
        if key != "disabled" and not isinstance(value, str):
            raise Unsupported(f"{key} edit must be text")
        target, prop, child = targets[key]
        node = target.find(f"property[@name='{prop}']/{child}")
        if node is None: raise Unsupported(f"missing {prop} property")
        if key in {"minimum", "maximum"} and not re.fullmatch(r"-?(?:0|[1-9][0-9]*)", str(value)):
            raise Unsupported(f"{key} must be an integer literal")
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
    result = re.sub(r"<input\b[^>]*>", mutate, text, count=1, flags=re.I).encode("utf-8")
    parsed = import_html(result)
    if parsed.minimum and parsed.maximum and float(parsed.minimum) > float(parsed.maximum):
        raise Unsupported("inverted numeric range")
    return result
