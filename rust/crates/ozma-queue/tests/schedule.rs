use ozma_queue::{schedule, schema};
use rusqlite::Connection;
use serde_json::json;

fn db() -> Connection {
    let mut db = Connection::open_in_memory().unwrap();
    schema::migrate(&mut db).unwrap();
    schedule::migrate(&mut db).unwrap();
    db
}

#[test]
fn failed_enqueue_rolls_back_schedule_advance_and_tick() {
    let mut db = db();
    schedule::dispatch(
        &mut db,
        "create",
        &json!({"id":"periodic","channel":"jobs","body":[1,2],"interval_ns":86400000000000i64}),
    )
    .unwrap();
    db.execute_batch(
        "CREATE TRIGGER reject_schedule_enqueue BEFORE INSERT ON ozmaqueue
         BEGIN SELECT RAISE(ABORT,'reject'); END;",
    )
    .unwrap();

    assert_eq!(schedule::dispatch(&mut db, "tick", &json!({})), Err(503));
    let (next, ticks): (i64, i64) = db
        .query_row(
            "SELECT next_ns,(SELECT count(*) FROM ozma_schedule_ticks) FROM ozma_schedules WHERE id='periodic'",
            [],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .unwrap();
    let anchor: i64 = db
        .query_row(
            "SELECT anchor_ns FROM ozma_schedules WHERE id='periodic'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(next, anchor);
    assert_eq!(ticks, 0);

    db.execute_batch("DROP TRIGGER reject_schedule_enqueue")
        .unwrap();
    assert_eq!(
        schedule::dispatch(&mut db, "tick", &json!({})).unwrap()["enqueued"],
        1
    );
}

#[test]
fn exhausted_tick_counter_does_not_rollback_other_jobs() {
    let mut db = db();
    for (id, start) in [("old", i64::MIN), ("normal", 0)] {
        schedule::dispatch(
            &mut db,
            "create",
            &json!({"id":id,"channel":"jobs","body":[1],"interval_ns":1,"start_ns":start}),
        )
        .unwrap();
    }
    let result = schedule::dispatch(&mut db, "tick", &json!({})).unwrap();
    assert_eq!(result, json!({"enqueued":1,"skipped":1}));
    let cancelled: bool = db
        .query_row(
            "SELECT cancelled FROM ozma_schedules WHERE id='old'",
            [],
            |r| r.get(0),
        )
        .unwrap();
    assert!(cancelled);
    let ticks: String = db
        .query_row("SELECT schedule_id FROM ozma_schedule_ticks", [], |r| {
            r.get(0)
        })
        .unwrap();
    assert_eq!(ticks, "normal");
}

#[test]
fn single_flight_skips_active_occurrence_then_catches_up() {
    let mut db = db();
    schedule::dispatch(
        &mut db,
        "create",
        &json!({"id":"periodic","channel":"jobs","body":[1,2],"interval_ns":86400000000000i64}),
    )
    .unwrap();
    assert_eq!(
        schedule::dispatch(&mut db, "tick", &json!({})).unwrap()["enqueued"],
        1
    );

    db.execute(
        "UPDATE ozma_schedules SET anchor_ns=anchor_ns-2*interval_ns,next_ns=0 WHERE id='periodic'",
        [],
    )
    .unwrap();
    assert_eq!(
        schedule::dispatch(&mut db, "tick", &json!({})).unwrap()["enqueued"],
        0
    );
    let ticks: Vec<i64> = {
        let mut stmt = db
            .prepare(
                "SELECT tick FROM ozma_schedule_ticks WHERE schedule_id='periodic' ORDER BY tick",
            )
            .unwrap();
        stmt.query_map([], |r| r.get(0))
            .unwrap()
            .collect::<rusqlite::Result<_>>()
            .unwrap()
    };
    assert_eq!(ticks, vec![0]);

    db.execute("UPDATE ozmaqueue SET status='done',body=NULL", [])
        .unwrap();
    db.execute(
        "UPDATE ozma_schedules SET anchor_ns=anchor_ns-interval_ns,next_ns=0 WHERE id='periodic'",
        [],
    )
    .unwrap();
    assert_eq!(
        schedule::dispatch(&mut db, "tick", &json!({})).unwrap()["enqueued"],
        1
    );
    let ticks: Vec<i64> = {
        let mut stmt = db
            .prepare(
                "SELECT tick FROM ozma_schedule_ticks WHERE schedule_id='periodic' ORDER BY tick",
            )
            .unwrap();
        stmt.query_map([], |r| r.get(0))
            .unwrap()
            .collect::<rusqlite::Result<_>>()
            .unwrap()
    };
    assert_eq!(ticks, vec![0, 3]);
}
