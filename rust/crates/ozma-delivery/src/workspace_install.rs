//! Constrained native workspace admission entry point.
#[path = "workspace_data.rs"]
mod workspace_data;
use rusqlite::{Connection, OpenFlags, OptionalExtension, TransactionBehavior};
use serde_json::Value;
use std::path::Path;

const PROFILES: &str = include_str!("workspace-profiles.json");

/// Validate `ROOT IMAGE PIN APP PRINCIPAL` and reject unless the entire package
/// (including its generated canonical profile) is supported.
pub fn run(args: &[String]) -> Result<(), String> {
    let [root, image, pin, app, principal, tail @ ..] = args else {
        return Err("expected ROOT IMAGE PIN APP PRINCIPAL".into());
    };
    if pin.len() != 64
        || !pin
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        || app.is_empty()
        || app.len() > 96
        || principal.is_empty()
        || principal == "guest"
    {
        return Err("invalid workspace admission".into());
    }
    let profiles: Value = serde_json::from_str(PROFILES).map_err(|_| "invalid bundled profiles")?;
    let recipe;
    let data_only = tail == ["--data-only"];
    let canonical = match tail {
        [] => Some(profiles.get(app).ok_or("unsupported workspace profile")?),
        [flag] if flag == "--documents-only" => None,
        [flag] if flag == "--data-only" => None,
        [flag, path, digest, expected] if flag == "--recipe" && digest == "--digest" => {
            recipe = validated_recipe(path, expected, pin, app)?;
            Some(&recipe)
        }
        _ => {
            return Err(
                "expected --recipe FILE --digest SHA256, --documents-only, or --data-only".into(),
            )
        }
    };
    use std::{
        fs::{File, OpenOptions},
        io::Read,
        os::unix::fs::OpenOptionsExt,
    };
    let dir = Path::new(root);
    let src = OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(image)
        .map_err(|_| "invalid source")?;
    if !src.metadata().map_err(|_| "invalid file")?.is_file() {
        return Err("regular file required".into());
    }
    let stage = dir.join(format!(".workspace-{}", std::process::id()));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&stage)
        .map_err(|_| "cannot stage image")?;
    let result = (|| -> Result<(), String> {
        const LIMIT: u64 = 64 * 1024 * 1024;
        if std::io::copy(&mut src.take(LIMIT + 1), &mut file).map_err(|_| "copy failed")? > LIMIT {
            return Err("image too large".into());
        }
        file.sync_all().map_err(|_| "sync failed")?;
        let dest = dir.join(format!("{pin}.ozro"));
        if dest.is_symlink() {
            return Err("unsafe destination".into());
        }
        let independent;
        let canonical = if let Some(profile) = canonical {
            profile
        } else {
            independent = if data_only {
                self::workspace_data::profile(&stage, pin, app)?
            } else {
                document_profile(&stage, pin, app)?
            };
            &independent
        };
        let mut resources = canonical["resources"]
            .as_object()
            .ok_or("invalid profile")?;
        // Choose one complete approved resource set; never mix generations.
        let previous: [Value; 5];
        if tail.is_empty()
            && !resources.iter().all(|(key, digest)| {
                crate::pack::inspect_checked(&stage, pin, key, digest.as_str()).is_ok()
            })
        {
            previous = [
                include_str!("workspace-resources-v5.json"),
                include_str!("workspace-resources-v4.json"),
                include_str!("workspace-resources-v3.json"),
                include_str!("workspace-resources-v2.json"),
                include_str!("workspace-resources-v1.json"),
            ]
            .map(|raw| serde_json::from_str(raw).expect("compiled profile"));
            resources = previous
                .iter()
                .filter_map(|set| set[app].as_object())
                .find(|set| {
                    set.iter().all(|(key, digest)| {
                        crate::pack::inspect_checked(&stage, pin, key, digest.as_str()).is_ok()
                    })
                })
                .ok_or("unsupported workspace resource")?;
        }
        let mut entries = Vec::new();
        for (key, digest) in resources {
            if !digest.as_str().is_some_and(|s| s.len() == 64) {
                return Err("invalid resource digest".into());
            }
            let (manifest, _, _) = crate::pack::inspect_checked(&stage, pin, key, digest.as_str())
                .map_err(|_| "unsupported workspace resource")?;
            if dest.exists() {
                crate::pack::inspect_checked(&dest, pin, key, digest.as_str())
                    .map_err(|_| "stored resource mismatch")?;
            }
            crate::workspace_intent::verify(&manifest)?;
            entries.push((key, manifest));
        }
        let parent = &entries
            .iter()
            .find(|(k, _)| **k == format!("app:{app}"))
            .ok_or("missing workspace")?
            .1;
        let members = parent["composition"]["members"]
            .as_array()
            .ok_or("missing composition")?;
        if parent["id"] != *app
            || parent["kind"] != "workspace"
            || !(2..=12).contains(&members.len())
            || entries.len() != members.len() + 1
        {
            return Err("invalid workspace".into());
        }
        let mut keys = std::collections::HashSet::new();
        for member in members {
            let key = format!(
                "surface:{app}:{}",
                member["id"].as_str().ok_or("missing member")?
            );
            let child = &entries
                .iter()
                .find(|(k, _)| **k == key)
                .ok_or("missing child")?
                .1;
            if !keys.insert(key)
                || child["kind"] != "document"
                || child["id"] != member["target"]
                || child["application"]["revision"] != member["revision"]
                || child["intent"]["revision"] != member["revision"]
            {
                return Err("invalid child binding".into());
            }
        }
        if !tail.is_empty() {
            check_bindings(parent, canonical)?;
        }
        let mut db = Connection::open_with_flags(
            Path::new(root).join("host.sqlite"),
            OpenFlags::SQLITE_OPEN_READ_WRITE,
        )
        .map_err(|_| "missing initialized host")?;
        let tx = db
            .transaction_with_behavior(TransactionBehavior::Immediate)
            .map_err(|_| "busy host")?;
        let existing: bool = tx
            .query_row(
                "SELECT EXISTS(SELECT 1 FROM users WHERE name=?1 AND name!='guest')",
                [principal],
                |r| r.get(0),
            )
            .optional()
            .map_err(|_| "host schema unavailable")?
            .unwrap_or(false);
        if !existing {
            return Err("existing non-guest principal required".into());
        }
        for sql in canonical["ddl"].as_array().ok_or("profile schema")? {
            tx.execute_batch(sql.as_str().ok_or("invalid schema")?)
                .map_err(|e| e.to_string())?;
        }
        for (key, manifest) in entries {
            let id = manifest["id"].as_str().ok_or("missing id")?;
            let kind = manifest["kind"].as_str().ok_or("missing kind")?;
            tx.execute(
                "INSERT INTO apps VALUES(?,?,?,?,?)",
                [
                    id,
                    manifest["title"].as_str().ok_or("missing title")?,
                    kind,
                    pin,
                    key,
                ],
            )
            .map_err(|e| e.to_string())?;
            tx.execute(
                "INSERT INTO grants VALUES(?,?,?)",
                [principal.as_str(), id, kind],
            )
            .map_err(|e| e.to_string())?;
        }
        for row in canonical["policy"].as_array().ok_or("invalid policy")? {
            if row[0] != *app || !row.as_array().is_some_and(|a| a.len() == 8) {
                return Err("invalid policy scope".into());
            }
            tx.execute(
                "INSERT INTO incident_policy VALUES(?,?,?,?,?,?,?,?)",
                rusqlite::params![
                    app,
                    pin,
                    row[2].as_str(),
                    row[3].as_str(),
                    row[4].as_str(),
                    row[5].as_str(),
                    row[6].as_str(),
                    row[7].as_i64()
                ],
            )
            .map_err(|e| e.to_string())?;
        }
        if let Some(rows) = canonical["summaries"].as_array() {
            for row in rows {
                if !row.as_array().is_some_and(|r| r.len() == 4) {
                    return Err("invalid summary".into());
                }
                tx.execute(
                    "INSERT INTO count_sources VALUES(?,?,?,?)",
                    rusqlite::params![row[0].as_str(), pin, row[2].as_str(), row[3].as_str()],
                )
                .map_err(|e| e.to_string())?;
            }
        }
        if !dest.exists() {
            std::fs::hard_link(&stage, &dest).map_err(|_| "install failed")?;
            File::open(dir)
                .and_then(|f| f.sync_all())
                .map_err(|_| "sync failed")?;
        }
        tx.commit().map_err(|_| "workspace commit failed")?;
        println!(
            "{}",
            serde_json::json!({"id":app,"pin":pin,"resources":resources.len()})
        );
        Ok(())
    })();
    let _ = std::fs::remove_file(stage);
    result
}

