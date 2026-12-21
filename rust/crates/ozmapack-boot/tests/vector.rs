use ozmapack_boot::{lookup, Device, Error};
use std::process::Command;
struct Image(Vec<u8>);
#[test]
fn native_readonly() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../python");
    let result=Command::new("python3").env("PYTHONPATH",root).env("ZIP",if cfg!(feature="deflate"){"1"}else{"0"}).arg("-c").arg(r#"
from ozma_sdk import Package
from ozma_sdk.ozmapack_ro import export
from pathlib import Path
import os,sys,tempfile
with tempfile.TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p') as p:
    with p.workspace(expected=p.head) as w:
        for i in range(50):w.put(str(i),b'a'*8192)
        for i in range(56):w.relate('edge'+str(i),'a','uses','b')
        w.put('tiny',b'123')
    old=p.head
    with p.workspace(expected=p.head) as w:w.retire('11');w.retire('edge2')
    path=Path(tmp)/'r';info=export(p,path,expected=p.head,compress=os.getenv('ZIP')=='1',block_size=4096)
    sys.stdout.buffer.write(bytes.fromhex(info['pin']+old)+path.read_bytes())
"#).output().unwrap();
    assert!(
        result.status.success(),
        "{:?}",
        String::from_utf8_lossy(&result.stderr)
    );
    let pin = result.stdout[..32].try_into().unwrap();
    let old = result.stdout[32..64].try_into().unwrap();
    let mut bytes = Image(result.stdout[64..].to_vec());
    let mut page = [0; 4096];
    let mut scratch = [0; 4096];
    let mut out = [0; 4096];
    let image = ozmapack_boot::readonly::Image::open(&bytes, pin, &mut page).unwrap();
    assert!(image.resolve("11", "native", None, &mut page).is_err());
    let r = image.resolve("11", "native", Some(old), &mut page).unwrap();
    assert_eq!(r.size(), 8192);
    assert_eq!(
        image.read_block(&r, 1, &mut page, &mut scratch, &mut out),
        Ok(4096)
    );
    assert_eq!(out, [b'a'; 4096]);
    let tiny = image.resolve("tiny", "native", None, &mut page).unwrap();
    assert_eq!(
        image.read_block(&tiny, 0, &mut page, &mut scratch, &mut out),
        Ok(3)
    );
    assert_eq!(&out[..3], b"123");
    let mut ids = [[0; 32]; 128];
    assert_eq!(image.change_ids(old, 0, &mut ids, &mut page), Ok(107));
    assert_eq!(
        image.change_ids(image.head(), 0, &mut ids, &mut page),
        Ok(2)
    );
    assert_eq!(
        image.edge_revision_ids("a", false, old, &mut 0, &mut ids, &mut page),
        Ok(56)
    );
    let mut cursor = 0;
    assert_eq!(
        image.edge_revision_ids(
            "b",
            true,
            image.head(),
            &mut cursor,
            &mut ids[..20],
            &mut page
        ),
        Ok(20)
    );
    assert_eq!(
        image.edge_revision_ids("b", true, image.head(), &mut cursor, &mut ids, &mut page),
        Ok(35)
    );
    let n = bytes.0.len();
    bytes.0[n - 1] ^= 1;
    let image = ozmapack_boot::readonly::Image::open(&bytes, pin, &mut page).unwrap();
    assert!(image.resolve("11", "native", Some(old), &mut page).is_err());
}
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
