// SPDX-License-Identifier: MIT
#![cfg(not(target_arch = "wasm32"))]
use clap::{Arg, Command};
use ozma_interaction::{Application, Event, Hints, Interaction, Surface};
use ratatui::{backend::TestBackend, widgets::List, widgets::ListState, Terminal};
use serde_json::{from_str, from_value, json, to_value, Value};

fn fixture() -> Value {
    from_str(include_str!(
        "../../../conformance/golden/application-interaction.json"
    ))
    .unwrap()
}

#[test]
fn wire_round_trip() {
    let f = fixture();
    let app: Application = from_value(f["application"].clone()).unwrap();
    let hints: Hints = from_value(f["hints"].clone()).unwrap();
    let trace: Vec<Interaction> = from_value(f["trace"].clone()).unwrap();
    assert_eq!(to_value(app).unwrap(), f["application"]);
    assert_eq!(to_value(hints).unwrap(), f["hints"]);
    assert_eq!(to_value(trace).unwrap(), f["trace"]);
    let mut bad = f["trace"][5].clone();
    bad["confirmed"] = json!(true);
    assert!(from_value::<Interaction>(bad).is_err());
}

#[test]
fn clap_and_ratatui_resolve_the_same_task() {
    let f = fixture();
    let hints: Hints = from_value(f["hints"].clone()).unwrap();
    let invocation: Interaction = from_value(f["trace"][5].clone()).unwrap();
    let Event::Invoke {
        task, arguments, ..
    } = invocation.event
    else {
        panic!("expected invocation")
    };
    let cli = hints
        .bindings
        .iter()
        .find(|b| b.surface == Surface::Cli && b.task == task)
        .unwrap();
    let path = cli.command.as_ref().unwrap();
    let field = &cli.positional.as_ref().unwrap()[0];
    let parser = Command::new(path[0].clone())
        .subcommand(Command::new(path[1].clone()).arg(Arg::new(field.clone()).required(true)));
    let matches = parser
        .try_get_matches_from(["focus", "activate", "--", "desk"])
        .unwrap();
    let id = matches
        .subcommand_matches(&path[1])
        .unwrap()
        .get_one::<String>(field)
        .unwrap();
    assert_eq!(arguments[field], *id);

    let mut terminal = Terminal::new(TestBackend::new(40, 4)).unwrap();
    let mut selection = ListState::default();
    for ids in [["desk", "lab"], ["lab", "desk"]] {
        selection.select(ids.iter().position(|item| *item == id));
        terminal
            .draw(|frame| {
                frame.render_stateful_widget(List::new(ids), frame.area(), &mut selection);
            })
            .unwrap();
        assert_eq!(ids[selection.selected().unwrap()], id);
    }
    let binding = hints
        .bindings
        .iter()
        .find(|b| {
            b.surface == Surface::Tui
                && b.keys
                    .as_ref()
                    .is_some_and(|keys| keys.iter().any(|key| key == "Enter"))
        })
        .unwrap();
    assert_eq!(binding.task, task);
    assert_eq!(
        arguments["node"],
        ["lab", "desk"][selection.selected().unwrap()]
    );
}
