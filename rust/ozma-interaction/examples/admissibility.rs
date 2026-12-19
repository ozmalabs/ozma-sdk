// SPDX-License-Identifier: MIT
//! Read one trusted, pre-filtered projection. No transport or execution path.
use ozma_interaction::admissibility::Projection;
use std::io::{self, Read};

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut bytes = Vec::new();
    io::stdin().take(1_048_577).read_to_end(&mut bytes)?;
    if bytes.len() > 1_048_576 {
        return Err("projection too large".into());
    }
    let input: Projection = serde_json::from_slice(&bytes)?;
    let result = input.resolve()?;
    match std::env::args().nth(1).as_deref() {
        None => println!("{}", serde_json::to_string(&result)?),
        Some("--choices") => {
            for step in result.steps {
                println!("choice\t{}", step.task);
            }
            for (fact, reason) in result.residuals {
                println!("need\t{}\t{}", fact, serde_json::to_string(&reason)?);
            }
            println!("satisfied\t{}", result.satisfied);
        }
        _ => return Err("expected --choices or no arguments".into()),
    }
    Ok(())
}
