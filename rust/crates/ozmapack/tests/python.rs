use std::process::Command;

#[test]
fn cross_language_vector() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../python");
    let path = std::env::temp_dir().join(format!("ozmapack-{}.ozma", std::process::id()));
    let result = Command::new("python3")
        .env("PYTHONPATH", root)
        .arg("-c")
        .arg(
            r#"
import sys
from ozma_sdk import Package
with Package.create(sys.argv[1],package_id='vector') as p:
    with p.workspace(expected=p.head) as w:w.put('greeting',b'hello')
    with p.workspace(expected=p.head) as w:w.put('α',b'a'*4194304+b'bc',metadata={'s':'café'})
"#,
        )
        .arg(&path)
        .status()
        .unwrap();
    assert!(result.success());
    let p = ozmapack::Package::open(&path).unwrap();
    let first = "c3173279e142b947dc03fa3ddf9c6bbd436a0d8681f8ddf7427e2601c7f88630";
    assert_eq!(p.read(first, "greeting", "native", 1, 3).unwrap(), b"ell");
    assert_eq!(
        p.read(&p.head().unwrap(), "α", "native", 4194303, 5)
            .unwrap(),
        b"abc"
    );
    drop(p);
    std::fs::remove_file(path).unwrap();
}
