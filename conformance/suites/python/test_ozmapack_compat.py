from pathlib import Path
import pytest
from ozma_sdk import Package
from ozma_sdk.ozmapack_compat import capture, inspect
from ozma_sdk.ozmapack_backup import recover


@pytest.mark.parametrize('kind,path,name,metadata', [
    ('flatpak', 'metadata', 'org.example.Editor',
     '[Application]\nname=org.example.Editor\nruntime=org.example.Runtime/x86_64/1\n'
     '[Context]\nfilesystems=host;\n[Session Bus Policy]\norg.example.Secret=talk\n'),
    ('snap', 'meta/snap.yaml', 'example-editor',
     'name: example-editor\nconfinement: classic\napps:\n  app:\n    command: bin/editor\n')])
def test_inventory(tmp_path, kind, path, name, metadata):
    if kind == 'snap':
        pytest.importorskip('yaml')
    src = tmp_path / 'src'
    (src / path).parent.mkdir(parents=True)
    (src / path).write_text(metadata)
    payload = Path('bin/editor' if kind == 'snap' else 'files/bin/editor')
    (src / payload).parent.mkdir(parents=True)
    (src / payload).write_bytes(b'fixture')
    dest = tmp_path / 'archive'
    report = capture(src, dest, kind)
    assert report['grants'] == [] and report['disposition'] == 'inventory-only'
    assert report['source_name'] == name
    with pytest.raises(FileExistsError):
        capture(src, dest, kind)
    (src / path).unlink()
    with Package.open(dest) as pack:
        assert inspect(pack, report['generation'], kind) == report
        with pytest.raises(ValueError):
            inspect(pack, '0' * 64, kind)
        recover(pack, tmp_path / 'copy', expected=report['generation'])
    assert (tmp_path / 'copy' / payload).read_bytes() == b'fixture'
    assert (tmp_path / 'copy' / path).read_text() == metadata


def test_duplicate_snap_name(tmp_path):
    pytest.importorskip('yaml')
    src = tmp_path / 'src'
    (src / 'meta').mkdir(parents=True)
    (src / 'meta/snap.yaml').write_text('name: one\nname: two\napps: {a: {command: x}}')
    with pytest.raises(ValueError, match='duplicate'):
        capture(src, tmp_path / 'dest', 'snap')
    assert not (tmp_path / 'dest').exists()
