import pytest
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_guest import stage


def test_rejects_nonempty_root_and_unsafe_command(tmp_path):
    with pytest.raises(ValueError, match='empty'):
        stage(tmp_path / 'missing', '0' * 64, tmp_path, 'flatpak', 'bin/x')
    for command in ('../x', 'bin/x\n', 'x;id', '/x', 'a//x'):
        with pytest.raises(ValueError, match='unsafe'):
            stage(tmp_path / 'missing', '0' * 64, tmp_path / 'empty', 'flatpak', command)


def test_rejects_links_without_partial_projection(tmp_path):
    with Package.create(tmp_path / 'pack') as pack:
        with pack.workspace(expected=pack.head) as w:
            w.put('entry:files/bin/editor', b'not run', kind='file', metadata={'mode': 0o755})
            w.put('entry:files/link', b'/etc/passwd', kind='symlink')
        pin = pack.head
    with pytest.raises(ValueError, match='unsupported guest entry'):
        stage(tmp_path / 'pack', pin, tmp_path / 'root', 'flatpak', 'bin/editor')
    assert not (tmp_path / 'root').exists()
