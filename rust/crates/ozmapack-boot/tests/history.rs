// SPDX-License-Identifier: MIT
//! Caller example for one binding. The trusted list defines the scope: this
//! cannot discover history omitted by its author or verify the whole image.
use ozmapack_boot::{
    readonly::{ExternalBlocks, ExternalBudget, ExternalRequest, Image, ReadPin},
    Device, Error,
};
use sha2::{Digest, Sha256};
use std::process::Command;

// Test-only fixed rows: generation, live flag, revision, big-endian size, content SHA-256.
type Hash = [u8; 32];
const ROW: usize = 32 + 1 + 32 + 8 + 32;
const BLOCK: usize = 4096;

// Allocation-free core. Supply both pins independently. Reserve logical work
// before fetching; repeated rows, repeated blocks and inline tails all count.
fn verify(
    device: &impl Device,
    image_pin: Hash,
    selection_pin: Hash,
    rows: &[u8],
    mut logical_bytes: u64,
    budget: &mut ExternalBudget,
    store: &mut impl ExternalBlocks,
) -> Result<(), Error> {
    if rows.is_empty()
        || rows.len() > 5 * ROW
        || !rows.len().is_multiple_of(ROW)
        || Sha256::digest(rows)[..] != selection_pin
    {
        return Err(Error::Invalid);
    }
    let size = |r: &[u8]| u64::from_be_bytes(r[65..73].try_into().unwrap());
    let rows = rows.as_chunks::<ROW>().0;
    for row in rows {
        logical_bytes = logical_bytes.checked_sub(size(row)).ok_or(Error::Invalid)?;
    }
    let mut page = [0; 4096];
    let image = Image::open(device, image_pin, &mut page)?;
    if image.block_size() != BLOCK {
        return Err(Error::Invalid);
    }
    let (mut scratch, mut out) = ([0; BLOCK], [0; BLOCK]);
    for row in rows {
        let pin = ReadPin {
            image: image_pin,
            generation: row[..32].try_into().unwrap(),
            name: "data",
            representation: "native",
            revision: row[33..65].try_into().unwrap(),
        };
        // Missing generation and missing binding can both yield Error::Missing.
        // Each fixture generation has at least one change, including retirement.
        if image.change_ids(pin.generation, 0, &mut [[0; 32]], &mut page)? != 1 {
            return Err(Error::Invalid);
        }
        let binding = image.resolve(
            pin.name,
            pin.representation,
            Some(pin.generation),
            &mut page,
        );
        if row[32] == 0
            && row[33..].iter().all(|&b| b == 0)
            && matches!(binding, Err(Error::Missing))
        {
            continue;
        }
        let resource = binding?;
        if row[32] != 1 || resource.revision() != pin.revision || resource.size() != size(row) {
            return Err(Error::Invalid);
        }
        let mut digest = Sha256::new();
        let mut left = size(row);
        for i in 0..left.div_ceil(BLOCK as u64) {
            let n = image.read_pinned_block(
                pin,
                i,
                &mut page,
                &mut scratch,
                &mut out,
                (budget, store),
            )?;
            if n as u64 != left.min(BLOCK as u64) {
                return Err(Error::Invalid);
            }
            digest.update(&out[..n]);
            left -= n as u64;
        }
        if digest.finalize()[..] != row[73..] {
            return Err(Error::Invalid);
        }
    }
    Ok(())
}

struct Disk<'a>(&'a [u8]);
impl Device for Disk<'_> {
    fn read_exact(&self, offset: u64, out: &mut [u8]) -> Result<(), Error> {
        let start = usize::try_from(offset).map_err(|_| Error::Read)?;
        out.copy_from_slice(
            self.0
                .get(start..)
                .and_then(|s| s.get(..out.len()))
                .ok_or(Error::Read)?,
        );
        Ok(())
    }
}

struct Store {
    historical: bool,
}
impl ExternalBlocks for Store {
    fn approve(&mut self, r: &ExternalRequest<'_>) -> bool {
        r.pin.name == "data" && r.pin.representation == "native" && r.size == BLOCK && r.index < 2
    }
    fn fetch(&mut self, r: &ExternalRequest<'_>, dst: &mut [u8]) -> Result<usize, Error> {
        for byte in *b"AB" {
            if byte == b'B' && !self.historical {
                continue;
            }
            dst.fill(byte);
            if Sha256::digest(&*dst)[..] == r.digest {
                return Ok(dst.len());
            }
        }
        Err(Error::Missing)
    }
}

