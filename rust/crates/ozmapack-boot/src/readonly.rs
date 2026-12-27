//! Heap-free OZMARO01 device reader. Callers own page and block buffers.
use super::{number, Device, Error};
use sha2::{Digest, Sha256};
type Hash = [u8; 32];
fn key(tag: u8, digest: Hash, n: u64) -> [u8; 41] {
    let mut k = [tag; 41];
    k[1..33].copy_from_slice(&digest);
    k[33..].copy_from_slice(&n.to_be_bytes());
    k
}
fn u32le(b: &[u8]) -> u32 {
    u32::from_le_bytes(b.try_into().unwrap())
}
pub struct Image<'a, D> {
    device: &'a D,
    pin: Hash,
    root: u64,
    digest: Hash,
    depth: u32,
    seq: u64,
    head: Hash,
    block: usize,
}
/// Independently approved image header hash and exact binding at a generation.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ReadPin<'a> {
    pub image: Hash,
    pub generation: Hash,
    pub name: &'a str,
    pub representation: &'a str,
    pub revision: Hash,
}

/// Authenticated occurrence, including context for caller policy even on cache hits.
pub struct ExternalRequest<'a> {
    pub pin: ReadPin<'a>,
    pub index: u64,
    pub digest: Hash,
    pub size: usize,
}

/// Remaining external attempts and full plaintext bytes. Share across reads.
pub struct ExternalBudget {
    pub calls: u64,
    pub bytes: u64,
}

