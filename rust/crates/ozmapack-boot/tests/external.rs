// SPDX-License-Identifier: MIT
use ozmapack_boot::{
    readonly::{ExternalBlocks, ExternalBudget, ExternalRequest, Image, ReadPin},
    Device, Error,
};
use sha2::{Digest, Sha256};
use std::process::Command;

struct Disk(Vec<u8>);
impl Device for Disk {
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
    alternate: Option<ReadPin<'static>>,
    allow: bool,
    approvals: usize,
    calls: usize,
    reply: Result<usize, Error>,
    byte: u8,
}
impl ExternalBlocks for Store {
    fn approve(&mut self, req: &ExternalRequest<'_>) -> bool {
        let size = match req.pin.name {
            "sample" => 4096,
            "short" => 33,
            _ => panic!("unexpected binding"),
        };
        if let Some(pin) = self.alternate {
            assert_eq!(req.pin, pin);
            assert_eq!(req.index, 0);
        } else {
            assert_eq!(req.pin.representation, "native");
        }
        assert_eq!(req.size, size);
        assert_eq!(req.digest[..], Sha256::digest(&[b'a'; 4096][..size])[..]);
        self.approvals += 1;
        self.allow
    }
    fn fetch(&mut self, req: &ExternalRequest<'_>, dst: &mut [u8]) -> Result<usize, Error> {
        assert_eq!(dst.len(), req.size);
        assert!(dst.iter().all(|&b| b == 0));
        self.calls += 1;
        dst.fill(self.byte);
        self.reply.as_ref().copied().map_err(|_| Error::Missing)
    }
}

