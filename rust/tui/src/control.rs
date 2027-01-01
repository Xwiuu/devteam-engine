//! What a person can do from the screen. Every action is one command of `dte`, run as it would be by hand: the controller and its
//! rules decide, this only asks. Nothing here writes to a project.
use crate::editor::Editor;
use dte_core::json::{clean, strings, text, Value};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc;

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Job {
    pub label: String,
    pub args: Vec<String>,
    /// Given on standard input: long text never becomes an argument.
    pub input: Option<String>,
    /// It asks the person things itself: the whole terminal is handed to it.
    pub terminal: bool,
    /// Open this folder when it succeeds.
    pub open: Option<PathBuf>,
    /// The draft to drop when it succeeds.
    pub draft: Option<Purpose>,
    /// What was asked and typed, to ask again when it is refused.
    pub asked: Option<(String, String)>,
}

impl Job {
    pub fn new(label: &str, args: &[&str]) -> Job {
        Job { label: label.into(), args: args.iter().map(|a| a.to_string()).collect(), ..Default::default() }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Purpose {
    Mission,
    Research,
    Answer,
}

impl Purpose {
    /// A question and a mission share a draft: changing one's mind does not lose the text.
    pub fn draft(self) -> usize {
        (self == Purpose::Answer) as usize
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum Do {
    Job(Job),
    Confirm(String, Job),
    /// The typed line becomes the last argument.
    Ask(String, Job),
    Open(PathBuf),
    NewProject,
    Compose(Purpose),
    Menu(String, Vec<(String, Do)>),
    Attach,
    Show(usize),
    Refresh,
    /// Leave, or go to another folder, although text that was never sent is lost.
    Quit,
    Leave(PathBuf),
}

pub enum Modal {
    Compose(Purpose),
    Menu { title: String, items: Vec<(String, Do)>, at: usize },
    Confirm { text: String, what: Do },
    Ask { text: String, job: Option<Job>, line: Editor },
    Output { title: String, text: String, scroll: u16 },
}

pub enum News {
    /// With the number of the question: an older answer must not undo a newer one.
    Setup(u64, Result<Value, String>),
    Done(Box<Job>, bool, String),
}

/// `dte tui` says how to call the very same version of `dte`.
pub fn base() -> Vec<String> {
    std::env::var("DTE_COMMAND").ok().and_then(|v| serde_json::from_str(&v).ok()).filter(|v: &Vec<String>| !v.is_empty()).unwrap_or_else(|| vec!["dte".into()])
}

pub fn command(repo: &Path, args: &[String]) -> Command {
    let base = base();
    let mut c = Command::new(&base[0]);
    c.args(&base[1..]).args(args).current_dir(repo);
    c
}

fn output(repo: &Path, args: &[String], input: Option<&str>) -> Result<(bool, String, String), String> {
    let asked = command(repo, args).stdin(if input.is_some() { Stdio::piped() } else { Stdio::null() }).stdout(Stdio::piped()).stderr(Stdio::piped()).spawn();
    let mut child = asked.map_err(|e| format!("dte did not start: {e}"))?;
    if let (Some(mut pipe), Some(words)) = (child.stdin.take(), input.map(str::to_owned)) {
        // on its own thread: a full pipe must not stop the reading of the answer
        std::thread::spawn(move || pipe.write_all(words.as_bytes()));
    }
    let done = child.wait_with_output().map_err(|e| e.to_string())?;
    Ok((done.status.success(), String::from_utf8_lossy(&done.stdout).into(), String::from_utf8_lossy(&done.stderr).into()))
}

pub fn setup(repo: &Path) -> Result<Value, String> {
    let (ok, out, err) = output(repo, &["setup".into(), "--json".into()], None)?;
    if !ok {
        return Err(lines(&err));
    }
    serde_json::from_str(&out).map_err(|e| format!("`dte setup --json` answered something else: {e}"))
}

/// Cleaned line by line: a program's words, shown in this terminal.
fn lines(raw: &str) -> String {
    raw.trim().lines().map(clean).collect::<Vec<_>>().join("\n")
}

pub fn ask_setup(repo: &Path, number: u64, tell: &mpsc::Sender<News>) {
    let (repo, tell) = (repo.to_path_buf(), tell.clone());
    std::thread::spawn(move || tell.send(News::Setup(number, setup(&repo))));
}

pub fn start(repo: &Path, job: Job, tell: &mpsc::Sender<News>) {
    let (repo, tell) = (repo.to_path_buf(), tell.clone());
    std::thread::spawn(move || {
        let (ok, said) = match output(&repo, &job.args, job.input.as_deref()) {
            Ok((ok, out, err)) => (ok, lines(&if ok || err.trim().is_empty() { format!("{out}\n{err}") } else { err })),
            Err(e) => (false, e),
        };
        tell.send(News::Done(Box::new(job), ok, said))
    });
}

pub fn list<'a>(v: &'a Value, key: &str) -> &'a [Value] {
    v[key].as_array().map_or(&[], Vec::as_slice)
}

/// The actions one step of the setup offers.
pub fn offers(step: &Value) -> Vec<(String, Do)> {
    list(step, "actions")
        .iter()
        .map(|a| {
            let label = text(a, "label");
            let job = Job { terminal: a["terminal"] == true, args: strings(a, "args"), ..Job::new(&label, &[]) };
            let (ask, warn) = (text(a, "ask"), text(a, "warn"));
            let what = if !ask.is_empty() {
                Do::Ask(ask, job)
            } else if !warn.is_empty() {
                Do::Confirm(format!("{label}: {warn}."), job)
            } else {
                Do::Job(job)
            };
            (label, what)
        })
        .collect()
}

fn seat(s: &Value) -> String {
    let model = text(s, "model");
    format!("{}{}{model}", text(s, "provider"), if model.is_empty() { "" } else { ":" })
}

pub fn named(s: &Value) -> String {
    let n = seat(s);
    if n.is_empty() {
        "claude".into()
    } else {
        n
    }
}

/// What may be changed in one role. The command refuses what the rules refuse; nothing is decided here.
pub fn role_menu(setup: &Value, role: &str) -> Vec<(String, Do)> {
    let now = &setup["team"][role];
    let (first, rest) = (named(now), list(now, "fallback"));
    let given = |first: &str, rest: &[String], accept: bool| {
        let mut args = vec!["team".to_string(), "set".into(), role.into(), first.into()];
        args.extend(rest.iter().flat_map(|f| ["--fallback".to_string(), f.clone()]));
        args.extend(accept.then(|| "--accept-exposed-login".into()));
        Job { args, ..Job::new(&format!("change {role}"), &[]) }
    };
    let (mut choose, mut add) = (vec![], vec![]);
    let kept: Vec<String> = rest.iter().map(seat).collect();
    let provider = |s: &str| s.split(':').next().unwrap_or("").to_string();
    let exposed = |id: &str| list(setup, "providers").iter().any(|p| text(p, "id") == id && text(p, "protection") != "brokered");
    for p in list(setup, "providers").iter().filter(|p| p["installed"] == true) {
        let (id, models) = (text(p, "id"), strings(p, "models"));
        let note = if p["ready"] == true { String::new() } else { format!("  [{}]", text(p, "why")) };
        let seen = if exposed(&id) { "  (its login is visible to the agent; cost not limited)" } else { "" };
        for s in std::iter::once(id.clone()).chain(models.iter().map(|m| format!("{id}:{m}"))) {
            let others: Vec<String> = kept.iter().filter(|k| provider(k) != id).cloned().collect();
            choose.push((format!("{s}{seen}{note}"), Do::Job(given(&s, &others, false))));
            if provider(&first) != id {
                let all: Vec<String> = others.into_iter().chain([s.clone()]).collect();
                if exposed(&id) && !exposed(&provider(&first)) {
                    let warn = format!("{s} keeps its login where the agent can read it, and {first} does not. Accept every substitute of {role} taking over by itself?");
                    add.push((format!("{s}, taking over by itself{note}"), Do::Confirm(warn, given(&first, &all, true))));
                    add.push((format!("{s}, listed but never by itself{note}"), Do::Job(given(&first, &all, false))));
                } else {
                    add.push((format!("{s}{note}"), Do::Job(given(&first, &all, false))));
                }
            }
        }
        if !models.is_empty() || id != "claude" {
            let job = Job { args: vec!["team".into(), "set".into(), role.into()], ..Job::new(&format!("change {role}"), &[]) };
            choose.push((format!("{id} with another model ..."), Do::Ask(format!("{role}: type {id}:MODEL, its substitutes are removed"), job)));
        }
    }
    let mut out = vec![("Choose provider and model".to_string(), Do::Menu(format!("{role}: first choice"), choose))];
    out.push(("Add a substitute".into(), Do::Menu(format!("{role}: who takes over"), add)));
    if !kept.is_empty() {
        out.push(("Remove the substitutes".into(), Do::Job(given(&first, &[], false))));
    }
    out
}

pub fn provider_menu(p: &Value) -> Vec<(String, Do)> {
    let (id, label, mut out) = (text(p, "id"), text(p, "label"), vec![]);
    let login = strings(p, "login");
    if !login.is_empty() && p["installed"] == true {
        out.push((format!("Sign in to {label}"), Do::Job(Job { args: login, terminal: true, ..Job::new(&format!("sign in to {label}"), &[]) })));
    }
    if p["authorized"] == true {
        out.push((format!("Stop using {label}"), Do::Job(Job::new(&format!("stop using {label}"), &["provider", "disable", &id]))));
    } else {
        let warn = if text(p, "protection") == "brokered" { String::new() } else { " Its login will be readable inside the agent's sandbox.".into() };
        out.push((
            format!("Allow {label} here"),
            Do::Confirm(format!("Allow {label} to work on this project?{warn}"), Job::new(&format!("allow {label}"), &["provider", "enable", &id])),
        ));
    }
    out.push(("Clear its pause after a failure".into(), Do::Job(Job::new(&format!("clear the pause of {label}"), &["provider", "reset", &id]))));
    out
}

pub fn presets(setup: &Value) -> Vec<(String, Do)> {
    let mut out: Vec<(String, Do)> = strings(setup, "presets")
        .into_iter()
        .map(|n| (n.clone(), Do::Confirm(format!("Replace the team of this project by the preset {n}?"), Job::new("change the team", &["team", "preset", &n]))))
        .collect();
    if setup["team"].as_object().is_some_and(|t| !t.is_empty()) {
        out.push(("Save this team as a preset ...".into(), Do::Ask("name of the preset".into(), Job::new("save the preset", &["team", "keep"]))));
        out.push(("Back to Claude in every role".into(), Do::Confirm("Forget the team of this project?".into(), Job::new("clear the team", &["team", "clear"]))));
    }
    out
}

pub fn projects(setup: &Value) -> Vec<(String, Do)> {
    let mut out = vec![("New project ...".to_string(), Do::NewProject)];
    out.extend(list(setup, "projects").iter().filter(|p| p["exists"] == true).map(|p| {
        let (repo, m) = (text(p, "repo"), text(p, "mission"));
        (format!("{repo}{}", if m.is_empty() { String::new() } else { format!("  ({m} {})", text(p, "phase")) }), Do::Open(repo.into()))
    }));
    out
}

/// `~` and relative folders as a shell would read them.
pub fn folder(typed: &str, repo: &Path) -> PathBuf {
    let home = std::env::var_os("HOME").map(PathBuf::from).unwrap_or_default();
    match typed.trim() {
        "~" => home,
        t => t.strip_prefix("~/").map_or_else(|| repo.join(t), |rest| home.join(rest)),
    }
}

pub fn simulated() -> Value {
    serde_json::from_str(
        r#"{"repo":"(simulated)","ready":true,"steps":[
  {"id":"tools","title":"Programs","state":"done","detail":"simulated: git, herdr, claude and bubblewrap"},
  {"id":"repository","title":"Git repository","state":"done","detail":"simulated"},
  {"id":"commit","title":"First commit","state":"done","detail":"simulated"},
  {"id":"trust","title":"Trust","state":"done","detail":"simulated: agents may run this repository's code, confined"},
  {"id":"tests","title":"Tests","state":"done","detail":"simulated: python"},
  {"id":"login","title":"Claude sign-in","state":"done","detail":"simulated"},
  {"id":"team","title":"Team","state":"done","detail":"simulated: 2 providers in 9 roles"},
  {"id":"budget","title":"Spending limit","state":"done","detail":"simulated: US$ 0.5. Not covered: codex, whose cost DTE cannot measure or limit"}],
 "providers":[
  {"id":"claude","label":"Claude Code","installed":true,"signed_in":true,"ready":true,"authorized":true,"protection":"brokered","evidence":"simulated","spending":"measured; stops at US$ 0.5"},
  {"id":"codex","label":"Codex","installed":true,"signed_in":true,"ready":true,"authorized":true,"protection":"exposed","evidence":"simulated","spending":"US$ not measured, no limit (tokens as it reports)"}],
 "roles":["CTO","PRINCIPAL_ENGINEER","REVIEWER","DEVELOPERS","DEVOPS","QA","SECURITY","RELEASE","RESEARCH_LEAD"],
 "team":{"CTO":{"provider":"claude","model":"opus"},"PRINCIPAL_ENGINEER":{"provider":"claude","model":"sonnet"},"REVIEWER":{"provider":"claude","model":"sonnet"},
  "DEVELOPERS":{"provider":"claude","model":"haiku","fallback":[{"provider":"codex","model":null,"accepted":true}]},"DEVOPS":{"provider":"claude","model":"sonnet"},
  "QA":{"provider":"codex","model":null},"SECURITY":{"provider":"claude","model":"sonnet"},"RELEASE":{"provider":"codex","model":null},
  "RESEARCH_LEAD":{"provider":"claude","model":"sonnet"}},
 "presets":["claude","multi-provider"],"projects":[]}"#,
    )
    .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_weaker_substitute_is_accepted_only_through_a_warning() {
        let setup = simulated();
        let menu = role_menu(&setup, "CTO");
        let Do::Menu(_, add) = &menu[1].1 else { panic!() };
        let accepting = |d: &Do| matches!(d, Do::Job(j) if j.args.iter().any(|a| a == "--accept-exposed-login"));
        assert!(!add.iter().any(|(_, d)| accepting(d)));
        assert!(add.iter().any(|(_, d)| matches!(d, Do::Confirm(_, j) if j.args.ends_with(&["codex".into(), "--accept-exposed-login".into()]))));
        let Do::Menu(_, first) = &menu[0].1 else { panic!() };
        assert!(!first.iter().any(|(_, d)| accepting(d)));
    }

    #[test]
    fn a_typed_folder_is_read_as_in_a_shell() {
        let home = PathBuf::from(std::env::var_os("HOME").unwrap());
        assert_eq!(folder(" ~/x ", Path::new("/r")), home.join("x"));
        assert_eq!((folder("y", Path::new("/r")), folder("/z", Path::new("/r"))), ("/r/y".into(), "/z".into()));
    }
}
