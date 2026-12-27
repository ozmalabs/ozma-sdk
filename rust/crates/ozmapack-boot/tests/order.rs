// SPDX-License-Identifier: MIT
use ozmapack_boot::{readonly::Image, Device, Error};
use std::{collections::BTreeSet, path::Path, process::Command};

type Id = [u8; 32];
struct Memory<'a>(&'a [u8]);
impl Device for Memory<'_> {
    fn read_exact(&self, offset: u64, out: &mut [u8]) -> Result<(), Error> {
        let start = usize::try_from(offset).map_err(|_| Error::Read)?;
        let bytes = self.0.get(start..).and_then(|s| s.get(..out.len()));
        out.copy_from_slice(bytes.ok_or(Error::Read)?);
        Ok(())
    }
}

fn take<const N: usize>(data: &mut &[u8]) -> [u8; N] {
    let (prefix, rest) = data.split_at(N);
    *data = rest;
    prefix.try_into().unwrap()
}

fn sequence(data: &mut &[u8]) -> Vec<Id> {
    let count = u16::from_be_bytes(take(data));
    let ids: Vec<Id> = (0..count).map(|_| take(data)).collect();
    assert_eq!(ids.iter().collect::<BTreeSet<_>>().len(), ids.len());
    ids
}

#[test]
fn exact_historical_enumeration() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR"));
    let result = Command::new("python3")
        .arg("-B")
        .arg(root.join("../../tests/boot_order.py"))
        .env("PYTHONPATH", root.join("../../../python"))
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let mut data = result.stdout.as_slice();
    let pin = take(&mut data);
    let mut history = Vec::new();
    for (nc, ne) in [(113, 112), (9, 108), (6, 109)] {
        let head: Id = take(&mut data);
        let changes = sequence(&mut data);
        let edges = sequence(&mut data);
        assert_eq!((changes.len(), edges.len()), (nc, ne));
        history.push((head, changes, edges));
    }
    let device = Memory(data);
    let mut page = [0; 4096];
    let image = Image::open(&device, pin, &mut page).unwrap();
    assert_eq!(image.head(), history[2].0);
    // Query both older snapshots after all retirements and reactivations.
    for (head, changes, edges) in history.iter().rev() {
        let mut buf = [[0; 32]; 128];
        for start in [1, 4, 44, 45, 46, changes.len() - 1, changes.len(), 4095] {
            let n = image
                .change_ids(*head, start as u16, &mut buf[..7], &mut page)
                .unwrap();
            let suffix = &changes[start.min(changes.len())..];
            assert_eq!(&buf[..n], &suffix[..suffix.len().min(7)]);
        }
        assert_eq!(
            image.change_ids(*head, 4096, &mut buf, &mut page),
            Err(Error::Invalid)
        );
        assert_eq!(image.change_ids(*head, 1, &mut [], &mut page), Ok(0));
        for width in [1, 7, 44, 45, 46, 128] {
            let mut offset = 0;
            for want in changes.chunks(width) {
                let n = image
                    .change_ids(*head, offset, &mut buf[..width], &mut page)
                    .unwrap();
                assert_eq!(&buf[..n], want);
                offset += n as u16;
            }
            assert_eq!(usize::from(offset), changes.len());
            assert_eq!(image.change_ids(*head, offset, &mut buf, &mut page), Ok(0));
            for (key, incoming) in [("left", false), ("right", true)] {
                let mut cursor = 0;
                assert_eq!(
                    image.edge_revision_ids(key, incoming, *head, &mut cursor, &mut [], &mut page),
                    Ok(0)
                );
                assert_eq!(cursor, 0);
                let mut seen = BTreeSet::new();
                for want in edges.chunks(width) {
                    let prior = cursor;
                    let n = image
                        .edge_revision_ids(
                            key,
                            incoming,
                            *head,
                            &mut cursor,
                            &mut buf[..width],
                            &mut page,
                        )
                        .unwrap();
                    assert!(cursor > prior);
                    assert_eq!(&buf[..n], want);
                    assert!(buf[..n].iter().all(|id| seen.insert(*id)));
                }
                assert_eq!(seen.len(), edges.len());
                for _ in 0..2 {
                    assert_eq!(
                        image.edge_revision_ids(
                            key,
                            incoming,
                            *head,
                            &mut cursor,
                            &mut buf,
                            &mut page
                        ),
                        Ok(0)
                    );
                }
            }
        }
        for (key, incoming) in [("left", true), ("right", false)] {
            assert_eq!(
                image.edge_revision_ids(key, incoming, *head, &mut 0, &mut buf, &mut page),
                Ok(0)
            );
        }
    }
}