#[test]
fn external_occurrences() {
    let python = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../python");
    let result = Command::new("python3")
        .env("PYTHONPATH", python)
        .args([
            "-B",
            "-c",
            r#"
from ozma_sdk import Package, ozmapack_ro as ro
from pathlib import Path
import sys, tempfile
with tempfile.TemporaryDirectory() as tmp, Package.create(Path(tmp)/'p') as p:
    with p.workspace(expected=p.head) as w:
        w.put('sample', b'a'*8192 + b'end')
        w.put('short', b'a'*(4096+33))
        w.put('sample', b'a'*4096, rep='alt', layout='grouped')
    old, revision = p.head, p.resolve('sample', 'alt').revision
    with p.workspace(expected=p.head) as w:
        w.retire('sample', rep='alt')
    retired = p.head
    with p.workspace(expected=p.head) as w:
        w.put('sample', b'a'*4096, rep='alt', layout='grouped')
    assert p.resolve('sample', 'alt').revision == revision
    path = Path(tmp)/'image'
    info = ro.export(p, path, expected=p.head, block_size=4096, publish=lambda k,b: None)
    ids = info['pin'] + p.head + p.resolve('sample').revision + p.resolve('short').revision
    sys.stdout.buffer.write(bytes.fromhex(ids + old + retired + revision) + path.read_bytes())
"#,
        ])
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    let b = result.stdout;
    let pin = ReadPin {
        image: b[..32].try_into().unwrap(),
        generation: b[32..64].try_into().unwrap(),
        name: "sample",
        representation: "native",
        revision: b[64..96].try_into().unwrap(),
    };
    let short = ReadPin {
        name: "short",
        revision: b[96..128].try_into().unwrap(),
        ..pin
    };
    let disk = Disk(b[224..].to_vec());
    let (mut page, mut scratch, mut out) = ([0; 4096], [0; 4096], [0; 4096]);
    let image = Image::open(&disk, pin.image, &mut page).unwrap();
    let r = image.resolve("sample", "native", None, &mut page).unwrap();
    assert_eq!(
        image.read_block(&r, 0, &mut page, &mut scratch, &mut out),
        Err(Error::Invalid)
    );
    let mut budget = ExternalBudget {
        calls: 5,
        bytes: 5 * 4096,
    };
    let mut store = Store {
        alternate: None,
        allow: true,
        approvals: 0,
        calls: 0,
        reply: Ok(4096),
        byte: b'a',
    };
    macro_rules! read {
        ($pin:expr, $index:expr) => {
            image.read_pinned_block(
                $pin,
                $index,
                &mut page,
                &mut scratch,
                &mut out,
                (&mut budget, &mut store),
            )
        };
    }
    for wrong in [
        ReadPin {
            image: [0; 32],
            ..pin
        },
        ReadPin {
            generation: [0; 32],
            ..pin
        },
        ReadPin {
            name: "absent",
            ..pin
        },
        ReadPin {
            representation: "alt",
            ..pin
        },
        ReadPin {
            revision: [0; 32],
            ..pin
        },
    ] {
        assert!(read!(wrong, 0).is_err());
    }
    assert!(read!(pin, u64::MAX).is_err());
    assert_eq!((store.approvals, store.calls), (0, 0));
    assert_eq!(read!(pin, 0), Ok(4096));
    assert_eq!(out, [b'a'; 4096]);
    store.allow = false;
    assert_eq!(read!(pin, 1), Err(Error::Read));
    assert_eq!((store.approvals, store.calls), (2, 1));
    store.allow = true;
    out.fill(77);
    store.reply = Err(Error::Missing);
    assert_eq!(read!(pin, 1), Err(Error::Missing));
    store.reply = Ok(4095);
    assert_eq!(read!(pin, 1), Err(Error::Read));
    store.reply = Ok(4096);
    store.byte = b'b';
    assert_eq!(read!(pin, 1), Err(Error::Invalid));
    assert_eq!(out, [77; 4096]);
    assert_eq!((budget.calls, budget.bytes), (1, 4096));
    store.byte = b'a';
    assert_eq!(read!(pin, 1), Ok(4096));
    assert_eq!((budget.calls, budget.bytes), (0, 0));
    assert_eq!(read!(pin, 2), Ok(3));
    assert_eq!(&out[..3], b"end");
    for (calls, bytes) in [(0, 4096), (1, 4095)] {
        budget = ExternalBudget { calls, bytes };
        assert_eq!(read!(pin, 0), Err(Error::Read));
        assert_eq!((budget.calls, budget.bytes), (calls, bytes));
    }
    assert_eq!((store.approvals, store.calls), (6, 5));
    budget = ExternalBudget {
        calls: 1,
        bytes: 32,
    };
    assert_eq!(read!(short, 1), Err(Error::Read));
    assert_eq!((budget.calls, budget.bytes), (1, 32));
    budget.bytes = 33;
    store.reply = Ok(33);
    out.fill(77);
    assert_eq!(read!(short, 1), Ok(33));
    assert_eq!(&out[..33], &[b'a'; 33]);
    assert_eq!(&out[33..], &[77; 4096 - 33]);
    assert_eq!((budget.calls, budget.bytes), (0, 0));
    assert_eq!((store.approvals, store.calls), (7, 6));

    // The same revision and digest require fresh approval after restoration.
    budget = ExternalBudget {
        calls: 2,
        bytes: 8192,
    };
    store.approvals = 0;
    store.calls = 0;
    store.reply = Ok(4096);
    let old = b[128..160].try_into().unwrap();
    let retired = b[160..192].try_into().unwrap();
    for generation in [old, retired, pin.generation] {
        let alt = ReadPin {
            generation,
            representation: "alt",
            revision: b[192..224].try_into().unwrap(),
            ..pin
        };
        store.alternate = Some(alt);
        if generation == retired {
            assert_eq!(read!(alt, 0), Err(Error::Missing));
            assert_eq!((store.approvals, store.calls), (1, 1));
        } else {
            assert_eq!(read!(alt, 0), Ok(4096));
            assert_eq!(out, [b'a'; 4096]);
        }
    }
    assert_eq!((store.approvals, store.calls), (2, 2));
    assert_eq!((budget.calls, budget.bytes), (0, 0));
}
