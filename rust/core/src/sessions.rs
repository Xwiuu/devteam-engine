//! What one Claude Code session consumed: tokens from its transcript, and what the CLI itself says through the
//! documented status line (https://code.claude.com/docs/en/statusline). Both are written by the agent: untrusted.
use crate::json::{self, clean, Value};
use crate::prices::{cost, Usage};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Seek, SeekFrom};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

const LINE: usize = 2 << 20;
/// No conversation is this large. The agent can write the file, so what is read and kept from it has a ceiling.
const TRANSCRIPT: u64 = 128 << 20;
const MESSAGES: usize = 100_000;
/// Providers that run headless; `dte/agent_run.py` keeps one record for each of their sessions.
const HEADLESS: [&str; 5] = ["codex", "agy", "opencode", "kilo", "kimi"];
const TOO_LARGE: &str = "transcript too large";

/// One window of a limit, as reported and when.
#[derive(Clone, Debug, PartialEq)]
pub struct Limit {
    pub provider: String,
    pub name: String,
    pub used_percent: f64,
    pub resets_at: Option<f64>,
    pub source: &'static str,
    pub at: f64,
}

#[derive(Clone, Debug, Default)]
pub struct Session {
    /// Who ran it: `claude`, or the provider whose record this is.
    pub provider: String,
    /// RUNNING, FINISHED or FAILED for a headless provider; empty for Claude, whose transcript does not say.
    pub state: String,
    pub error: String,
    pub model: String,
    /// Tokens of the last prompt: what the conversation occupies now.
    pub context: Option<u64>,
    pub window: Option<u64>,
    pub context_percent: Option<f64>,
    pub total: Usage,
    /// Did anybody report tokens? If not, `total` says nothing.
    pub counted: bool,
    pub responses: usize,
    /// None: nobody reported a cost and no public price is known here.
    pub usd: Option<f64>,
    pub tools: Vec<(String, usize)>,
    pub last_tool: String,
    pub limits: Vec<Limit>,
}

#[derive(Default)]
struct Transcript {
    inode: u64,
    offset: u64,
    messages: HashMap<String, (String, Usage)>,
    tools: Vec<(String, usize)>,
    last: Option<(String, Usage)>,
    last_tool: String,
    too_large: bool,
}

impl Transcript {
    /// Reads only what was appended since the last look; a file that shrank or was replaced is read again.
    fn follow(&mut self, path: &Path) {
        let Some((mut file, info)) = json::open_regular(path) else { return };
        if info.ino() != self.inode || info.size() < self.offset {
            *self = Transcript { inode: info.ino(), ..Default::default() };
        }
        if self.too_large || info.size() > TRANSCRIPT || self.messages.len() > MESSAGES {
            *self = Transcript { inode: info.ino(), offset: self.offset, too_large: true, ..Default::default() };
            return;
        }
        if info.size() == self.offset || file.seek(SeekFrom::Start(self.offset)).is_err() {
            return;
        }
        let (mut reader, mut line) = (BufReader::new(file), Vec::new());
        loop {
            line.clear();
            let n = std::io::Read::take(&mut reader, LINE as u64).read_until(b'\n', &mut line).unwrap_or(0);
            if n == 0 || (line.last() != Some(&b'\n') && n < LINE) {
                return; // the end, or a line still being written
            }
            self.offset += n as u64;
            if self.messages.len() > MESSAGES {
                continue;
            }
            if let Ok(entry) = serde_json::from_slice::<Value>(&line) {
                self.take(&entry);
            }
        }
    }

