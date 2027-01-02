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
    /// A second question, and the option its answer is given with.
    pub more: Option<(String, String)>,
    /// What follows when it succeeds.
    pub then: Option<Box<Job>>,
    /// Where to begin again when a pair of questions was refused.
    pub restart: Option<Box<Do>>,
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
    /// Open the guided setup; choose the whole team again.
    Guide,
    Pick,
    /// Put a provider and a model in one role of the team being chosen: as its first choice, or as its substitute (None: nobody).
    Seat(String, bool, Option<(String, String)>),
    /// Begin the choice from this team.
    Crew(Value),
    /// The team as it was chosen becomes that of the project; `true`: and of every new one.
    Use(bool),
    /// Show what a mission would start with; send it; go back to its text.
    Review,
    Send,
    Edit,
    /// As if this key was pressed.
    Press(char),
    Say(String, String),
    Close,
    /// Leave, or go to another folder, although text that was never sent is lost.
    Quit,
    Leave(PathBuf),
}

pub enum Modal {
    Compose(Purpose),
    /// With `find` it is the command palette: what is typed narrows it.
    Menu {
        title: String,
        items: Vec<(String, Do)>,
        at: usize,
        find: Option<String>,
    },
    Review {
        at: usize,
    },
    Confirm {
        text: String,
        what: Do,
    },
    Ask {
        text: String,
        job: Option<Job>,
        line: Editor,
    },
    /// `again`: what may be tried once more. `at`: the button chosen, if any was.
    Output {
        title: String,
        text: String,
        scroll: u16,
        again: Option<Do>,
        at: Option<usize>,
    },
}

/// The items a palette shows for what was typed: every word has to be there.
pub fn found<'a>(items: &'a [(String, Do)], find: Option<&str>) -> Vec<&'a (String, Do)> {
    let words: Vec<String> = find.unwrap_or("").to_lowercase().split_whitespace().map(str::to_string).collect();
    items.iter().filter(|(label, _)| words.iter().all(|w| label.to_lowercase().contains(w))).collect()
}

