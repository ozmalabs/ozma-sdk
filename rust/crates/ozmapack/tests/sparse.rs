// SPDX-License-Identifier: MIT
use ozmapack::{LeafBudget, Package, ReadPin};
use std::{fs, path::PathBuf, process::Command};

type Point = (String, String, u32, u64);
type Call = (String, u64, u64, u64, u64);
type Row = (usize, u64, u64, Vec<u8>, Vec<Call>);

struct Scratch(PathBuf);
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn sparse_history_windows() {
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let dir = std::env::temp_dir().join(format!("sparse-{}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let _scratch = Scratch(dir.clone());
    let status = Command::new("python3")
        .env("PYTHONPATH", repo.join("python"))
        .arg("-B")
        .arg(repo.join("rust/tests/sparse.py"))
        .arg(&dir)
        .status()
        .unwrap();
    assert!(status.success());
    let (points, rows): (Vec<Point>, Vec<Row>) =
        serde_json::from_slice(&fs::read(dir.join("windows.json")).unwrap()).unwrap();
    assert_eq!(rows.len(), 44);
    let calls = rows.iter().flat_map(|r| &r.4).count() as u64;
    let bytes = rows.iter().flat_map(|r| &r.4).map(|c| c.1).sum::<u64>();
    let mut budget = LeafBudget { calls, bytes };
    let full = Package::open(dir.join("compact")).unwrap();
    let thin = Package::open(dir.join("thin")).unwrap();
    let mut charged = (0, 0);
    for (phase, off, n, want, expected) in &rows {
        let pin = ReadPin {
            package: "sparse-test",
            point: &points[*phase].0,
            resource: "file",
            representation: "native",
            revision: &points[*phase].1,
        };
        assert_eq!(
            &full.read(pin.point, "file", "native", *off, *n).unwrap(),
            want
        );
        let mut trace = Vec::new();
        let result = thin
            .read_thin(pin, *off, *n, &mut budget, |r| {
                assert_eq!(r.pin, pin);
                let call = (
                    r.digest.to_owned(),
                    r.size,
                    r.resource_offset,
                    r.leaf_offset,
                    r.length,
                );
                assert_eq!(call, expected[trace.len()]);
                trace.push(call);
                Ok(fs::read(dir.join("leaves").join(r.digest))?)
            })
            .unwrap();
        assert_eq!(&result, want);
        assert_eq!(&trace, expected);
        charged.0 += expected.len() as u64;
        charged.1 += expected.iter().map(|c| c.1).sum::<u64>();
        assert_eq!((calls - budget.calls, bytes - budget.bytes), charged);
    }
    assert_eq!((budget.calls, budget.bytes), (0, 0));
    assert_eq!((calls, bytes), (50, 167986));
}
