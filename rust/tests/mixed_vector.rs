// SPDX-License-Identifier: MIT
use std::{fs, path::PathBuf, process::Command};

pub const ENDS: [usize; 3] = [4096, 65536, 4194304];
pub const SIZE: usize = 4194304 + 19;
pub const LAYOUTS: [&str; 2] = ["stream", "paged"];
pub const TINY: [usize; 5] = [0, 1, 3, 32, 33];

pub struct Fixture {
    pub dir: PathBuf,
    pub rows: Vec<Vec<String>>,
}
impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.dir);
    }
}
impl Fixture {
    pub fn new() -> Self {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../..");
        let dir = std::env::temp_dir().join(format!("mixed-{}", std::process::id()));
        fs::create_dir(&dir).unwrap();
        let mut fixture = Self { dir, rows: vec![] };
        let result = Command::new("python3")
            .env("PYTHONPATH", root.join("python"))
            .arg("-B")
            .arg(root.join("rust/tests/mixed_vector.py"))
            .arg(&fixture.dir)
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        fixture.rows = String::from_utf8(result.stdout)
            .unwrap()
            .lines()
            .map(|s| s.split_whitespace().map(String::from).collect())
            .collect();
        assert_eq!(fixture.rows.len(), 6);
        println!("mixed head {}", fixture.rows[3][0]);
        fixture
    }
}

// No expected bytes come from a package reader.
pub fn expected(layout: usize, generation: usize) -> Vec<u8> {
    let mut data: Vec<u8> = (0..SIZE)
        .map(|i| ((i + layout * 71 + i / 4096 + i / 65536) % 251) as u8)
        .collect();
    for (step, &end) in ENDS[..generation].iter().enumerate() {
        data[end - 1] = 251 + layout as u8;
        data[end] = 253 + step as u8;
    }
    data
}
