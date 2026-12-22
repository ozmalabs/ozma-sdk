"""Explicit plain title/body slide exchange. Styling is outside this profile."""

from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, BadZipFile, ZipFile

from .widget_odf import (
    MAX_ARCHIVE,
    MAX_XML,
    OFFICE,
    TEXT,
    Q,
    _authorized,
    _literal,
    _package,
    _read_literal,
)

DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
SVG = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"
ODP = "application/vnd.oasis.opendocument.presentation"


def export_odp(slides, *, authorized=False):
    """Export explicitly selected title/body pairs, with no inferred metadata."""
    _authorized(authorized)
    if type(slides) is not list or not 1 <= len(slides) <= 100:
        raise ValueError("expected 1–100 slides")
    root = ET.Element(Q(OFFICE, "document-content"), {Q(OFFICE, "version"): "1.2"})
    deck = ET.SubElement(
        ET.SubElement(root, Q(OFFICE, "body")), Q(OFFICE, "presentation")
    )
    for index, slide in enumerate(slides, 1):
        if type(slide) is not dict or set(slide) != {"title", "body"}:
            raise ValueError("only title and body are supported")
        page = ET.SubElement(deck, Q(DRAW, "page"), {Q(DRAW, "name"): f"Slide {index}"})
        for key, y, height in [("title", "1cm", "2cm"), ("body", "4cm", "10cm")]:
            value = slide[key]
            if type(value) is not str or len(value) > 4096:
                raise ValueError("invalid slide text")
            frame = ET.SubElement(
                page,
                Q(DRAW, "frame"),
                {
                    Q(DRAW, "name"): key,
                    Q(SVG, "x"): "1cm",
                    Q(SVG, "y"): y,
                    Q(SVG, "width"): "22cm",
                    Q(SVG, "height"): height,
                },
            )
            _literal(
                ET.SubElement(ET.SubElement(frame, Q(DRAW, "text-box")), Q(TEXT, "p")),
                value,
            )
    return _package(ODP, root)


def export_pptx(slides, *, authorized=False, converter):
    """Convert only SDK-authored literal slides via a trusted LibreOffice binary."""
    import subprocess
    import tempfile
    from pathlib import Path

    data = export_odp(slides, authorized=authorized)
    binary = Path(converter)
    if not binary.is_absolute() or not binary.is_file():
        raise ValueError("trusted absolute LibreOffice path required")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "slides.odp"
        source.write_bytes(data)
        subprocess.run(
            [
                str(binary),
                "-env:UserInstallation=" + (root / "profile").as_uri(),
                "--headless",
                "--convert-to",
                "pptx",
                "--outdir",
                tmp,
                str(source),
            ],
            cwd=tmp,
            check=True,
            timeout=30,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        output = source.with_suffix(".pptx")
        if not output.is_file() or output.stat().st_size > MAX_ARCHIVE:
            raise ValueError("conversion failed or presentation too large")
        with ZipFile(output) as pack:
            if "ppt/presentation.xml" not in pack.namelist() or not all(
                f"ppt/slides/slide{i + 1}.xml" in pack.namelist()
                for i in range(len(slides))
            ):
                raise ValueError("missing slide")
        return output.read_bytes()


def import_odp(raw, *, authorized=False):
    """Accept only canonical archives produced by export_odp."""
    _authorized(authorized)
    if type(raw) is not bytes or len(raw) > MAX_ARCHIVE:
        raise ValueError("invalid archive")
    try:
        with ZipFile(BytesIO(raw)) as pack:
            if pack.namelist() != [
                "mimetype",
                "content.xml",
                "META-INF/manifest.xml",
            ] or any(
                i.compress_type != ZIP_STORED
                or i.file_size > MAX_XML
                or i.flag_bits & 1
                for i in pack.infolist()
            ):
                raise ValueError("unsupported package")
            xml = pack.read("content.xml").decode("utf-8")
            if "<!" in xml or "\x00" in xml:
                raise ValueError("unsupported markup")
            root = ET.fromstring(xml)
        slides = []
        for page in root[0][0]:
            if len(page) != 2 or len(slides) >= 100:
                raise ValueError("invalid slide")
            slides.append(
                {
                    "title": _read_literal(page[0][0][0]),
                    "body": _read_literal(page[1][0][0]),
                }
            )
        if export_odp(slides, authorized=True) != raw:
            raise ValueError("noncanonical presentation")
        return slides
    except (IndexError, ET.ParseError, BadZipFile, KeyError, UnicodeError) as exc:
        raise ValueError("invalid presentation") from exc
