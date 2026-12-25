use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::sync::OnceLock;

macro_rules! embedded {
    ($name:literal) => {
        include_bytes!(concat!(
            "../../../../python/ozma_sdk/delivery_assets/",
            $name
        ))
    };
}

const STYLES: &[&str] = &[
    "suite.css",
    "forms.css",
    "office.css",
    "sheets.css",
    "design.css",
    "draw.css",
    "live.css",
    "boards.css",
    "ozagia.css",
    "admin.css",
];
const SCRIPTS: &[&str] = &[
    "offline.js",
    "forms.js",
    "grid_ops.js",
    "sheets.js",
    "temporal.js",
    "scene.js",
    "scene_sequence.js",
    "design.js",
    "drawio.js",
    "lenses.js",
    "draw.js",
    "boards.js",
    "graphio.js",
    "proposals.js",
    "live.js",
    "projections.js",
    "command_bar.js",
    "workspace.js",
    "review.js",
    "shape_ops.js",
    "office_parts.js",
    "office_exchange.js",
    "writer_ops.js",
    "text_anchors.js",
    "suggestions.js",
    "office.js",
    "ozagia.js",
    "admin.js",
    "suite.js",
];

fn mime(name: &str) -> &'static str {
    match name.rsplit_once('.').map(|(_, ext)| ext) {
        Some("css") => "text/css",
        Some("js") => "text/javascript",
        _ => "application/octet-stream",
    }
}

fn registry() -> &'static HashMap<String, (&'static str, Vec<u8>)> {
    static ASSETS: OnceLock<HashMap<String, (&'static str, Vec<u8>)>> = OnceLock::new();
    ASSETS.get_or_init(|| {
        let mut assets = HashMap::new();
        let mut urls = Vec::new();
        let mut styles = String::new();
        let mut scripts = String::new();
        for &name in STYLES.iter().chain(SCRIPTS) {
            let body: &'static [u8] = match name {
                "admin.js" => embedded!("admin.js"), "admin.css" => embedded!("admin.css"),
                "command_bar.js" => embedded!("command_bar.js"),
                "workspace.js" => embedded!("workspace.js"),
                "suite.css" => embedded!("suite.css"), "forms.css" => embedded!("forms.css"),
                "office.css" => embedded!("office.css"), "sheets.css" => embedded!("sheets.css"),
                "design.css" => embedded!("design.css"), "draw.css" => embedded!("draw.css"),
                "live.css" => embedded!("live.css"), "boards.css" => embedded!("boards.css"),
                "ozagia.css" => embedded!("ozagia.css"), "offline.js" => embedded!("offline.js"),
                "grid_ops.js" => embedded!("grid_ops.js"),
                "forms.js" => embedded!("forms.js"), "sheets.js" => embedded!("sheets.js"),
                "temporal.js" => embedded!("temporal.js"),
                "scene.js" => embedded!("scene.js"),
                "scene_sequence.js" => embedded!("scene_sequence.js"),
                "design.js" => embedded!("design.js"), "drawio.js" => embedded!("drawio.js"),
                "lenses.js" => embedded!("lenses.js"), "draw.js" => embedded!("draw.js"),
                "boards.js" => embedded!("boards.js"), "graphio.js" => embedded!("graphio.js"),
                "proposals.js" => embedded!("proposals.js"), "live.js" => embedded!("live.js"),
                "review.js" => embedded!("review.js"),
                "shape_ops.js" => embedded!("shape_ops.js"),
                "office_parts.js" => embedded!("office_parts.js"),
                "office_exchange.js" => embedded!("office_exchange.js"),
                "writer_ops.js" => embedded!("writer_ops.js"),
                "text_anchors.js" => embedded!("text_anchors.js"),
                "suggestions.js" => embedded!("suggestions.js"),
                "projections.js" => embedded!("projections.js"), "office.js" => embedded!("office.js"),
                "ozagia.js" => embedded!("ozagia.js"), "suite.js" => embedded!("suite.js"),
                _ => unreachable!(),
            };
            let hash = format!("{:x}", Sha256::digest(body));
            let url = format!("/static/{hash}/{name}");
            if STYLES.contains(&name) { styles.push_str(&format!("<link rel=\"stylesheet\" href=\"{url}\">")); }
            else { scripts.push_str(&format!("<script defer src=\"{url}\"></script>")); }
            urls.push(url.clone());
            assets.insert(url, (mime(name), body.to_vec()));
        }
        let shell = format!("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Ozma</title>{styles}<div id=\"app\"></div>{scripts}</html>").into_bytes();
        assets.insert("/".into(), ("text/html; charset=utf-8", shell.clone()));
        assets.insert("/login".into(), ("text/html; charset=utf-8", shell.clone()));
        assets.insert("/offline.html".into(), ("text/html; charset=utf-8", shell));
        let worker = [b"const FILES=".as_slice(), serde_json::to_string(&urls).unwrap().as_bytes(), b";\n", embedded!("sw.js")].concat();
        assets.insert("/sw.js".into(), ("text/javascript", worker));
        assets
    })
}

pub fn get(path: &str) -> Option<(&'static str, Vec<u8>)> {
    registry()
        .get(path)
        .map(|(mime, body)| (*mime, body.clone()))
}
