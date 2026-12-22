//! Single-resource OZMARO01 writer for bounded, uncompressed evidence increments.
use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeMap, fs::OpenOptions, io::Write, os::unix::fs::OpenOptionsExt, path::Path,
};
type Hash = [u8; 32];
const ZERO: Hash = [0; 32];
const PAGE: usize = 4096;
const BLOCK: usize = 65536;
const NAME: &str = "provider-evidence";
const KIND: &str = "org.ozma.provider-evidence/1";
fn hash(data: impl AsRef<[u8]>) -> Hash {
    Sha256::digest(data).into()
}
fn hex(h: Hash) -> String {
    h.iter().map(|b| format!("{b:02x}")).collect()
}
fn key(tag: u8, h: Hash, n: u64) -> Vec<u8> {
    [&[tag][..], &h, &n.to_be_bytes()].concat()
}
fn reference(offset: u64, len: u32, h: Hash) -> Vec<u8> {
    [
        &offset.to_le_bytes()[..],
        &len.to_le_bytes(),
        &len.to_le_bytes(),
        &h,
    ]
    .concat()
}
fn store(out: &mut Vec<u8>, data: &[u8]) -> Vec<u8> {
    let r = reference(out.len() as u64, data.len() as u32, hash(data));
    out.extend(data);
    r
}

fn encode(e: &Value) -> Result<(Vec<u8>, String), String> {
    let data = e.to_string();
    let data = data.as_bytes();
    if data.len() > 32 * BLOCK {
        return Err("evidence exceeds image profile".into());
    }
    let chunks: Vec<_> = data
        .chunks(BLOCK)
        .map(|b| json!([hex(hash([&[0][..], b].concat())), b.len()]))
        .collect();
    let (root, height) = if chunks.len() == 1 {
        (chunks[0][0].clone(), 0)
    } else {
        (json!(hex(hash(json!(["branch", chunks]).to_string()))), 1)
    };
    let rev = hash(
        json!([
            "revision",
            NAME,
            "native",
            KIND,
            "{}",
            root,
            data.len(),
            height
        ])
        .to_string(),
    );
    let id = format!(
        "evidence-{}",
        e["metadata"]["installation"]
            .as_str()
            .ok_or("missing installation")?
    );
    let genesis = hash(json!(["generation", id, 0, null, []]).to_string());
    let change = hash(json!(["change", NAME, "native", null, hex(rev), null, "{}"]).to_string());
    let head = hash(json!(["generation", id, 1, hex(genesis), [hex(change)]]).to_string());
    let mut out = vec![0; PAGE];
    let mut rows = BTreeMap::new();
    for (seq, h) in [(0, genesis), (1, head)] {
        rows.insert(key(b'G', h, 0), reference(seq, 0, ZERO));
        rows.insert(key(b'H', ZERO, seq), reference(0, 0, h));
    }
    rows.insert(
        key(b'B', hash(b"provider-evidence\0native"), 1),
        reference(data.len() as u64, 0, rev),
    );
    rows.insert(key(b'L', ZERO, 4096), reference(0, 0, change));
    for (k, v) in [
        (key(b'P', ZERO, 0), json!(id)),
        (
            key(b'M', rev, 0),
            json!([NAME, "native", KIND, {}, data.len(), root, height]),
        ),
        (
            key(b'C', change, 0),
            json!([1, 0, NAME, "native", null, hex(rev), null, "{}"]),
        ),
    ] {
        rows.insert(k, store(&mut out, v.to_string().as_bytes()));
    }
    for (i, block) in data.chunks(BLOCK).enumerate() {
        rows.insert(key(b'D', rev, i as u64), store(&mut out, block));
    }
    let offset = out.len().next_multiple_of(PAGE);
    out.resize(offset, 0);
    out.extend([0, rows.len() as u8]);
    for (k, v) in rows {
        out.extend(k);
        out.extend(v)
    }
    out.resize(offset + PAGE, 0);
    let digest = hash(&out[offset..]);
    let header = [
        &b"OZMARO01"[..],
        &(BLOCK as u32).to_le_bytes(),
        &0u32.to_le_bytes(),
        &(out.len() as u64).to_le_bytes(),
        &1u64.to_le_bytes(),
        &head,
        &(offset as u64).to_le_bytes(),
        &digest,
    ]
    .concat();
    out[..header.len()].copy_from_slice(&header);
    let pin = hex(hash(&out[..PAGE]));
    Ok((out, pin))
}

pub fn run(args: &[String]) -> Result<(), String> {
    match args {
        [op, src, path, tail @ ..] if op == "export" => {
            let base = match tail {
                [] => None,
                [flag, b] if flag == "--base" => Some(Path::new(b)),
                _ => return Err("expected --base REPLICA".into()),
            };
            let value = crate::provider_delta::export(Path::new(src), base)?;
            let (bytes, pin) = encode(&value)?;
            let mut f = OpenOptions::new()
                .create_new(true)
                .write(true)
                .mode(0o600)
                .open(path)
                .map_err(|_| "new image path required")?;
            f.write_all(&bytes)
                .and_then(|_| f.sync_all())
                .map_err(|_| "image write failed")?;
            println!("{}", json!({"pin":pin}));
            Ok(())
        }
        [op, path, pin, dest] if op == "apply" => {
            let e =
                crate::pack::evidence(Path::new(path), pin).map_err(|_| "invalid pinned image")?;
            let after = crate::provider_delta::apply(&e, Path::new(dest))?;
            println!("{}", json!({"after":after}));
            Ok(())
        }
        _ => Err("expected export REPLICA IMAGE [--base BASE] or apply IMAGE PIN DEST".into()),
    }
}
