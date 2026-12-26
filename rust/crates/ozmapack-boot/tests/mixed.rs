// SPDX-License-Identifier: MIT
#[path = "../../../tests/mixed_vector.rs"]
mod mixed_vector;
use mixed_vector::*;
use ozmapack_boot::{readonly::Image, Device, Error};

struct Bytes(Vec<u8>);
impl Device for Bytes {
    fn read_exact(&self, offset: u64, buf: &mut [u8]) -> Result<(), Error> {
        let start = usize::try_from(offset).map_err(|_| Error::Read)?;
        let end = start.checked_add(buf.len()).ok_or(Error::Read)?;
        buf.copy_from_slice(self.0.get(start..end).ok_or(Error::Read)?);
        Ok(())
    }
}
fn id(s: &str) -> [u8; 32] {
    std::array::from_fn(|i| u8::from_str_radix(&s[2 * i..2 * i + 2], 16).unwrap())
}

#[test]
fn mixed_blocks() {
    let f = Fixture::new();
    for (file, row, block) in [("raw", 4, 4096), ("zip", 5, 65536)] {
        let bytes = Bytes(std::fs::read(f.dir.join(file)).unwrap());
        let mut page = [0; 4096];
        let mut scratch = vec![0; block];
        let mut out = vec![0; block];
        let image = Image::open(&bytes, id(&f.rows[row][0]), &mut page).unwrap();
        assert_eq!(image.head(), id(&f.rows[3][0]));
        assert_eq!(image.block_size(), block);
        let compressed_unsupported = file == "zip" && !cfg!(feature = "deflate");
        println!("{file}: block={block}, expect compressed rejection={compressed_unsupported}");
        for g in (0..4).rev() {
            let at = (g != 3).then(|| id(&f.rows[g][0]));
            for (j, name) in LAYOUTS.iter().enumerate() {
                let r = image.resolve(name, "native", at, &mut page).unwrap();
                assert_eq!(r.revision(), id(&f.rows[g][1 + j]));
                assert_eq!(r.size(), SIZE as u64);
                let data = expected(j, g);
                for (index, part) in data.chunks(block).enumerate() {
                    let result =
                        image.read_block(&r, index as u64, &mut page, &mut scratch, &mut out);
                    if compressed_unsupported && part.len() == block {
                        assert_eq!(result, Err(Error::Invalid));
                    } else {
                        assert_eq!(result, Ok(part.len()));
                        assert!(&out[..part.len()] == part, "{name} at {g} block {index}");
                    }
                }
                assert_eq!(
                    image.read_block(
                        &r,
                        SIZE.div_ceil(block) as u64,
                        &mut page,
                        &mut scratch,
                        &mut out
                    ),
                    Err(Error::Invalid)
                );
                for n in TINY {
                    let tiny = image
                        .resolve(&format!("{name}-{n}"), "native", at, &mut page)
                        .unwrap();
                    assert_eq!(tiny.size(), n as u64);
                    let result = image.read_block(&tiny, 0, &mut page, &mut scratch, &mut out);
                    if n == 0 || (compressed_unsupported && n == 33) {
                        assert_eq!(result, Err(Error::Invalid));
                    } else {
                        assert_eq!(result, Ok(n));
                        assert_eq!(&out[..n], vec![65 + j as u8; n]);
                    }
                }
            }
            let gone = image.resolve("gone", "native", at, &mut page);
            if g == 0 {
                assert_eq!(
                    image.read_block(&gone.unwrap(), 0, &mut page, &mut scratch, &mut out),
                    Ok(3)
                );
                assert_eq!(&out[..3], b"old");
            } else {
                assert!(matches!(gone, Err(Error::Missing)));
            }
        }
    }
}
