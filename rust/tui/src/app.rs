//! What the person is looking at, and what they ask for. Nothing here changes the project: an order leaves as an `Act`.
use crate::control::{self, Do, Job, Modal, Purpose};
use crate::crew::{self, Member};
use crate::editor::Editor;
use dte_core::json::{text, Value};
use dte_core::world::World;
use ratatui::crossterm::event::{KeyCode, KeyEvent, KeyModifiers, MouseButton, MouseEvent, MouseEventKind};
use ratatui::layout::{Position, Rect};
use std::collections::VecDeque;
use std::path::PathBuf;

pub const TABS: [&str; 9] = ["Overview", "Agents", "Tasks", "Usage", "Research", "Metrics", "Logs", "Team", "Setup"];
pub const TEAM: usize = 7;
pub const SETUP: usize = 8;
pub const HISTORY: usize = 240;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Hit {
    Tab(usize),
    Agent(usize),
    Task(usize),
    Row(usize),
}

#[derive(Debug, PartialEq)]
pub enum Act {
    None,
    Quit,
    /// Hand the terminal to Herdr, on this unit's pane.
    Attach(String),
    Run(Job),
    /// Leave this project's screen for that of another folder.
    Open(PathBuf),
    Refresh,
}

pub struct App {
    pub world: World,
    pub members: Vec<Member>,
    pub extra: usize,
    pub tab: usize,
    pub agent: usize,
    pub task: usize,
    pub scroll: usize,
    pub motion: bool,
    pub ascii: bool,
    pub color: bool,
    pub help: bool,
    pub frame: usize,
    pub notice: String,
    pub hits: Vec<(Rect, Hit)>,
    /// (CPU percent, MiB) of the project's processes at each reading since this screen was opened.
    pub history: VecDeque<(f64, f64)>,
    /// `dte setup --json`; None when the screen was opened only to look at a state directory.
    pub setup: Option<Value>,
    pub repo: Option<PathBuf>,
    pub row: usize,
    pub modal: Option<Modal>,
    pub drafts: [Editor; 2],
    /// The command at work, one at a time.
    pub busy: Option<String>,
    /// A command changed the project and it has not been read again yet.
    pub stale: bool,
    /// Windows that wait until the person has closed the one they are typing in.
    pub waiting: VecDeque<Modal>,
    /// The window is too small for the whole question: nobody can agree to what they cannot read.
    pub cut: bool,
}

impl App {
    pub fn new(world: World) -> App {
        let mut app = App {
            world: World::default(),
            members: vec![],
            extra: 0,
            tab: 0,
            agent: 0,
            task: 0,
            scroll: 0,
            motion: true,
            ascii: false,
            color: true,
            help: false,
            frame: 0,
            notice: String::new(),
            hits: vec![],
            history: VecDeque::new(),
            setup: None,
            repo: None,
            row: 0,
            modal: None,
            drafts: Default::default(),
            busy: None,
            stale: false,
            waiting: VecDeque::new(),
            cut: false,
        };
        app.update(world);
        app
    }

    pub fn update(&mut self, world: World) {
        let selected = self.members.get(self.agent).map(|m| m.unit.clone());
        (self.members, self.extra) = crew::members(&world);
        // the selection follows the agent, not its place on the stage
        self.agent = selected.and_then(|u| self.members.iter().position(|m| m.unit == u)).unwrap_or(0);
        self.task = self.task.min(world.tasks.len().saturating_sub(1));
        let used = world.sample.groups.values();
        if let Some(cpu) = used.clone().filter_map(|u| u.cpu).reduce(|a, b| a + b) {
            self.history.push_back((cpu, used.map(|u| u.mib).sum()));
            if self.history.len() > HISTORY {
                self.history.pop_front();
            }
        }
        let phase = |w: &World| w.mission.as_ref().map(|m| (m.id.clone(), m.phase.clone()));
        if phase(&self.world) != phase(&world) {
            self.notice.clear(); // what the mission needs now matters more than what was said before
        }
        self.world = world;
    }

