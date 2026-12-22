//! Stream a pinned native resource. Discard ALL output on any error.
#![forbid(unsafe_code)]
use ozmapack_boot::{readonly::Image, Device, Error};
use std::fs::File;
use std::io::{Read, Seek, SeekFrom, Write};

struct Disk(File);
impl Device for Disk {
    fn read_exact(&self, offset: u64, buf: &mut [u8]) -> Result<(), Error> {
        let mut f = &self.0;
        f.seek(SeekFrom::Start(offset))
            .and_then(|_| f.read_exact(buf))
            .map_err(|_| Error::Read)
    }
}

fn hash(s: &str) -> Result<[u8; 32], Error> {
    if s.len() != 64 || !s.is_ascii() {
        return Err(Error::Invalid);
    }
    let mut out = [0; 32];
    for (i, byte) in out.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&s[i * 2..i * 2 + 2], 16).map_err(|_| Error::Invalid)?;
    }
    Ok(out)
}

fn main() -> Result<(), Error> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [path, pin, generation, name] = args.as_slice() else {
        eprintln!("verified-copy IMAGE HEADER_SHA256 GENERATION RESOURCE");
        return Err(Error::Invalid);
    };
    let disk = Disk(File::open(path).map_err(|_| Error::Read)?);
    let mut page = [0; 4096];
    let image = Image::open(&disk, hash(pin)?, &mut page)?;
    if image.head() != hash(generation)? {
        return Err(Error::Invalid);
    }
    let resource = image.resolve(name, "native", None, &mut page)?;
    if !(1..=128 * 1024 * 1024).contains(&resource.size()) {
        return Err(Error::Invalid);
    }
    let mut scratch = vec![0; image.block_size()];
    let mut buf = vec![0; image.block_size()];
    let mut out = std::io::stdout().lock();
    for i in 0..resource.size().div_ceil(image.block_size() as u64) {
        let n = image.read_block(&resource, i, &mut page, &mut scratch, &mut buf)?;
        out.write_all(&buf[..n]).map_err(|_| Error::Read)?;
    }
    out.flush().map_err(|_| Error::Read)
}
