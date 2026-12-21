use ozma_projections::handle;
use rusqlite::{params, Connection};
use serde_json::{json, Value};

fn fixture() -> Connection {
    let db = Connection::open_in_memory().unwrap();
    db.execute_batch(
        "CREATE TABLE grants(name TEXT, app TEXT, capability TEXT);
         CREATE TABLE apps(id TEXT PRIMARY KEY, title TEXT, kind TEXT, pin TEXT, resource TEXT);
         CREATE TABLE state(name TEXT, app TEXT, version INTEGER, value TEXT,
                            PRIMARY KEY(name,app));
         CREATE TABLE live_policy(name TEXT PRIMARY KEY, generation INTEGER, edit INTEGER, control INTEGER);
         CREATE TABLE live_receipts(name TEXT, request_id TEXT, digest TEXT, point TEXT,
                                    PRIMARY KEY(name,request_id));
         CREATE TABLE ozmaqueue(
             seq INTEGER PRIMARY KEY, channel TEXT NOT NULL, id TEXT NOT NULL,
             body BLOB, digest BLOB NOT NULL, status TEXT NOT NULL, ready INTEGER NOT NULL,
             token TEXT, attempts INTEGER NOT NULL, position INTEGER,
             paused INTEGER NOT NULL DEFAULT 0, completed INTEGER NOT NULL DEFAULT 0,
             total INTEGER, checkpoint TEXT, yield_requested INTEGER NOT NULL DEFAULT 0,
             expires_ns INTEGER, control_epoch INTEGER NOT NULL DEFAULT 0, UNIQUE(channel,id));
         CREATE INDEX ozmaqueue_ready ON ozmaqueue(channel,status,ready,seq);
         CREATE TABLE ozmaqueue_audit(seq INTEGER PRIMARY KEY, channel TEXT NOT NULL,
             message_id TEXT NOT NULL, at INTEGER NOT NULL, actor TEXT NOT NULL, outcome TEXT NOT NULL);
         CREATE TABLE ozmaqueue_controls(channel TEXT PRIMARY KEY,
             paused INTEGER NOT NULL DEFAULT 0, manual INTEGER NOT NULL DEFAULT 0);
         CREATE TABLE ozmaqueue_policy(channel TEXT PRIMARY KEY, max_items INTEGER,
             max_bytes INTEGER, slots INTEGER, state TEXT NOT NULL DEFAULT 'active');
         CREATE INDEX ozmaqueue_expiry ON ozmaqueue(channel,expires_ns)
             WHERE expires_ns IS NOT NULL;
         CREATE TABLE delta_ledger(seq INTEGER PRIMARY KEY AUTOINCREMENT,
             point TEXT NOT NULL UNIQUE, scope TEXT NOT NULL, kind TEXT NOT NULL,
             ref TEXT NOT NULL, parents TEXT NOT NULL);"
    ).unwrap();
    db.execute("INSERT INTO apps VALUES ('draw','Draw','draw','p','{}'), ('notes','Notes','notes','n','{}')", []).unwrap();
    db.execute(
        "INSERT INTO live_policy VALUES ('alice',7,1,1), ('bob',7,1,1)",
        [],
    )
    .unwrap();
    db
}

fn request(user: &str, pin: &str, operation: &str, args: Value) -> Value {
    json!({"user":user,"pin":pin,"operation":operation,"args":args})
}

fn grant(db: &Connection) {
    db.execute("INSERT INTO grants(name,app,capability) VALUES ('alice','draw','draw'), ('alice','notes','notes')", []).unwrap();
}

fn call(db: &mut Connection, operation: &str, args: Value) -> Result<Value, u16> {
    handle(db, request("alice", "p", operation, args))
}

