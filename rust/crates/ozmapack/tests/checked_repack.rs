// SPDX-License-Identifier: MIT
use ozmapack::Package;
use std::{fs, path::Path, process::Command};

#[test]
fn mixed_checked_history_after_standalone() {
    let repo = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let dir = std::env::temp_dir().join(format!("checked-repack-{}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let output = Command::new("python3")
        .env("PYTHONPATH", repo.join("python"))
        .arg("-B")
        .arg(repo.join("rust/tests/checked_repack.py"))
        .arg(&dir)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let text = String::from_utf8(output.stdout).unwrap();
    let points: Vec<_> = text
        .lines()
        .map(|s| s.split_whitespace().next().unwrap())
        .collect();
    assert_eq!(points.len(), 4);
    let original = Package::open(dir.join("original")).unwrap();
    let restored = Package::open(dir.join("restored")).unwrap();
    assert_eq!(original.head().unwrap(), points[1]);
    assert_eq!(restored.head().unwrap(), points[3]);
    let prefix: Vec<u8> = (0..65536).map(|i| (i % 251) as u8).collect();
    for g in (0..4).rev() {
        for key in ["index", "log", "media"] {
            let mut data = prefix.repeat(2);
            match key {
                "index" => {
                    data.extend(vec![b'i'; 4097]);
                    if g >= 2 {
                        data[65534..65538].copy_from_slice(b"EDIT");
                    }
                }
                "log" => {
                    data.extend_from_slice(&prefix[..4096]);
                    if g >= 2 {
                        data.extend(vec![b'L'; 16385]);
                    }
                }
                _ => data.extend([b'm'; 37]),
            }
            let read = |p: &Package| p.read(points[g], key, "native", 0, 200000);
            assert!(read(&restored).unwrap() == data, "{g} {key}");
            if g < 2 {
                assert!(read(&original).unwrap() == data);
            } else {
                assert!(read(&original).is_err());
            }
        }
    }
    drop((original, restored));
    fs::remove_dir_all(dir).unwrap();
}
