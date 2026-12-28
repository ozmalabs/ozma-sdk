// SPDX-License-Identifier: MIT
use super::{check, Package, ReadPin, Result, Source};
use rusqlite::{Connection, MAIN_DB};
use sha2::{Digest, Sha256};
use std::fs::File;
use std::io::{Error, Read, Seek, SeekFrom};
use std::path::Path;

const SLOT: u64 = 65_536;
const HEADER: usize = 112;

fn catalog_size(length: u64, limit: u64) -> Result<usize> {
    // rusqlite 0.37's safe stream deserializer converts size to a C int.
    if length > limit || length > i32::MAX as u64 {
        return Err(Error::other("OzmaPack catalog byte limit").into());
    }
    Ok(usize::try_from(length)?)
}

#[test]
fn catalog_allocator_boundary_without_allocation() {
    let max = i32::MAX as u64;
    assert_eq!(catalog_size(max, max).unwrap() as u64, max);
    assert!(catalog_size(max + 1, u64::MAX).is_err());
    assert!(catalog_size(u64::MAX, u64::MAX).is_err());
}

struct Publication {
    serial: u64,
    alignment: u64,
    start: u64,
    length: u64,
    head: [u8; 32],
    digest: [u8; 32],
}

fn latest(file: &mut File) -> Result<Publication> {
    let metadata = file.metadata()?;
    check(metadata.is_file())?;
    let mut selected: Option<Publication> = None;
    for slot in 0..2 {
        let mut raw = [0; HEADER + 32];
        file.seek(SeekFrom::Start(slot * SLOT))?;
        if let Err(e) = file.read_exact(&mut raw) {
            if e.kind() == std::io::ErrorKind::UnexpectedEof {
                continue;
            }
            return Err(e.into());
        }
        if Sha256::digest(&raw[..HEADER])[..] != raw[HEADER..] {
            continue;
        }
        // Match Volume.latest: only incomplete or checksum-invalid slots are
        // skipped. An intact but malformed publication is a hard error.
        let alignment = u32::from_le_bytes(raw[12..16].try_into()?) as u64;
        let serial = u64::from_le_bytes(raw[16..24].try_into()?);
        let start = u64::from_le_bytes(raw[24..32].try_into()?);
        let length = u64::from_le_bytes(raw[32..40].try_into()?);
        let end = u64::from_le_bytes(raw[40..48].try_into()?);
        check(
            &raw[..8] == b"OZMAPK01"
                && raw[8..12] == 1u32.to_le_bytes()
                && alignment.is_power_of_two()
                && (4096..=16_777_216).contains(&alignment)
                && serial % 2 == slot
                && start >= 2 * SLOT
                && start.is_multiple_of(alignment)
                && length > 0
                && start.checked_add(length) == Some(end)
                && end <= metadata.len(),
        )?;
        if selected.as_ref().is_none_or(|p| serial > p.serial) {
            selected = Some(Publication {
                serial,
                alignment,
                start,
                length,
                head: raw[48..80].try_into()?,
                digest: raw[80..112].try_into()?,
            });
        }
    }
    selected.ok_or_else(|| Error::other("no published OzmaPack slot").into())
}

pub(super) struct Volume {
    file: File,
    publication: Publication,
}

impl Volume {
    pub(super) fn block(&self, db: &Connection, key: &str) -> Result<Vec<u8>> {
        let descriptor: [u8; 12] = db.query_row(
            "SELECT data FROM blocks WHERE hash=? AND typeof(data)='blob' AND length(data)=12",
            [key],
            |row| row.get(0),
        )?;
        let offset = u64::from_le_bytes(descriptor[..8].try_into()?);
        let n = u32::from_le_bytes(descriptor[8..].try_into()?) as u64;
        // Shared runs can contain consecutive 64 KiB leaves even on a
        // volume with a larger allocation alignment.
        check(
            offset >= 2 * SLOT
                && offset.is_multiple_of(self.publication.alignment.min(SLOT))
                && n <= SLOT
                && offset
                    .checked_add(n)
                    .is_some_and(|end| end <= self.publication.start),
        )?;
        let mut data = vec![0; usize::try_from(n)?];
        let mut file = &self.file;
        file.seek(SeekFrom::Start(offset))?;
        file.read_exact(&mut data)?;
        Ok(data)
    }
}