#[test]
fn missing_grant_is_refused() {
    let mut db = fixture();
    assert!(call(
        &mut db,
        "edit",
        json!({"generation":7,"request_id":"r1","expected":0,"value":"hello"})
    )
    .is_err());
    assert_eq!(
        db.query_row("SELECT count(*) FROM state", [], |r| r.get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn allowed_edit_applies_value() {
    let mut db = fixture();
    grant(&db);
    assert!(call(
        &mut db,
        "edit",
        json!({"generation":7,"request_id":"r1","expected":0,"value":"hello"})
    )
    .is_ok());
    let value: String = db
        .query_row("SELECT value FROM state WHERE name='alice'", [], |r| {
            r.get(0)
        })
        .unwrap();
    assert_eq!(value, "hello");
}

#[test]
fn replay_creates_only_one_ledger_and_outbox_record() {
    let mut db = fixture();
    grant(&db);
    let args = json!({"generation":7,"request_id":"same-id","expected":0,"value":"hello"});
    assert!(call(&mut db, "edit", args.clone()).is_ok());
    assert!(call(&mut db, "edit", args).is_ok());
    assert_eq!(
        db.query_row("SELECT count(*) FROM delta_ledger", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        1
    );
    assert_eq!(
        db.query_row("SELECT count(*) FROM ozmaqueue", [], |r| r.get::<_, i64>(0))
            .unwrap(),
        1
    );
}

#[test]
fn conflicting_replay_returns_409() {
    let mut db = fixture();
    grant(&db);
    assert!(call(
        &mut db,
        "edit",
        json!({"generation":7,"request_id":"id","expected":0,"value":"hello"})
    )
    .is_ok());
    assert_eq!(
        call(
            &mut db,
            "edit",
            json!({"generation":7,"request_id":"id","expected":1,"value":"changed"})
        )
        .unwrap_err(),
        409
    );
}

#[test]
fn stale_policy_generation_is_refused() {
    let mut db = fixture();
    grant(&db);
    assert!(call(
        &mut db,
        "edit",
        json!({"generation":6,"request_id":"old","expected":0,"value":"hello"})
    )
    .is_err());
    assert_eq!(
        db.query_row("SELECT count(*) FROM delta_ledger", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn outbox_failure_rolls_back_edit_and_ledger() {
    let mut db = fixture();
    grant(&db);
    db.execute_batch("CREATE TRIGGER reject_outbox BEFORE INSERT ON ozmaqueue BEGIN SELECT RAISE(ABORT,'outbox unavailable'); END;").unwrap();
    assert_eq!(
        call(
            &mut db,
            "edit",
            json!({"generation":7,"request_id":"rollback","expected":0,"value":"hello"})
        )
        .unwrap_err(),
        503
    );
    assert_eq!(
        db.query_row("SELECT count(*) FROM state", [], |r| r.get::<_, i64>(0))
            .unwrap(),
        0
    );
    assert_eq!(
        db.query_row("SELECT count(*) FROM delta_ledger", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
    assert_eq!(
        db.query_row("SELECT count(*) FROM live_receipts", [], |r| r
            .get::<_, i64>(0))
            .unwrap(),
        0
    );
}

#[test]
fn control_uses_edited_point_and_enforces_principal_scope() {
    let mut db = fixture();
    grant(&db);
    let edit = call(
        &mut db,
        "edit",
        json!({"generation":7,"request_id":"edit-1","expected":0,"value":"hello"}),
    )
    .unwrap();
    let point = edit["point"]
        .as_str()
        .expect("edit response point")
        .to_owned();
    assert!(call(
        &mut db,
        "control",
        json!({"generation":7,"request_id":"control-1","id":point,"epoch":0,"expected":false,"paused":true})
    )
    .is_ok());
    db.execute("INSERT INTO grants(name,app,capability) VALUES ('bob','draw','draw'), ('bob','notes','notes')",[]).unwrap();
    let bob=handle(&mut db,request("bob","p","control",json!({"generation":7,"request_id":"bob-control","id":point,"epoch":0,"expected":true,"paused":false}))).unwrap_err();
    assert_eq!(bob, 409);
    let missing=handle(&mut db,request("bob","p","control",json!({"generation":7,"request_id":"bob-missing","id":"missing-item","epoch":0,"expected":true,"paused":false}))).unwrap_err();
    assert_eq!(missing, 409);
    let paused: i64 = db
        .query_row(
            "SELECT paused FROM ozmaqueue WHERE id=?1",
            params![point],
            |r| r.get(0),
        )
        .unwrap();
    assert_eq!(paused, 1);
}
