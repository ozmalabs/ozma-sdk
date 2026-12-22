from zipfile import ZipFile
from io import BytesIO

import pytest

from ozma_sdk.widget_odf import export_odf, import_odf


@pytest.mark.parametrize(
    "fmt,model",
    [
        (
            "odt",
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
        ),
        (
            "ods",
            {
                "type": "table",
                "revision": 4,
                "columns": ["A", "B"],
                "rows": [["=literal", "value"]],
            },
        ),
    ],
)
def test_round_trip_and_zip_layout(fmt, model):
    raw = export_odf(model, fmt, authorized=True)
    with ZipFile(BytesIO(raw)) as z:
        assert z.namelist() == ["mimetype", "content.xml", "META-INF/manifest.xml"]
        assert z.getinfo("mimetype").compress_type == 0
    expected = dict(model, revision=0)
    if fmt == "odt":
        expected["paragraphs"] = [
            [
                dict(run, bold=run.get("bold", False), italic=run.get("italic", False))
                for run in p
            ]
            for p in model["paragraphs"]
        ]
    assert import_odf(raw, authorized=True) == expected


def test_requires_explicit_authorization():
    with pytest.raises(PermissionError):
        export_odf({"type": "document", "revision": 0, "paragraphs": []}, "odt")
    with pytest.raises(PermissionError):
        import_odf(b"", authorized=1)


def test_run_order_and_real_styles():
    model = dict(
        type="document",
        revision=0,
        paragraphs=[
            [
                dict(text="bold", bold=True),
                dict(text=" plain  text\n\tβ"),
                dict(text="end"),
            ]
        ],
    )
    raw = export_odf(model, "odt", authorized=True)
    from ozma_sdk.widget_models import validate_model

    assert import_odf(raw, authorized=True) == validate_model(model)
    with ZipFile(BytesIO(raw)) as z:
        assert b'font-weight="bold"' in z.read("content.xml")
        assert b"content.xml" in z.read("META-INF/manifest.xml")


def test_rejects_bad_package_and_unsafe_xml():
    with pytest.raises(ValueError):
        import_odf(b"not zip", authorized=True)
    out = BytesIO()
    with ZipFile(out, "w") as z:
        for name, data in (
            ("mimetype", b"application/vnd.oasis.opendocument.text"),
            ("content.xml", b'<!DOCTYPE x [<!ENTITY e "x">]><x/>'),
            ("META-INF/manifest.xml", b""),
        ):
            z.writestr(name, data)
    with pytest.raises(ValueError):
        import_odf(out.getvalue(), authorized=True)


def test_rejects_links_and_unsupported_models():
    model = {"type": "menu", "revision": 0, "items": []}
    with pytest.raises(ValueError):
        export_odf(model, "odt", authorized=True)
