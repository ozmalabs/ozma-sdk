// SPDX-License-Identifier: MIT
#[path = "../../../tests/mixed_vector.rs"]
mod mixed_vector;
use mixed_vector::*;
use ozmapack::Package;

#[test]
fn mixed_ranges() {
    let f = Fixture::new();
    let p = Package::open(f.dir.join("archive")).unwrap();
    assert!(Package::open(f.dir.join("aligned")).is_err());
    assert_eq!(p.head().unwrap(), f.rows[3][0]);
    for g in (0..4).rev() {
        let point = &f.rows[g][0];
        let read = |key: &str, off: usize, len: usize| {
            p.read(point, key, "native", off as u64, len as u64)
        };
        for (j, name) in LAYOUTS.iter().enumerate() {
            let data = expected(j, g);
            for end in ENDS {
                assert_eq!(read(name, end - 7, 17).unwrap(), &data[end - 7..end + 10]);
            }
            assert_eq!(read(name, SIZE - 5, 30).unwrap(), &data[SIZE - 5..]);
            assert!(read(name, SIZE + 1, 1).unwrap().is_empty());
            assert!(read(name, 4096, 0).unwrap().is_empty());
            assert!(read(name, 0, 8388609).is_err());
            assert!(read(name, 0, SIZE).unwrap() == data, "{name} at {g}");
            for n in TINY {
                assert_eq!(
                    read(&format!("{name}-{n}"), 0, 40).unwrap(),
                    vec![65 + j as u8; n]
                );
            }
        }
        let gone = read("gone", 0, 3);
        if g == 0 {
            assert_eq!(gone.unwrap(), b"old");
        } else {
            assert!(gone.is_err());
        }
    }
}
