use ozmapack_boot::{
    readonly::{Image, Resource},
    Device, Error,
};
use serde_json::Value;
use std::{fs::File, os::unix::fs::FileExt, path::Path};

const PAGE: usize = 4096;
const MAX_MANIFEST: u64 = 65536;
const MAX_FILE: u64 = 1048576;
pub fn evidence(path: &Path, pin: &str) -> Result<Value, u16> {
    let disk = Disk(File::open(path).map_err(|_| 404u16)?);
    let mut page = [0; PAGE];
    let img = image(&disk, pin, &mut page)?;
    let res = img
        .resolve("provider-evidence", "native", None, &mut page)
        .map_err(missing)?;
    if res.size() > 2 * MAX_FILE {
        return Err(413);
    }
    let mut raw = read_file(&img, &res, 0, res.size().min(MAX_FILE))?;
    if res.size() > MAX_FILE {
        raw.extend(read_file(&img, &res, MAX_FILE, res.size() - MAX_FILE)?);
    }
    serde_json::from_slice(&raw).map_err(|_| 400u16)
}

struct Disk(File);
impl Device for Disk {
    fn read_exact(&self, offset: u64, out: &mut [u8]) -> Result<(), Error> {
        self.0.read_exact_at(out, offset).map_err(|_| Error::Read)
    }
}
fn missing(e: Error) -> u16 {
    if e == Error::Missing {
        404u16
    } else {
        503u16
    }
}
fn valid_pin(pin: &str) -> bool {
    pin.len() == 64
        && pin
            .bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}
