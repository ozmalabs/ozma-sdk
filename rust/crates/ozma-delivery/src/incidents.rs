//! Transitions are part of the accepted publication. Reads never open incidents.
use rusqlite::{Connection, OptionalExtension, TransactionBehavior};
use serde_json::{json, Value};

pub fn transition(db: &Connection, digest: &str, version: u64, stamp: u64) -> Result<(), u16> {
    if !db
        .table_exists(None, "incident_policy")
        .map_err(|_| 503u16)?
    {
        return Ok(());
    }
    let mut stmt=db.prepare("SELECT o.name,p.workspace,p.pin,p.binding,p.definition FROM observations o JOIN incident_policy p ON p.workspace=o.workspace AND p.pin=o.pin AND p.input=o.binding WHERE o.digest=?").map_err(|_|503u16)?;
    let rows = stmt
        .query_map([digest], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, String>(3)?,
                r.get::<_, String>(4)?,
            ))
        })
        .map_err(|_| 503u16)?;
    for row in rows {
        let (user, workspace, pin, binding, raw) = row.map_err(|_| 503u16)?;
        let b: Value = serde_json::from_str(&raw).map_err(|_| 503u16)?;
        let state = crate::observations::read(db, &user, &workspace, &pin, &b)?;
        match state["value"].as_bool() {
            Some(true) => {
                db.execute("INSERT INTO incidents(name,workspace,pin,binding,id,opened) SELECT ?1,?2,?3,?4,?5,?6 WHERE NOT EXISTS(SELECT 1 FROM incidents WHERE name=?1 AND workspace=?2 AND pin=?3 AND binding=?4 AND recovered IS NULL)",(&user,&workspace,&pin,&binding,version,stamp)).map_err(|_|503u16)?;
            }
            Some(false) => {
                db.execute("UPDATE incidents SET recovered=?,recovered_version=? WHERE name=? AND workspace=? AND pin=? AND binding=? AND recovered IS NULL",(stamp,version,&user,&workspace,&pin,&binding)).map_err(|_|503u16)?;
            }
            None => (),
        }
    }
    Ok(())
}

pub fn latest(db: &Connection, key: [&str; 4]) -> Result<Option<Value>, u16> {
    let mut result=db.query_row("SELECT id,opened,recovered,recovered_version,acknowledged,EXISTS(SELECT 1 FROM incident_ack_allowed WHERE name=?1 AND workspace=?2 AND pin=?3 AND binding=?4) FROM incidents WHERE name=?1 AND workspace=?2 AND pin=?3 AND binding=?4 ORDER BY id DESC LIMIT 1",key,|r|{
        let recovered=r.get::<_,Option<u64>>(2)?;
        let ack=r.get::<_,Option<u64>>(4)?;
        Ok(json!({"id":r.get::<_,u64>(0)?,"openedAtMs":r.get::<_,u64>(1)?,"recoveredAtMs":recovered,"recoveredVersion":r.get::<_,Option<u64>>(3)?,"status":if recovered.is_some(){"recovered"}else{"open"},"acknowledged":ack.is_some(),"acknowledgedAtMs":ack,"canAcknowledge":ack.is_none() && r.get::<_,bool>(5)?}))
    }).optional().map_err(|_|503u16)?;
    if let Some(info) = result.as_mut() {
        if db
            .table_exists(None, "maintenance_register")
            .map_err(|_| 503u16)?
        {
            let id = info["id"].as_u64().ok_or(503u16)?;
            if db
                .table_exists(None, "maintenance_jobs")
                .map_err(|_| 503u16)?
            {
                if let Some(progress)=db.query_row("SELECT state,attempt,finished FROM maintenance_progress WHERE name=? AND workspace=? AND pin=? AND binding=? AND id=?",(key[0],key[1],key[2],key[3],id),|r|Ok(json!({"state":r.get::<_,String>(0)?,"attempt":r.get::<_,u64>(1)?,"finishedAtMs":r.get::<_,Option<u64>>(2)?}))).optional().map_err(|_|503u16)?{
                    info["job"]=progress;
                }
            }
            let receipt=db.query_row("SELECT requested FROM maintenance_register WHERE name=? AND workspace=? AND pin=? AND binding=? AND id=?",(key[0],key[1],key[2],key[3],id),|r|r.get::<_,Option<u64>>(0)).optional().map_err(|_|503u16)?;
            if let Some(stamp) = receipt {
                info["maintenance"] = match stamp {
                    Some(t) => json!({"status":"requested","id":id,"requestedAtMs":t}),
                    None => json!({"status":"withheld"}),
                };
            }
        }
    }
    Ok(result)
}

pub fn acknowledge(db: &mut Connection, user: &str, body: &[u8]) -> Result<crate::api::Reply, u16> {
    if body.len() > 1024 {
        return Err(413);
    }
    let data: Value = serde_json::from_slice(body).map_err(|_| 400u16)?;
    let id = data["id"].as_u64().filter(|i| *i > 0).ok_or(400u16)?;
    if data.as_object().ok_or(400u16)?.len() != 5 {
        return Err(400);
    }
    if data["principal"] != user {
        return Err(403);
    }
    let key = [
        user,
        data["workspace"].as_str().ok_or(400u16)?,
        data["pin"].as_str().ok_or(400u16)?,
        data["binding"].as_str().ok_or(400u16)?,
    ];
    let tx = db
        .transaction_with_behavior(TransactionBehavior::Immediate)
        .map_err(|_| 503u16)?;
    tx.query_row(
        "SELECT 1 FROM incident_ack_allowed WHERE name=? AND workspace=? AND pin=? AND binding=?",
        key,
        |_| Ok(()),
    )
    .map_err(|_| 403u16)?;
    let current = latest(&tx, key)?.ok_or(409u16)?;
    if current["id"] != id {
        return Err(409);
    }
    tx.execute("UPDATE incidents SET acknowledged=unixepoch()*1000+CAST(substr(strftime('%f','now'),4,3) AS INTEGER) WHERE name=? AND workspace=? AND pin=? AND binding=? AND id=? AND acknowledged IS NULL",(user,key[1],key[2],key[3],id)).map_err(|_|503u16)?;
    let result = latest(&tx, key)?.ok_or(409u16)?;
    tx.commit().map_err(|_| 503u16)?;
    Ok(crate::api::json_reply(200, result))
}
