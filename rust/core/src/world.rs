//! One consistent picture of a project, read from the controller's own records. What a record does not say stays
//! None: the screens show "N/A" for it, never zero or a guess.
use crate::json::{self, clean, count, strings, text, Value};
use crate::procs::{self, Host, Sample, Sampler};
use crate::scheduler::{self, truthy, Item};
use crate::sessions::{Limit, Session, Sessions};
use std::collections::{hash_map::Entry, HashMap, VecDeque};
use std::io::{Read, Seek, SeekFrom};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const KEEP: usize = 1000;
/// `WORKERS` in `dte/modes.py`: the most workers a mission mode may use.
const MODES: [(&str, usize); 4] = [("SOLO", 1), ("PAIR", 2), ("ELASTIC", 6), ("MISSION_CRITICAL", 3)];

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Event {
    pub ts: f64,
    pub task: String,
    pub what: String,
    pub detail: String,
}

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Handoff {
    pub ts: f64,
    pub source: String,
    pub target: String,
    pub task: String,
    pub state: String,
}

#[derive(Clone, Debug, Default)]
pub struct Task {
    pub item: Item,
    pub prompt: String,
    pub review: String,
    pub attention: String,
    pub waiting: String,
    pub provider: String,
    /// The model the adaptive ladder chose, and why; empty when the project uses one model for everything.
    pub model: String,
    pub model_why: String,
    pub session: String,
    pub sessions: Vec<String>,
    pub executions: usize,
    pub refusals: u64,
    pub rounds: u64,
    pub crashes: u64,
    pub first_started: Option<f64>,
    pub done_at: Option<f64>,
    pub progress_at: Option<f64>,
    pub wait_until: Option<f64>,
    pub gates: Vec<(String, String)>,
    pub tests: Option<u64>,
    pub summary: String,
    pub review_note: String,
}

#[derive(Clone, Debug, Default)]
pub struct Claim {
    pub id: String,
    pub state: String,
    pub confidence: String,
    pub claim: String,
}

#[derive(Clone, Debug, Default)]
pub struct Mission {
    pub id: String,
    pub kind: String,
    pub text: String,
    pub phase: String,
    pub why: String,
    pub mode: String,
    pub mode_why: String,
    pub branch: String,
    pub tasks: Vec<String>,
    pub gates: Vec<(String, String)>,
    pub decision: String,
    pub note: String,
    pub questions: Vec<String>,
    pub objective: String,
    pub claims: Vec<Claim>,
    pub refused: usize,
    pub history: Vec<(String, String, String)>,
}

#[derive(Clone, Debug, Default)]
pub struct Api {
    pub requests: u64,
    pub tokens: u64,
    pub input: Option<u64>,
    pub output: Option<u64>,
    pub cache_read: Option<u64>,
    pub cache_write: Option<u64>,
}

/// Who a session was given to: the role, the provider and the model asked for.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Seat {
    pub role: String,
    pub provider: String,
    pub model: String,
}

#[derive(Clone, Debug, Default)]
pub struct World {
    pub demo: bool,
    pub now: f64,
    pub project: String,
    pub repo: String,
    pub controller: Option<u32>,
    pub mission: Option<Mission>,
    pub tasks: Vec<Task>,
    pub next: Vec<String>,
    pub roles: HashMap<String, String>,
    pub reviewing: String,
    pub review_session: String,
    pub consulting: String,
    pub admission: String,
    pub down: Vec<(String, String, Option<f64>)>,
    pub ceiling: usize,
    pub configured_model: String,
    pub events: VecDeque<Event>,
    pub handoffs: VecDeque<Handoff>,
    pub api: Option<Api>,
    /// Owner's caps on requests and tokens; None is no cap.
    pub caps: (Option<u64>, Option<u64>),
    pub limits: Vec<Limit>,
    pub sessions: HashMap<String, Session>,
    pub seats: HashMap<String, Seat>,
    /// The owner's first choice for each role; empty without a team.
    pub team: HashMap<String, Seat>,
    pub sample: Sample,
    pub host: Host,
    pub lessons: Option<usize>,
    pub problems: Vec<String>,
}