/// Read-only view of one published `OZMAPK01` snapshot on a trusted, stable
/// local file. The caller must keep the file unchanged while this handle lives.
/// No temporary catalog file or writable source handle is used.
///
/// This reader checks the chosen catalog and the visited range, not the full
/// generation chain. Supply independently trusted identities. Reopen explicitly
/// to select a different publication.
///
/// ```no_run
/// use ozmapack::{AlignedPackage, ReadPin};
/// # fn example(head: &str, selection: ReadPin<'_>) -> Result<(), Box<dyn std::error::Error>> {
/// // The selected point may predate the expected current head.
/// let volume = AlignedPackage::open("snapshot.ozma", head, 16 * 1024 * 1024)?;
/// let bytes = volume.read(selection, 0, 4096)?;
/// # Ok(())
/// # }
/// ```
pub struct AlignedPackage {
    catalog: Package,
    volume: Volume,
}

impl AlignedPackage {
    /// Select the highest published serial and check its logical head.
    /// `max_catalog_bytes` is inclusive and applies to the catalog alone.
    /// Opening uses two catalog buffers transiently, plus SQLite overhead.
    /// Refusal never retries an older catalog.
    pub fn open(
        path: impl AsRef<Path>,
        expected_head: &str,
        max_catalog_bytes: u64,
    ) -> Result<Self> {
        let mut file = File::open(path)?;
        let publication = latest(&mut file)?;
        let n = catalog_size(publication.length, max_catalog_bytes)?;
        let header_head = format!(
            "{:x}",
            sha2::digest::Output::<Sha256>::from(publication.head)
        );
        check(header_head == expected_head)?;
        let mut bytes = Vec::new();
        bytes.try_reserve_exact(n)?;
        bytes.resize(n, 0);
        file.seek(SeekFrom::Start(publication.start))?;
        file.read_exact(&mut bytes)?;
        check(Sha256::digest(&bytes)[..] == publication.digest)?;
        let mut db = Connection::open_in_memory()?;
        db.deserialize_read_exact(MAIN_DB, bytes.as_slice(), n, true)?;
        drop(bytes);
        db.execute_batch(
            "PRAGMA query_only=ON; PRAGMA temp_store=MEMORY; PRAGMA cache_size=-4096;",
        )?;
        let catalog = Package::catalog(db, 2)?;
        let db = &catalog.0;
        check(db.query_row(
            "SELECT count(*)=6 AND sum(name IN ('package','blocks','revisions','generations','changes','relations'))=6
             FROM sqlite_schema WHERE type='table'",
            [], |row| row.get(0),
        )?)?;
        check(db.query_row(
            "SELECT NOT EXISTS(SELECT 1 FROM sqlite_schema WHERE type IN ('trigger','view') OR sql LIKE 'CREATE VIRTUAL%')",
            [], |row| row.get(0),
        )?)?;
        let package: String =
            db.query_row("SELECT min(id) FROM package HAVING count(*)=1", [], |row| {
                row.get(0)
            })?;
        check(!package.trim().is_empty() && !package.contains('\0') && package.len() <= 4096)?;
        check(catalog.head()? == header_head)?;
        Ok(Self {
            catalog,
            volume: Volume { file, publication },
        })
    }

    /// Read stored bytes at an explicit generation, verifying the package and
    /// selected revision even for an empty range. Requests are limited to 8 MiB.
    /// No external leaves, link following or frame decoding.
    pub fn read(&self, pin: ReadPin<'_>, offset: u64, length: u64) -> Result<Vec<u8>> {
        self.catalog.read_inner(
            pin.point,
            pin.resource,
            pin.representation,
            offset,
            length,
            Source::Aligned(&self.volume, pin),
        )
    }
}