    fn take(&mut self, entry: &Value) {
        let message = &entry["message"];
        if entry["type"] != "assistant" || message["model"] == "<synthetic>" {
            return;
        }
        for block in message["content"].as_array().into_iter().flatten().filter(|b| b["type"] == "tool_use") {
            self.last_tool = clean(block["name"].as_str().unwrap_or("?"));
            if let Some((_, n)) = self.tools.iter_mut().find(|(n, _)| *n == self.last_tool) {
                *n += 1;
            } else if self.tools.len() < 64 {
                self.tools.push((self.last_tool.clone(), 1));
            }
        }
        let (Some(id), u) = (message["id"].as_str(), &message["usage"]) else { return };
        if !u.is_object() {
            return;
        }
        let n = |k: &str| u[k].as_u64().unwrap_or(0);
        let usage = Usage {
            input: n("input_tokens"),
            output: n("output_tokens"),
            cache_write: n("cache_creation_input_tokens"),
            cache_write_5m: u["cache_creation"]["ephemeral_5m_input_tokens"].as_u64().unwrap_or(0),
            cache_read: n("cache_read_input_tokens"),
        };
        let model = clean(message["model"].as_str().unwrap_or(""));
        self.last = Some((model.clone(), usage));
        self.messages.insert(id.into(), (model, usage)); // one message is written several times: the last one counts
    }
}

/// Follows every session of a project. Paths are looked for again only while a session has none.
#[derive(Default)]
pub struct Sessions {
    seen: HashMap<String, (Vec<PathBuf>, Vec<Transcript>)>,
}

fn real_directory(path: &Path) -> bool {
    std::fs::symlink_metadata(path).is_ok_and(|m| m.is_dir())
}

fn directories(path: &Path) -> Vec<PathBuf> {
    if !real_directory(path) {
        return Vec::new();
    }
    std::fs::read_dir(path).map(|d| d.flatten().filter(|e| e.file_type().is_ok_and(|t| t.is_dir())).map(|e| e.path()).collect()).unwrap_or_default()
}

impl Sessions {
    pub fn read(&mut self, state: &Path, id: &str) -> Option<Session> {
        if id.is_empty() || !id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-') {
            return None;
        }
        let homes: Vec<PathBuf> = directories(&state.join("agent-home")).into_iter().map(|d| d.join("claude")).filter(|d| real_directory(d)).collect();
        let (paths, transcripts) = self.seen.entry(id.into()).or_default();
        if paths.is_empty() {
            let own = std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".claude"));
            *paths = homes
                .iter()
                .chain(&own)
                .flat_map(|h| directories(&h.join("projects")))
                .map(|d| d.join(format!("{id}.jsonl")))
                .filter(|p| json::open_regular(p).is_some())
                .collect();
            transcripts.resize_with(paths.len(), Default::default);
        }
        for (path, t) in paths.iter().zip(transcripts.iter_mut()) {
            t.follow(path);
        }
        let mut s = Session { provider: "claude".into(), ..Default::default() };
        for t in transcripts.iter() {
            s.responses += t.messages.len();
            for (model, u) in t.messages.values() {
                s.total.input += u.input;
                s.total.output += u.output;
                s.total.cache_write += u.cache_write;
                s.total.cache_read += u.cache_read;
                s.usd = Some(s.usd.unwrap_or(0.0) + cost(model, u));
            }
            for (name, n) in &t.tools {
                match s.tools.iter_mut().find(|(x, _)| x == name) {
                    Some((_, m)) => *m += n,
                    None => s.tools.push((name.clone(), *n)),
                }
            }
            if let Some((model, u)) = &t.last {
                (s.model, s.context, s.last_tool) = (model.clone(), Some(u.prompt()), t.last_tool.clone());
            }
        }
        s.counted = s.responses > 0;
        if transcripts.iter().any(|t| t.too_large) {
            s = Session { provider: "claude".into(), model: TOO_LARGE.into(), ..Default::default() };
            // no figure rather than a partial one
        }
        for path in homes.iter().map(|h| h.join("dte-status")).filter(|d| real_directory(d)).map(|d| d.join(format!("{id}.json"))) {
            if let Some((status, at)) = status(&path) {
                apply(&mut s, &status, at);
            }
        }
        if s.responses > 0 || !s.model.is_empty() {
            return Some(s);
        }
        let file = format!("{id}.json");
        directories(&state.join("agent-home")).iter().find_map(|unit| {
            HEADLESS.iter().find_map(|name| {
                let home = unit.join(name);
                let kept = home.join("dte-session");
                let (record, at) = (real_directory(&home) && real_directory(&kept)).then(|| status(&kept.join(&file)))??;
                Some(headless(name, &record, at))
            })
        })
    }
}