impl World {
    pub fn task(&self, id: &str) -> Option<&Task> {
        self.tasks.iter().find(|t| t.item.id == id)
    }

    /// (integrated, total) of the mission's tasks, or of the whole ledger when there is no mission.
    pub fn progress(&self) -> (usize, usize) {
        let mine = |t: &&Task| t.item.task != "CANCELLED" && self.mission.as_ref().is_none_or(|m| m.tasks.contains(&t.item.id));
        let all: Vec<_> = self.tasks.iter().filter(mine).collect();
        (all.iter().filter(|t| t.item.delivery == "INTEGRATED").count(), all.len())
    }
}

/// Follows an append-only JSON-lines file.
#[derive(Default)]
struct Tail {
    inode: u64,
    offset: u64,
    bad: usize,
}

impl Tail {
    fn read(&mut self, path: &Path, mut each: impl FnMut(&Value)) {
        let Some((mut file, info)) = json::open_regular(path) else { return };
        let mut cut = false;
        if info.ino() != self.inode || info.size() < self.offset {
            // a long log is entered near its end: only the latest entries are kept anyway
            *self = Tail { inode: info.ino(), offset: info.size().saturating_sub(4 << 20), bad: 0 };
            cut = self.offset > 0;
        }
        let mut raw = Vec::new();
        if file.seek(SeekFrom::Start(self.offset)).is_err() || file.take(8 << 20).read_to_end(&mut raw).is_err() {
            return;
        }
        let Some(end) = raw.iter().rposition(|b| *b == b'\n') else { return };
        for (n, line) in raw[..end].split(|b| *b == b'\n').enumerate() {
            match serde_json::from_slice::<Value>(line) {
                Ok(v) if v.is_object() => each(&v),
                _ if line.is_empty() || (n == 0 && cut) => {}
                _ => self.bad += 1,
            }
        }
        self.offset += end as u64 + 1;
    }
}

fn keep<T>(list: &mut VecDeque<T>, item: T) {
    list.push_back(item);
    if list.len() > KEEP {
        list.pop_front();
    }
}

pub fn now() -> f64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map_or(0.0, |d| d.as_secs_f64())
}

pub struct Reader {
    state: PathBuf,
    events: (Tail, VecDeque<Event>),
    handoffs: (Tail, VecDeque<Handoff>),
    sessions: Sessions,
    sampler: Sampler,
}

fn gates(v: &Value) -> Vec<(String, String)> {
    v.as_object().map(|o| o.iter().map(|(k, g)| (clean(k), text(g, "state"))).collect()).unwrap_or_default()
}

fn task(id: &str, t: &Value) -> Task {
    let of = |list: &str| -> Vec<String> { t[list].as_array().into_iter().flatten().filter_map(|e| e["session"].as_str().or(e.as_str()).map(String::from)).collect() };
    let mut sessions = of("executions");
    let executions = sessions.len();
    sessions.extend(of("review_sessions"));
    Task {
        item: Item::read(&clean(id), t),
        prompt: text(t, "prompt"),
        review: text(t, "review"),
        attention: text(t, "attention"),
        waiting: text(t, "waiting"),
        provider: text(t, "provider"),
        model: text(t, "model"),
        model_why: text(t, "model_why"),
        session: text(t, "session"),
        sessions,
        executions,
        refusals: count(t, "refusals").unwrap_or(0),
        rounds: count(t, "rounds").unwrap_or(0),
        crashes: count(t, "crashes").unwrap_or(0),
        first_started: t["first_started"].as_f64(),
        done_at: t["done_at"].as_f64(),
        progress_at: t["progress_at"].as_f64(),
        wait_until: t["wait_until"].as_f64(),
        gates: gates(&t["quality"]["gates"]),
        tests: t["evidence"]["tests"].as_u64(),
        summary: text(t, "summary"),
        review_note: text(t, "review_note"),
    }
}