    /// A new answer of `dte setup --json`. On the Setup screen the selection goes to what is to be done now.
    pub fn learn(&mut self, setup: Value) {
        let todo = |s: &Value| control::list(s, "steps").iter().position(|x| x["state"] == "todo").unwrap_or(0);
        if self.tab == SETUP && self.setup.as_ref().map(todo) != Some(todo(&setup)) {
            self.row = todo(&setup);
        }
        self.setup = Some(setup);
    }

    /// Providers at work, or chosen, whose cost nobody measures: the figures in US$ leave them out.
    pub fn unpriced(&self) -> Vec<String> {
        let none = Value::Null;
        let seats = self.setup.as_ref().unwrap_or(&none)["team"].as_object().into_iter().flat_map(|t| t.values());
        let allowed = control::list(self.setup.as_ref().unwrap_or(&none), "providers").iter().filter(|p| p["authorized"] == true).map(|p| text(p, "id"));
        let chosen = seats.flat_map(|s| control::list(s, "fallback").iter().chain([s]).map(|x| text(x, "provider")).collect::<Vec<_>>());
        let mut out: Vec<String> =
            chosen.chain(allowed).chain(self.world.sessions.values().map(|s| s.provider.clone())).filter(|p| !p.is_empty() && p != "claude").collect();
        out.sort();
        out.dedup();
        out
    }

    fn step(&mut self, by: isize) {
        let to = |now: usize, len: usize| now.saturating_add_signed(by).min(len.saturating_sub(1));
        match self.tab {
            0 | 1 => self.agent = to(self.agent, self.members.len()),
            2 => self.task = to(self.task, self.world.tasks.len()),
            // the log is read from its end: up goes back in time
            6 => self.scroll = self.scroll.saturating_add_signed(-by).min(self.world.events.len().saturating_sub(1)),
            TEAM | SETUP => self.row = to(self.row, self.rows().len()),
            _ => {}
        }
    }

    pub fn show(&mut self, tab: usize) {
        (self.tab, self.row) = (tab % TABS.len(), 0);
        self.help = false;
    }

    pub fn key(&mut self, k: KeyEvent) -> Act {
        self.notice.clear();
        if self.modal.is_some() {
            let act = self.modal_key(k);
            if self.modal.is_none() {
                self.modal = self.waiting.pop_front();
            }
            return act;
        }
        if k.code == KeyCode::Char('c') && k.modifiers.contains(KeyModifiers::CONTROL) {
            return self.leave(Do::Quit);
        }
        match k.code {
            KeyCode::Esc if self.help => self.help = false,
            KeyCode::Char('q') | KeyCode::Esc => return self.leave(Do::Quit),
            KeyCode::Char('?') | KeyCode::Char('h') => self.help = !self.help,
            KeyCode::Char(c @ '1'..='9') => self.show(c as usize - '1' as usize),
            KeyCode::Tab | KeyCode::Right => self.show(self.tab + 1),
            KeyCode::BackTab | KeyCode::Left => self.show(self.tab + TABS.len() - 1),
            KeyCode::Down | KeyCode::Char('j') => self.step(1),
            KeyCode::Up | KeyCode::Char('k') => self.step(-1),
            KeyCode::PageDown => self.step(10),
            KeyCode::PageUp => self.step(-10),
            KeyCode::End => self.scroll = 0,
            KeyCode::Enter if self.tab == 0 => self.show(1),
            KeyCode::Enter if matches!(self.tab, TEAM | SETUP) => return self.open_row(),
            KeyCode::Char('n') => self.compose(),
            KeyCode::Char('x') => self.menu("what now", self.actions()),
            KeyCode::Char('r') => return Act::Refresh,
            KeyCode::Char('m') => self.motion = !self.motion,
            KeyCode::Char('g') => self.ascii = !self.ascii,
            KeyCode::Char('a') => return self.attach(),
            _ => {}
        }
        Act::None
    }

