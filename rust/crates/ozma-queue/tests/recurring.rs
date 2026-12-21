use ozma_queue::{actions, recurring, schedule, schema};
use rusqlite::Connection;
use serde_json::json;

fn db() -> Connection {
    let mut db = Connection::open_in_memory().unwrap();
    schema::migrate(&mut db).unwrap();
    actions::migrate(&mut db).unwrap();
    schedule::migrate(&mut db).unwrap();
    recurring::migrate(&mut db).unwrap();
    actions::route(
        &mut db,
        "bind",
        &json!({"route":"words","tenant":"local","principal":"alice","resource":"notes"}),
    )
    .unwrap();
    db
}

fn create_report(db: &mut Connection) {
    recurring::dispatch(
        db,
        "report-create",
        &json!({"id":"sample","route":"words","generation":1,"text":"Hello world","interval_ns":86400000000000i64}),
    )
    .unwrap();
}

fn activate(db: &mut Connection) {
    recurring::dispatch(db, "activate", &json!({})).unwrap();
}

fn action_count(db: &Connection) -> i64 {
    db.query_row("SELECT count(*) FROM ozma_actions", [], |r| r.get(0))
        .unwrap()
}

#[test]
fn pause_resume_cancel_and_schedule_due_reports() {
    let mut db = db();
    create_report(&mut db);

    recurring::dispatch(&mut db, "report-pause", &json!({"id":"sample"})).unwrap();
    activate(&mut db);
    assert_eq!(action_count(&db), 0);

    recurring::dispatch(&mut db, "report-resume", &json!({"id":"sample"})).unwrap();
    activate(&mut db);
    let rows: (i64, i64) = db.query_row(
        "SELECT count(*), sum(CASE WHEN state='finished' AND json_extract(result,'$.words')=2 THEN 1 ELSE 0 END) FROM ozma_actions",
        [],
        |r| Ok((r.get(0)?, r.get(1)?)),
    ).unwrap();
    assert_eq!(rows, (1, 1));
    activate(&mut db);
    assert_eq!(action_count(&db), 1);

    db.execute(
        "UPDATE ozma_reports SET anchor_ns=anchor_ns-86400000000000, next_ns=0",
        [],
    )
    .unwrap();
    activate(&mut db);
    let ids: Vec<String> = {
        let mut stmt = db
            .prepare("SELECT action_id FROM ozma_actions ORDER BY action_id")
            .unwrap();
        stmt.query_map([], |r| r.get(0))
            .unwrap()
            .collect::<Result<_, _>>()
            .unwrap()
    };
    assert_eq!(ids.len(), 2);
    assert_ne!(ids[0], ids[1]);

    recurring::dispatch(&mut db, "report-cancel", &json!({"id":"sample"})).unwrap();
    db.execute(
        "UPDATE ozma_reports SET anchor_ns=anchor_ns-86400000000000, next_ns=0",
        [],
    )
    .unwrap();
    activate(&mut db);
    assert_eq!(action_count(&db), 2);
}

#[test]
fn pending_work_resumes_before_next_interval() {
    let mut db = db();
    create_report(&mut db);
    db.execute(
        "INSERT INTO ozmaqueue_controls(channel,paused) VALUES('actions:words',1)",
        [],
    )
    .unwrap();
    activate(&mut db);
    assert_eq!(action_count(&db), 0);
    db.execute("UPDATE ozmaqueue_controls SET paused=0", [])
        .unwrap();
    activate(&mut db);
    assert_eq!(action_count(&db), 1);
    let state: String = db
        .query_row("SELECT state FROM ozma_actions", [], |r| r.get(0))
        .unwrap();
    assert_eq!(state, "finished");
}

#[test]
fn revoked_generation_does_not_execute_report() {
    let mut db = db();
    create_report(&mut db);
    actions::route(&mut db, "revoke", &json!({"route":"words"})).unwrap();
    activate(&mut db);
    assert_eq!(action_count(&db), 0);
}