fn mission(m: &Value) -> Mission {
    let d = &m["decision"];
    let objects = |v: &Value| v.as_array().cloned().unwrap_or_default();
    Mission {
        id: text(m, "id"),
        kind: text(m, "kind"),
        text: text(m, "text"),
        phase: text(m, "phase"),
        why: text(m, "why"),
        mode: text(m, "mode"),
        mode_why: text(m, "mode_why"),
        branch: text(m, "branch"),
        tasks: strings(m, "tasks"),
        gates: gates(&m["gates"]),
        decision: text(d, "decision"),
        note: text(d, "note"),
        questions: strings(m, "questions"),
        objective: text(&m["spec"], "objective"),
        claims: objects(&d["claims"])
            .iter()
            .map(|c| Claim { id: text(c, "id"), state: text(c, "state"), confidence: text(c, "confidence"), claim: text(c, "claim") })
            .collect(),
        refused: objects(&m["refused"]).len(),
        history: objects(&m["history"]).iter().map(|h| (text(h, "id"), text(h, "phase"), text(h, "text"))).collect(),
    }
}

/// What `dte/subscription.py` was told by a provider's own CLI.
fn plan_limits(provider: &str, q: &Value) -> Vec<Limit> {
    let at = q["at"].as_f64().unwrap_or(0.0);
    (q["windows"].as_array().into_iter().flatten().take(16))
        .filter_map(|l| {
            let used_percent = l["used_percent"].as_f64().filter(|p| p.is_finite() && *p >= 0.0)?;
            Some(Limit { provider: provider.into(), name: text(l, "name"), used_percent, resets_at: l["resets_at"].as_f64(), source: "its own CLI", at })
        })
        .collect()
}

/// `anthropic-ratelimit-*` response headers, kept by the broker exactly as received. Two families are understood:
/// `...-<window>-utilization` (a fraction) and `...-<kind>-limit` with `-remaining`. Anything else is not shown.
fn header_limits(record: &Value) -> Vec<Limit> {
    let (at, h) = (record["at"].as_f64().unwrap_or(0.0), &record["headers"]);
    let number = |key: &str| h[key].as_str().and_then(|s| s.parse::<f64>().ok()).filter(|n| n.is_finite() && *n >= 0.0);
    let mut out = Vec::new();
    for key in h.as_object().into_iter().flat_map(|o| o.keys()) {
        let Some(name) = key.strip_prefix("anthropic-ratelimit-") else { continue };
        let found = if let Some(window) = name.strip_suffix("-utilization") {
            number(key).map(|u| (window, u * 100.0))
        } else if let Some(kind) = name.strip_suffix("-limit") {
            let left = number(&format!("anthropic-ratelimit-{kind}-remaining"));
            number(key).zip(left).filter(|(l, _)| *l > 0.0).map(|(l, r)| (kind, (1.0 - r / l) * 100.0))
        } else {
            None
        };
        if let Some((name, used)) = found {
            out.push(Limit {
                provider: "claude".into(),
                name: clean(name).replace("unified-", "").replace('-', " "),
                used_percent: used,
                resets_at: number(&format!("anthropic-ratelimit-{}-reset", name)),
                source: "API headers",
                at,
            });
        }
    }
    out
}

impl Reader {
    pub fn new(state: &Path) -> Reader {
        Reader { state: state.into(), events: Default::default(), handoffs: Default::default(), sessions: Default::default(), sampler: Default::default() }
    }