    /// Text that was written and not sent is not lost without a word.
    fn leave(&mut self, what: Do) -> Act {
        if self.drafts.iter().all(|d| d.text().trim().is_empty()) {
            return self.perform(what);
        }
        self.show_next(Modal::Confirm { text: "Leave? The text you wrote and did not send is lost.".into(), what });
        Act::None
    }

    /// At once, or after the window in front: what somebody is typing must not land somewhere else.
    fn show_next(&mut self, window: Modal) {
        if self.modal.is_none() {
            self.modal = Some(window);
        } else {
            self.waiting.push_back(window);
        }
    }

    fn attach(&mut self) -> Act {
        if self.world.demo {
            self.notice = "this is a simulation: there is no terminal to open".into();
        } else if self.world.controller.is_none() {
            self.notice = "the controller is stopped: `dte start` first".into();
        } else if let Some(m) = self.members.get(self.agent) {
            return Act::Attach(m.unit.clone());
        }
        Act::None
    }

    /// Actions need `dte tui`; a demo and a bare state directory are only looked at.
    fn commands(&mut self) -> bool {
        if self.world.demo {
            self.notice = "this is a simulation: nothing can be sent".into();
        } else if self.repo.is_none() {
            self.notice = "this screen was opened to look only: use `dte tui` in the project".into();
        }
        !self.world.demo && self.repo.is_some()
    }

    fn phase(&self) -> &str {
        self.world.mission.as_ref().map_or("", |m| m.phase.as_str())
    }

    pub fn compose(&mut self) {
        if !self.commands() {
            return;
        }
        match self.phase() {
            "WAITING_OWNER" => self.modal = Some(Modal::Compose(Purpose::Answer)),
            "" | "DONE" | "BLOCKED" => self.modal = Some(Modal::Compose(Purpose::Mission)),
            phase => self.notice = format!("a mission is in progress ({phase}): one at a time"),
        }
    }

    pub fn paste(&mut self, pasted: &str) {
        if self.modal.is_none() {
            self.compose();
        }
        match &mut self.modal {
            Some(Modal::Compose(purpose)) => self.drafts[purpose.draft()].paste(pasted),
            Some(Modal::Ask { line, .. }) => line.paste(pasted.trim().lines().next().unwrap_or("")),
            _ => {}
        }
    }

    fn menu(&mut self, title: &str, items: Vec<(String, Do)>) {
        if self.commands() && !items.is_empty() {
            self.modal = Some(Modal::Menu { title: title.into(), items, at: 0 });
        }
    }

