"""Bounded literal ODT/ODS interchange for widget document and table models.

This intentionally supports a small ODF subset; unsupported constructs fail
closed rather than being silently discarded. Import/export require explicit
caller authorization.
"""

from io import BytesIO
from zipfile import ZIP_STORED, BadZipFile, ZipFile, ZipInfo
from xml.etree import ElementTree as ET

from .widget_models import validate_model

ODT = "application/vnd.oasis.opendocument.text"
ODS = "application/vnd.oasis.opendocument.spreadsheet"
MAX_ARCHIVE = 2 * 1024 * 1024
MAX_XML = 1024 * 1024
OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
STYLE = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"


def Q(ns, name):
    return f"{{{ns}}}{name}"


def _authorized(value):
    if type(value) is not bool or not value:
        raise PermissionError("explicit ODF interchange authorization required")


MANIFEST = "urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"
FO = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"


def _manifest(mime):
    root = ET.Element(Q(MANIFEST, "manifest"), {Q(MANIFEST, "version"): "1.2"})
    for path, kind in [("/", mime), ("content.xml", "text/xml")]:
        ET.SubElement(
            root,
            Q(MANIFEST, "file-entry"),
            {Q(MANIFEST, "full-path"): path, Q(MANIFEST, "media-type"): kind},
        )
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _styles():
    styles = ET.Element(Q(OFFICE, "automatic-styles"))
    for name in ("N", "B", "I", "BI"):
        style = ET.SubElement(
            styles,
            Q(STYLE, "style"),
            {Q(STYLE, "name"): name, Q(STYLE, "family"): "text"},
        )
        ET.SubElement(
            style,
            Q(STYLE, "text-properties"),
            {
                Q(FO, "font-weight"): "bold" if "B" in name else "normal",
                Q(FO, "font-style"): "italic" if "I" in name else "normal",
            },
        )
    return styles


def _literal(node, value):
    import re

    if re.search(r"[\x00-\x08\x0b-\x1f\ufffe\uffff]", value):
        raise ValueError("unsupported control")
    last = None
    for part in re.findall(r" +|\t|\n|[^ \t\n]+", value):
        if part.startswith(" "):
            last = ET.SubElement(node, Q(TEXT, "s"), {Q(TEXT, "c"): str(len(part))})
        elif part in ("\t", "\n"):
            last = ET.SubElement(node, Q(TEXT, "tab" if part == "\t" else "line-break"))
        elif last is None:
            node.text = part
        else:
            last.tail = part


def _read_literal(node):
    value = node.text or ""
    for n in node:
        if len(n) or n.text:
            raise ValueError("nested literal")
        if n.tag == Q(TEXT, "s") and set(n.attrib) == {Q(TEXT, "c")}:
            count = int(n.attrib[Q(TEXT, "c")])
            if not 1 <= count <= 4096:
                raise ValueError("invalid spaces")
            value += " " * count
        elif not n.attrib and n.tag in (Q(TEXT, "tab"), Q(TEXT, "line-break")):
            value += "\t" if n.tag == Q(TEXT, "tab") else "\n"
        else:
            raise ValueError("unsupported literal")
        value += n.tail or ""
        if len(value) > 4096:
            raise ValueError("literal too long")
    return value


def _package(mime, root):
    content = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if len(content) > MAX_XML:
        raise ValueError("ODF content too large")
    manifest_xml = _manifest(mime)
    out = BytesIO()
    with ZipFile(out, "w") as z:
        info = ZipInfo("mimetype", (1980, 1, 1, 0, 0, 0))
        info.compress_type = ZIP_STORED
        z.writestr(info, mime)
        for name, data in (
            ("content.xml", content),
            ("META-INF/manifest.xml", manifest_xml),
        ):
            info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_STORED
            z.writestr(info, data)
    return out.getvalue()


def export_odf(model, format, *, authorized=False):
    """Export a widget model to ``odt`` or ``ods`` after caller authorization."""
    _authorized(authorized)
    m = validate_model(model)
    fmt = format.lower() if isinstance(format, str) else ""
    root = ET.Element(Q(OFFICE, "document-content"), {Q(OFFICE, "version"): "1.2"})
    if fmt == "odt":
        root.append(_styles())
    body = ET.SubElement(root, Q(OFFICE, "body"))
    if fmt == "odt" and m["type"] == "document":
        doc = ET.SubElement(body, Q(OFFICE, "text"))
        for paragraph in m["paragraphs"]:
            p = ET.SubElement(doc, Q(TEXT, "p"))
            for run in paragraph:
                style = ("B" if run["bold"] else "") + ("I" if run["italic"] else "")
                node = ET.SubElement(
                    p, Q(TEXT, "span"), {Q(TEXT, "style-name"): style or "N"}
                )
                _literal(node, run["text"])
    elif fmt == "ods" and m["type"] == "table":
        sheet = ET.SubElement(body, Q(OFFICE, "spreadsheet"))
        tab = ET.SubElement(sheet, Q(TABLE, "table"), {Q(TABLE, "name"): "Widget"})
        for values in [m["columns"]] + m["rows"]:
            row = ET.SubElement(tab, Q(TABLE, "table-row"))
            for value in values:
                cell = ET.SubElement(
                    row, Q(TABLE, "table-cell"), {Q(OFFICE, "value-type"): "string"}
                )
                _literal(ET.SubElement(cell, Q(TEXT, "p")), value)
    else:
        raise ValueError("model/format combination unsupported")
    return _package(ODT if fmt == "odt" else ODS, root)