fn document_profile(stage: &Path, pin: &str, app: &str) -> Result<Value, String> {
    if !app.as_bytes()[0].is_ascii_alphanumeric()
        || !app
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"_.-".contains(&b))
    {
        return Err("invalid workspace id".into());
    }
    let key = format!("app:{app}");
    let (parent, hash) = crate::pack::manifest_digest(stage, pin, &key)?;
    crate::workspace_intent::verify(&parent)?;
    let composition = &parent["composition"];
    if !composition.as_object().is_some_and(|o| o.len() == 3) {
        return Err("data bindings require a trusted recipe".into());
    }
    let members = composition["members"]
        .as_array()
        .filter(|v| (2..=12).contains(&v.len()))
        .ok_or("invalid members")?;
    let mut resources = serde_json::Map::new();
    resources.insert(key, Value::String(hash));
    for member in members {
        let key = format!(
            "surface:{app}:{}",
            member["id"].as_str().ok_or("invalid member")?
        );
        let (_, hash) = crate::pack::manifest_digest(stage, pin, &key)?;
        resources.insert(key, Value::String(hash));
    }
    let catalog: Vec<(String, String)> =
        serde_json::from_str(include_str!("workspace-schema.json"))
            .map_err(|_| "invalid catalog")?;
    let ddl: Vec<_> = catalog
        .into_iter()
        .filter(|(k, _)| k.starts_with("trigger:revoke_workspace_"))
        .map(|(_, s)| s)
        .collect();
    if ddl.len() != 4 {
        return Err("missing revocation triggers".into());
    }
    Ok(serde_json::json!({"resources":resources,"policy":[],"summaries":[],"ddl":ddl}))
}

