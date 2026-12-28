// SPDX-License-Identifier: MIT
#![cfg(feature = "aligned")]
#![forbid(unsafe_code)]

use ozmapack::{AlignedPackage, Package, ReadPin};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{fs, path::PathBuf, process::Command};

struct Fixture {
    dir: PathBuf,
    meta: Value,
}

impl Drop for Fixture {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.dir).unwrap();
    }
}

impl Fixture {
    fn new(label: &str) -> Self {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
        let dir =
            std::env::temp_dir().join(format!("ozmapack-aligned-{}-{label}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let mut f = Self {
            dir,
            meta: Value::Null,
        };
        let output = Command::new("python3")
            .env("PYTHONPATH", root.join("python"))
            .arg("-B")
            .arg(root.join("rust/tests/aligned_vector.py"))
            .arg(&f.dir)
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        f.meta = serde_json::from_slice(&output.stdout).unwrap();
        f
    }
    fn head(&self, g: usize) -> &str {
        self.meta["points"][g]["head"].as_str().unwrap()
    }
    fn pin<'a>(&'a self, g: usize, key: &'a str) -> ReadPin<'a> {
        ReadPin {
            package: "aligned-vector",
            point: self.head(g),
            resource: if key == "alt" { "paged" } else { key },
            representation: if key == "alt" { "alt" } else { "native" },
            revision: self.meta["points"][g]["rev"][key].as_str().unwrap(),
        }
    }
    fn open(&self, path: &str) -> AlignedPackage {
        AlignedPackage::open(self.dir.join(path), self.head(2), 8 << 20).unwrap()
    }
}

#[test]
fn mixed_snapshots_and_explicit_history() {
    let f = Fixture::new("history");
    let compact = Package::open(f.dir.join("compact")).unwrap();
    assert!(AlignedPackage::open(f.dir.join("compact"), f.head(2), 8 << 20).is_err());
    for file in ["live", "4096", "65536", "131072", "interior"] {
        assert!(Package::open(f.dir.join(file)).is_err());
        let p = f.open(file);
        for g in (0..3).rev() {
            for (j, name) in ["stream", "paged", "grouped"].iter().enumerate() {
                let mut expected: Vec<_> = (0..65553).map(|i| ((i + 17 * j) % 251) as u8).collect();
                for end in [4096, 65536].into_iter().take(g) {
                    expected[end - 1..end + 1].copy_from_slice(b"XY");
                }
                let pin = f.pin(g, name);
                assert!(p.read(pin, 0, 70000).unwrap() == expected);
                for start in [4093, 16382, 65534, 65552] {
                    let bytes = p.read(pin, start, 7).unwrap();
                    assert_eq!(
                        bytes,
                        &expected[start as usize..expected.len().min(start as usize + 7)]
                    );
                    assert_eq!(
                        bytes,
                        compact.read(pin.point, name, "native", start, 7).unwrap()
                    );
                }
                assert!(p.read(pin, u64::MAX, 10).unwrap().is_empty());
            }
            assert_eq!(p.read(f.pin(g, "alt"), 0, 7).unwrap(), b"preview");
            assert!(p.read(f.pin(g, "empty"), 0, 10).unwrap().is_empty());
        }
        let gone = f.pin(0, "gone");
        assert_eq!(p.read(gone, 0, 4).unwrap(), b"old");
        assert!(p
            .read(
                ReadPin {
                    point: f.head(1),
                    ..gone
                },
                0,
                1
            )
            .is_err());
        assert_eq!(p.read(f.pin(2, "gone"), 0, 4).unwrap(), b"new");
        for wrong in [
            ReadPin {
                point: "unknown",
                ..gone
            },
            ReadPin {
                package: "other",
                ..gone
            },
            ReadPin {
                point: f.head(2),
                ..gone
            },
            ReadPin {
                representation: "alt",
                ..gone
            },
            ReadPin {
                resource: "paged",
                ..gone
            },
        ] {
            assert!(p.read(wrong, 0, 0).is_err());
        }
        assert!(p.read(gone, 0, 8_388_609).is_err());
    }
}

#[test]
fn publication_and_catalog_limits() {
    let f = Fixture::new("slots");
    let dest = f.dir.join("probe");
    let cap = f.meta["limit"].as_u64().unwrap();
    for n in [0, cap - 1] {
        assert!(AlignedPackage::open(f.dir.join("4096"), f.head(2), n).is_err());
    }
    AlignedPackage::open(f.dir.join("4096"), f.head(2), cap).unwrap();
    let live = fs::read(f.dir.join("live")).unwrap();
    let slot = 65536;
    let open = |bytes: &[u8], g| {
        fs::write(&dest, bytes).unwrap();
        AlignedPackage::open(&dest, f.head(g), 8 << 20)
    };
    let mut torn = live.clone();
    torn[slot] ^= 1;
    assert!(open(&torn, 2).is_err());
    assert_eq!(
        open(&torn, 1).unwrap().read(f.pin(1, "alt"), 0, 7).unwrap(),
        b"preview"
    );
    let mut even = fs::read(f.dir.join("even")).unwrap();
    open(&even, 1).unwrap();
    even[0] ^= 1;
    open(&even, 0).unwrap();
    assert!(open(&live[..slot + 100], 2).is_err());
    assert!(open(&live[..live.len() - 1], 1).is_err());
    let mut bad = live.clone();
    *bad.last_mut().unwrap() ^= 1;
    for g in [1, 2] {
        assert!(open(&bad, g).is_err());
    }
    // With a valid checksum, even a malformed older slot is fatal.
    for index in [0, 8, 12, 16, 24, 32, 40, slot + 48] {
        let mut bad = live.clone();
        bad[index] ^= 1;
        let base = index / slot * slot;
        let hash = Sha256::digest(&bad[base..base + 112]);
        bad[base + 112..base + 144].copy_from_slice(&hash);
        assert!(open(&bad, 2).is_err(), "field {index}");
    }
}

#[test]
fn invalid_catalog_and_visited_blocks() {
    let f = Fixture::new("corruption");
    for case in ["version", "application", "view", "extra", "package", "head"] {
        assert!(
            AlignedPackage::open(f.dir.join(case), f.head(2), 8 << 20).is_err(),
            "{case}"
        );
    }
    for case in [
        "short",
        "text",
        "reserved",
        "unaligned",
        "long",
        "cross",
        "overflow",
        "wrong_leaf",
        "wrong_revision",
        "wrong_binding",
        "corrupt_leaf",
    ] {
        let pack = f.open(case);
        assert!(pack.read(f.pin(2, "alt"), 0, 1).is_err(), "{case}");
    }
    assert!(f.open("branch").read(f.pin(2, "stream"), 0, 1).is_err());
}

#[cfg(unix)]
#[test]
fn no_source_writes_or_sidecars() {
    use std::os::unix::fs::PermissionsExt;
    let f = Fixture::new("readonly");
    let dir = f.dir.join("inputs");
    fs::create_dir(&dir).unwrap();
    let file = dir.join("volume");
    let mut data = fs::read(f.dir.join("live")).unwrap();
    data.extend_from_slice(b"unpublished suffix");
    fs::write(&file, &data).unwrap();
    fs::set_permissions(&file, fs::Permissions::from_mode(0o400)).unwrap();
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o500)).unwrap();
    let before = fs::metadata(&file).unwrap();
    let pack = AlignedPackage::open(&file, f.head(2), 8 << 20).unwrap();
    assert_eq!(pack.read(f.pin(0, "gone"), 0, 4).unwrap(), b"old");
    drop(pack);
    assert!(AlignedPackage::open(&file, f.head(0), 8 << 20).is_err());
    assert_eq!(fs::read_dir(&dir).unwrap().count(), 1);
    let after = fs::metadata(&file).unwrap();
    assert_eq!(before.permissions(), after.permissions());
    assert_eq!(before.modified().unwrap(), after.modified().unwrap());
    assert!(fs::read(&file).unwrap() == data);
    fs::set_permissions(&dir, fs::Permissions::from_mode(0o700)).unwrap();
    let held = AlignedPackage::open(&file, f.head(2), 8 << 20).unwrap();
    fs::rename(f.dir.join("even"), &file).unwrap();
    assert!(AlignedPackage::open(&file, f.head(2), 8 << 20).is_err());
    assert_eq!(held.read(f.pin(2, "gone"), 0, 4).unwrap(), b"new");
}
