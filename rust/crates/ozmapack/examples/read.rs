use std::io::Write;
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() != 7 {
        return Err("usage: read PACK HEAD RESOURCE REP OFFSET LENGTH".into());
    }
    let pack = ozmapack::Package::open(&args[1])?;
    let data = pack.read(
        &args[2],
        &args[3],
        &args[4],
        args[5].parse()?,
        args[6].parse()?,
    )?;
    std::io::stdout().write_all(&data)?;
    Ok(())
}
