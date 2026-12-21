use ozmapack_boot::{lookup, Device, Error};
use std::process::Command;
struct Image(Vec<u8>);
impl Device for Image {
    fn read_exact(&self, offset: u64, out: &mut [u8]) -> Result<(), Error> {
        let a = offset as usize;
        out.copy_from_slice(self.0.get(a..a + out.len()).ok_or(Error::Read)?);
        Ok(())
    }
}
#[test]
fn python_boot_vector() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../python");
    let result = Command::new("python3")
        .env("PYTHONPATH", root)
        .arg("-c")
        .arg(
            r#"
from ozma_sdk import Package
from ozma_sdk.ozmapack_boot import export
from pathlib import Path
import sys,tempfile
with tempfile.TemporaryDirectory() as t,Package.create(Path(t)/'p') as p:
    keys=[f'part:{i:02}' for i in range(18)]
    with p.workspace(expected=p.head) as w:
        for name in keys:w.put(name,b'X'*4100)
    image=Path(t)/'boot'
    sys.stdout.buffer.write(bytes.fromhex(export(p,image,keys))+image.read_bytes())
"#,
        )
        .output()
        .unwrap();
    assert!(result.status.success());
    let pin = result.stdout[..32].try_into().unwrap();
    let mut image = Image(result.stdout[32..].to_vec());
    let entry = lookup(&image, pin, "part:17").unwrap();
    entry.verify(&image).unwrap();
    image.0[entry.offset as usize] ^= 1;
    assert_eq!(entry.verify(&image), Err(Error::Invalid));
    image.0[4096] ^= 1;
    assert!(lookup(&image, pin, "part:17").is_err());
}
