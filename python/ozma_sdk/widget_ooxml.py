"""Bounded literal DOCX/XLSX interchange for widget document and table models.

Only inline-string text is supported: no formulas, macros, shared strings,
hyperlinks, or external relationships. Import/export require explicit
caller authorization; unsupported constructs fail closed.
"""

import re
from io import BytesIO
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo
from xml.etree import ElementTree as ET

from .widget_models import validate_model

DOCX = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
MAX_ARCHIVE = 2 * 1024 * 1024
MAX_XML = 1024 * 1024
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"
RELS = "application/vnd.openxmlformats-package.relationships+xml"
_BAD = re.compile(r"[\x00-\x08\x0b-\x1f\ufffe\uffff]")

DOCX_FILES = [
    "[Content_Types].xml",
    "_rels/.rels",
    "word/document.xml",
    "word/_rels/document.xml.rels",
]
XLSX_FILES = [
    "[Content_Types].xml",
    "_rels/.rels",
    "xl/workbook.xml",
    "xl/_rels/workbook.xml.rels",
    "xl/worksheets/sheet1.xml",
]


def Q(ns, name):
    return f"{{{ns}}}{name}"


def _authorized(v):
    if type(v) is not bool or not v:
        raise PermissionError("explicit OOXML interchange authorization required")


def _xml(root):
    ns = root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else ""
    ET.register_namespace("w", W)
    ET.register_namespace("r", R)
    ET.register_namespace("s", SS)
    if ns in (CT, PR):
        ET.register_namespace("", ns)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _check(value):
    if _BAD.search(value):
        raise ValueError("unsupported control")


def _text_elem(parent, ns, value):
    _check(value)
    ET.SubElement(parent, Q(ns, "t"), {Q(XML_NS, "space"): "preserve"}).text = value


def _content_types(fmt):
    root = ET.Element(Q(CT, "Types"))
    for ext, kind in (("rels", RELS), ("xml", "application/xml")):
        ET.SubElement(root, Q(CT, "Default"), {"Extension": ext, "ContentType": kind})
    parts = (
        [(("/word/document.xml"), DOCX)]
        if fmt == "docx"
        else [
            ("/xl/workbook.xml", XLSX),
            (
                "/xl/worksheets/sheet1.xml",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml",
            ),
        ]
    )
    for part, kind in parts:
        ET.SubElement(root, Q(CT, "Override"), {"PartName": part, "ContentType": kind})
    return _xml(root)


def _rels(rels):
    root = ET.Element(Q(PR, "Relationships"))
    for rel in rels:
        ET.SubElement(root, Q(PR, "Relationship"), rel)
    return _xml(root)


def _workbook():
    root = ET.Element(Q(SS, "workbook"))
    ET.SubElement(
        ET.SubElement(root, Q(SS, "sheets")),
        Q(SS, "sheet"),
        {"name": "Widget", "sheetId": "1", Q(R, "id"): "rId1"},
    )
    return _xml(root)


def _document(m):
    root = ET.Element(Q(W, "document"))
    body = ET.SubElement(root, Q(W, "body"))
    for para in m["paragraphs"]:
        p = ET.SubElement(body, Q(W, "p"))
        for run in para:
            r = ET.SubElement(p, Q(W, "r"))
            if run["bold"] or run["italic"]:
                rpr = ET.SubElement(r, Q(W, "rPr"))
                if run["bold"]:
                    ET.SubElement(rpr, Q(W, "b"))
                if run["italic"]:
                    ET.SubElement(rpr, Q(W, "i"))
            _text_elem(r, W, run["text"])
    return _xml(root)


def _ref(row, col):
    out, n = "", col
    while True:
        out = chr(65 + n % 26) + out
        n = n // 26 - 1
        if n < 0:
            return f"{out}{row + 1}"