fn status(path: &Path) -> Option<(Value, f64)> {
    let at = json::open_regular(path)?.1.mtime() as f64;
    Some((serde_json::from_slice(&json::read_regular(path, 1 << 20)?).ok()?, at))
}

/// What `dte/agent_run.py` recorded. A figure the provider did not report is None, never zero.
fn headless(provider: &str, r: &Value, at: f64) -> Session {
    let (known, n) = (r["tokens"].as_object().is_some_and(|t| t.values().any(|v| v.is_u64())), |k: &str| r["tokens"][k].as_u64().unwrap_or(0));
    let window = r["window"].as_u64().filter(|n| *n > 0);
    let context = r["context"].as_u64().filter(|n| *n > 0);
    let named = json::text(r, "model");
    Session {
        provider: provider.into(),
        state: json::text(r, "state"),
        error: json::text(&r["error"], "text"),
        model: if named.is_empty() { json::text(r, "asked_model") } else { named },
        context,
        window,
        context_percent: context.zip(window).map(|(c, w)| c as f64 / w as f64 * 100.0).filter(|p| *p <= 100.0),
        counted: known,
        total: if known {
            Usage { input: n("input"), output: n("output"), cache_read: n("cache_read"), cache_write: n("cache_write"), ..Default::default() }
        } else {
            Usage::default()
        },
        responses: r["responses"].as_u64().unwrap_or(0) as usize,
        usd: r["cost_usd"].as_f64().filter(|c| c.is_finite() && *c >= 0.0),
        tools: r["tools"].as_object().into_iter().flatten().take(64).map(|(k, v)| (clean(k), v.as_u64().unwrap_or(0) as usize)).collect(),
        last_tool: json::text(r, "last_tool"),
        limits: (r["limits"].as_array().into_iter().flatten().take(16))
            .filter_map(|l| {
                let used = l["used_percent"].as_f64().filter(|p| p.is_finite() && *p >= 0.0)?;
                Some(Limit {
                    provider: provider.into(),
                    name: json::text(l, "name"),
                    used_percent: used,
                    resets_at: l["resets_at"].as_f64(),
                    source: "session record",
                    at,
                })
            })
            .collect(),
    }
}

