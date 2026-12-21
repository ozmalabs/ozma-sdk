use rusqlite::OpenFlags;
use serde_json::json;
use std::io::{self, Read};
fn main() {
    let path = match std::env::args_os().nth(1) {
        Some(p) => p,
        None => {
            println!("{{\"status\":503,\"body\":{{}}}}");
            return;
        }
    };
    let mut b = Vec::new();
    if io::stdin().take(131073).read_to_end(&mut b).is_err() || b.len() > 131072 {
        println!("{{\"status\":400,\"body\":{{}}}}");
        return;
    }
    let result = (|| {
        let mut c = rusqlite::Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_WRITE)
            .map_err(|_| 503u16)?;
        c.busy_timeout(std::time::Duration::from_secs(2))
            .map_err(|_| 503u16)?;
        let v: serde_json::Value = serde_json::from_slice(&b).map_err(|_| 400u16)?;
        ozma_projections::handle(&mut c, v)
    })();
    match result {
        Ok(v) => println!("{}", json!({"status":200,"body":v})),
        Err(s) => println!("{}", json!({"status":s,"body":{}})),
    }
}