/// What an item of a menu does, in the words of the command line.
pub fn tip(what: &Do) -> String {
    match what {
        Do::Job(j) => format!("runs: dte {}", j.args.join(" ")),
        Do::Confirm(_, j) => format!("asks first, then runs: dte {}", j.args.join(" ")),
        Do::Ask(_, j) => format!("asks for a text, then runs: dte {} ...", j.args.join(" ")),
        Do::NewProject => "asks for a folder, then runs: dte new ...".into(),
        Do::Open(_) => "opens it here; the team of this project keeps working".into(),
        Do::Menu(..) => "shows the choices".into(),
        Do::Seat(..) | Do::Crew(_) => "changes the team on the screen; nothing is used before you say so".into(),
        Do::Attach => "opens the agent's own screen in Herdr".into(),
        _ => String::new(),
    }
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

/// A defect of DTE itself ends in Python's own words: what happened comes first, in one sentence, and the rest is for a report.
fn plain(said: &str) -> String {
    match said.lines().last().filter(|_| said.starts_with("Traceback ")) {
        Some(last) => format!("DTE met a problem it did not expect: {last}\nIf trying again does not help, this is what to report:\n\n{said}"),
        None => said.strip_prefix("dte: ").unwrap_or(said).to_string(),
    }
}

pub fn ask_setup(repo: &Path, number: u64, tell: &mpsc::Sender<News>) {
    let (repo, tell) = (repo.to_path_buf(), tell.clone());
    std::thread::spawn(move || tell.send(News::Setup(number, setup(&repo))));
}

pub fn start(repo: &Path, job: Job, tell: &mpsc::Sender<News>) {
    let (repo, tell) = (repo.to_path_buf(), tell.clone());
    std::thread::spawn(move || {
        let (ok, said) = match output(&repo, &job.args, job.input.as_deref()) {
            Ok((ok, out, err)) => (ok, plain(&lines(&if ok || err.trim().is_empty() { format!("{out}\n{err}") } else { err }))),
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
            let more = (!text(a, "then").is_empty()).then(|| (text(a, "flag"), text(a, "then")));
            let job = Job { terminal: a["terminal"] == true, args: strings(a, "args"), more, ..Job::new(&label, &[]) };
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

/// The team of this project, or the one a new project begins with.
pub fn crew(setup: &Value) -> &Value {
    let set = |k: &str| setup[k].as_object().is_some_and(|t| !t.is_empty());
    &setup[if set("team") || !set("default_team") { "team" } else { "default_team" }]
}

fn provider<'a>(setup: &'a Value, id: &str) -> &'a Value {
    list(setup, "providers").iter().find(|p| p["id"] == id).unwrap_or(&Value::Null)
}

/// A seat in the words of a person: "Claude Code, opus".
pub fn called(setup: &Value, seat: &Value) -> String {
    let (id, model) = (text(seat, "provider"), text(seat, "model"));
    let label = text(provider(setup, &id), "label");
    format!("{}{}{model}", if label.is_empty() { id } else { label }, if model.is_empty() { "" } else { ", " })
}

/// How a provider stands, in the words of `dte setup --json`.
pub fn standing(setup: &Value, id: &str) -> String {
    Some(text(provider(setup, id), "state")).filter(|s| !s.is_empty()).unwrap_or_else(|| "N/A".into())
}

/// Every provider of this computer under its state, a line for each state.
pub fn standings(setup: &Value) -> Vec<String> {
    ["Ready", "Login required", "Restricted", "Unavailable", "Not installed"]
        .iter()
        .filter_map(|state| {
            let who: Vec<String> = list(setup, "providers").iter().filter(|p| p["state"] == *state && p["id"] != "ollama").map(|p| text(p, "label")).collect();
            (!who.is_empty()).then(|| format!("{state}: {}", who.join(", ")))
        })
        .collect()
}

/// Who may sit in one role of the team being chosen, each with its state. Who cannot says why.
pub fn candidates(setup: &Value, role: &str, seat: &Value) -> Vec<(String, Do)> {
    let works = strings(setup, "working").iter().any(|r| r == role);
    let who = |first: bool| -> Vec<(String, Do)> {
        let there = list(setup, "providers").iter().filter(|p| p["id"] != "ollama" && (first || p["id"] != seat["provider"]));
        there
            .map(|p| {
                let (id, label, state, why) = (text(p, "id"), text(p, "label"), text(p, "state"), text(p, "why"));
                let fullest = list(p, "windows").iter().filter_map(|w| Some((w["used_percent"].as_f64()?, text(w, "name")))).max_by(|a, b| a.0.total_cmp(&b.0));
                let used = fullest.map(|(n, w)| format!("  {n:.0}% of its {w} limit used")).unwrap_or_default();
                let attended = text(p, "attended");
                let refused = if matches!(state.as_str(), "Not installed") || state == "Unavailable" && list(p, "windows").is_empty() {
                    why
                } else if !attended.is_empty() && (works || !first) {
                    attended
                } else {
                    String::new()
                };
                let what = if refused.is_empty() {
                    let sit = |m: &str| Do::Seat(role.into(), first, Some((id.clone(), m.into())));
                    let models = strings(p, "models");
                    let mut of: Vec<(String, Do)> = models.iter().map(|m| (m.clone(), sit(m))).collect();
                    of.insert(0, ("the model its own CLI chooses".into(), sit("")));
                    if models.is_empty() {
                        sit("")
                    } else {
                        Do::Menu(format!("{label}: which model?"), of)
                    }
                } else {
                    Do::Say(format!("{label} cannot be chosen here"), refused)
                };
                (format!("{label:<14} {state}{used}"), what)
            })
            .collect()
    };
    let mut out = who(true);
    out.push(("Substitute, when the first cannot work ...".into(), Do::Menu(format!("{role}: who takes over?"), who(false))));
    if !list(seat, "fallback").is_empty() {
        out.push(("No substitute".into(), Do::Seat(role.into(), false, None)));
    }
    out
}

/// The team with one seat changed.
pub fn seated(mut crew: Value, role: &str, first: bool, seat: Option<(String, String)>) -> Value {
    let new = seat.map(|(p, m)| serde_json::json!({"provider": p, "model": if m.is_empty() { Value::Null } else { m.into() }}));
    let now = &mut crew[role];
    let mut rest = list(now, "fallback").to_vec();
    match new {
        Some(s) if first => {
            rest.retain(|f| f["provider"] != s["provider"]);
            *now = s;
        }
        s => rest = s.into_iter().collect(),
    }
    now["fallback"] = rest.into();
    crew
}

/// What a team needs the person to agree to, in sentences; empty when there is nothing to accept.
pub fn accepted(setup: &Value, crew: &Value) -> Vec<String> {
    let seats = || crew.as_object().into_iter().flatten().flat_map(|(_, s)| std::iter::once(s).chain(list(s, "fallback")));
    let of = |keep: &dyn Fn(&Value) -> bool| {
        let named = list(setup, "providers").iter().filter(|p| keep(p) && seats().any(|s| s["provider"] == p["id"]));
        named.map(|p| text(p, "label")).collect::<Vec<_>>().join(", ")
    };
    let mut out = vec![];
    let seen = of(&|p| text(p, "protection") != "brokered");
    if !seen.is_empty() {
        out.push(format!("{seen}: the agents that use it can read its login."));
    }
    let over: Vec<String> = (crew.as_object().into_iter().flatten())
        .flat_map(|(r, s)| list(s, "fallback").iter().map(move |f| format!("{} for {}", called(setup, f), r.to_lowercase().replace('_', " "))))
        .collect();
    if !over.is_empty() {
        out.push(format!("Substitutes take over by themselves: {}.", over.join("; ")));
    }
    out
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
    let of = |s: &str| s.split(':').next().unwrap_or("").to_string();
    let exposed = |id: &str| list(setup, "providers").iter().any(|p| text(p, "id") == id && text(p, "protection") != "brokered");
    for p in list(setup, "providers").iter().filter(|p| p["installed"] == true) {
        let (id, models) = (text(p, "id"), strings(p, "models"));
        let note = if p["ready"] == true { String::new() } else { format!("  [{}]", text(p, "state")) };
        let new = exposed(&id) && p["authorized"] != true;
        let seen = if exposed(&id) { "  (its login is visible to the agent)" } else { "" };
        for s in std::iter::once(id.clone()).chain(models.iter().map(|m| format!("{id}:{m}"))) {
            let others: Vec<String> = kept.iter().filter(|k| of(k) != id).cloned().collect();
            // the first use of a login that an agent can read is a decision of its own
            let agreed = |job| if new { Do::Confirm(format!("Let {s} work in this project? {}: {EXPOSED}", text(p, "label")), job) } else { Do::Job(job) };
            choose.push((format!("{s}{seen}{note}"), agreed(given(&s, &others, false))));
            if of(&first) != id {
                let all: Vec<String> = others.into_iter().chain([s.clone()]).collect();
                if exposed(&id) && !exposed(&of(&first)) {
                    let warn = format!("{s} keeps its login where the agent can read it, and {first} does not. Accept every substitute of {role} taking over by itself?");
                    add.push((format!("{s}, taking over by itself{note}"), Do::Confirm(warn, given(&first, &all, true))));
                    add.push((format!("{s}, listed but never by itself{note}"), agreed(given(&first, &all, false))));
                } else {
                    add.push((format!("{s}{note}"), agreed(given(&first, &all, false))));
                }
            }
        }
        if !new && (!models.is_empty() || id != "claude") {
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
    if p["installed"] == false {
        let said = format!("{label} is not installed on this computer. Install it as its maker says, then choose Look again. Your team works without it.");
        return vec![(format!("{label} is not installed: what to do"), Do::Say(label, said))];
    }
    if p["state"] != "Ready" && !text(p, "why").is_empty() {
        out.push((format!("{}: why", text(p, "state")), Do::Say(label.clone(), text(p, "why"))));
    }
    if id == "codex" && p["signed_in"] == false {
        let said = "Codex keeps one sign-in, your own. Run `codex login` in another terminal, come back and choose Look again.\nDTE shows that file to the agents that use Codex, read-only.";
        out.push((format!("Sign in to {label}: how"), Do::Say(label.clone(), said.into())));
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
    if text(p, "why").starts_with("paused") {
        out.push(("Try it again now".into(), crate::guide::again(&id)));
    }
    out
}

const EXPOSED: &str = "the agents that use it can read its login.";

/// The saved teams by name; those of one provider alone say so.
pub fn teams(setup: &Value) -> Vec<(String, String, Value)> {
    let only = |t: &Value| {
        let mut who: Vec<String> =
            t.as_object().into_iter().flatten().flat_map(|(_, s)| std::iter::once(s).chain(list(s, "fallback"))).map(|s| text(s, "provider")).collect();
        who.sort();
        who.dedup();
        if who.len() == 1 {
            format!("  ({} in every role)", text(provider(setup, &who[0]), "label"))
        } else {
            String::new()
        }
    };
    setup["presets"].as_object().into_iter().flatten().map(|(n, t)| (n.clone(), format!("{n}{}", only(t)), t.clone())).collect()
}

pub fn presets(setup: &Value) -> Vec<(String, Do)> {
    let mut out: Vec<(String, Do)> = vec![("Choose the whole team again ...".into(), Do::Pick)];
    let set = |k: &str| setup[k].as_object().is_some_and(|t| !t.is_empty());
    if set("team") {
        let warn = "Begin every new project with this team? What you accepted here about logins and substitutes holds there too.";
        out.push(("Save as default team, for every new project".into(), Do::Confirm(warn.into(), Job::new("save the default team", &["team", "default", "save"]))));
        out.push(("Save this team under a name ...".into(), Do::Ask("name of the team".into(), Job::new("save the team", &["team", "keep"]))));
    }
    if set("default_team") {
        out.push(("No default team for new projects".into(), Do::Job(Job::new("forget the default team", &["team", "default", "clear"]))));
    }
    out.extend(teams(setup).into_iter().map(|(n, label, _)| {
        let seen = strings(&setup["exposes"], &n).join(", ");
        let seen = if seen.is_empty() { seen } else { format!(" {seen}: {EXPOSED}") };
        (format!("Use {label}"), Do::Confirm(format!("Replace the team of this project by {n}?{seen}"), Job::new("change the team", &["team", "preset", &n])))
    }));
    out
}

pub fn projects(setup: &Value) -> Vec<(String, Do)> {
    let mut out = vec![("New project ...".to_string(), Do::NewProject)];
    out.extend(list(setup, "projects").iter().filter(|p| p["exists"] == true && p["repo"] != setup["repo"]).map(|p| {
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
  {"id":"team","title":"Team","state":"done","detail":"simulated: 2 providers in 9 roles"},
  {"id":"login","title":"Claude sign-in","state":"done","detail":"simulated"},
  {"id":"plan","title":"Subscription only","state":"done","detail":"simulated: plans only, no API key and no credits"}],
 "providers":[
  {"id":"claude","label":"Claude Code","installed":true,"signed_in":true,"ready":true,"authorized":true,"protection":"brokered","evidence":"simulated","state":"Ready","plan":"pro","models":["opus","sonnet"]},
  {"id":"codex","label":"Codex","installed":true,"signed_in":true,"ready":true,"authorized":true,"protection":"exposed","evidence":"simulated","state":"Ready","plan":"plus"}],
 "roles":["CTO","PRINCIPAL_ENGINEER","REVIEWER","DEVELOPERS","DEVOPS","QA","SECURITY","RELEASE","RESEARCH_LEAD"],
 "working":["CTO","PRINCIPAL_ENGINEER","REVIEWER","DEVELOPERS","RESEARCH_LEAD"],"origin":"project","team":{"CTO":{"provider":"claude","model":"opus"},"PRINCIPAL_ENGINEER":{"provider":"claude","model":"sonnet"},"REVIEWER":{"provider":"claude","model":"sonnet"},
  "DEVELOPERS":{"provider":"claude","model":"haiku","fallback":[{"provider":"codex","model":null,"accepted":true}]},"DEVOPS":{"provider":"claude","model":"sonnet"},
  "QA":{"provider":"codex","model":null},"SECURITY":{"provider":"claude","model":"sonnet"},"RELEASE":{"provider":"codex","model":null},
  "RESEARCH_LEAD":{"provider":"claude","model":"sonnet"}},
 "presets":{"claude":{"CTO":{"provider":"claude","model":"opus"}}},"projects":[]}"#,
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
    fn a_defect_is_told_in_a_sentence_before_its_details() {
        let said = plain("Traceback (most recent call last):\n  File \"x\"\nKeyError: 'a'");
        assert!(said.starts_with("DTE met a problem it did not expect: KeyError: 'a'") && said.contains("File \"x\""));
        assert_eq!(plain("dte: not trusted"), "not trusted");
    }

    #[test]
    fn a_typed_folder_is_read_as_in_a_shell() {
        let home = PathBuf::from(std::env::var_os("HOME").unwrap());
        assert_eq!(folder(" ~/x ", Path::new("/r")), home.join("x"));
        assert_eq!((folder("y", Path::new("/r")), folder("/z", Path::new("/r"))), ("/r/y".into(), "/z".into()));
    }
}
