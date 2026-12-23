import os
import pytest
from ozma_sdk.program_contract import edit
from ozma_sdk.widget_intent import compile_tree, validate_records
from ozma_sdk.program_terminal import TerminalEditor


def fixture():
    nodes = [
        dict(id=k, parent=p, role=r, label=k, visible=True, enabled=True)
        for k, p, r in [("root", None, "window"), ("stock", "root", "table")]
    ]
    data = compile_tree(
        "shop",
        nodes,
        model_contracts={
            "stock": dict(
                permission="stock.write", columns=[1], maxLength=8, required=True
            )
        },
    )
    return data, dict(
        type="table", columns=["id", "name"], revision=1, rows=[["1", "Old"]]
    )


def test_scoped_edit():
    data, model = fixture()
    revision = data["application"]["revision"]

    def commit(p):
        return edit(
            data,
            "stock",
            model,
            p,
            revision=revision,
            authorize=lambda r: r["task"]["permissions"] == ["stock.write"],
        )

    terminal = TerminalEditor(model, commit=commit)
    terminal.render(height=2, page=1)
    assert (
        not terminal.edit(2, "2")
        and not terminal.edit(3, "")
        and not terminal.edit(3, "too long here")
    )
    assert terminal.edit(3, "New")["rows"] == [["1", "New"]]
    with pytest.raises(PermissionError):
        edit(data, "stock", model, {}, revision="wrong", authorize=lambda _: True)
    data["application"]["tasks"]["model.stock"]["permissions"] = []
    with pytest.raises(ValueError):
        validate_records(data)


@pytest.mark.parametrize("toolkit", ["gtk4", "qt5"])
def test_real_cell(toolkit):
    if not (os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY')):pytest.skip('native display required')
    pytest.importorskip('gi' if toolkit=='gtk4' else 'PyQt5.QtWidgets')
    from ozma_sdk.program_table import NativeTable

    data, model = fixture()
    calls = []

    def commit(p):
        calls.append(p)
        return edit(
            data,
            "stock",
            model,
            p,
            revision=data["application"]["revision"],
            authorize=lambda _: True,
        )

    table = NativeTable(toolkit, model, commit=commit)
    if toolkit == "gtk4":
        cell = table.table.get_child_at(1, 1)
        cell.set_text("New")
        cell.emit("activate")
        cell.emit("activate")
    else:
        cell = table.table.cellWidget(0, 1)
        cell.setText("New")
        cell.returnPressed.emit()
        cell.returnPressed.emit()
    assert len(calls) == 1 and calls[0]["value"] == "New"
