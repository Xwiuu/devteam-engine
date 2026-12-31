//! Tolerant access to records other programs wrote, and the only door by which their text reaches a terminal.
pub use serde_json::Value;
use std::io::Read;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt};
use std::path::Path;

const O_NONBLOCK: i32 = 0o4000;
const O_NOFOLLOW: i32 = if cfg!(any(target_arch = "aarch64", target_arch = "arm")) { 0o100000 } else { 0o400000 };

/// Opens a file somebody else may have written: never through a link, never blocking on a fifo, regular files only.
pub fn open_regular(path: &Path) -> Option<(std::fs::File, std::fs::Metadata)> {
    let file = std::fs::OpenOptions::new().read(true).custom_flags(O_NONBLOCK | O_NOFOLLOW).open(path).ok()?;
    let info = file.metadata().ok()?;
    info.file_type().is_file().then_some((file, info))
}

pub fn read_regular(path: &Path, limit: u64) -> Option<Vec<u8>> {
    let (file, info) = open_regular(path)?;
    if info.size() > limit {
        return None;
    }
    let mut out = Vec::new();
    file.take(limit).read_to_end(&mut out).ok()?;
    Some(out)
}

pub fn load(path: &Path) -> Option<Value> {
    serde_json::from_slice(&read_regular(path, 64 << 20)?).ok()
}

pub fn text(v: &Value, key: &str) -> String {
    match &v[key] {
        Value::String(s) => clean(s),
        Value::Null => String::new(),
        other => clean(&other.to_string()),
    }
}

pub fn count(v: &Value, key: &str) -> Option<u64> {
    v[key].as_u64()
}

pub fn strings(v: &Value, key: &str) -> Vec<String> {
    v[key].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(clean)).collect()).unwrap_or_default()
}

/// Agents write much of what is shown. Control characters (escape sequences included) and the invisible marks that
/// reorder text never reach the terminal.
pub fn clean(s: &str) -> String {
    s.chars()
        .take(4000)
        .map(|c| match c {
            '\n' | '\t' | '\r' => ' ',
            c if c.is_control() || matches!(c, '\u{61c}' | '\u{200b}'..='\u{200f}' | '\u{2028}'..='\u{202e}' | '\u{2060}'..='\u{2069}' | '\u{feff}') => '\u{b7}',
            c => c,
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn escape_sequences_and_reordering_marks_do_not_survive() {
        let out = clean("ok\x1b]52;c;aGk=\x07\u{202e}x\ny\u{9b}2J\u{61c}");
        assert!(!out.chars().any(|c| c.is_control() || c == '\u{202e}' || c == '\u{61c}'), "{out:?}");
        assert!(out.starts_with("ok") && out.contains("x y"));
    }

    #[test]
    fn links_and_fifos_are_not_read() {
        let dir = std::env::temp_dir().join(format!("dte-json-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("real"), "{}").unwrap();
        std::os::unix::fs::symlink(dir.join("real"), dir.join("link")).unwrap();
        assert!(std::process::Command::new("mkfifo").arg(dir.join("fifo")).status().unwrap().success());
        assert!(read_regular(&dir.join("real"), 10).is_some());
        assert!(read_regular(&dir.join("real"), 1).is_none());
        assert!(read_regular(&dir.join("link"), 10).is_none());
        assert!(read_regular(&dir.join("fifo"), 10).is_none());
        std::fs::remove_dir_all(dir).unwrap();
    }
}