    fn actions(&self) -> Vec<(String, Do)> {
        let (none, running, phase) = (Value::Null, self.world.controller.is_some(), self.phase());
        let setup = self.setup.as_ref().unwrap_or(&none);
        let mut out = vec![];
        match phase {
            "WAITING_OWNER" => out.push(("Answer the CTO".to_string(), Do::Compose(Purpose::Answer))),
            "" | "DONE" | "BLOCKED" => {
                if phase == "BLOCKED" {
                    if self.world.mission.as_ref().is_some_and(|m| m.gates.iter().any(|(g, s)| g == "DEVOPS" && s == "NOT_RUN")) {
                        let job = Job::new("set the build check", &["release", "check", "DEVOPS"]);
                        out.push((
                            "Give the command that builds this project".into(),
                            Do::Ask("build or syntax check; it must fail when the project is broken".into(), job),
                        ));
                    }
                    out.push(("Continue the blocked mission".into(), Do::Job(Job::new("continue the mission", &["retry"]))));
                }
                out.push(("New mission".into(), Do::Compose(Purpose::Mission)));
                out.push(("Research question".into(), Do::Compose(Purpose::Research)));
            }
            _ => {}
        }
        if running {
            out.push(("Open the agent's terminal".into(), Do::Attach));
            let warn = "Stop the team? Every agent ends now; tasks, branches and worktrees are kept.";
            out.push(("Stop the team".into(), Do::Confirm(warn.into(), Job::new("stop the team", &["stop"]))));
        } else if !self.world.repo.is_empty() {
            out.push(("Start the team".into(), Do::Job(Job::new("start the team", &["start"]))));
        }
        let task = match self.tab {
            2 => self.world.tasks.get(self.task),
            0 | 1 => self.members.get(self.agent).and_then(|m| m.unit.strip_prefix("w-")).and_then(|id| self.world.task(id)),
            _ => None,
        };
        if let Some(t) = task.filter(|t| !matches!(t.item.task.as_str(), "DONE" | "CANCELLED")) {
            let id = t.item.id.as_str();
            let word = if t.item.held { "resume" } else { "interrupt" };
            out.push((format!("Task {id}: {word}"), Do::Job(Job::new(&format!("{word} {id}"), &["task", word, id]))));
        }
        let down = self
            .world
            .down
            .iter()
            .map(|(n, class, _)| (format!("Try {n} again (paused: {class})"), Do::Job(Job::new(&format!("clear the pause of {n}"), &["provider", "reset", n]))));
        out.extend(down);
        let limit = control::list(setup, "steps").iter().find(|s| s["id"] == "budget").map(control::offers);
        out.extend(limit.unwrap_or_default().into_iter().map(|(_, what)| ("Spending limit".to_string(), what)));
        out.push(("Team: who does what".into(), Do::Show(TEAM)));
        out.push(("Team presets".into(), Do::Menu("team presets".into(), control::presets(setup))));
        out.push(("Setup".into(), Do::Show(SETUP)));
        out.push(("Projects".into(), Do::Menu("projects".into(), control::projects(setup))));
        out.push(("Look again".into(), Do::Refresh));
        out
    }

    /// The rows of the Team and Setup screens, as (kind, data).
    pub fn rows(&self) -> Vec<(&'static str, Value)> {
        let Some(s) = &self.setup else { return vec![] };
        let of = |key: &str, kind| control::list(s, key).iter().map(move |v| (kind, v.clone()));
        match self.tab {
            TEAM => of("roles", "role").chain(of("providers", "provider")).collect(),
            _ => of("steps", "step").collect(),
        }
    }

    fn open_row(&mut self) -> Act {
        if self.stale || self.busy.is_some() {
            // the choices would be built from what is changing
            self.notice = format!("still at work: {}; press enter again in a moment", self.busy.as_deref().unwrap_or("reading the project again"));
            return Act::None;
        }
        let (Some((kind, v)), Some(setup)) = (self.rows().into_iter().nth(self.row), self.setup.clone()) else { return Act::None };
        let (title, mut items) = match kind {
            "role" => (v.as_str().unwrap_or("").to_string(), control::role_menu(&setup, v.as_str().unwrap_or(""))),
            "provider" => (text(&v, "label"), control::provider_menu(&v)),
            _ if v["id"] == "team" => {
                self.show(TEAM);
                return Act::None;
            }
            _ => (text(&v, "title"), control::offers(&v)),
        };
        if items.len() == 1 && self.commands() {
            return self.perform(items.remove(0).1);
        }
        if items.is_empty() {
            self.notice = "nothing to do here".into();
        }
        self.menu(&title, items);
        Act::None
    }

    fn perform(&mut self, what: Do) -> Act {
        self.modal = None;
        match what {
            Do::Job(job) => return self.run(job),
            Do::Confirm(text, job) => self.modal = Some(Modal::Confirm { text, what: Do::Job(job) }),
            Do::Ask(text, job) => self.modal = Some(Modal::Ask { text, job: Some(job), line: Editor::default() }),
            Do::NewProject => self.modal = Some(Modal::Ask { text: "folder to create, such as ~/projects/new-app".into(), job: None, line: Editor::default() }),
            Do::Compose(purpose) => self.modal = Some(Modal::Compose(purpose)),
            Do::Menu(title, items) => self.menu(&title, items),
            Do::Open(path) => return self.leave(Do::Leave(path)),
            Do::Quit => return Act::Quit,
            Do::Leave(path) => return Act::Open(path),
            Do::Attach => return self.attach(),
            Do::Show(tab) => self.show(tab),
            Do::Refresh => return Act::Refresh,
        }
        Act::None
    }