fn image<'a>(disk: &'a Disk, pin: &str, page: &mut [u8; PAGE]) -> Result<Image<'a, Disk>, u16> {
    if !valid_pin(pin) {
        return Err(404u16);
    }
    let mut hash = [0; 32];
    for (i, pair) in pin.as_bytes().as_chunks::<2>().0.iter().enumerate() {
        hash[i] = (pair[0] as char).to_digit(16).unwrap() as u8 * 16
            + (pair[1] as char).to_digit(16).unwrap() as u8;
    }
    Image::open(disk, hash, page).map_err(missing)
}
fn read_file(
    image: &Image<'_, Disk>,
    resource: &Resource,
    start: u64,
    len: u64,
) -> Result<Vec<u8>, u16> {
    if len > MAX_FILE {
        return Err(416u16);
    }
    let block = image.block_size() as u64;
    let mut out = vec![0; len as usize];
    let mut page = [0; PAGE];
    let mut scratch = vec![0; image.block_size()];
    let mut decoded = vec![0; image.block_size()];
    let mut done = 0usize;
    while done < out.len() {
        let absolute = start.checked_add(done as u64).ok_or(503u16)?;
        let index = absolute / block;
        let inner = (absolute % block) as usize;
        let n = (out.len() - done).min(decoded.len() - inner);
        let got = image
            .read_block(resource, index, &mut page, &mut scratch, &mut decoded)
            .map_err(|_| 503u16)?;
        if inner.checked_add(n).ok_or(503u16)? > got {
            return Err(503u16);
        }
        out[done..done + n].copy_from_slice(&decoded[inner..inner + n]);
        done += n;
    }
    Ok(out)
}
fn range(s: &str, size: u64) -> Result<(u64, u64), u16> {
    let spec = s.strip_prefix("bytes=").ok_or(416u16)?;
    if spec.contains(',') || spec.contains(' ') {
        return Err(416u16);
    }
    let (a, b) = spec.split_once('-').ok_or(416u16)?;
    if a.is_empty() || a.starts_with('+') || b.starts_with('+') {
        return Err(416u16);
    }
    let lo = a.parse::<u64>().map_err(|_| 416u16)?;
    let hi = if b.is_empty() {
        size.checked_sub(1).ok_or(416u16)?
    } else {
        b.parse::<u64>().map_err(|_| 416u16)?
    };
    if lo > hi || lo >= size {
        return Err(416u16);
    }
    let hi = hi.min(size.checked_sub(1).ok_or(416u16)?);
    Ok((lo, hi))
}
pub fn manifest(root: &Path, pin: &str, key: &str) -> Result<(Value, String, String), u16> {
    if !valid_pin(pin) {
        return Err(404u16);
    }
    inspect_file(&root.join(format!("{pin}.ozro")), pin, key)
}
pub fn inspect_file(path: &Path, pin: &str, key: &str) -> Result<(Value, String, String), u16> {
    inspect_checked(path, pin, key, None)
}
pub fn manifest_digest(path: &Path, pin: &str, key: &str) -> Result<(Value, String), String> {
    use sha2::{Digest, Sha256};
    let disk = Disk(File::open(path).map_err(|_| "missing image")?);
    let mut page = [0; PAGE];
    let img = image(&disk, pin, &mut page).map_err(|_| "invalid image")?;
    let res = img
        .resolve(key, "native", None, &mut page)
        .map_err(|_| "missing manifest")?;
    if res.size() > MAX_MANIFEST {
        return Err("oversize manifest".into());
    }
    let bytes = read_file(&img, &res, 0, res.size()).map_err(|_| "invalid resource")?;
    Ok((
        serde_json::from_slice(&bytes).map_err(|_| "invalid manifest")?,
        format!("{:x}", Sha256::digest(bytes)),
    ))
}
pub fn inspect_checked(
    path: &Path,
    pin: &str,
    key: &str,
    digest: Option<&str>,
) -> Result<(Value, String, String), u16> {
    use sha2::{Digest, Sha256};
    let disk = Disk(File::open(path).map_err(|_| 404u16)?);
    let mut page = [0; PAGE];
    let image = image(&disk, pin, &mut page)?;
    let head = image.head();
    let generation = head.iter().map(|b| format!("{b:02x}")).collect::<String>();
    let res = image
        .resolve(key, "native", None, &mut page)
        .map_err(missing)?;
    if res.size() > MAX_MANIFEST {
        return Err(503u16);
    }
    let data = read_file(&image, &res, 0, res.size())?;
    if digest.is_some_and(|s| s != format!("{:x}", Sha256::digest(&data))) {
        return Err(400);
    }
    let value = serde_json::from_slice(&data).map_err(|_| 503u16)?;
    let revision = res.revision().iter().map(|b| format!("{b:02x}")).collect();
    Ok((value, revision, generation))
}
pub fn resource(
    root: &Path,
    pin: &str,
    key: &str,
    range_header: Option<&str>,
) -> Result<(Vec<u8>, Option<String>), u16> {
    if !valid_pin(pin) {
        return Err(404u16);
    }
    let disk = Disk(File::open(root.join(format!("{pin}.ozro"))).map_err(|_| 404u16)?);
    let mut page = [0; PAGE];
    let image = image(&disk, pin, &mut page)?;
    let res = image
        .resolve(key, "native", None, &mut page)
        .map_err(missing)?;
    let size = res.size();
    let (start, end, header) = match range_header {
        Some(s) => {
            let (a, b) = range(s, size)?;
            (a, b, Some(format!("bytes {a}-{b}/{size}")))
        }
        None => (0, size.saturating_sub(1), None),
    };
    let len = if size == 0 {
        0
    } else {
        end.checked_sub(start)
            .and_then(|n| n.checked_add(1))
            .ok_or(416u16)?
    };
    Ok((read_file(&image, &res, start, len)?, header))
}
#[cfg(test)]
mod tests {
    use super::range;
    #[test]
    fn supported_ranges() {
        assert_eq!(range("bytes=0-0", 10), Ok((0, 0)));
        assert_eq!(range("bytes=8-", 10), Ok((8, 9)));
        for s in [
            "bytes=-1",
            "bytes=1-2,4-5",
            "bytes=9-3",
            "bytes=10-",
            "bytes=0-18446744073709551616",
            "bytes=+1-2",
        ] {
            assert_eq!(range(s, 10), Err(416u16), "{s}");
        }
    }
}