fn apply(s: &mut Session, status: &Value, at: f64) {
    if s.model.is_empty() {
        s.model = json::text(&status["model"], "id");
    }
    let w = &status["context_window"];
    s.window = w["context_window_size"].as_u64().filter(|n| *n > 0);
    s.context_percent = w["used_percentage"].as_f64().filter(|p| (0.0..=100.0).contains(p));
    for name in ["five_hour", "seven_day"] {
        let r = &status["rate_limits"][name];
        if let Some(used) = r["used_percentage"].as_f64().filter(|p| p.is_finite() && *p >= 0.0) {
            s.limits.push(Limit {
                provider: "claude".into(),
                name: name.replace('_', " "),
                used_percent: used,
                resets_at: r["resets_at"].as_f64(),
                source: "status line",
                at,
            });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn line(id: &str, out: u64) -> String {
        format!(
            r#"{{"type":"assistant","message":{{"id":"{id}","model":"claude-haiku-5-5","content":[{{"type":"tool_use","name":"Bash"}}],"usage":{{"input_tokens":10,"output_tokens":{out},"cache_creation_input_tokens":5,"cache_read_input_tokens":100}}}}}}"#
        )
    }

    #[test]
    fn a_growing_transcript_is_counted_once_and_a_torn_line_waits() {
        let state = std::env::temp_dir().join(format!("dte-sessions-{}", std::process::id()));
        let home = state.join("agent-home/T1/claude");
        std::fs::create_dir_all(home.join("projects/p")).unwrap();
        std::fs::create_dir_all(home.join("dte-status")).unwrap();
        let path = home.join("projects/p/abc-1.jsonl");
        std::fs::write(&path, format!("{}\n{}\n", line("m1", 1), line("m1", 7))).unwrap();
        let mut all = Sessions::default();
        let s = all.read(&state, "abc-1").unwrap();
        assert_eq!((s.total.output, s.responses, s.context, s.context_percent), (7, 1, Some(115), None));
        let mut f = std::fs::OpenOptions::new().append(true).open(&path).unwrap();
        let next = line("m2", 3);
        f.write_all(&next.as_bytes()[..40]).unwrap();
        assert_eq!(all.read(&state, "abc-1").unwrap().responses, 1);
        f.write_all(format!("{}\n", &next[40..]).as_bytes()).unwrap();
        std::fs::write(
            home.join("dte-status/abc-1.json"),
            r#"{"context_window":{"context_window_size":200000,"used_percentage":12.5},"rate_limits":{"five_hour":{"used_percentage":40,"resets_at":99}}}"#,
        )
        .unwrap();
        let s = all.read(&state, "abc-1").unwrap();
        assert_eq!((s.total.output, s.responses, s.window, s.context_percent), (10, 2, Some(200000), Some(12.5)));
        assert_eq!((s.limits.len(), s.limits[0].used_percent, s.limits[0].resets_at), (1, 40.0, Some(99.0)));
        assert_eq!(s.tools, [("Bash".to_string(), 3)]);
        assert!(all.read(&state, "../x").is_none());
        // sparse: no space used, a terabyte to read
        std::fs::File::create(home.join("projects/p/big.jsonl")).unwrap().set_len(1 << 40).unwrap();
        let s = Sessions::default().read(&state, "big").unwrap();
        assert_eq!((s.model.as_str(), s.context, s.responses), (TOO_LARGE, None, 0));
        // a link to somewhere else is not this project's record
        std::fs::create_dir_all(state.join("agent-home/T2")).unwrap();
        std::os::unix::fs::symlink(&home, state.join("agent-home/T2/claude")).unwrap();
        std::fs::remove_dir_all(home.join("dte-status")).unwrap();
        std::fs::rename(home.join("projects"), state.join("elsewhere")).unwrap();
        std::os::unix::fs::symlink(state.join("elsewhere"), home.join("projects")).unwrap();
        assert!(Sessions::default().read(&state, "abc-1").is_none());
        std::fs::remove_dir_all(state).unwrap();
    }

    #[test]
    fn a_headless_record_gives_its_figures_and_what_it_lacks_stays_unknown() {
        let state = std::env::temp_dir().join(format!("dte-headless-{}", std::process::id()));
        let kept = state.join("agent-home/T1/codex/dte-session");
        std::fs::create_dir_all(&kept).unwrap();
        std::fs::write(
            kept.join("c-1.json"),
            r#"{"model":"gpt-x","window":1000,"context":250,"tokens":{"input":9,"output":4},"responses":2,"tools":{"shell":3},"state":"FAILED","error":{"text":"quota"},
               "limits":[{"name":"5h","used_percent":70,"resets_at":5},{"name":"bad"}]}"#,
        )
        .unwrap();
        std::fs::write(kept.join("c-2.json"), r#"{"asked_model":"m","state":"RUNNING"}"#).unwrap();
        let s = Sessions::default().read(&state, "c-1").unwrap();
        assert_eq!((s.provider.as_str(), s.context_percent, s.total.output, s.usd, s.limits.len()), ("codex", Some(25.0), 4, None, 1));
        assert_eq!((s.state.as_str(), s.error.as_str(), s.tools.len()), ("FAILED", "quota", 1));
        let s = Sessions::default().read(&state, "c-2").unwrap();
        assert_eq!((s.model.as_str(), s.context, s.usd, s.responses, s.counted), ("m", None, None, 0, false));
        std::fs::remove_dir_all(state).unwrap();
    }
}