    fn run(&mut self, job: Job) -> Act {
        if let Some(now) = &self.busy {
            self.notice = format!("still at work: {now}");
            return Act::None;
        }
        Act::Run(job)
    }

    fn send(&mut self, purpose: Purpose) -> Act {
        let words = self.drafts[purpose.draft()].text();
        if words.trim().is_empty() {
            self.notice = "nothing is written yet".into();
            return Act::None;
        }
        if purpose != Purpose::Answer && self.setup.as_ref().is_some_and(|s| s["ready"] != true) {
            self.modal = None;
            self.show(SETUP);
            self.notice = "first finish the steps marked ->; your text is kept (n opens it)".into();
            return Act::None;
        }
        let (label, verb) = match purpose {
            Purpose::Mission => ("send the mission", "run"),
            Purpose::Research => ("send the question", "research"),
            Purpose::Answer => ("send the answer", "answer"),
        };
        if self.busy.is_none() {
            self.modal = None;
        }
        self.run(Job { input: Some(words), draft: Some(purpose), ..Job::new(label, &[verb, "-"]) })
    }

    /// The end of a command: a line when it went well, its whole answer when it did not.
    pub fn done(&mut self, job: &Job, ok: bool, said: String) -> Act {
        self.busy = None;
        if !ok {
            let text = if said.is_empty() { "it failed and said nothing".into() } else { said };
            if self.modal.is_some() {
                self.notice = format!("not done: {} (the reason opens when you close this)", job.label);
            }
            self.show_next(Modal::Output { title: format!("not done: dte {}", job.args.join(" ")), text, scroll: 0 });
            if let Some((question, typed)) = &job.asked {
                let mut line = Editor::default();
                line.paste(typed);
                let again = job.open.is_none().then(|| Job { args: job.args[..job.args.len() - 1].to_vec(), asked: None, ..job.clone() });
                self.waiting.push_back(Modal::Ask { text: question.clone(), job: again, line });
            }
            return Act::None;
        }
        if let Some(purpose) = job.draft {
            let draft = &mut self.drafts[purpose.draft()];
            if Some(draft.text()) == job.input {
                draft.clear(); // what was written since then is another text
            }
            self.show(0);
        }
        let last = said.lines().last().unwrap_or("").to_string();
        self.notice = format!("done: {}{}{last}", job.label, if last.is_empty() { "" } else { ": " });
        job.open.clone().map_or(Act::None, |path| self.leave(Do::Leave(path)))
    }

