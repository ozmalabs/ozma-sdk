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

fn session() -> (Application, Vec<Interaction>) {
    let f = fixture();
    (
        from_value(f["application"].clone()).unwrap(),
        from_value(f["trace"].clone()).unwrap(),
    )
}

#[test]
fn replay_golden_and_interrupted_traces() {
    let (app, trace) = session();
    let state = app.replay(&trace).unwrap();
    assert_eq!(
        json!(state.values),
        json!({"nodes":["desk"],"selected":"desk","focus":"desk"})
    );
    assert!(state.pending.is_empty());
    let failed = app.replay(&trace[..7]).unwrap();
    assert!(!failed.values.contains_key("focus"));
    assert!(failed.pending.is_empty());
    let pending = app.replay(&trace[..8]).unwrap();
    assert_eq!(json!(pending.pending), json!({"4":"focus.activate"}));
    assert_eq!(pending.values, failed.values);
}

#[test]
fn replay_serializes_by_slot_and_allows_reverse_completion() {
    use ozma_interaction::ReplayError;
    let (mut app, trace) = session();
    let independent = [0, 7, 8, 1].map(|i| trace[i].clone());
    let state = app.replay(&independent).unwrap();
    assert_eq!(
        json!(state.values),
        json!({"nodes":["desk"],"focus":"desk"})
    );
    assert!(state.pending.is_empty());
    app.tasks.get_mut("nodes.list").unwrap().updates = Some("focus".into());
    assert_eq!(app.replay(&independent), Err(ReplayError::ConcurrentUpdate));
}

#[test]
fn replay_rejects_duplicate_invocations_and_unmatched_outcomes() {
    use ozma_interaction::ReplayError;
    let (app, trace) = session();
    let run =
        |ids: &[usize]| app.replay(&ids.iter().map(|&i| trace[i].clone()).collect::<Vec<_>>());
    assert_eq!(run(&[5, 6, 5]), Err(ReplayError::DuplicateInvocation));
    assert_eq!(run(&[0, 1, 0]), Err(ReplayError::DuplicateInvocation));
    assert_eq!(run(&[5, 6, 7, 8, 6]), Err(ReplayError::UnmatchedOutcome));
    assert_eq!(run(&[7, 8, 8]), Err(ReplayError::UnmatchedOutcome));
    let mut wrong = trace[1].clone();
    if let Event::Return { task, .. } = &mut wrong.event {
        *task = "nodes.inspect".into();
    }
    assert_eq!(
        app.replay(&[trace[0].clone(), wrong]),
        Err(ReplayError::UnmatchedOutcome)
    );
}

#[test]
fn replay_checks_identity_and_slot_owners() {
    use ozma_interaction::ReplayError;
    let (mut app, mut trace) = session();
    trace[0].revision.push('x');
    assert_eq!(app.replay(&trace), Err(ReplayError::WrongApplication));
    trace[1].app_id.push('x');
    assert_eq!(app.replay(&trace[1..]), Err(ReplayError::WrongApplication));
    if let Event::Local { slot, .. } = &mut trace[2].event {
        *slot = "focus".into();
    }
    assert_eq!(app.replay(&trace[2..]), Err(ReplayError::InvalidSlot));
    app.tasks.get_mut("focus.activate").unwrap().updates = Some("selected".into());
    assert_eq!(app.replay(&trace[5..]), Err(ReplayError::InvalidSlot));
    app.tasks.remove("focus.activate");
    assert_eq!(app.replay(&trace[5..]), Err(ReplayError::UnknownTask));
}
