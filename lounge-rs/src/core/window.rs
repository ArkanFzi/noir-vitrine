use anyhow::{Context, Result};
use std::collections::HashMap;
use std::path::PathBuf;

#[derive(Clone, Debug, Default)]
pub struct Args {
    pub frames_dir: PathBuf,
    pub state_file: PathBuf,
    pub port: u16,
    pub bridge_http: String,
    pub bridge_ws: String,
    pub gpu: String,
    pub shot_path: Option<PathBuf>,
    pub room: String,
}

impl Args {
    pub fn parse() -> Self {
        let home = std::env::var("HOME").unwrap_or_else(|_| ".".into());
        let mut a = Args {
            frames_dir: PathBuf::from(&home)
                .join(".local/share/noir-vitrine/frames"),
            state_file: PathBuf::from(&home)
                .join(".local/share/noir-vitrine/lounge-host-state.json"),
            port: 45895,
            bridge_http: "http://127.0.0.1:44044".into(),
            bridge_ws: "ws://127.0.0.1:44044/ws".into(),
            gpu: std::env::var("NOIR_LOUNGE_GPU").unwrap_or_else(|_| "intel".into()),
            shot_path: None,
            room: "lounge".into(),
        };
        let args: Vec<String> = std::env::args().collect();
        let mut i = 1;
        while i < args.len() {
            let key = args[i].as_str();
            let val = args.get(i + 1).cloned();
            match (key, val) {
                ("--frames", Some(v)) => { a.frames_dir = PathBuf::from(v); i += 2; }
                ("--state", Some(v)) => { a.state_file = PathBuf::from(v); i += 2; }
                ("--port", Some(v)) => {
                    a.port = v.parse().unwrap_or(45895);
                    i += 2;
                }
                ("--bridge", Some(v)) => {
                    a.bridge_http = v.trim_end_matches('/').to_string();
                    a.bridge_ws = format!("{}/ws", a.bridge_http.replacen("http", "ws", 1));
                    i += 2;
                }
                ("--gpu", Some(v)) => { a.gpu = v; i += 2; }
                ("--shot", Some(v)) => { a.shot_path = Some(PathBuf::from(v)); i += 2; }
                ("--room", Some(v)) => { a.room = v; i += 2; }
                _ => { i += 1; }
            }
        }
        a
    }
}

#[derive(Clone, Debug, serde::Deserialize)]
pub struct Surface {
    pub quad_norm: [[f64; 2]; 4],
}

#[derive(Clone, Debug, serde::Deserialize)]
pub struct Meta {
    #[serde(default)]
    pub images: HashMap<String, String>,
    #[serde(default)]
    pub image: Option<String>,
    pub surfaces: HashMap<String, Surface>,
    #[serde(default)]
    pub resolution: Option<[u32; 2]>,
    #[serde(default)]
    pub reference: Option<[u32; 2]>,
    #[serde(default)]
    pub overscan_px: Option<Overscan>,
}

#[derive(Clone, Debug, serde::Deserialize, Default)]
pub struct Overscan {
    #[serde(default)]
    pub x: f32,
    #[serde(default)]
    pub y: f32,
}

impl Meta {
    pub fn load(path: &std::path::Path) -> Result<Self> {
        let raw = std::fs::read_to_string(path)
            .with_context(|| format!("baca meta {}", path.display()))?;
        serde_json::from_str(&raw).with_context(|| "parse lounge-meta.json")
    }

    pub fn surface(&self, key: &str) -> Option<[[f64; 2]; 4]> {
        self.surfaces.get(key).map(|s| s.quad_norm)
    }
}
