from io import BytesIO
import os
import platform
import subprocess
import shutil
import pytest
from ozma_sdk.ozmapack import Package
from ozma_sdk.ozmapack_git import git, snapshot, publish, checkout
from ozma_sdk.ozmapack_build import build, executable, verified_binaries
from ozma_sdk.ozmaos_pack import release

def test_truncated_machine_field(tmp_path):
    target = "x86_64-linux"
    key = "bin:demo:" + target
    # EOF after the low byte of the two-byte e_machine field.
    data = b"\x7fELF\x02\x01" + bytes(12) + b"\x3e"
    index = release("application", "demo", "1", target,
                    {"build:source": BytesIO(b"{}"), key: BytesIO(data)})
    with Package.create(tmp_path / "binary") as pack:
        with pack.workspace(expected=pack.head) as w:
            w.put("build:source", b"{}", kind="org.ozma.build/1")
            w.put(key, data, kind="org.ozma.executable/1", metadata={"name": "demo", "target": target})
            w.put("release.json", index)
        with pytest.raises(ValueError, match="incompatible ELF"):
            verified_binaries(pack, pack.head, target)


@pytest.fixture
def source(tmp_path, monkeypatch):
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv("GIT_" + role + "_NAME", "Fixture")
        monkeypatch.setenv("GIT_" + role + "_EMAIL", "fixture@example.invalid")
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "demo.c").write_text(
        "#include <stdio.h>\nint main(void){puts(MSG);return 0;}\n"
    )
    (repo / "tool").write_bytes(b"demo")
    (repo / "tool").chmod(0o755)
    (repo / "link").symlink_to("/missing")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    path = tmp_path / "source.ozma"
    info = snapshot(repo, path)
    (repo / "demo.c").write_text("uncommitted")
    return repo, path, info


def test_git_publication(tmp_path, source):
    repo, path, info = source
    remote = tmp_path / "upstream"
    git(repo, "clone", "-q", "--bare", str(repo), remote)
    git(repo, "remote", "add", "origin", remote)
    with Package.open(path, writable=True) as p:
        checkout(p, p.head, tmp_path / "work")
        assert (tmp_path / "work/link").read_bytes() == b"/missing" and not (
            tmp_path / "work/link"
        ).is_symlink()
        with p.workspace(expected=info["head"]) as w:
            w.put(
                "file:tool", b"changed", metadata={"path": "tool", "git_mode": "100755"}
            )
        args = (p, p.head, repo, "origin", "main", info["commit"], "update")
        preview = publish(*args)
        with pytest.raises(ValueError):
            publish(*args, review="bad")
        assert git(remote, "rev-parse", "main").decode().strip() == info["commit"]
        assert publish(*args, review=preview["review"])["applied"]
        assert git(remote, "diff", "--name-only", info["commit"], "main") == b"tool\n"
        assert git(remote, "show", "main:tool") == b"changed"
        with pytest.raises(ValueError):
            publish(*args, review=preview["review"])


@pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() not in ("x86_64", "aarch64")
    or not shutil.which("cc")
    or not os.path.exists("/usr/include/openssl/evp.h"),
    reason="Linux C toolchain with OpenSSL required",
)
@pytest.mark.parametrize("count", [1, 2])
def test_binary(tmp_path, source, count):
    _, path, info = source
    binary = tmp_path / "release"
    exe = tmp_path / "run"
    targets = [
        {
            "name": name,
            "target": platform.machine() + "-linux",
            "argv": ["sh", "-ec", f'''cc demo.c -DMSG='"{name}"' -o "$OZMA_OUTPUT"'''],
        }
        for name in ["first", "second"][:count]
    ]
    recipe = {"id": "org.example.demo", "version": "1", "binaries": targets}
    with Package.open(path) as p:
        with pytest.raises(ValueError):
            build(p, "bad", binary, recipe)
        result = build(p, info["head"], binary, recipe)
    with Package.open(binary, writable=True) as p:
        assert executable(p, p.head, exe)["release"] == result["release"]
        with p.workspace(expected=p.head) as w:
            w.put("build:source", b"changed")
        with pytest.raises(ValueError):
            executable(p, p.head, tmp_path / "bad")
    path.unlink()
    binary.unlink()
    for t in targets:
        assert (
            subprocess.check_output([exe] + ([t["name"]] if count > 1 else [])).strip()
            == t["name"].encode()
        )
    with exe.open("ab") as f:
        f.write(b"!")
    assert subprocess.run([exe, "first"]).returncode == 126
