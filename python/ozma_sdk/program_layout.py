"""Browser presentation resources for admitted, application-independent widget intent."""

from importlib.resources import files

from .widget_intent import validate_records


def presentation(records):
    """Return detached records and trusted static assets; the host supplies authority."""
    admitted = validate_records(records)
    assets = files("ozma_sdk").joinpath("delivery_assets")
    return {
        "records": admitted,
        "script": assets.joinpath("command_bar.js").read_text(encoding="utf8"),
        "style": assets.joinpath("suite.css").read_text(encoding="utf8"),
    }