def import_odf(data, *, authorized=False):
    """Import the exact literal subset emitted here; reject other ODF content."""
    _authorized(authorized)
    if not isinstance(data, (bytes, bytearray)) or len(data) > MAX_ARCHIVE:
        raise ValueError("invalid or oversized ODF archive")
    try:
        with ZipFile(BytesIO(data)) as z:
            if z.namelist() != ["mimetype", "content.xml", "META-INF/manifest.xml"]:
                raise ValueError("unsupported ODF package structure")
            if any(
                i.compress_type != ZIP_STORED
                or i.file_size > MAX_XML
                or i.flag_bits & 1
                for i in z.infolist()
            ):
                raise ValueError("unsupported compression")
            mime = z.read("mimetype").decode("ascii")
            xml = z.read("content.xml")
            if (
                len(xml) > MAX_XML
                or b"<!DOCTYPE" in xml.upper()
                or b"<!ENTITY" in xml.upper()
            ):
                raise ValueError("unsafe or oversized XML")
            if (
                mime not in (ODT, ODS)
                or b"\x00" in xml
                or z.read("META-INF/manifest.xml") != _manifest(mime)
            ):
                raise ValueError("invalid manifest")
            root = ET.fromstring(xml.decode("utf-8"))
            stack = [(root, 0)]
            while stack:
                node, depth = stack.pop()
                if depth > 10:
                    raise ValueError("excessive nesting")
                if (
                    node.tag not in (Q(TEXT, "p"), Q(TEXT, "span"))
                    and node.text
                    and node.text.strip()
                ):
                    raise ValueError("unexpected content")
                if (
                    node.tag
                    not in (
                        Q(TEXT, "span"),
                        Q(TEXT, "s"),
                        Q(TEXT, "tab"),
                        Q(TEXT, "line-break"),
                    )
                    and node.tail
                    and node.tail.strip()
                ):
                    raise ValueError("unexpected trailing text")
                stack.extend((child, depth + 1) for child in node)
            if mime == ODT:
                if not len(root) or ET.tostring(root[0]) != ET.tostring(_styles()):
                    raise ValueError("unsupported styles")
                root.remove(root[0])
    except (OSError, KeyError, BadZipFile, ET.ParseError, UnicodeError) as e:
        raise ValueError("malformed ODF archive") from e
    if root.tag != Q(OFFICE, "document-content") or root.attrib != {
        Q(OFFICE, "version"): "1.2"
    }:
        raise ValueError("unsupported ODF root")
    if len(root) != 1 or root[0].tag != Q(OFFICE, "body") or len(root[0]) != 1:
        raise ValueError("unsupported ODF structure")
    body = root[0][0]
    if root.attrib.keys() - {Q(OFFICE, "version")} or root[0].attrib or body.attrib:
        raise ValueError("unsupported attributes")
    if mime == ODT and body.tag == Q(OFFICE, "text"):
        paras = []
        for p in body:
            if p.tag != Q(TEXT, "p") or p.attrib:
                raise ValueError("unsupported document structure")
            runs = []
            if p.text:
                runs.append({"text": p.text, "bold": False, "italic": False})
            for child in p:
                if child.tag != Q(TEXT, "span") or set(child.attrib) != {
                    Q(TEXT, "style-name")
                }:
                    raise ValueError("unsupported document run")
                style = child.attrib[Q(TEXT, "style-name")]
                if style not in ("N", "B", "I", "BI"):
                    raise ValueError("unsupported document style")
                runs.append(
                    {
                        "text": _read_literal(child),
                        "bold": style in ("B", "BI"),
                        "italic": style in ("I", "BI"),
                    }
                )
                if child.tail:
                    runs.append({"text": child.tail, "bold": False, "italic": False})
            paras.append(runs)
        return validate_model({"type": "document", "revision": 0, "paragraphs": paras})
    if (
        mime == ODS
        and body.tag == Q(OFFICE, "spreadsheet")
        and len(body) == 1
        and body[0].tag == Q(TABLE, "table")
    ):
        if body[0].attrib != {Q(TABLE, "name"): "Widget"}:
            raise ValueError("invalid sheet attributes")
        rows = []
        for row in body[0]:
            if row.tag != Q(TABLE, "table-row") or row.attrib:
                raise ValueError("unsupported table structure")
            cells = []
            for cell in row:
                if (
                    cell.tag != Q(TABLE, "table-cell")
                    or cell.attrib != {Q(OFFICE, "value-type"): "string"}
                    or len(cell) != 1
                    or cell[0].tag != Q(TEXT, "p")
                    or cell[0].attrib
                ):
                    raise ValueError("unsupported or formula cell")
                cells.append(_read_literal(cell[0]))
            rows.append(cells)
        if not rows:
            raise ValueError("table has no header")
        return validate_model(
            {"type": "table", "revision": 0, "columns": rows[0], "rows": rows[1:]}
        )
    raise ValueError("unsupported ODF document type")
