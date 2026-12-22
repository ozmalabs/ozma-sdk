import pytest
from ozma_sdk.slide_interchange import export_odp, import_odp


def test_literal_slides():
    slides = [
        {"title": "Plan β", "body": "one\n two"},
        {"title": "Second", "body": "<literal>"},
    ]
    raw = export_odp(slides, authorized=True)
    assert import_odp(raw, authorized=True) == slides
    with pytest.raises(PermissionError):
        import_odp(raw)
    with pytest.raises(PermissionError):
        export_odp(slides)
    with pytest.raises(ValueError):
        import_odp(raw + b"other", authorized=True)
    with pytest.raises(ValueError):
        export_odp([dict(slides[0], notes="private")], authorized=True)


def test_powerpoint_conversion():
    from io import BytesIO
    from shutil import which
    from zipfile import ZipFile

    from ozma_sdk.slide_interchange import export_pptx

    binary = which("libreoffice")
    with pytest.raises(PermissionError):
        export_pptx([], converter=binary)
    if not binary:
        pytest.skip("optional LibreOffice required")
    slides = [{"title": "First", "body": "One"}, {"title": "Second", "body": "Two"}]
    raw = export_pptx(slides, authorized=True, converter=binary)
    with ZipFile(BytesIO(raw)) as pack:
        for i, slide in enumerate(slides, 1):
            xml = pack.read(f"ppt/slides/slide{i}.xml")
            assert all(value.encode() in xml for value in slide.values())
