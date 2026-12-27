// SPDX-License-Identifier: MIT
use ozmapack::{LeafBudget, Package, ReadPin};
use std::{fs, io, path::PathBuf, process::Command};

struct Scratch(PathBuf);
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn historical_thin_ranges() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let path = std::env::temp_dir().join(format!("thin-{}", std::process::id()));
    fs::create_dir(&path).unwrap();
    let _scratch = Scratch(path.clone());
    let fixture = Command::new("python3")
        .env("PYTHONPATH", root.join("python"))
        .arg("-B")
        .arg(root.join("rust/tests/thin_vector.py"))
        .arg(&path)
        .output()
        .unwrap();
    assert!(
        fixture.status.success(),
        "{}",
        String::from_utf8_lossy(&fixture.stderr)
    );
    type Row = (usize, String, String, String, Vec<(u64, u64)>);
    let rows: Vec<Row> = serde_json::from_slice(&fixture.stdout).unwrap();
    assert_eq!(rows.len(), 12);
    let original = fs::read(path.join("thin")).unwrap();
    let p = Package::open(path.join("thin")).unwrap();
    let mut budget = LeafBudget {
        calls: 1000,
        bytes: 8 * 1024 * 1024,
    };
    let mut reads = 0;
    for (generation, point, name, revision, ranges) in rows.iter().rev() {
        let pin = ReadPin {
            package: "thin-vector",
            point,
            resource: name,
            representation: "native",
            revision,
        };
        let data = fs::read(path.join(format!("{generation}-{name}"))).unwrap();
        for &(off, n) in ranges {
            let mut pos = off;
            let got = p
                .read_thin(pin, off, n, &mut budget, |request| {
                    assert_eq!(request.pin, pin);
                    assert_eq!(request.resource_offset, pos);
                    assert!(
                        request.length > 0 && request.leaf_offset + request.length <= request.size
                    );
                    pos += request.length;
                    Ok(fs::read(path.join("leaves").join(request.digest))?)
                })
                .unwrap();
            assert_eq!(
                got,
                data[(off as usize).min(data.len())..((off + n) as usize).min(data.len())]
            );
            assert_eq!(pos, off + got.len() as u64);
            reads += 1;
        }
    }
    println!(
        "{reads} thin ranges; {} leaf calls; {} full bytes",
        1000 - budget.calls,
        8 * 1024 * 1024 - budget.bytes
    );
    let (_, point, name, revision, _) = &rows[3];
    let pin = ReadPin {
        package: "thin-vector",
        point,
        resource: name,
        representation: "native",
        revision,
    };
    assert_eq!(name, "index");
    assert!(p.read(point, name, "native", 0, 1).is_err());
    for wrong in [
        ReadPin {
            package: "other",
            ..pin
        },
        ReadPin {
            point: &rows[0].1,
            ..pin
        },
        ReadPin {
            revision: &rows[0].3,
            ..pin
        },
        ReadPin {
            resource: "tiny",
            ..pin
        },
        ReadPin {
            representation: "other",
            ..pin
        },
    ] {
        assert!(p.read_thin(wrong, 0, 1, &mut budget, |_| panic!()).is_err());
    }
    for bad in ["missing", "corrupt", "child", "full"] {
        let other = Package::open(path.join(bad)).unwrap();
        assert!(other
            .read_thin(pin, 0, 1, &mut budget, |_| panic!())
            .is_err());
    }
    assert!(p
        .read_thin(pin, 0, 8388609, &mut budget, |_| panic!())
        .is_err());
    let mut limit = LeafBudget {
        calls: 2,
        bytes: 8192,
    };
    let mut shared = LeafBudget {
        calls: 3,
        bytes: 8192,
    };
    for off in [0, 4096] {
        let got = p
            .read_thin(pin, off, 1, &mut shared, |r| {
                Ok(fs::read(path.join("leaves").join(r.digest))?)
            })
            .unwrap();
        assert_eq!(got, [0]);
    }
    assert!(p.read_thin(pin, 0, 1, &mut shared, |_| panic!()).is_err());
    assert_eq!((shared.calls, shared.bytes), (1, 0));
    assert!(p
        .read_thin(pin, 0, 0, &mut shared, |_| panic!())
        .unwrap()
        .is_empty());
    let mut first = None;
    let err = p
        .read_thin(pin, 4095, 3, &mut limit, |r| {
            if let Some(ref id) = first {
                assert_eq!(id, r.digest);
                assert_eq!((r.resource_offset, r.leaf_offset, r.length), (4096, 0, 2));
                return Err(io::Error::from(io::ErrorKind::PermissionDenied).into());
            }
            first = Some(r.digest.to_string());
            assert_eq!(
                (r.resource_offset, r.leaf_offset, r.length),
                (4095, 4095, 1)
            );
            Ok(fs::read(path.join("leaves").join(r.digest))?)
        })
        .unwrap_err();
    assert_eq!(
        err.downcast_ref::<io::Error>().unwrap().kind(),
        io::ErrorKind::PermissionDenied
    );
    assert_eq!((limit.calls, limit.bytes), (0, 0));
    // An unchanged revision at another point still needs a fresh decision.
    let tiny = ReadPin {
        resource: "tiny",
        point: &rows[2].1,
        revision: &rows[2].3,
        ..pin
    };
    assert_eq!(rows[2].3, rows[5].3);
    let mut per_pin = LeafBudget { calls: 2, bytes: 8 };
    let mut provider =
        |r: ozmapack::LeafRequest<'_>| -> Result<Vec<u8>, Box<dyn std::error::Error>> {
            if r.pin != tiny {
                return Err(io::Error::from(io::ErrorKind::PermissionDenied).into());
            }
            Ok(fs::read(path.join("leaves").join(r.digest))?)
        };
    assert_eq!(
        p.read_thin(tiny, 0, 4, &mut per_pin, &mut provider)
            .unwrap(),
        b"tiny"
    );
    let later = ReadPin {
        point: &rows[5].1,
        ..tiny
    };
    assert!(p
        .read_thin(later, 0, 4, &mut per_pin, &mut provider)
        .is_err());
    assert_eq!((per_pin.calls, per_pin.bytes), (0, 0));
    for (calls, bytes) in [(0, 4096), (1, 4095)] {
        let mut small = LeafBudget { calls, bytes };
        assert!(p.read_thin(pin, 1, 1, &mut small, |_| panic!()).is_err());
        assert_eq!((small.calls, small.bytes), (calls, bytes));
    }
    let mut exact = LeafBudget {
        calls: 3,
        bytes: 3 * 4096,
    };
    for len in [4095, 4097, 4096] {
        assert!(p
            .read_thin(pin, 0, 1, &mut exact, |r| {
                let mut b = fs::read(path.join("leaves").join(r.digest))?;
                b.resize(len, 0);
                b[len - 1] ^= 1;
                Ok(b)
            })
            .is_err());
    }
    assert_eq!((exact.calls, exact.bytes), (0, 0));
    assert!(p.read_thin(pin, 0, 1, &mut exact, |_| panic!()).is_err());
    assert_eq!(original, fs::read(path.join("thin")).unwrap());
}