fn validated_recipe(path: &str, digest: &str, pin: &str, app: &str) -> Result<Value, String> {
    use sha2::{Digest, Sha256};
    use std::{io::Read, os::unix::fs::OpenOptionsExt};
    let file = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK)
        .open(path)
        .map_err(|_| "missing recipe")?;
    if !file.metadata().map_err(|_| "invalid recipe")?.is_file() {
        return Err("regular recipe required".into());
    }
    let mut raw = Vec::new();
    file.take(262145)
        .read_to_end(&mut raw)
        .map_err(|_| "recipe read failed")?;
    if raw.len() > 262144 || format!("{:x}", Sha256::digest(&raw)) != digest {
        return Err("recipe digest mismatch".into());
    }
    let mut recipe: Value = serde_json::from_slice(&raw).map_err(|_| "invalid recipe")?;
    if recipe["schema"] != "org.ozma.workspace-recipe/1"
        || recipe["pin"] != pin
        || recipe["app"] != app
        || !recipe.as_object().is_some_and(|o| o.len() == 7)
        || !recipe["summaries"].is_array()
        || !recipe["resources"]
            .as_object()
            .is_some_and(|o| o.len() <= 13)
    {
        return Err("invalid recipe scope".into());
    }
    let features = recipe["features"].as_array().ok_or("missing features")?;
    for name in [
        "trigger:revoke_workspace_children_DELETE",
        "trigger:revoke_workspace_children_UPDATE",
        "trigger:revoke_workspace_parent_delete",
        "trigger:revoke_workspace_parent_update",
    ] {
        if !features.iter().any(|f| f == name) {
            return Err("missing revocation policy".into());
        }
    }
    let catalog: Vec<(String, String)> =
        serde_json::from_str(include_str!("workspace-schema.json"))
            .map_err(|_| "invalid feature catalog")?;
    let ddl: Vec<_> = catalog
        .into_iter()
        .filter(|(name, _)| features.iter().any(|f| f == name))
        .map(|(_, sql)| sql)
        .collect();
    if ddl.len() != features.len() || ddl.len() < 4 {
        return Err("unsupported recipe features".into());
    }
    recipe["ddl"] = serde_json::json!(ddl);
    Ok(recipe)
}

fn check_bindings(parent: &Value, recipe: &Value) -> Result<(), String> {
    let composition = &parent["composition"];
    let members = composition["members"].as_array().ok_or("missing members")?;
    let target = |surface: &Value| {
        members
            .iter()
            .find(|m| m["id"] == *surface)
            .map(|m| &m["target"])
            .ok_or("unknown surface")
    };
    let policies = recipe["policy"].as_array().ok_or("missing policies")?;
    let summaries = recipe["summaries"].as_array().ok_or("missing summaries")?;
    let summary = composition["countPolicy"]["providers"]
        .as_array()
        .or_else(|| composition["countProviders"].as_array())
        .is_some_and(|list| list.iter().any(|p| p == "summary"));
    let mut count = 0;
    let mut sources = Vec::new();
    for binding in composition["bindings"].as_array().into_iter().flatten() {
        if binding.get("incident").is_some() {
            let row = policies
                .iter()
                .find(|r| r[2] == binding["id"])
                .ok_or("missing incident policy")?;
            let definition: Value =
                serde_json::from_str(row[6].as_str().ok_or("invalid definition")?)
                    .map_err(|_| "invalid policy")?;
            if definition != *binding
                || row[3] != binding["input"]
                || row[4] != *target(&binding["source"])?
                || row[5] != *target(&binding["targets"][0])?
                || row[7] != binding["incident"]["retention"]
            {
                return Err("policy differs from package".into());
            }
            count += 1;
        }
        if summary && binding["type"] == "integer" {
            let row = serde_json::json!([
                target(&binding["source"])?,
                null,
                binding["measure"],
                composition["dataRevision"]
            ]);
            if !sources.contains(&row) {
                sources.push(row)
            }
        }
    }
    if count != policies.len()
        || sources.len() != summaries.len()
        || sources.iter().any(|s| !summaries.contains(s))
    {
        return Err("workspace policy mismatch".into());
    }
    Ok(())
}