    pub fn read(&mut self) -> World {
        let load = |name: &str| json::load(&self.state.join(name));
        let mut w = World { now: now(), ..Default::default() };
        let project = load("project.json").unwrap_or_default();
        w.project = self.state.file_name().map(|n| clean(&n.to_string_lossy())).unwrap_or_default();
        w.repo = text(&project, "repo");
        let ledger = match load("state.json") {
            Some(v) => v,
            None => {
                if self.state.join("state.json").exists() {
                    w.problems.push("state.json is unreadable".into());
                }
                Value::Null
            }
        };
        let (settings, policy) = (load("settings.json").unwrap_or_default(), load("policy.json").unwrap_or_default());
        w.configured_model = text(&settings, "model");
        w.mission = load("mission.json").as_ref().map(mission);
        let mode = w.mission.as_ref().filter(|m| !matches!(m.phase.as_str(), "DONE" | "BLOCKED")).map(|m| m.mode.clone());
        w.ceiling = count(&settings, "max_workers").unwrap_or(3) as usize;
        if let Some((_, most)) = MODES.iter().find(|(n, _)| Some(*n) == mode.as_deref()) {
            w.ceiling = w.ceiling.min(*most);
        }
        w.caps =
            (Some(count(&policy, "api_max_requests").unwrap_or(500)).filter(|n| *n > 0), Some(count(&policy, "api_max_tokens").unwrap_or(20_000_000)).filter(|n| *n > 0));
        w.tasks = ledger["tasks"].as_object().map(|o| o.iter().map(|(k, t)| task(k, t)).collect()).unwrap_or_default();
        w.next = scheduler::ready(&w.tasks.iter().map(|t| t.item.clone()).collect::<Vec<_>>()).0;
        w.roles = ledger["roles"].as_object().map(|o| o.iter().filter_map(|(k, v)| Some((clean(k), v.as_str()?.into()))).collect()).unwrap_or_default();
        w.seats = (ledger["seats"].as_object().into_iter().flatten())
            .map(|(id, s)| (id.clone(), Seat { role: text(s, "role"), provider: text(s, "provider"), model: text(s, "model") }))
            .collect();
        w.team = (load("team.json").unwrap_or_default().as_object().into_iter().flatten())
            .map(|(role, s)| (clean(role), Seat { role: clean(role), provider: text(s, "provider"), model: text(s, "model") }))
            .collect();
        w.reviewing = text(&ledger, "reviewing");
        w.consulting = text(&ledger, "mission_unit");
        w.admission = text(&ledger, "admission");
        w.down = ledger["down"]
            .as_object()
            .into_iter()
            .flatten()
            .map(|(n, d)| (clean(n), text(d, "class"), d["until"].as_f64()))
            .filter(|(_, _, until)| until.is_none_or(|u| u > w.now))
            .collect();
        w.lessons = json::read_regular(&self.state.join("memory.jsonl"), 16 << 20).map(|b| b.iter().filter(|c| **c == b'\n').count());

        let (tail, events) = &mut self.events;
        tail.read(&self.state.join("events.jsonl"), |e| {
            keep(events, Event { ts: e["ts"].as_f64().unwrap_or(0.0), task: text(e, "task"), what: text(e, "event"), detail: text(e, "detail") })
        });
        if tail.bad > 0 {
            w.problems.push(format!("{} unreadable line(s) in events.jsonl", tail.bad));
        }
        w.events = events.clone();
        let (tail, handoffs) = &mut self.handoffs;
        tail.read(&self.state.join("handoffs.jsonl"), |h| {
            keep(
                handoffs,
                Handoff { ts: h["ts"].as_f64().unwrap_or(0.0), source: text(h, "source"), target: text(h, "target"), task: text(h, "task"), state: text(h, "state") },
            )
        });
        w.handoffs = handoffs.clone();

        w.controller = load("controller.json").and_then(|c| {
            let pid = c["pid"].as_u64()? as u32;
            (procs::born(pid)? == c["start"].as_u64()?).then_some(pid)
        });
        let mut expected = w.roles.clone();
        for t in &w.tasks {
            if t.item.working() {
                expected.insert(format!("w-{}", t.item.id), t.session.clone());
            }
            if t.item.id == w.reviewing {
                w.review_session = t.sessions[t.executions..].last().cloned().unwrap_or_default();
                expected.insert("PE".into(), w.review_session.clone());
            }
        }
        w.sample = self.sampler.sample(&w.project, &format!("dte-{}", w.project), w.controller, truthy(&ledger["reviewing"]), &expected);
        w.host = procs::host();

        let asked = ledger["consultations"].as_array().into_iter().flatten().filter_map(|c| c["session"].as_str());
        let known: Vec<String> = w.tasks.iter().flat_map(|t| t.sessions.iter().cloned()).chain(w.roles.values().cloned()).chain(asked.map(String::from)).collect();
        for id in known {
            if let Entry::Vacant(place) = w.sessions.entry(id) {
                if let Some(s) = self.sessions.read(&self.state, place.key()) {
                    place.insert(s);
                }
            }
        }
        let reported = load("api-limits.json").map(|r| header_limits(&r)).unwrap_or_default();
        // of the plans, as each official CLI told it: one reading for all the projects of this computer
        let plans = ["codex", "agy"].into_iter().filter_map(|p| Some((p, json::load(&self.state.parent()?.join(format!("quota-{p}.json")))?)));
        let plans: Vec<Limit> = plans.flat_map(|(p, q)| plan_limits(p, &q)).collect();
        for l in reported.into_iter().chain(plans).chain(w.sessions.values().flat_map(|s| s.limits.clone())) {
            // a window that ended says nothing about the current one; of two reports, the newer
            if l.resets_at.is_some_and(|r| r <= w.now) {
                continue;
            }
            match w.limits.iter_mut().find(|k| k.provider == l.provider && k.name == l.name && k.source == l.source) {
                Some(k) if k.at < l.at => *k = l,
                Some(_) => {}
                None => w.limits.push(l),
            }
        }
        w.limits.sort_by(|a, b| (&a.provider, a.source, &a.name).cmp(&(&b.provider, b.source, &b.name)));
        w.api = load("api-usage.json").map(|u| Api {
            requests: count(&u, "requests").unwrap_or(0),
            tokens: count(&u, "tokens").unwrap_or(0),
            input: count(&u, "input"),
            output: count(&u, "output"),
            cache_read: count(&u, "cache_read"),
            cache_write: count(&u, "cache_write"),
        });
        w
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_empty_or_broken_state_is_reported_and_never_invented() {
        let dir = std::env::temp_dir().join(format!("dte-world-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let w = Reader::new(&dir).read();
        assert!(w.api.is_none() && w.mission.is_none() && w.controller.is_none() && w.problems.is_empty());
        std::fs::write(dir.join("state.json"), "{ torn").unwrap();
        std::fs::write(dir.join("events.jsonl"), "{\"ts\":1,\"task\":\"T\",\"event\":\"added\",\"detail\":\"\"}\nnot json\n{\"ts\":2").unwrap();
        let mut r = Reader::new(&dir);
        let w = r.read();
        assert_eq!((w.problems.len(), w.events.len()), (2, 1));
        assert_eq!(r.read().events.len(), 1);
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn limits_come_only_from_what_was_reported() {
        let r: Value = serde_json::from_str(r#"{"at":5,"headers":{"anthropic-ratelimit-unified-5h-utilization":"0.25","anthropic-ratelimit-unified-5h-reset":"900",
            "anthropic-ratelimit-tokens-limit":"200","anthropic-ratelimit-tokens-remaining":"50","anthropic-ratelimit-unified-status":"allowed","anthropic-ratelimit-requests-limit":"9"}}"#).unwrap();
        let found: Vec<_> = header_limits(&r).into_iter().map(|l| (l.name, l.used_percent, l.resets_at)).collect();
        assert_eq!(found, [("5h".to_string(), 25.0, Some(900.0)), ("tokens".to_string(), 75.0, None)]);
        let q = serde_json::json!({"at": 5, "ok": true, "windows": [{"name": "weekly", "used_percent": 12.0, "resets_at": null}, {"name": "5h"}]});
        let found: Vec<_> = plan_limits("codex", &q).into_iter().map(|l| (l.name, l.used_percent, l.resets_at)).collect();
        assert_eq!(found, [("weekly".to_string(), 12.0, None)], "a window without a figure is not shown as one");
    }
}