def _sheet(m):
    root = ET.Element(Q(SS, "worksheet"))
    data = ET.SubElement(root, Q(SS, "sheetData"))
    for r, values in enumerate([m["columns"]] + m["rows"]):
        row = ET.SubElement(data, Q(SS, "row"), {"r": str(r + 1)})
        for c, value in enumerate(values):
            cell = ET.SubElement(row, Q(SS, "c"), {"r": _ref(r, c), "t": "inlineStr"})
            _text_elem(ET.SubElement(cell, Q(SS, "is")), SS, value)
    return _xml(root)


def _package(files):
    out = BytesIO()
    with ZipFile(out, "w") as z:
        for name, data in files:
            if len(data) > MAX_XML:
                raise ValueError("OOXML part too large")
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_STORED
            z.writestr(info, data)
    return out.getvalue()


def export_ooxml(model, format, *, authorized=False):
    """Export a widget model to ``docx`` or ``xlsx`` after authorization."""
    _authorized(authorized)
    m = validate_model(model)
    fmt = format.lower() if isinstance(format, str) else ""
    if fmt == "docx" and m["type"] == "document":
        return _package(
            [
                ("[Content_Types].xml", _content_types("docx")),
                (
                    "_rels/.rels",
                    _rels(
                        [
                            {
                                "Id": "rId1",
                                "Type": R + "/officeDocument",
                                "Target": "word/document.xml",
                            }
                        ]
                    ),
                ),
                ("word/document.xml", _document(m)),
                ("word/_rels/document.xml.rels", _rels([])),
            ]
        )
    if fmt == "xlsx" and m["type"] == "table":
        return _package(
            [
                ("[Content_Types].xml", _content_types("xlsx")),
                (
                    "_rels/.rels",
                    _rels(
                        [
                            {
                                "Id": "rId1",
                                "Type": R + "/officeDocument",
                                "Target": "xl/workbook.xml",
                            }
                        ]
                    ),
                ),
                ("xl/workbook.xml", _workbook()),
                (
                    "xl/_rels/workbook.xml.rels",
                    _rels(
                        [
                            {
                                "Id": "rId1",
                                "Type": R + "/worksheet",
                                "Target": "worksheets/sheet1.xml",
                            }
                        ]
                    ),
                ),
                ("xl/worksheets/sheet1.xml", _sheet(m)),
            ]
        )
    raise ValueError("model/format combination unsupported")


def _tree(root, text_tag):
    stack = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > 10 or (node.tag != text_tag and node.text) or node.tail:
            raise ValueError("unexpected content or nesting")
        stack.extend((c, depth + 1) for c in node)


def _plain_text(elem):
    if (
        elem.tag not in (Q(W, "t"), Q(SS, "t"))
        or elem.attrib != {Q(XML_NS, "space"): "preserve"}
        or len(elem)
    ):
        raise ValueError("unsupported text element")
    text = elem.text or ""
    _check(text)
    return text


def _read_document(root):
    if root.tag != Q(W, "document") or root.attrib or len(root) != 1:
        raise ValueError("unsupported DOCX root")
    body = root[0]
    if body.tag != Q(W, "body") or body.attrib:
        raise ValueError("unsupported DOCX body")
    _tree(root, Q(W, "t"))
    paras = []
    for p in body:
        if p.tag != Q(W, "p") or p.attrib:
            raise ValueError("unsupported DOCX paragraph")
        runs = []
        for r in p:
            if r.tag != Q(W, "r") or r.attrib:
                raise ValueError("unsupported DOCX run")
            bold = italic = False
            if len(r) == 2 and r[0].tag == Q(W, "rPr"):
                rpr = r[0]
                if rpr.attrib or len(rpr) == 0:
                    raise ValueError("unsupported DOCX run properties")
                for child in rpr:
                    if child.attrib or len(child):
                        raise ValueError("unsupported DOCX run properties")
                    if child.tag == Q(W, "b") and not bold and not italic:
                        bold = True
                    elif child.tag == Q(W, "i") and not italic:
                        italic = True
                    else:
                        raise ValueError("unsupported DOCX run properties")
                t = r[1]
            elif len(r) == 1:
                t = r[0]
            else:
                raise ValueError("unsupported DOCX run")
            runs.append({"text": _plain_text(t), "bold": bold, "italic": italic})
        paras.append(runs)
    return validate_model({"type": "document", "revision": 0, "paragraphs": paras})


