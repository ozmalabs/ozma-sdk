//! Database-free verified boot projection reader. Host pins the header and supplies stable reads.
#![no_std]
#![forbid(unsafe_code)]
use sha2::{Digest, Sha256};
pub mod readonly;

#[derive(Debug, PartialEq)]
pub enum Error {
    Read,
    Invalid,
    Missing,
}
pub trait Device {
    fn read_exact(&self, offset: u64, out: &mut [u8]) -> Result<(), Error>;
}
pub struct Entry {
    pub offset: u64,
    pub size: u64,
    pub revision: [u8; 32],
    pub digest: [u8; 32],
}
fn number(s: &[u8]) -> u64 {
    u64::from_le_bytes(s.try_into().unwrap())
}
pub fn lookup(d: &impl Device, root: [u8; 32], key: &str) -> Result<Entry, Error> {
    let mut header = [0; 88];
    d.read_exact(0, &mut header)?;
    let count = number(&header[16..24]);
    if Sha256::digest(header)[..] != root
        || &header[..8] != b"OZBOOT01"
        || header[8..12] != 1u32.to_le_bytes()
        || header[12..16] != 4096u32.to_le_bytes()
        || !(1..=65536).contains(&count)
    {
        return Err(Error::Invalid);
    }
    let mut digest = Sha256::new();
    let mut found = None;
    let mut page = [0; 4096];
    let mut previous = [0u8; 128];
    let mut end = 4096 + count.div_ceil(16) * 4096;
    for i in 0..count {
        if i % 16 == 0 {
            d.read_exact(4096 + i * 256, &mut page)?;
        }
        let pos = (i % 16) as usize * 256;
        let row = &page[pos..pos + 256];
        digest.update(row);
        let n = row[..128]
            .iter()
            .position(|x| *x == 0)
            .ok_or(Error::Invalid)?;
        let offset = number(&row[128..136]);
        let size = number(&row[136..144]);
        if n == 0
            || row[n..128].iter().any(|x| *x != 0)
            || row[..128] <= previous[..]
            || !offset.is_multiple_of(4096)
            || offset < end
        {
            return Err(Error::Invalid);
        }
        previous.copy_from_slice(&row[..128]);
        end = offset.checked_add(size).ok_or(Error::Invalid)?;
        if &row[..n] == key.as_bytes() {
            found = Some(Entry {
                offset,
                size,
                revision: row[144..176].try_into().unwrap(),
                digest: row[176..208].try_into().unwrap(),
            });
        }
    }
    if digest.finalize()[..] != header[56..88] {
        return Err(Error::Invalid);
    }
    found.ok_or(Error::Missing)
}
impl Entry {
    pub fn verify(&self, d: &impl Device) -> Result<(), Error> {
        let mut bytes = [0; 4096];
        let mut digest = Sha256::new();
        let mut pos = 0;
        while pos < self.size {
            let n = (self.size - pos).min(4096) as usize;
            d.read_exact(
                self.offset.checked_add(pos).ok_or(Error::Invalid)?,
                &mut bytes[..n],
            )?;
            digest.update(&bytes[..n]);
            pos += n as u64;
        }
        if digest.finalize()[..] != self.digest {
            return Err(Error::Invalid);
        }
        Ok(())
    }
}
