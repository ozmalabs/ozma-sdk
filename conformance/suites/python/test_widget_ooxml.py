from io import BytesIO
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

from ozma_sdk.widget_ooxml import DOCX_FILES, XLSX_FILES, export_ooxml, import_ooxml


def test_calc_inline_attributes():
    from xml.etree import ElementTree as ET

    raw = export_ooxml(
        {"type": "table", "revision": 0, "columns": ["A"], "rows": [["=1+2"]]},
        "xlsx",
        authorized=True,
    )
    with ZipFile(BytesIO(raw)) as pack:
        sheet = ET.fromstring(pack.read("xl/worksheets/sheet1.xml"))
        assert sheet[0][1][0].attrib == {"r": "A2", "t": "inlineStr"}


@pytest.mark.parametrize(
    "fmt,model,files",
    [
        (
            "docx",
            {
                "type": "document",
                "revision": 8,
                "paragraphs": [
                    [
                        {"text": "plain"},
                        {"text": "bold", "bold": True},
                        {"text": "both", "bold": True, "italic": True},
                    ]
                ],
            },
            DOCX_FILES,
        ),
        (
            "xlsx",
            {
                "type": "table",
                "revision": 4,
                "columns": ["A", "B"],
                "rows": [["=literal", "value"]],
            },
            XLSX_FILES,
        ),
    ],
)
def test_round_trip_and_zip_layout(fmt, model, files):
    raw = export_ooxml(model, fmt, authorized=True)
    with ZipFile(BytesIO(raw)) as z:
        assert z.namelist() == files
        assert all(i.compress_type == ZIP_STORED for i in z.infolist())
    expected = dict(model, revision=0)
    if fmt == "docx":
        expected["paragraphs"] = [
            [
                dict(run, bold=run.get("bold", False), italic=run.get("italic", False))
                for run in p
            ]
            for p in model["paragraphs"]
        ]
    assert import_ooxml(raw, authorized=True) == expected


def test_requires_explicit_authorization():
    with pytest.raises(PermissionError):
        export_ooxml({"type": "document", "revision": 0, "paragraphs": []}, "docx")
    with pytest.raises(PermissionError):
        import_ooxml(b"", authorized=1)


def test_docx_styles_and_whitespace_round_trip():
    from ozma_sdk.widget_models import validate_model

    model = {
        "type": "document",
        "revision": 0,
        "paragraphs": [
            [
                {"text": "bold", "bold": True},
                {"text": " plain  text\n\tβ"},
                {"text": "end", "italic": True},
                {"text": ""},
            ]
        ],
    }
    raw = export_ooxml(model, "docx", authorized=True)
    assert import_ooxml(raw, authorized=True) == validate_model(model)
    with ZipFile(BytesIO(raw)) as z:
        assert b"<w:b" in z.read("word/document.xml")
        assert b"<w:i" in z.read("word/document.xml")
        assert b"word/document.xml" in z.read("_rels/.rels")


def test_xlsx_header_and_literals_round_trip():
    model = {
        "type": "table",
        "revision": 0,
        "columns": [" Name ", "=H"],
        "rows": [["  a\tb", "=1+1"], ["", "β"]],
    }
    assert import_ooxml(
        export_ooxml(model, "xlsx", authorized=True), authorized=True
    ) == dict(model, revision=0)


def test_rejects_bad_package_unsafe_xml_and_deflated():
    with pytest.raises(ValueError):
        import_ooxml(b"not zip", authorized=True)
    raw = export_ooxml(
        {"type": "document", "revision": 0, "paragraphs": [[{"text": "x"}]]},
        "docx",
        authorized=True,
    )
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        with ZipFile(BytesIO(raw)) as src:
            for name in src.namelist():
                z.writestr(name, src.read(name))
    with pytest.raises(ValueError):
        import_ooxml(out.getvalue(), authorized=True)
    out = BytesIO()
    with ZipFile(out, "w") as z:
        with ZipFile(BytesIO(raw)) as src:
            for name in src.namelist():
                z.writestr(
                    name,
                    b'<!DOCTYPE x [<!ENTITY e "x">]><x/>'
                    if name == "word/document.xml"
                    else src.read(name),
                )
    with pytest.raises(ValueError):
        import_ooxml(out.getvalue(), authorized=True)


def _rewrite(raw, name, data):
    out = BytesIO()
    with ZipFile(BytesIO(raw)) as src, ZipFile(out, "w") as z:
        for n in src.namelist():
            z.writestr(n, data if n == name else src.read(n))
    return out.getvalue()


def test_rejects_formula_hyperlink_macro_and_extra_part():
    table = {"type": "table", "revision": 0, "columns": ["A"], "rows": [["1"]]}
    sheet = export_ooxml(table, "xlsx", authorized=True)
    with ZipFile(BytesIO(sheet)) as z:
        xml = z.read("xl/worksheets/sheet1.xml")
    assert b"<s:f" not in xml
    formula = xml.replace(b"<s:is>", b"<s:f>1+1</s:f><s:is>").replace(
        b't="inlineStr"', b""
    )
    with pytest.raises(ValueError):
        import_ooxml(
            _rewrite(sheet, "xl/worksheets/sheet1.xml", formula), authorized=True
        )
    doc = export_ooxml(
        {"type": "document", "revision": 0, "paragraphs": [[{"text": "x"}]]},
        "docx",
        authorized=True,
    )
    with ZipFile(BytesIO(doc)) as z:
        xml = z.read("word/document.xml")
    linked = xml.replace(b"<w:r>", b'<w:hyperlink r:id="rId9"><w:r>')
    with pytest.raises(ValueError):
        import_ooxml(_rewrite(doc, "word/document.xml", linked), authorized=True)
    out = BytesIO()
    with ZipFile(BytesIO(doc)) as src, ZipFile(out, "w") as z:
        for n in src.namelist():
            z.writestr(n, src.read(n))
        z.writestr("word/vbaProject.bin", b"macro")
    with pytest.raises(ValueError):
        import_ooxml(out.getvalue(), authorized=True)


def test_rejects_unsupported_models_and_formats():
    with pytest.raises(ValueError):
        export_ooxml(
            {"type": "menu", "revision": 0, "items": []}, "docx", authorized=True
        )
    with pytest.raises(ValueError):
        export_ooxml(
            {"type": "table", "revision": 0, "columns": ["A"], "rows": []},
            "docx",
            authorized=True,
        )
    with pytest.raises(ValueError):
        export_ooxml(
            {"type": "document", "revision": 0, "paragraphs": []},
            "pdf",
            authorized=True,
        )