/// Caller-owned policy and transport. Approval must not retrieve data.
pub trait ExternalBlocks {
    fn approve(&mut self, request: &ExternalRequest<'_>) -> bool;
    /// Fill exactly this zeroed slice and report bytes written, or return an error.
    fn fetch(&mut self, request: &ExternalRequest<'_>, dst: &mut [u8]) -> Result<usize, Error>;
}

pub struct Resource {
    revision: Hash,
    size: u64,
}
impl Resource {
    pub fn size(&self) -> u64 {
        self.size
    }
    pub fn revision(&self) -> Hash {
        self.revision
    }
}
impl<'a, D: Device> Image<'a, D> {
    pub fn open(device: &'a D, pin: Hash, page: &mut [u8; 4096]) -> Result<Self, Error> {
        device.read_exact(0, page)?;
        let block = u32le(&page[8..12]) as usize;
        let depth = u32le(&page[12..16]);
        let root = number(&page[64..72]);
        if &page[..8] != b"OZMARO01"
            || Sha256::digest(&page[..])[..] != pin
            || depth > 15
            || !root.is_multiple_of(4096)
            || root < 4096
            || root.checked_add(4096) != Some(number(&page[16..24]))
            || !block.is_power_of_two()
            || !(4096..=65536).contains(&block)
        {
            return Err(Error::Invalid);
        }
        Ok(Self {
            device,
            pin,
            root,
            digest: page[72..104].try_into().unwrap(),
            depth,
            seq: number(&page[24..32]),
            head: page[32..64].try_into().unwrap(),
            block,
        })
    }
    pub fn head(&self) -> Hash {
        self.head
    }
    pub fn block_size(&self) -> usize {
        self.block
    }
    fn lookup(&self, k: [u8; 41], page: &mut [u8; 4096]) -> Result<[u8; 48], Error> {
        let (mut pos, mut digest) = (self.root, self.digest);
        for level in (0..=self.depth).rev() {
            self.device.read_exact(pos, page)?;
            if Sha256::digest(&page[..])[..] != digest
                || u32::from(page[0]) != level
                || !(1..=45).contains(&page[1])
            {
                return Err(Error::Invalid);
            }
            let (rows, _) = page[2..2 + 89 * usize::from(page[1])].as_chunks::<89>();
            let row = rows
                .iter()
                .rev()
                .find(|r| r[..41] <= k[..])
                .ok_or(Error::Missing)?;
            if level == 0 {
                let n = if k[0] == b'B' { 33 } else { 41 };
                if row[..n] != k[..n] {
                    return Err(Error::Missing);
                }
                return Ok(row[41..].try_into().unwrap());
            }
            let child = number(&row[41..49]);
            if child < 4096 || !child.is_multiple_of(4096) || child >= pos {
                return Err(Error::Invalid);
            }
            pos = child;
            digest.copy_from_slice(&row[57..]);
        }
        Err(Error::Invalid)
    }
    pub fn resolve(
        &self,
        name: &str,
        rep: &str,
        at: Option<Hash>,
        page: &mut [u8; 4096],
    ) -> Result<Resource, Error> {
        if name.contains('\0') || rep.contains('\0') {
            return Err(Error::Invalid);
        }
        let seq = match at {
            None => self.seq,
            Some(h) => number(&self.lookup(key(b'G', h, 0), page)?[..8]),
        };
        let mut hash = Sha256::new();
        hash.update(name);
        hash.update([0]);
        hash.update(rep);
        let row = self.lookup(key(b'B', hash.finalize().into(), seq), page)?;
        if row[16..] == [0; 32] {
            return Err(Error::Missing);
        }
        Ok(Resource {
            size: number(&row[..8]),
            revision: row[16..].try_into().unwrap(),
        })
    }
    /// Ordered generation changes from a zero-based position, bounded by out.
    pub fn change_ids(
        &self,
        generation: Hash,
        start: u16,
        out: &mut [Hash],
        page: &mut [u8; 4096],
    ) -> Result<usize, Error> {
        let seq = number(&self.lookup(key(b'G', generation, 0), page)?[..8]);
        if seq > u64::MAX >> 12 || start >= 4096 {
            return Err(Error::Invalid);
        }
        let mut count = 0;
        for (slot, pos) in out.iter_mut().zip(start..4096) {
            match self.lookup(key(b'L', [0; 32], (seq << 12) | u64::from(pos)), page) {
                Ok(row) => {
                    slot.copy_from_slice(&row[16..]);
                    count += 1;
                }
                Err(Error::Missing) => break,
                Err(e) => return Err(e),
            }
        }
        Ok(count)
    }

    /// Seek the next indexed relationship. Keep the cursor for subsequent calls.
    pub fn edge_revision_ids(
        &self,
        name: &str,
        incoming: bool,
        generation: Hash,
        cursor: &mut u64,
        out: &mut [Hash],
        page: &mut [u8; 4096],
    ) -> Result<usize, Error> {
        let seq = number(&self.lookup(key(b'G', generation, 0), page)?[..8]);
        let tag = if incoming { b'I' } else { b'O' };
        let digest: Hash = Sha256::digest(name.as_bytes()).into();
        let mut count = 0;
        while count < out.len() {
            let k = key(tag, digest, *cursor);
            let (mut pos, mut expected) = (self.root, self.digest);
            let mut next = None;
            let mut found = None;
            for level in (0..=self.depth).rev() {
                self.device.read_exact(pos, page)?;
                if Sha256::digest(&page[..])[..] != expected
                    || page[0] as u32 != level
                    || !(1..=45).contains(&page[1])
                {
                    return Err(Error::Invalid);
                }
                let (rows, _) = page[2..2 + 89 * usize::from(page[1])].as_chunks::<89>();
                if level == 0 {
                    found = rows.iter().find(|r| r[..41] >= k[..]).copied();
                    break;
                }
                let mut child = None;
                for row in rows {
                    if child.is_some() && row[..41] > k[..] {
                        next = Some(<[u8; 41]>::try_from(&row[..41]).unwrap());
                        break;
                    }
                    child = Some(row);
                }
                let row = child.ok_or(Error::Invalid)?;
                let offset = number(&row[41..49]);
                if offset < 4096 || offset >= pos || !offset.is_multiple_of(4096) {
                    return Err(Error::Invalid);
                }
                pos = offset;
                expected.copy_from_slice(&row[57..]);
            }
            let Some(row) = found else {
                if let Some(n) = next.filter(|n| n[..33] == k[..33]) {
                    *cursor = u64::from_be_bytes(n[33..].try_into().unwrap());
                    continue;
                }
                break;
            };
            if row[..33] != k[..33] {
                break;
            }
            let order = u64::from_be_bytes(row[33..41].try_into().unwrap());
            if order >> 12 > seq {
                break;
            }
            let rev: Hash = row[57..].try_into().unwrap();
            let a = self.lookup(key(b'A', rev, 0), page)?;
            let binding = self.lookup(key(b'B', a[16..].try_into().unwrap(), seq), page)?;
            if binding[16..] == rev {
                out[count] = rev;
                count += 1;
            }
            *cursor = order.checked_add(1).ok_or(Error::Invalid)?;
        }
        Ok(count)
    }

    /// Read a verified decoded block. Discard output on error.
    pub fn read_block(
        &self,
        r: &Resource,
        index: u64,
        page: &mut [u8; 4096],
        scratch: &mut [u8],
        out: &mut [u8],
    ) -> Result<usize, Error> {
        self.decode(r, index, page, scratch, out, |_, _| Err(Error::Invalid))
    }

    /// Resolve the pinned binding on this image and read one block. Only an
    /// external occurrence asks for approval. Denial or insufficient budget
    /// returns Read without fetching or charging. Each approved fetch consumes
    /// one call and its full size before invocation, even on failure. No retry.
    ///
    /// On success use only `out[..n]`. External bytes reach out only after exact
    /// length and SHA-256 verification. Discard page and scratch on error; they
    /// may contain partial, unverified data. Discard out on any error (local
    /// decoding may have written a prefix). Earlier successful reads are not
    /// rolled back. This checks a single occurrence on a stable device.
    pub fn read_pinned_block(
        &self,
        pin: ReadPin<'_>,
        index: u64,
        page: &mut [u8; 4096],
        scratch: &mut [u8],
        out: &mut [u8],
        external: (&mut ExternalBudget, &mut impl ExternalBlocks),
    ) -> Result<usize, Error> {
        if pin.image != self.pin {
            return Err(Error::Invalid);
        }
        let r = self.resolve(pin.name, pin.representation, Some(pin.generation), page)?;
        if r.revision != pin.revision {
            return Err(Error::Invalid);
        }
        let (budget, provider) = external;
        self.decode(&r, index, page, scratch, out, |digest, dst| {
            let size = dst.len();
            let request = ExternalRequest {
                pin,
                index,
                digest,
                size,
            };
            if budget.calls == 0 || budget.bytes < size as u64 || !provider.approve(&request) {
                return Err(Error::Read);
            }
            budget.calls -= 1;
            budget.bytes -= size as u64;
            dst.fill(0);
            if provider.fetch(&request, dst)? != size {
                return Err(Error::Read);
            }
            Ok(())
        })
    }

    fn decode(
        &self,
        r: &Resource,
        index: u64,
        page: &mut [u8; 4096],
        scratch: &mut [u8],
        out: &mut [u8],
        fetch: impl FnOnce(Hash, &mut [u8]) -> Result<(), Error>,
    ) -> Result<usize, Error> {
        let start = index.checked_mul(self.block as u64).ok_or(Error::Invalid)?;
        if start >= r.size {
            return Err(Error::Invalid);
        }
        let row = self.lookup(key(b'D', r.revision, index), page)?;
        let pos = number(&row[..8]);
        let n = u32le(&row[8..12]) as usize;
        let size = u32le(&row[12..16]) as usize;
        if out.len() < size || size != (r.size - start).min(self.block as u64) as usize {
            return Err(Error::Invalid);
        }
        if n >> 28 == 2 {
            if pos != 0 || n & 0xfffffff != size || scratch.len() < size {
                return Err(Error::Invalid);
            }
            let dst = &mut scratch[..size];
            fetch(row[16..].try_into().unwrap(), dst)?;
            if Sha256::digest(&*dst)[..] != row[16..] {
                return Err(Error::Invalid);
            }
            out[..size].copy_from_slice(dst);
            return Ok(size);
        }
        if n >> 28 == 1 {
            if pos != 0 || size > 32 || n & 0xfffffff != size {
                return Err(Error::Invalid);
            }
            out[..size].copy_from_slice(&row[16..16 + size]);
            return Ok(size);
        }
        if n == 0
            || n > size
            || scratch.len() < n
            || pos < 4096
            || pos > self.root
            || n as u64 > self.root - pos
        {
            return Err(Error::Invalid);
        }
        self.device.read_exact(pos, &mut scratch[..n])?;
        if Sha256::digest(&scratch[..n])[..] != row[16..] {
            return Err(Error::Invalid);
        }
        if n == size {
            out[..n].copy_from_slice(&scratch[..n]);
            return Ok(n);
        }
        #[cfg(feature = "deflate")]
        {
            use miniz_oxide::inflate::{
                core::{decompress, inflate_flags::*, DecompressorOxide},
                TINFLStatus,
            };
            let result = decompress(
                &mut DecompressorOxide::new(),
                &scratch[..n],
                &mut out[..size],
                0,
                TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF | TINFL_FLAG_PARSE_ZLIB_HEADER,
            );
            if result == (TINFLStatus::Done, n, size) {
                return Ok(size);
            }
        }
        Err(Error::Invalid)
    }
}
