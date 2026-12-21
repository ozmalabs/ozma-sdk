use ozma_queue::{actions, admission, execution, pump, schema};
use rusqlite::Connection;
use serde_json::{json, Value};

fn db() -> Connection {
    let mut db = Connection::open_in_memory().unwrap();
    schema::migrate(&mut db).unwrap();
    actions::migrate(&mut db).unwrap();
    actions::route(
        &mut db,
        "bind",
        &json!({"route":"words","tenant":"t","principal":"p","resource":"x"}),
    )
    .unwrap();
    db
}

#[test]
fn unicode_action_digest_and_pump_execution() {
    let mut db = db();
    let submitted = admission::dispatch(
        &mut db,
        "submit",
        &json!({"route":"words","generation":1,"action_id":"unicode","payload":{"text":"😀\u{7f}\n雪"}}),
    )
    .unwrap();
    assert!(submitted.is_object());
    admission::dispatch(&mut db, "admit", &json!({"route":"words","generation":1})).unwrap();

    let digest: String = db
        .query_row(
            "SELECT digest FROM ozma_actions WHERE action_id='unicode'",
            [],
            |row| row.get(0),
        )
        .unwrap();
    assert_eq!(
        digest,
        "915080755658ad66a47a2f043f9c72f7a6e8296f2d4903033a8b3d24e426811a"
    );

    let result = pump::once(&mut db, &json!({"route":"words","generation":1})).unwrap();
    assert!(result.is_object());
    let idle: Value = pump::once(&mut db, &json!({"route":"words","generation":1})).unwrap();
    assert!(idle.is_null());
}

#[test]
fn failed_ack_rolls_back_admission_and_receipts() {
    let mut db = db();
    let route = json!({"route":"words","generation":1});
    let request =
        json!({"route":"words","generation":1,"action_id":"retry","payload":{"text":"report"}});
    admission::dispatch(&mut db, "submit", &request).unwrap();
    db.execute_batch(
        "CREATE TRIGGER reject_ack BEFORE UPDATE OF status ON ozmaqueue
        WHEN NEW.status='done' BEGIN SELECT RAISE(ABORT,'reject'); END;",
    )
    .unwrap();
    assert_eq!(admission::dispatch(&mut db, "admit", &route), Err(503));
    let counts: (i64,i64) = db.query_row("SELECT (SELECT count(*) FROM ozma_actions), (SELECT count(*) FROM ozma_action_receipts)",[],|r|Ok((r.get(0)?,r.get(1)?))).unwrap();
    assert_eq!(counts, (0, 0));
    db.execute_batch("DROP TRIGGER reject_ack").unwrap();
    assert_eq!(pump::once(&mut db, &route).unwrap()["result"]["words"], 1);
}

#[test]
fn revoked_route_rejects_action_after_start() {
    let mut db = db();
    admission::dispatch(
        &mut db,
        "submit",
        &json!({"route":"words","generation":1,"action_id":"revoked","payload":{"text":"hello"}}),
    )
    .unwrap();
    admission::dispatch(&mut db, "admit", &json!({"route":"words","generation":1})).unwrap();
    let started = execution::dispatch(&mut db, "start", &json!({"action_id":"revoked"}));
    assert!(started.is_ok());
    let lease = started.unwrap();
    assert!(lease["token"].is_string());
    actions::route(&mut db, "revoke", &json!({"route":"words"})).unwrap();
    assert_eq!(execution::dispatch(&mut db, "execute", &lease), Err(409));
}