def _read_sheet(root):
    if root.tag != Q(SS, "worksheet") or root.attrib or len(root) != 1:
        raise ValueError("unsupported XLSX worksheet")
    data = root[0]
    if data.tag != Q(SS, "sheetData") or data.attrib:
        raise ValueError("unsupported XLSX sheet data")
    _tree(root, Q(SS, "t"))
    rows = []
    for ri, row in enumerate(data):
        if row.tag != Q(SS, "row") or row.attrib != {"r": str(ri + 1)}:
            raise ValueError("unsupported XLSX row")
        values = []
        for ci, cell in enumerate(row):
            if cell.attrib != {"r": _ref(ri, ci), "t": "inlineStr"} or len(cell) != 1:
                raise ValueError("unsupported or formula cell")
            wrap = cell[0]
            if wrap.tag != Q(SS, "is") or wrap.attrib or len(wrap) != 1:
                raise ValueError("unsupported XLSX inline string")
            values.append(_plain_text(wrap[0]))
        rows.append(values)
    if not rows:
        raise ValueError("table has no header")
    return validate_model(
        {"type": "table", "revision": 0, "columns": rows[0], "rows": rows[1:]}
    )


def import_ooxml(data, *, authorized=False):
    """Import the exact literal subset emitted here; reject other OOXML."""
    _authorized(authorized)
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_ARCHIVE:
        raise ValueError("invalid or oversized OOXML archive")
    try:
        with ZipFile(BytesIO(data)) as z:
            if z.namelist() == DOCX_FILES:
                fmt = "docx"
            elif z.namelist() == XLSX_FILES:
                fmt = "xlsx"
            else:
                raise ValueError("unsupported OOXML package structure")
            if any(
                i.compress_type != ZIP_STORED
                or i.file_size > MAX_XML
                or i.flag_bits & 1
                for i in z.infolist()
            ):
                raise ValueError("unsupported compression")
            parts = {name: z.read(name) for name in z.namelist()}
    except (OSError, KeyError, BadZipFile) as e:
        raise ValueError("malformed OOXML archive") from e
    if fmt == "docx":
        expected = {
            "[Content_Types].xml": _content_types("docx"),
            "_rels/.rels": _rels(
                [
                    {
                        "Id": "rId1",
                        "Type": R + "/officeDocument",
                        "Target": "word/document.xml",
                    }
                ]
            ),
            "word/_rels/document.xml.rels": _rels([]),
        }
        main, reader = parts["word/document.xml"], _read_document
    else:
        expected = {
            "[Content_Types].xml": _content_types("xlsx"),
            "_rels/.rels": _rels(
                [
                    {
                        "Id": "rId1",
                        "Type": R + "/officeDocument",
                        "Target": "xl/workbook.xml",
                    }
                ]
            ),
            "xl/workbook.xml": _workbook(),
            "xl/_rels/workbook.xml.rels": _rels(
                [
                    {
                        "Id": "rId1",
                        "Type": R + "/worksheet",
                        "Target": "worksheets/sheet1.xml",
                    }
                ]
            ),
        }
        main, reader = parts["xl/worksheets/sheet1.xml"], _read_sheet
    if any(parts[name] != value for name, value in expected.items()):
        raise ValueError("invalid OOXML package metadata")
    if (
        len(main) > MAX_XML
        or b"\x00" in main
        or b"<!DOCTYPE" in main.upper()
        or b"<!ENTITY" in main.upper()
    ):
        raise ValueError("unsafe or oversized XML")
    try:
        root = ET.fromstring(main.decode("utf-8"))
    except (ET.ParseError, UnicodeError) as e:
        raise ValueError("malformed OOXML XML") from e
    model = reader(root)
    if (_sheet(model) if fmt == "xlsx" else _document(model)) != main:
        raise ValueError("noncanonical OOXML content")
    return model