    fn modal_key(&mut self, k: KeyEvent) -> Act {
        let control = k.modifiers.contains(KeyModifiers::CONTROL);
        if control && k.code == KeyCode::Char('c') {
            self.modal = None; // closes the window; the draft stays
            return Act::None;
        }
        let Some(modal) = self.modal.as_mut() else { return Act::None };
        if k.code == KeyCode::Esc {
            if let Modal::Compose(p) = modal {
                let kept = self.drafts[p.draft()].len() > 0;
                self.notice = if kept { "draft kept: n opens it again".into() } else { String::new() };
            }
            self.modal = None;
            return Act::None;
        }
        match modal {
            Modal::Compose(purpose) => {
                let (p, draft) = (*purpose, &mut self.drafts[purpose.draft()]);
                match k.code {
                    KeyCode::Char('s') if control => return self.send(p),
                    KeyCode::Char('r') if control && p != Purpose::Answer => *purpose = if p == Purpose::Mission { Purpose::Research } else { Purpose::Mission },
                    KeyCode::Char('x') if control => draft.clear(),
                    KeyCode::Enter => draft.insert('\n'),
                    KeyCode::PageUp => draft.vertical(-10),
                    KeyCode::PageDown => draft.vertical(10),
                    KeyCode::Up => draft.vertical(-1),
                    KeyCode::Down => draft.vertical(1),
                    _ => typed(draft, k),
                }
            }
            Modal::Menu { items, at, .. } => match k.code {
                KeyCode::Up | KeyCode::Char('k') => *at = at.saturating_sub(1),
                KeyCode::Down | KeyCode::Char('j') => *at = (*at + 1).min(items.len() - 1),
                KeyCode::Enter => {
                    let what = items[*at].1.clone();
                    return self.perform(what);
                }
                KeyCode::Char('q') => self.modal = None,
                _ => {}
            },
            Modal::Confirm { what, .. } => match k.code {
                KeyCode::Char('y') if !self.cut => {
                    let what = what.clone();
                    return self.perform(what);
                }
                KeyCode::Char('n') | KeyCode::Char('q') => self.modal = None,
                _ => {} // enter does not confirm: it is what opened this
            },
            Modal::Ask { text, job, line } => match k.code {
                KeyCode::Enter => {
                    let words = line.text().trim().to_string();
                    if let (false, Some(now)) = (words.is_empty(), &self.busy) {
                        self.notice = format!("still at work: {now}; press enter again in a moment");
                        return Act::None;
                    }
                    if words.is_empty() {
                        return Act::None;
                    }
                    let asked = Some((text.clone(), words.clone()));
                    let job = match job.take() {
                        Some(mut job) => {
                            job.args.push(words);
                            Job { asked, ..job }
                        }
                        None => {
                            let path = control::folder(&words, self.repo.as_deref().unwrap_or(".".as_ref()));
                            Job { open: Some(path.clone()), asked, ..Job::new("create the project", &["new", &path.to_string_lossy()]) }
                        }
                    };
                    self.modal = None;
                    return self.run(job);
                }
                _ => typed(line, k),
            },
            Modal::Output { scroll, .. } => match k.code {
                KeyCode::Down | KeyCode::Char('j') => *scroll = scroll.saturating_add(1),
                KeyCode::Up | KeyCode::Char('k') => *scroll = scroll.saturating_sub(1),
                KeyCode::Enter => self.modal = None,
                _ => {} // a letter meant for somewhere else closes nothing
            },
        }
        Act::None
    }

    pub fn mouse(&mut self, m: MouseEvent) -> Act {
        if self.modal.is_some() {
            return Act::None;
        }
        match m.kind {
            MouseEventKind::ScrollDown => self.step(1),
            MouseEventKind::ScrollUp => self.step(-1),
            MouseEventKind::Down(MouseButton::Left) => {
                let at = Position::new(m.column, m.row);
                match self.hits.iter().rev().find(|(r, _)| r.contains(at)).map(|(_, h)| *h) {
                    Some(Hit::Tab(n)) => self.show(n),
                    Some(Hit::Agent(n)) if self.agent == n && self.tab == 0 => self.show(1), // a second click opens it
                    Some(Hit::Agent(n)) => self.agent = n,
                    Some(Hit::Task(n)) => self.task = n,
                    Some(Hit::Row(n)) if self.row == n => return self.open_row(),
                    Some(Hit::Row(n)) => self.row = n,
                    None => {}
                }
            }
            _ => {}
        }
        Act::None
    }
}