#[test]
fn supplied_history() {
    let python = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../python");
    let fixture = Command::new("python3").env("PYTHONPATH", python).args(["-B", "-c", r#"
from hashlib import sha256
from pathlib import Path
import sys, tempfile
from ozma_sdk import Package, ozmapack_ro as ro
with tempfile.TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p') as p:
    a = b'A' * 8192 + b'end'
    rows = bytearray()
    for data in (b'', a, b'B' * 4096 + b'old', None, a):
        with p.workspace(expected=p.head) as w:
            if data is None: w.retire('data')
            else: w.put('data', data)
        rows.extend(bytes.fromhex(p.head))
        if data is None:
            rows.extend(bytes(73))
        else:
            rows.extend(b'\x01' + bytes.fromhex(p.resolve('data').revision))
            rows.extend(len(data).to_bytes(8, 'big') + sha256(data).digest())
    path = Path(tmp)/'image'
    info = ro.export(p, path, expected=p.head, block_size=4096, publish=lambda k,b: None)
    sys.stdout.buffer.write(bytes.fromhex(info['pin']) + sha256(rows).digest() + rows + path.read_bytes())
"#]).output().unwrap();
    assert!(
        fixture.status.success(),
        "{}",
        String::from_utf8_lossy(&fixture.stderr)
    );
    let b = fixture.stdout;
    let image = b[..32].try_into().unwrap();
    let selection = b[32..64].try_into().unwrap();
    let (rows, raw) = b[64..].split_at(5 * ROW);
    let run = |list: &[u8], pin, available, logical, calls, bytes| {
        let mut budget = ExternalBudget { calls, bytes };
        let result = verify(
            &Disk(raw),
            image,
            pin,
            list,
            logical,
            &mut budget,
            &mut Store {
                historical: available,
            },
        );
        (result, calls - budget.calls, bytes - budget.bytes)
    };
    let full = 8195 + 4099 + 8195;
    let current = &rows[4 * ROW..];
    let current_pin = Sha256::digest(current).into();
    assert_eq!(
        run(current, current_pin, false, 8195, 2, 8192),
        (Ok(()), 2, 8192)
    );
    // Omitting just B hides its loss only if the caller trusts the shorter list.
    let mut omitted = [0; 4 * ROW];
    omitted[..2 * ROW].copy_from_slice(&rows[..2 * ROW]);
    omitted[2 * ROW..].copy_from_slice(&rows[3 * ROW..]);
    assert_eq!(
        run(&omitted, selection, false, full, 5, 20480),
        (Err(Error::Invalid), 0, 0)
    );
    let shorter = Sha256::digest(omitted).into();
    assert_eq!(
        run(&omitted, shorter, false, 16390, 4, 16384),
        (Ok(()), 4, 16384)
    );
    assert_eq!(
        run(rows, selection, false, full, 5, 20480),
        (Err(Error::Missing), 3, 12288)
    );
    assert_eq!(
        run(rows, selection, true, full, 5, 20480),
        (Ok(()), 5, 20480)
    );
    assert_eq!(
        run(rows, selection, true, full - 1, 5, 20480),
        (Err(Error::Invalid), 0, 0)
    );
    for (calls, bytes) in [(4, 20480), (5, 20479)] {
        assert_eq!(
            run(rows, selection, true, full, calls, bytes),
            (Err(Error::Read), 4, 16384)
        );
    }
    let mut absent = [0; ROW];
    let check_absent = |row: &[u8]| run(row, Sha256::digest(row).into(), true, 0, 0, 0);
    assert_eq!(check_absent(&rows[3 * ROW..4 * ROW]), (Ok(()), 0, 0));
    assert_eq!(check_absent(&absent), (Err(Error::Missing), 0, 0));
    absent[..32].copy_from_slice(&rows[..32]); // Live empty binding, not retired.
    assert_eq!(check_absent(&absent), (Err(Error::Invalid), 0, 0));
}