/// The keys every text field has.
fn typed(e: &mut Editor, k: KeyEvent) {
    match k.code {
        KeyCode::Char(c) if !k.modifiers.intersects(KeyModifiers::CONTROL | KeyModifiers::ALT) => e.insert(c),
        KeyCode::Backspace => e.backspace(),
        KeyCode::Delete => e.delete(),
        KeyCode::Left => e.sideways(-1),
        KeyCode::Right => e.sideways(1),
        KeyCode::Home => e.edge(false),
        KeyCode::End => e.edge(true),
        _ => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use ratatui::crossterm::event::KeyCode::*;

    fn press(app: &mut App, code: KeyCode) -> Act {
        app.key(KeyEvent::new(code, KeyModifiers::NONE))
    }

    fn with(app: &mut App, c: char) -> Act {
        app.key(KeyEvent::new(Char(c), KeyModifiers::CONTROL))
    }

    fn app(ready: bool) -> App {
        let mut app = App::new(World::default());
        let mut setup = control::simulated();
        setup["ready"] = ready.into();
        (app.repo, app.setup) = (Some("/r".into()), Some(setup));
        app
    }

    #[test]
    fn a_pasted_mission_is_sent_whole_and_kept_until_it_is_accepted() {
        let mut app = app(true);
        app.paste("first\r\nq second"); // the q is text here, not the key that leaves
        press(&mut app, Enter);
        press(&mut app, Char('q'));
        let Act::Run(job) = with(&mut app, 's') else { panic!() };
        assert_eq!((job.args.join(" "), job.input.as_deref()), ("run -".into(), Some("first\nq second\nq")));
        app.done(&job, false, "not trusted".into());
        assert!(matches!(&app.modal, Some(Modal::Output { text, .. }) if text == "not trusted"));
        assert!(app.drafts[0].len() > 0);
        app.modal = None;
        app.done(&job, true, "mission M1".into());
        assert!(app.drafts[0].len() == 0 && app.notice.contains("M1"));
    }

    #[test]
    fn what_is_missing_is_shown_before_a_mission_goes() {
        let mut app = app(false);
        app.paste("do it");
        assert_eq!(with(&mut app, 's'), Act::None);
        assert!(app.tab == SETUP && app.drafts[0].len() == 5 && app.modal.is_none());
    }

    #[test]
    fn stopping_asks_first_and_enter_is_not_a_yes() {
        let mut app = app(true);
        app.world.controller = Some(1);
        press(&mut app, Char('x'));
        let Some(Modal::Menu { items, at, .. }) = &mut app.modal else { panic!() };
        *at = items.iter().position(|(l, _)| l == "Stop the team").unwrap();
        assert_eq!((press(&mut app, Enter), press(&mut app, Enter)), (Act::None, Act::None));
        let Act::Run(job) = press(&mut app, Char('y')) else { panic!() };
        assert_eq!(job.args, ["stop"]);
    }

    #[test]
    fn a_question_opens_its_own_draft_and_a_mission_in_progress_takes_no_other() {
        let mut app = app(true);
        app.world.mission = Some(dte_core::world::Mission { phase: "WAITING_OWNER".into(), ..Default::default() });
        app.paste("yes");
        let Act::Run(job) = with(&mut app, 's') else { panic!() };
        assert_eq!(job.args, ["answer", "-"]);
        app.world.mission.as_mut().unwrap().phase = "EXECUTING".into();
        press(&mut app, Char('n'));
        assert!(app.modal.is_none() && app.notice.contains("in progress"));
    }

    #[test]
    fn an_old_notice_never_hides_that_the_cto_waits() {
        let mut app = app(true);
        let at = |phase: &str| World { mission: Some(dte_core::world::Mission { phase: phase.into(), ..Default::default() }), ..Default::default() };
        app.update(at("SPEC"));
        app.notice = "done: send the mission".into();
        app.update(at("SPEC"));
        assert!(!app.notice.is_empty());
        app.update(at("WAITING_OWNER"));
        assert!(app.notice.is_empty() && crate::panels::next(&app).unwrap().contains("needs an answer"));
    }

    fn words(app: &mut App, text: &str) -> Vec<Act> {
        text.chars().map(|c| press(app, Char(c))).collect()
    }

    #[test]
    fn a_failure_waits_for_who_is_typing_and_letters_close_nothing() {
        let mut app = app(true);
        press(&mut app, Char('n'));
        words(&mut app, "the ");
        app.done(&Job::new("x", &["start"]), false, "no".into());
        assert!(words(&mut app, "quick").iter().all(|a| *a == Act::None) && app.drafts[0].text() == "the quick");
        press(&mut app, Esc);
        assert!(matches!(app.modal, Some(Modal::Output { .. })));
        words(&mut app, "quit");
        assert!(matches!(app.modal, Some(Modal::Output { .. })));
        press(&mut app, Enter);
        assert!(app.modal.is_none());
    }

    #[test]
    fn a_text_written_while_another_is_sent_stays_and_leaving_asks() {
        let mut app = app(true);
        app.paste("one");
        let Act::Run(job) = with(&mut app, 's') else { panic!() };
        app.paste(" and two");
        app.done(&job, true, String::new());
        assert_eq!(app.drafts[0].text(), "one and two");
        press(&mut app, Esc);
        assert_eq!(press(&mut app, Esc), Act::None);
        assert!(matches!(app.modal, Some(Modal::Confirm { .. })));
        assert_eq!(press(&mut app, Char('y')), Act::Quit);
    }

    #[test]
    fn choices_wait_for_the_project_to_be_read_again_and_a_mission_does_not() {
        let mut app = app(true);
        app.stale = true;
        app.show(TEAM);
        assert_eq!(press(&mut app, Enter), Act::None);
        assert!(app.modal.is_none() && app.notice.contains("reading the project again"));
        app.paste("one");
        assert!(matches!(with(&mut app, 's'), Act::Run(_)));
    }

    #[test]
    fn a_refused_line_is_asked_again_as_it_was_typed() {
        let mut app = app(true);
        app.modal = Some(Modal::Ask { text: "name".into(), job: Some(Job::new("keep", &["team", "keep"])), line: Editor::default() });
        words(&mut app, "mine");
        app.busy = Some("other".into());
        assert_eq!(press(&mut app, Enter), Act::None);
        app.busy = None;
        let Act::Run(job) = press(&mut app, Enter) else { panic!() };
        assert_eq!(job.args, ["team", "keep", "mine"]);
        app.done(&job, false, "bad name".into());
        press(&mut app, Enter);
        let Act::Run(again) = press(&mut app, Enter) else { panic!() };
        assert_eq!(again.args, job.args);
    }

    #[test]
    fn the_spending_limit_is_set_from_the_screen_and_says_whom_it_leaves_out() {
        let mut app = app(true);
        let mut setup = app.setup.clone().unwrap();
        for s in setup["steps"].as_array_mut().unwrap().iter_mut().filter(|s| s["id"] == "budget") {
            *s = serde_json::from_str(r#"{"id":"budget","title":"Spending limit","state":"done","detail":"none","actions":[{"label":"Set the limit","args":["policy","set","api_max_usd"],"ask":"US$"}]}"#).unwrap();
        }
        app.learn(setup);
        let (_, what) = app.actions().into_iter().find(|(l, _)| l == "Spending limit").unwrap();
        app.perform(what);
        words(&mut app, "0.50");
        let Act::Run(job) = press(&mut app, Enter) else { panic!() };
        assert_eq!(job.args, ["policy", "set", "api_max_usd", "0.50"]);
        assert_eq!(app.unpriced(), ["codex"]);
    }

    #[test]
    fn nobody_agrees_to_a_question_that_does_not_fit() {
        use ratatui::{backend::TestBackend, Terminal};
        let mut app = app(true);
        let path = "/long/path".repeat(40);
        app.perform(Do::Confirm(path, Job::new("trust", &["setup", "trust"])));
        for (w, h, fits) in [(40, 8, false), (30, 6, false), (120, 40, true)] {
            Terminal::new(TestBackend::new(w, h)).unwrap().draw(|f| crate::view::draw(f, &mut app)).unwrap();
            assert_eq!(matches!(press(&mut app, Char('y')), Act::Run(_)), fits);
        }
    }

    #[test]
    fn looking_only_sends_nothing() {
        for demo in [true, false] {
            let mut app = App::new(World { demo, ..Default::default() });
            app.setup = Some(control::simulated());
            for tab in [0, TEAM, SETUP] {
                app.show(tab);
                for key in [Char('n'), Char('x'), Enter] {
                    assert_eq!(press(&mut app, key), Act::None);
                    assert!(app.modal.is_none());
                }
            }
        }
    }
}
