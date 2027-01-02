//! What the person is looking at, and what they ask for. Nothing here changes the project: an order leaves as an `Act`.
use crate::control::{self, Do, Job, Modal, Purpose};
use crate::crew::{self, Member};
use crate::editor::Editor;
use crate::guide;
use dte_core::json::{text, Value};
use dte_core::world::World;
use ratatui::crossterm::event::{KeyCode, KeyEvent, KeyModifiers, MouseButton, MouseEvent, MouseEventKind};
use ratatui::layout::{Position, Rect};
use std::collections::VecDeque;
use std::path::PathBuf;
use std::time::Instant;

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
    /// A choice of the guided setup, an item of a menu, a button under a text.
    Choice(usize),
    Item(usize),
    Button(usize),
    /// The field where the mission is written.
    Field,
    Key(KeyEvent),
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
    /// The guided setup is in front; `choice` is where the person is in its question, `asking` which question that is.
    pub guide: bool,
    pub choice: usize,
    asking: String,
    /// The team being chosen; `touched`: by the person, so that a new reading of the computer does not undo it.
    pub crew: Value,
    touched: bool,
    /// The whole team is being chosen again, although there is one.
    pub picking: bool,
    /// On the Overview: 0 is the mission's text, the others the buttons under it.
    pub focus: usize,
    pub kind: Purpose,
    /// Why `dte setup --json` gave nothing.
    pub trouble: String,
    pub began: Option<Instant>,
    /// Something was typed in the mission's text since the command at work began: no window may open under those hands.
    wrote: bool,
    /// The mission as it was sent, whole.
    sent: Option<String>,
    /// The last click and the last enter: a second one right after is the same gesture, not an answer to what it opened.
    /// `fresh`: the last one opened the window in front.
    fresh: bool,
    /// The last click and the last enter: a second one right after is the same gesture, not an answer to what it opened.
    clicked: Option<(Instant, Position)>,
    /// (the last enter, the last one that was answered): who presses again and again gets through, a held key does not.
    entered: Option<(Instant, Instant)>,
    /// The labels of the question in front, so that the choice stays on its answer when the list changes.
    offered: Vec<String>,
}

/// Too soon to be another decision. A key held down repeats after 660 ms at the most, as desktops come, and then many times a second.
fn just(t: Instant) -> bool {
    t.elapsed().as_millis() < 700
}

const LOOKING: &str = "looking again ...";

fn key(code: KeyCode) -> KeyEvent {
    KeyEvent::new(code, KeyModifiers::NONE)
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
            guide: false,
            choice: 0,
            asking: String::new(),
            crew: Value::Null,
            touched: false,
            picking: false,
            focus: 0,
            kind: Purpose::Mission,
            trouble: String::new(),
            began: None,
            wrote: false,
            sent: None,
            fresh: false,
            clicked: None,
            entered: None,
            offered: vec![],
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
                                 // recorded, even if the command that sent it failed later: it must not be sent twice
            let recorded = world.mission.as_ref().map(|m| m.text.trim().to_string()).unwrap_or_default();
            if self.sent.as_ref().is_some_and(|s| dte_core::json::clean(s.trim()).trim() == recorded) && self.sent == Some(self.drafts[0].text()) {
                self.drafts[0].clear(); // exactly what was sent: a word added since then is another text
            }
        }
        self.world = world;
    }

    /// A new answer of `dte setup --json`. On the Setup screen the selection goes to what is to be done now.
    pub fn learn(&mut self, setup: Value) {
        let todo = |s: &Value| control::list(s, "steps").iter().position(|x| x["state"] == "todo").unwrap_or(0);
        if self.tab == SETUP && self.setup.as_ref().map(todo) != Some(todo(&setup)) {
            self.row = todo(&setup);
        }
        let first = self.setup.is_none();
        if !self.touched {
            self.crew = Some(control::crew(&setup)).filter(|t| t.as_object().is_some_and(|t| !t.is_empty())).unwrap_or(&setup["proposal"]).clone();
        }
        self.setup = Some(setup);
        self.trouble.clear();
        if self.notice == LOOKING {
            self.notice = "done: looked again".into();
        }
        // nothing is put in front of a team at work
        let active = self.members.len() > 6 || !matches!(self.phase(), "" | "DONE" | "BLOCKED");
        let working = self.world.controller.is_some() && active;
        self.guide |= first && !self.world.demo && !working && guide::page(self).is_some();
        self.turn();
    }

    /// To the question that comes now; out of the guided setup when none is left.
    fn turn(&mut self) {
        let now = guide::page(self).map(|(p, ..)| (p.key, p.first, p.choices.into_iter().map(|c| c.label).collect::<Vec<_>>()));
        match now {
            Some((key, first, labels)) => {
                if key != self.asking {
                    self.choice = first;
                } else if labels != self.offered && !(key == "team" && labels.len() == self.offered.len()) {
                    self.choice = self.offered.get(self.choice).and_then(|old| labels.iter().position(|l| l == old)).unwrap_or(first);
                }
                (self.asking, self.offered) = (key, labels);
            }
            None => {
                self.asking.clear();
                if std::mem::take(&mut self.guide) {
                    self.home();
                    let free = matches!(self.phase(), "" | "DONE");
                    self.notice = format!("done: everything is ready{}", if free { ". Describe what you want to build" } else { "" });
                }
            }
        }
    }

    /// To the place where a mission is written.
    fn home(&mut self) {
        self.show(0);
        self.focus = 0;
    }

    /// What the middle of the Overview says: always when it waits for a person, otherwise while no developer needs the place.
    pub fn now(&self) -> Option<guide::Now> {
        guide::now(self).filter(|n| n.urgent || self.members.len() <= 6)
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
        self.focus = 1; // the keys that change screens go on working: the text is one key away
        self.help = false;
    }

    /// The person is in the mission's text, and wrote there while a command was at work.
    fn writing(&self) -> bool {
        self.wrote && self.tab == 0 && self.focus == 0 && !self.guide && self.now().is_some_and(|n| n.field)
    }

    /// Which window is in front.
    fn face(&self) -> String {
        match &self.modal {
            None => String::new(),
            Some(Modal::Compose(_)) => "compose".into(),
            Some(Modal::Review { .. }) => "review".into(),
            Some(Modal::Menu { title, items, .. }) => format!("menu {title} {}", items.len()),
            Some(Modal::Confirm { text, .. }) => format!("confirm {text}"),
            Some(Modal::Ask { text, .. }) => format!("ask {text}"),
            Some(Modal::Output { title, .. }) => format!("output {title}"),
        }
    }

    /// After a key or a click: a window that waited may come, and what has just opened is known as such.
    fn settle(&mut self, before: String) {
        if self.modal.is_none() && !self.writing() {
            self.modal = self.waiting.pop_front();
        }
        self.fresh = self.modal.is_some() && self.face() != before;
    }

    pub fn key(&mut self, k: KeyEvent) -> Act {
        let enter = k.code == KeyCode::Enter;
        let twice = enter && self.entered.is_some_and(|(last, answered)| last.elapsed().as_millis() < 150 || just(answered));
        if twice && (self.fresh || self.guide && !self.help) {
            self.entered = self.entered.map(|(_, answered)| (Instant::now(), answered));
            self.notice = "this is another question: press enter again to answer it".into();
            return Act::None; // a key held down answers nothing
        }
        if enter {
            self.entered = Some((Instant::now(), Instant::now()));
        }
        let before = self.face();
        let act = self.handle(k);
        self.settle(before);
        act
    }

    fn handle(&mut self, k: KeyEvent) -> Act {
        self.notice.clear();
        if self.modal.is_some() {
            return self.modal_key(k);
        }
        if k.modifiers.contains(KeyModifiers::CONTROL) {
            match k.code {
                KeyCode::Char('c') => return self.leave(Do::Quit),
                KeyCode::Char('p') => {
                    let items = self.palette();
                    self.modal = Some(Modal::Menu { title: "what do you want to do?".into(), items, at: 0, find: Some(String::new()) });
                    return Act::None;
                }
                _ => {}
            }
        }
        if k.code == KeyCode::F(1) {
            self.help = !self.help;
            return Act::None;
        }
        if self.help {
            if matches!(k.code, KeyCode::Esc | KeyCode::Enter | KeyCode::Char('?' | 'h' | 'q')) {
                self.help = false;
                return Act::None;
            }
            self.help = false;
        }
        if self.guide {
            return self.guide_key(k);
        }
        if let Some(now) = self.now().filter(|n| self.tab == 0 && (n.field || !n.buttons.is_empty())) {
            if let Some(act) = self.now_key(&now, k) {
                return act;
            }
        }
        if k.modifiers.contains(KeyModifiers::CONTROL) {
            return Act::None; // never a plain letter by accident
        }
        match k.code {
            KeyCode::Char('q') => return self.leave(Do::Quit),
            KeyCode::Esc if self.tab != 0 => self.show(0),
            KeyCode::Esc => self.notice = "q leaves; your team keeps working".into(),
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
            KeyCode::Char('s') if self.repo.is_some() => return self.perform(Do::Guide),
            KeyCode::Char('p') if self.tab == TEAM => {
                let items = control::presets(self.setup.as_ref().unwrap_or(&Value::Null));
                self.menu("saved teams", items);
            }
            KeyCode::Char('x') => self.menu("what now", self.actions()),
            KeyCode::Char('r') => return Act::Refresh,
            KeyCode::Char('m') => self.motion = !self.motion,
            KeyCode::Char('g') => self.ascii = !self.ascii,
            KeyCode::Char('a') => return self.attach(),
            _ => {}
        }
        Act::None
    }

    /// The guided setup: one list, and nothing else to know.
    fn guide_key(&mut self, k: KeyEvent) -> Act {
        let Some((page, ..)) = guide::page(self) else { return Act::None };
        match k.code {
            KeyCode::Up | KeyCode::Char('k') | KeyCode::BackTab => self.choice = self.choice.saturating_sub(1),
            KeyCode::Down | KeyCode::Char('j') | KeyCode::Tab => self.choice = (self.choice + 1).min(page.choices.len() - 1),
            KeyCode::Enter => return self.choose(),
            KeyCode::Char('r') => return Act::Refresh,
            KeyCode::Char('?') => self.help = true,
            KeyCode::Char('q') => return self.leave(Do::Quit),
            KeyCode::Esc => {
                (self.guide, self.picking, self.touched) = (false, false, false);
                self.home();
                self.notice = "the setup can wait: Finish the setup opens it again".into();
            }
            _ => {}
        }
        Act::None
    }

    fn choose(&mut self) -> Act {
        if self.reading() {
            return Act::None;
        }
        match guide::page(self).and_then(|(mut p, ..)| (self.choice < p.choices.len()).then(|| p.choices.swap_remove(self.choice))) {
            Some(c) => self.perform(c.what),
            None => Act::None,
        }
    }

    /// The Overview with something to write or to press. None: the key means what it means everywhere.
    fn now_key(&mut self, now: &guide::Now, k: KeyEvent) -> Option<Act> {
        let (control, last) = (k.modifiers.contains(KeyModifiers::CONTROL), now.buttons.len());
        if !now.field || self.focus > last {
            self.focus = self.focus.clamp(1, last.max(1));
        }
        if now.field && control {
            match k.code {
                KeyCode::Char('s') => return Some(self.perform(Do::Review)),
                KeyCode::Char('r') => self.kind = if self.kind == Purpose::Mission { Purpose::Research } else { Purpose::Mission },
                KeyCode::Char('x') => self.drafts[0].clear(),
                _ => return None,
            }
            return Some(Act::None);
        }
        if self.focus == 0 {
            self.wrote = true;
            let draft = &mut self.drafts[0];
            match k.code {
                KeyCode::Esc | KeyCode::Tab => self.focus = 1,
                KeyCode::BackTab => self.focus = last,
                KeyCode::Enter => draft.insert('\n'),
                KeyCode::Up => draft.vertical(-1),
                KeyCode::Down => draft.vertical(1),
                KeyCode::PageUp => draft.vertical(-10),
                KeyCode::PageDown => draft.vertical(10),
                _ => typed(draft, k),
            }
            return Some(Act::None);
        }
        let least = if now.field { 0 } else { 1 };
        match k.code {
            KeyCode::Right | KeyCode::Tab => self.focus = if self.focus >= last { least } else { self.focus + 1 },
            KeyCode::Left | KeyCode::BackTab => self.focus = if self.focus <= least { last } else { self.focus - 1 },
            KeyCode::Up | KeyCode::Esc if now.field => self.focus = 0,
            KeyCode::Enter => return Some(self.press(now, self.focus - 1)),
            _ => return None,
        }
        Some(Act::None)
    }

    fn press(&mut self, now: &guide::Now, n: usize) -> Act {
        match now.buttons.get(n) {
            Some((_, what)) => self.perform(what.clone()),
            None => Act::None,
        }
    }

    /// Everything that can be done, to be found by its name.
    fn palette(&self) -> Vec<(String, Do)> {
        let mut out = if self.repo.is_some() && !self.world.demo { self.actions() } else { vec![] };
        if self.repo.is_some() && self.setup.as_ref().is_some_and(|s| s["ready"] != true) {
            out.insert(0, ("Finish the setup".into(), Do::Guide));
        }
        out.extend(TABS.iter().enumerate().map(|(n, t)| (format!("Go to {t}"), Do::Show(n))));
        out.extend([("Help", '?'), ("Animations on or off", 'm'), ("Plain ASCII drawing on or off", 'g')].map(|(l, c)| (l.to_string(), Do::Press(c))));
        out.push(("Leave (the team keeps working)".into(), Do::Quit));
        out
    }

    /// The choices on the screen were built from what is changing: wait for it.
    fn reading(&mut self) -> bool {
        let busy = self.stale || self.busy.is_some();
        if busy {
            self.notice = format!("still at work: {}; press enter again in a moment", self.busy.as_deref().unwrap_or("reading the project again"));
        }
        busy
    }

    /// Text that was written and not sent is not lost without a word.
    fn leave(&mut self, what: Do) -> Act {
        if self.drafts.iter().all(|d| d.text().trim().is_empty()) {
            return self.perform(what);
        }
        let window = Modal::Confirm { text: "Leave? The text you wrote and did not send is lost.".into(), what };
        if self.modal.is_none() {
            self.modal = Some(window);
        } else {
            self.waiting.push_back(window);
        }
        Act::None
    }

    /// At once, or after the window in front: what somebody is typing must not land somewhere else.
    fn show_next(&mut self, window: Modal) {
        if self.modal.is_none() && !self.writing() {
            self.modal = Some(window);
        } else {
            self.waiting.push_back(window);
        }
    }

    fn attach(&mut self) -> Act {
        if self.world.demo {
            self.notice = "this is a simulation: there is no terminal to open".into();
        } else if self.world.controller.is_none() {
            self.notice = "the team is not running: its terminals open when it starts".into();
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
            "" | "DONE" if self.setup.is_some() => {
                self.guide = false;
                self.home();
                if !self.now().is_some_and(|n| n.field) {
                    self.modal = Some(Modal::Compose(self.kind)); // developers hold the middle of the screen
                }
            }
            "" | "DONE" | "BLOCKED" => self.modal = Some(Modal::Compose(self.kind)),
            phase => self.notice = format!("a mission is in progress ({phase}): one at a time"),
        }
    }

    pub fn paste(&mut self, pasted: &str) {
        if self.modal.is_none() {
            self.compose();
            if self.modal.is_none() && self.tab == 0 && self.now().is_some_and(|n| n.field) {
                (self.focus, self.wrote) = (0, true);
                self.drafts[0].paste(pasted);
            }
            if self.modal.is_none() {
                return;
            }
        }
        match &mut self.modal {
            Some(Modal::Compose(purpose)) => self.drafts[purpose.draft()].paste(pasted),
            Some(Modal::Ask { line, .. }) => line.paste(pasted.trim().lines().next().unwrap_or("")),
            _ => self.notice = "nothing was pasted: close this window first".into(),
        }
    }

    fn menu(&mut self, title: &str, items: Vec<(String, Do)>) {
        if self.commands() && !items.is_empty() {
            self.modal = Some(Modal::Menu { title: title.into(), items, at: 0, find: None });
        }
    }

    fn actions(&self) -> Vec<(String, Do)> {
        let (none, running, phase) = (Value::Null, self.world.controller.is_some(), self.phase());
        let setup = self.setup.as_ref().unwrap_or(&none);
        let mut out = guide::resume(self);
        let resumes = out.iter().any(|(l, _)| l == "Resume mission");
        if matches!(phase, "" | "DONE" | "BLOCKED") {
            out.push(("New mission".into(), Do::Compose(Purpose::Mission)));
            out.push(("Research question".into(), Do::Compose(Purpose::Research)));
        }
        if running {
            out.push(("Open the agent's terminal".into(), Do::Attach));
            let warn = "Stop the team? Every agent ends now; tasks, branches and worktrees are kept.";
            out.push(("Stop the team".into(), Do::Confirm(warn.into(), Job::new("stop the team", &["stop"]))));
        } else if !self.world.repo.is_empty() && !resumes {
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
        out.push(("Team: who does what".into(), Do::Show(TEAM)));
        out.push(("Saved teams".into(), Do::Menu("saved teams".into(), control::presets(setup))));
        out.push(("Project settings".into(), Do::Show(SETUP)));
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
        if self.reading() {
            return Act::None;
        }
        let (Some((kind, v)), Some(setup)) = (self.rows().into_iter().nth(self.row), self.setup.clone()) else { return Act::None };
        let (title, mut items) = match kind {
            "role" if setup["team"].as_object().is_none_or(|t| t.is_empty()) && self.commands() => return self.perform(Do::Pick), // the whole team first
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
            self.notice = if v["state"] == "wait" { "a step above comes first" } else { "nothing to change here" }.into();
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
            Do::Compose(Purpose::Answer) => self.modal = Some(Modal::Compose(Purpose::Answer)),
            Do::Compose(purpose) => {
                self.kind = purpose;
                self.compose();
            }
            Do::Guide => {
                self.guide = guide::page(self).is_some();
                self.turn();
                if !self.guide {
                    self.show(SETUP);
                    self.notice = "nothing is missing. Select a line and press enter to change it".into();
                }
            }
            Do::Pick => {
                (self.picking, self.touched) = (true, false);
                if let Some(s) = self.setup.clone() {
                    self.learn(s);
                }
                self.guide = true;
                self.turn();
            }
            Do::Seat(role, first, seat) => {
                (self.crew, self.touched) = (control::seated(self.crew.take(), &role, first, seat), true);
                self.turn();
            }
            Do::Crew(team) => {
                (self.crew, self.touched) = (team, true);
                self.turn();
            }
            Do::Use(always) => return self.take(always),
            Do::Review => return self.review(),
            Do::Send => return self.send(self.kind),
            Do::Edit => self.compose(),
            Do::Press('m') => self.motion = !self.motion,
            Do::Press('g') => self.ascii = !self.ascii,
            Do::Press(_) => self.help = true,
            Do::Say(title, text) => self.modal = Some(Modal::Output { title, text, scroll: 0, again: None, at: None }),
            Do::Close => {}
            Do::Menu(title, items) => self.menu(&title, items),
            Do::Open(path) => return self.leave(Do::Leave(path)),
            Do::Quit => return Act::Quit,
            Do::Leave(path) => return Act::Open(path),
            Do::Attach => return self.attach(),
            Do::Show(tab) => {
                self.guide = false;
                self.show(tab);
            }
            Do::Refresh => {
                self.notice = LOOKING.into();
                return Act::Refresh;
            }
        }
        Act::None
    }

    /// The team on the screen, whole, in one command; first what has to be agreed to is said.
    fn take(&mut self, always: bool) -> Act {
        let Some(setup) = &self.setup else { return Act::None };
        let mut team = self.crew.clone();
        for seat in team.as_object_mut().into_iter().flat_map(|t| t.values_mut()) {
            for f in seat["fallback"].as_array_mut().into_iter().flatten() {
                f["accepted"] = true.into(); // the sentence below says who takes over by itself
            }
        }
        let agreed = control::accepted(setup, &team);
        let mut args = vec!["team", "use", "-"];
        args.extend(always.then_some("--default"));
        let job = Job { input: Some(team.to_string()), ..Job::new("choose the team", &args) };
        if agreed.is_empty() {
            return self.run(job);
        }
        let every = if always { "\nEvery new project begins with this team, and with what you accept here." } else { "" };
        self.modal = Some(Modal::Confirm { text: format!("Use this team?\n{}{every}", agreed.join("\n")), what: Do::Job(job) });
        Act::None
    }

    /// The command is at work from now on.
    pub fn begin(&mut self, label: &str) {
        (self.busy, self.began, self.wrote) = (Some(label.into()), Some(Instant::now()), false);
    }

    fn run(&mut self, job: Job) -> Act {
        if let Some(now) = &self.busy {
            self.notice = format!("still at work: {now}");
            return Act::None;
        }
        self.wrote = false;
        Act::Run(job)
    }

    /// Before a mission goes: what it will use and what deserves a second look, or what is still missing.
    fn review(&mut self) -> Act {
        self.modal = None;
        let empty = self.drafts[0].text().trim().is_empty();
        if self.setup.as_ref().is_some_and(|s| s["ready"] != true) {
            self.perform(Do::Guide);
            self.notice = if empty { "" } else { "your text is kept: a few questions first" }.into();
        } else if empty {
            self.compose();
            self.notice = "describe what you want to build first".into();
        } else {
            self.modal = Some(Modal::Review { at: 0 });
            return Act::Refresh; // what is agreed to is how the project is now, not when this screen was opened
        }
        Act::None
    }

    pub const REVIEW: [(&'static str, Do); 3] = [("Start mission", Do::Send), ("Edit the text", Do::Edit), ("Configure team", Do::Show(TEAM))];

    fn review_press(&mut self, n: usize) -> Act {
        match n {
            0 if self.cut => self.notice = "enlarge the window to read it all first".into(),
            0 if self.reading() => {}
            0 if !self.trouble.is_empty() => {
                self.notice = format!("not sent, the project could not be read: {}. Trying again", self.trouble);
                return Act::Refresh;
            }
            0 if self.setup.as_ref().is_some_and(|s| s["ready"] != true) => return self.review(),
            0 => return self.perform(Do::Send),
            _ => return self.perform(App::REVIEW[n.min(2)].1.clone()),
        }
        Act::None
    }

    /// The buttons under what a command said.
    pub fn answers(&self, again: &Option<Do>) -> Vec<(String, Do)> {
        let mut out = vec![];
        if again.is_some() && !self.guide && self.setup.as_ref().is_some_and(|s| s["ready"] != true) {
            out.push(("Show what is missing".to_string(), Do::Guide));
        }
        let taken = *again == Some(Do::Review) && !matches!(self.phase(), "" | "DONE" | "BLOCKED");
        out.extend(again.clone().filter(|_| !taken).map(|what| ("Try again".to_string(), what)));
        out.push(("Close".into(), Do::Close));
        out
    }

    /// The button enter presses when none was chosen: what solves it, or the one that only closes.
    pub fn answer(&self, buttons: &[(String, Do)], at: Option<usize>) -> usize {
        at.unwrap_or(if buttons[0].1 == Do::Guide { 0 } else { buttons.len() - 1 })
    }

    fn send(&mut self, purpose: Purpose) -> Act {
        let words = self.drafts[purpose.draft()].text();
        if words.trim().is_empty() {
            self.notice = "nothing is written yet".into();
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
        // an answer is of no use to a team that is not there
        let start = (purpose == Purpose::Answer && self.world.controller.is_none()).then(|| Box::new(Job::new("start the team", &["start", "--isolation", "strict"])));
        if purpose != Purpose::Answer {
            self.sent = Some(words.clone());
        }
        self.run(Job { input: Some(words), draft: Some(purpose), then: start, ..Job::new(label, &[verb, "-"]) })
    }

    /// The end of a command: a line when it went well, its whole answer when it did not.
    pub fn done(&mut self, job: &Job, ok: bool, said: String) -> Act {
        (self.busy, self.began) = (None, None);
        if !ok {
            let text = if said.is_empty() { "it failed and said nothing".into() } else { said };
            if self.modal.is_some() {
                self.notice = format!("not done: {} (the reason opens when you close this)", job.label);
            } else if self.writing() {
                self.notice = format!("not done: {}. esc leaves the text and shows the reason", job.label);
            }
            let again = if let Some(first) = &job.restart {
                Some((**first).clone())
            } else if job.asked.is_some() {
                None // the question itself comes back
            } else if matches!(job.draft, Some(Purpose::Mission | Purpose::Research)) {
                Some(Do::Review)
            } else if job.draft.is_some() {
                Some(Do::Compose(Purpose::Answer))
            } else {
                Some(Do::Job(job.clone()))
            };
            self.show_next(Modal::Output { title: format!("not done: {}", job.label), text, scroll: 0, again, at: None });
            if let Some((question, typed)) = job.asked.as_ref().filter(|_| job.restart.is_none()) {
                let mut line = Editor::default();
                line.paste(typed);
                let again = job.open.is_none().then(|| Job { args: job.args[..job.args.len() - 1].to_vec(), asked: None, ..job.clone() });
                self.waiting.push_back(Modal::Ask { text: question.clone(), job: again, line });
            }
            return Act::None;
        }
        if job.args.starts_with(&["team".into(), "use".into()]) {
            (self.picking, self.touched) = (false, false);
        }
        if let Some(purpose) = job.draft {
            let draft = &mut self.drafts[purpose.draft()];
            if Some(draft.text()) == job.input {
                draft.clear(); // what was written since then is another text
            }
            self.show(0);
        }
        let last = said.lines().last().filter(|l| l.chars().any(char::is_alphanumeric)).unwrap_or("").to_string();
        self.notice = format!("done: {}{}{last}", job.label, if last.is_empty() { "" } else { ": " });
        if let Some(next) = &job.then {
            return Act::Run((**next).clone());
        }
        let Some(path) = job.open.clone() else { return Act::None };
        if self.writing() {
            self.waiting.push_back(Modal::Confirm { text: "Leave? The text you wrote and did not send is lost.".into(), what: Do::Leave(path) });
            self.notice = "done: the new project is ready. esc leaves the text and asks whether to open it".into();
            return Act::None;
        }
        self.leave(Do::Leave(path))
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
                    KeyCode::Char('s') if control && p != Purpose::Answer => {
                        self.kind = p;
                        return self.review();
                    }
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
            Modal::Menu { items, at, find, .. } => {
                let shown = control::found(items, find.as_deref());
                match k.code {
                    KeyCode::Up => *at = at.saturating_sub(1),
                    KeyCode::Down => *at = (*at + 1).min(shown.len().saturating_sub(1)),
                    KeyCode::Enter => {
                        if let Some(what) = shown.get(*at).map(|i| i.1.clone()) {
                            return self.perform(what);
                        }
                    }
                    KeyCode::Char(c) if find.is_some() && !control => {
                        find.as_mut().unwrap().push(c);
                        *at = 0;
                    }
                    KeyCode::Backspace if find.is_some() => {
                        find.as_mut().unwrap().pop();
                        *at = 0;
                    }
                    KeyCode::Char('k') if !control => *at = at.saturating_sub(1),
                    KeyCode::Char('j') if !control => *at = (*at + 1).min(shown.len().saturating_sub(1)),
                    KeyCode::Char('q') if !control => self.modal = None,
                    _ => {}
                }
            }
            Modal::Review { at } => match k.code {
                KeyCode::Right | KeyCode::Tab => *at = (*at + 1) % App::REVIEW.len(),
                KeyCode::Left | KeyCode::BackTab => *at = (*at + App::REVIEW.len() - 1) % App::REVIEW.len(),
                KeyCode::Enter => {
                    let n = *at;
                    return self.review_press(n);
                }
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
                        Some(mut job) if job.more.is_some() => {
                            job.restart = Some(Box::new(Do::Ask(text.clone(), job.clone())));
                            let (flag, question) = job.more.take().unwrap();
                            job.args.extend([words, flag]);
                            self.modal = Some(Modal::Ask { text: question, job: Some(job), line: Editor::default() });
                            return Act::None;
                        }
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
            Modal::Output { scroll, again, at, .. } => match k.code {
                KeyCode::Down | KeyCode::Char('j') => *scroll = scroll.saturating_add(1),
                KeyCode::Up | KeyCode::Char('k') => *scroll = scroll.saturating_sub(1),
                KeyCode::Enter | KeyCode::Left | KeyCode::Right | KeyCode::Tab | KeyCode::BackTab => {
                    let (again, at) = (again.clone(), *at);
                    let mut buttons = self.answers(&again);
                    let (now, len) = (self.answer(&buttons, at).min(buttons.len() - 1), buttons.len());
                    if k.code == KeyCode::Enter {
                        return self.perform(buttons.swap_remove(now).1);
                    }
                    let to = if matches!(k.code, KeyCode::Right | KeyCode::Tab) { now + 1 } else { now + len - 1 } % len;
                    if let Some(Modal::Output { at, .. }) = &mut self.modal {
                        *at = Some(to);
                    }
                }
                _ => {} // a letter meant for somewhere else closes nothing
            },
        }
        Act::None
    }

    pub fn mouse(&mut self, m: MouseEvent) -> Act {
        if !matches!(m.kind, MouseEventKind::Down(_) | MouseEventKind::ScrollDown | MouseEventKind::ScrollUp) {
            return Act::None;
        }
        let (before, fresh) = (self.face(), self.fresh);
        let act = self.pointed(m);
        self.settle(before.clone());
        self.fresh |= fresh && self.face() == before; // the same window, and the same gesture
        act
    }

    fn pointed(&mut self, m: MouseEvent) -> Act {
        let writing = self.guide || self.tab == 0 && self.focus == 0 && self.now().is_some_and(|n| n.field);
        match m.kind {
            MouseEventKind::ScrollDown if self.modal.is_some() || writing => return self.key(key(KeyCode::Down)),
            MouseEventKind::ScrollUp if self.modal.is_some() || writing => return self.key(key(KeyCode::Up)),
            MouseEventKind::ScrollDown => self.step(1),
            MouseEventKind::ScrollUp => self.step(-1),
            // what can be done with what is under the pointer
            MouseEventKind::Down(MouseButton::Right) if self.modal.is_none() && !self.guide => {
                let at = Position::new(m.column, m.row);
                match self.hits.iter().rev().find(|(r, _)| r.contains(at)).map(|(_, h)| *h) {
                    Some(Hit::Agent(n)) => self.agent = n,
                    Some(Hit::Task(n)) => self.task = n,
                    Some(Hit::Row(n)) => {
                        self.row = n;
                        return self.open_row();
                    }
                    _ => {}
                }
                let items = self.actions();
                self.menu("what now", items);
            }
            MouseEventKind::Down(MouseButton::Left) => {
                let at = Position::new(m.column, m.row);
                let twice = self.clicked.is_some_and(|(t, p)| just(t) && p.x.abs_diff(at.x) < 3 && p.y.abs_diff(at.y) < 2);
                if twice && self.fresh {
                    return Act::None; // the second half of a double click agrees to nothing
                }
                self.clicked = Some((Instant::now(), at));
                self.entered = None;
                let at = Position::new(m.column, m.row);
                let hit = self.hits.iter().rev().find(|(r, _)| r.contains(at)).map(|(_, h)| *h);
                if !matches!(hit, None | Some(Hit::Key(_))) {
                    self.notice.clear();
                }
                match hit {
                    Some(Hit::Key(k)) => return self.key(k),
                    Some(Hit::Item(n)) => {
                        if let Some(Modal::Menu { at, .. }) = &mut self.modal {
                            *at = n;
                            return self.key(key(KeyCode::Enter));
                        }
                    }
                    Some(Hit::Button(n)) => {
                        match &mut self.modal {
                            Some(Modal::Review { at }) => *at = n,
                            Some(Modal::Output { at, .. }) => *at = Some(n),
                            Some(_) => return Act::None,
                            None => self.focus = n + 1,
                        }
                        return self.key(key(KeyCode::Enter));
                    }
                    Some(Hit::Choice(n)) => {
                        self.choice = n;
                        return self.choose();
                    }
                    Some(Hit::Field) => self.focus = 0,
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

    /// At a person's pace: what is held down goes through `held`.
    fn press(app: &mut App, code: KeyCode) -> Act {
        app.entered = None;
        held(app, code)
    }

    fn held(app: &mut App, code: KeyCode) -> Act {
        app.key(KeyEvent::new(code, KeyModifiers::NONE))
    }

    fn with(app: &mut App, c: char) -> Act {
        app.key(KeyEvent::new(Char(c), KeyModifiers::CONTROL))
    }

    fn setup(ready: bool) -> Value {
        let mut setup = control::simulated();
        setup["ready"] = ready.into();
        if !ready {
            setup["steps"][4]["state"] = "todo".into();
        }
        setup
    }

    fn app(ready: bool) -> App {
        let mut app = App::new(World::default());
        (app.repo, app.setup) = (Some("/r".into()), Some(setup(ready)));
        app
    }

    /// Ctrl+S shows what it will use; enter starts it.
    fn sent(app: &mut App) -> Job {
        assert_eq!(with(app, 's'), Act::Refresh, "the project is read again before it is agreed to");
        assert!(matches!(app.modal, Some(Modal::Review { .. })));
        app.entered = None; // after reading it
        let Act::Run(job) = press(app, Enter) else { panic!() };
        job
    }

    fn at(phase: &str, controller: Option<u32>) -> World {
        World {
            controller,
            repo: "/r".into(),
            mission: Some(dte_core::world::Mission { id: "M1".into(), phase: phase.into(), ..Default::default() }),
            ..Default::default()
        }
    }

    fn drawn(app: &mut App, w: u16, h: u16) -> String {
        let mut t = ratatui::Terminal::new(ratatui::backend::TestBackend::new(w, h)).unwrap();
        t.draw(|f| crate::view::draw(f, app)).unwrap();
        t.backend().to_string()
    }

    fn click(app: &mut App, text: &str) -> Act {
        let s = drawn(app, 130, 40);
        let (row, line) = s.lines().enumerate().find(|(_, l)| l.contains(text)).unwrap_or_else(|| panic!("no {text} in {s}"));
        let column = line[..line.find(text).unwrap()].chars().count() as u16 - 1; // the backend quotes each line
        app.clicked = None; // somebody who reads before they click
        app.mouse(MouseEvent { kind: MouseEventKind::Down(MouseButton::Left), column, row: row as u16, modifiers: KeyModifiers::NONE })
    }

    fn first_time() -> Value {
        let mut s = setup(false);
        s["steps"][4]["state"] = "done".into();
        s["steps"][5]["state"] = "todo".into();
        s["team"] = Value::Null;
        s["providers"][1]["models"] = serde_json::json!(["gpt-6.3"]);
        s["proposal"] = control::simulated()["team"].clone();
        s["proposal"]["DEVELOPERS"] = serde_json::json!({"provider": "agy", "model": null, "fallback": [{"provider": "codex", "model": null}]});
        let agy = r#"{"id":"agy","label":"Antigravity","installed":true,"state":"Login required","why":"signed in on this computer","protection":"exposed","models":["gemini-4"],"windows":[]}"#;
        let kimi = r#"{"id":"kimi","label":"Kimi Code","installed":true,"state":"Restricted","why":"x","attended":"a person has to be there","protection":"exposed"}"#;
        let kilo = r#"{"id":"kilo","label":"Kilo Code","installed":true,"state":"Unavailable","why":"prepaid credits","protection":"exposed"}"#;
        for p in [agy, kimi, kilo] {
            s["providers"].as_array_mut().unwrap().push(serde_json::from_str(p).unwrap());
        }
        s
    }

    fn pick(app: &mut App, label: &str) -> Act {
        let Some(Modal::Menu { items, at, .. }) = &mut app.modal else { panic!("no menu for {label}") };
        *at = items.iter().position(|(l, _)| l.starts_with(label)).unwrap_or_else(|| panic!("no {label} in {items:?}"));
        press(app, Enter)
    }

    #[test]
    fn a_new_project_is_asked_who_does_what_and_never_for_money_or_a_language() {
        let mut app = App::new(World::default());
        app.repo = Some("/r".into());
        assert!(app.now().unwrap().title.contains("Looking"));
        let mut s = first_time();
        app.learn(s.clone());
        let seen = drawn(&mut app, 120, 40);
        for shown in [
            "Who should be on your team?",
            "Ready: Claude Code, Codex",
            "Login required: Antigravity",
            "Restricted: Kimi Code",
            "Unavailable: Kilo Code",
            "Save as default team",
            "Claude Code, opus",
            "Antigravity, then Codex  [Login required]",
        ] {
            assert!(seen.contains(shown), "{shown}: {seen}");
        }
        let small = drawn(&mut app, 80, 24);
        assert!(small.contains("> Use this team") && small.contains("Research Lead"), "{small}");
        assert!(!["US$", "list price", "pending limit"].iter().any(|w| seen.contains(w) || small.contains(w)), "{seen}");
        for _ in 0..5 {
            press(&mut app, Down); // the developers
        }
        press(&mut app, Enter);
        pick(&mut app, "Codex");
        pick(&mut app, "gpt-6.3");
        assert!(app.modal.is_none() && app.guide && app.choice == 5, "back to the role that was changed");
        assert_eq!(app.crew["DEVELOPERS"], serde_json::json!({"provider": "codex", "model": "gpt-6.3", "fallback": []}), "nobody stands in for himself");
        press(&mut app, Enter);
        pick(&mut app, "Kimi Code");
        assert!(matches!(&app.modal, Some(Modal::Output { text, .. }) if text.contains("a person has to be there")), "never on its own");
        press(&mut app, Esc);
        press(&mut app, Enter);
        pick(&mut app, "Substitute");
        pick(&mut app, "Claude Code");
        pick(&mut app, "sonnet");
        app.learn(s.clone());
        assert_eq!(app.crew["DEVELOPERS"]["fallback"][0]["provider"], "claude", "reading the computer again undoes nothing");
        for _ in 0..4 {
            press(&mut app, Up);
        }
        assert_eq!(press(&mut app, Enter), Act::None);
        let Some(Modal::Confirm { text, .. }) = &app.modal else { panic!() };
        for said in ["Codex: the agents that use it can read its login", "Claude Code, sonnet for developers", "Every new project begins"] {
            assert!(text.contains(said), "{said}: {text}");
        }
        let Act::Run(job) = press(&mut app, Char('y')) else { panic!() };
        assert_eq!(job.args, ["team", "use", "-", "--default"]);
        let sent: Value = serde_json::from_str(job.input.as_ref().unwrap()).unwrap();
        assert!(sent["DEVELOPERS"]["fallback"][0]["accepted"] == true && sent["CTO"]["model"] == "opus");
        app.done(&job, true, String::new());
        (s["team"], s["ready"], s["steps"][5]["state"]) = (sent, true.into(), "done".into());
        app.learn(s);
        assert!(!app.guide && app.focus == 0 && app.now().unwrap().field, "the mission comes next");
        words(&mut app, "q?1nx");
        assert_eq!(app.drafts[0].text(), "q?1nx");
    }

    #[test]
    fn a_team_can_be_chosen_again_and_left_as_it_was() {
        let mut app = app(true);
        app.perform(Do::Pick);
        assert!(app.guide && app.crew == control::simulated()["team"]);
        app.perform(Do::Seat("QA".into(), true, Some(("claude".into(), String::new()))));
        press(&mut app, Esc);
        assert!(!app.guide && !app.picking && app.now().unwrap().field);
        app.perform(Do::Pick);
        assert_eq!(app.crew["QA"]["provider"], "codex");
    }

    #[test]
    fn a_computer_without_any_plan_says_so_and_offers_to_look_again() {
        let mut s = first_time();
        s["proposal"] = serde_json::json!({});
        let mut app = App::new(World::default());
        app.repo = Some("/r".into());
        app.learn(s);
        assert!(drawn(&mut app, 120, 40).contains("No provider here can work on a plan"));
        assert_eq!(press(&mut app, Enter), Act::Refresh);
    }

    #[test]
    fn a_project_of_an_earlier_version_is_told_what_it_kept() {
        let mut app = App::new(World::default());
        app.repo = Some("/r".into());
        let mut s = setup(true);
        (s["origin"], s["team"]) = ("earlier".into(), Value::Null);
        app.learn(s);
        assert!(drawn(&mut app, 120, 40).contains("Tests: simulated: python"));
        assert!(matches!(press(&mut app, Enter), Act::Run(j) if j.args == ["setup", "seen"]));
        let mut s = setup(true);
        s["team"] = Value::Null;
        app.learn(s);
        assert!(!app.guide, "nothing else is asked");
    }

    fn tap(app: &mut App, what: Hit) -> Act {
        app.hits = vec![(Rect::new(0, 0, 9, 1), what)];
        app.mouse(MouseEvent { kind: MouseEventKind::Down(MouseButton::Left), column: 1, row: 0, modifiers: KeyModifiers::NONE })
    }

    #[test]
    fn a_double_click_or_a_held_enter_agrees_to_nothing() {
        let mut app = app(true);
        app.perform(Do::Menu("m".into(), vec![("Stop".into(), Do::Confirm("Stop?".into(), Job::new("stop", &["stop"])))]));
        let yes = Hit::Key(key(Char('y')));
        assert_eq!(tap(&mut app, Hit::Item(0)), Act::None);
        for _ in 0..3 {
            assert_eq!(tap(&mut app, yes), Act::None);
            assert!(matches!(app.modal, Some(Modal::Confirm { .. })));
        }
        app.clicked = None;
        assert!(matches!(tap(&mut app, yes), Act::Run(_)));

        app.drafts[0].paste("a shop");
        app.focus = 1;
        assert_eq!(press(&mut app, Enter), Act::Refresh);
        assert_eq!(held(&mut app, Enter), Act::None);
        assert!(matches!(app.modal, Some(Modal::Review { .. })), "still to be read");
        app.entered = None;
        assert!(matches!(press(&mut app, Enter), Act::Run(_)));
    }

    #[test]
    fn who_presses_enter_again_and_again_gets_through_and_a_held_key_does_not() {
        let ago = |ms| Instant::now() - std::time::Duration::from_millis(ms);
        for (last, answered, through) in [(500, 500, false), (500, 1000, true), (30, 5000, false)] {
            let mut app = app(true);
            app.modal = Some(Modal::Menu { title: "m".into(), items: vec![("Leave".into(), Do::Quit)], at: 0, find: None });
            (app.fresh, app.entered) = (true, Some((ago(last), ago(answered))));
            assert_eq!(held(&mut app, Enter) == Act::Quit, through, "{last} {answered}");
        }
    }

    #[test]
    fn what_is_added_while_a_long_mission_is_sent_stays() {
        let world = |text: &str| {
            let mut w = at("SPEC", Some(1));
            w.mission.as_mut().unwrap().text = dte_core::json::clean(text);
            w
        };
        let long = "specification ".repeat(500);
        for (more, left) in [("", false), ("and this", true)] {
            let mut app = app(true);
            app.paste(&long);
            sent(&mut app);
            app.drafts[0].paste(more);
            app.update(world(&long));
            assert_eq!(!app.drafts[0].text().is_empty(), left, "{more}");
        }
    }

    #[test]
    fn a_reached_limit_is_said_over_the_team_and_can_be_raised() {
        let mut app = App::new(crate::demo::world(20.0, 1e9));
        app.world.demo = false;
        app.world.down = vec![("claude".into(), "PROJECT_LIMIT".into(), None)];
        (app.repo, app.setup) = (Some("/r".into()), Some(setup(true)));
        assert!(app.members.len() > 6 && app.now().unwrap().text.contains("tokens was reached"));
        assert!(guide::next(&app).unwrap().0.contains("press x"));
        let (label, what) = app.now().unwrap().buttons.remove(0);
        assert!(
            label.starts_with("Raise")
                && matches!(what, Do::Menu(_, items) if matches!(&items[0].1, Do::Job(j) if j.args == ["policy", "set", "api_max_requests", "1000"]))
        );
    }

    #[test]
    fn a_waiting_window_comes_to_who_uses_only_the_mouse() {
        let mut app = app(true);
        app.begin("x");
        press(&mut app, Char('b'));
        app.done(&Job::new("x", &["x"]), false, "why".into());
        assert!(app.modal.is_none());
        tap(&mut app, Hit::Tab(3));
        assert!(matches!(app.modal, Some(Modal::Output { .. })));
    }

    #[test]
    fn no_window_opens_under_the_hands_of_who_writes_the_mission() {
        let mut app = app(true);
        app.begin("create the project");
        press(&mut app, Char('a'));
        let job = Job { open: Some("/x".into()), ..Job::new("create the project", &["new", "/x"]) };
        assert_eq!(app.done(&job, true, String::new()), Act::None);
        assert!(app.modal.is_none() && app.notice.contains("esc"));
        assert_eq!(press(&mut app, Char('y')), Act::None);
        assert_eq!(app.drafts[0].text(), "ay");
        press(&mut app, Esc);
        assert!(matches!(app.modal, Some(Modal::Confirm { .. })));
        press(&mut app, Char('n'));
        app.focus = 0;
        app.begin("x");
        press(&mut app, Char('b'));
        app.done(&Job::new("x", &["x"]), false, "why".into());
        press(&mut app, Char('c'));
        assert!(app.modal.is_none() && app.drafts[0].text() == "aybc");
    }

    #[test]
    fn the_palette_acts_and_writes_nothing() {
        let mut app = app(true);
        app.drafts[0].paste("hello");
        let motion = app.motion;
        app.perform(Do::Press('m'));
        app.perform(Do::Press('?'));
        assert!(app.help && app.motion != motion && app.drafts[0].text() == "hello");
        let mut app = App::new(World::default());
        app.repo = Some("/r".into());
        app.learn(setup(false));
        assert!(app.guide);
        app.perform(Do::Show(3));
        assert!(!app.guide && app.tab == 3);
    }

    #[test]
    fn the_choice_stays_on_its_answer_when_the_list_changes() {
        let mut app = App::new(World::default());
        app.repo = Some("/r".into());
        let with = |labels: &[&str]| {
            let mut s = setup(false);
            s["steps"][4]["actions"] = labels.iter().map(|l| serde_json::json!({"label": l, "args": ["profile", l]})).collect();
            s
        };
        app.learn(with(&["python", "node"]));
        press(&mut app, Down);
        app.learn(with(&["Use node", "python", "node"]));
        assert_eq!(app.choice, 2);
        app.learn(with(&["go", "rust"]));
        assert_eq!(app.choice, 0, "its answer is gone: back to the first");
    }

    #[test]
    fn a_mission_goes_only_on_a_reading_that_worked() {
        let mut app = app(true);
        app.drafts[0].paste("a shop");
        with(&mut app, 's');
        app.stale = true;
        assert_eq!(press(&mut app, Enter), Act::None);
        (app.stale, app.trouble, app.entered) = (false, "broken".into(), None);
        assert_eq!(press(&mut app, Enter), Act::Refresh);
        app.learn(setup(false));
        app.entered = None;
        press(&mut app, Enter);
        assert!(app.guide && app.drafts[0].text() == "a shop", "something is missing by now");
    }

    #[test]
    fn a_paste_is_kept_or_its_loss_is_said() {
        let mut app = app(true);
        app.drafts[0].paste("a");
        with(&mut app, 's');
        app.paste("more");
        assert!(app.notice.contains("nothing was pasted") && app.drafts[0].text() == "a");
        let mut app = App::new(crate::demo::world(20.0, 1e9));
        (app.world.demo, app.world.mission) = (false, None);
        (app.repo, app.setup) = (Some("/r".into()), Some(setup(true)));
        assert!(app.members.len() > 6);
        app.paste("a long text");
        assert!(matches!(app.modal, Some(Modal::Compose(_))) && app.drafts[0].text() == "a long text");
    }

    #[test]
    fn an_exposed_login_is_a_question_of_its_own() {
        let mut s = setup(true);
        s["providers"] =
            serde_json::json!([{"id": "codex", "label": "Codex", "installed": true, "ready": true, "authorized": false, "protection": "exposed", "models": []}]);
        s["exposes"] = serde_json::json!({"claude": ["Codex"]});
        let Do::Menu(_, first) = &control::role_menu(&s, "QA")[0].1 else { panic!() };
        assert!(first.len() == 1 && matches!(&first[0].1, Do::Confirm(t, _) if t.contains("read its login")));
        assert!(matches!(&control::presets(&s).last().unwrap().1, Do::Confirm(t, _) if t.contains("Codex: the agents that use it can read its login")));
        s["providers"][0]["authorized"] = true.into();
        let Do::Menu(_, first) = &control::role_menu(&s, "QA")[0].1 else { panic!() };
        assert!(matches!(first[0].1, Do::Job(_)));
    }

    #[test]
    fn a_team_at_work_is_not_covered_by_questions() {
        for (controller, covered) in [(Some(1), false), (None, true)] {
            let mut app = App::new(at("EXECUTING", controller));
            app.repo = Some("/r".into());
            app.learn(setup(false));
            assert_eq!(app.guide, covered);
        }
    }

    #[test]
    fn an_interrupted_mission_goes_on_with_one_key_or_one_click() {
        let mut app = app(true);
        app.update(at("EXECUTING", None));
        let start = ["start", "--isolation", "strict"];
        assert!(matches!(press(&mut app, Enter), Act::Run(j) if j.args == start));
        assert!(matches!(click(&mut app, "[ Resume mission ]"), Act::Run(j) if j.args == start));
        app.update(at("BLOCKED", None)); // both are needed: the record, and the team to read it
        let Act::Run(job) = press(&mut app, Enter) else { panic!() };
        assert_eq!(job.args, ["retry"]);
        assert!(matches!(app.done(&job, true, String::new()), Act::Run(j) if j.args == start));
        assert_eq!(app.done(&job, false, "no".into()), Act::None);
        app.modal = None;
        app.waiting.clear();
        app.update(at("BLOCKED", Some(1)));
        assert!(matches!(press(&mut app, Enter), Act::Run(j) if j.then.is_none()));
    }

    #[test]
    fn the_review_names_every_risk_and_shows_it_before_it_starts() {
        let mut app = app(true);
        let mut s = setup(true);
        s["providers"][0]["windows"] = serde_json::json!([{"name": "5h", "used_percent": 31.0}]);
        s["providers"][1]["ready"] = false.into();
        s["providers"][1]["why"] = "not signed in".into();
        app.setup = Some(s);
        app.paste("build it");
        with(&mut app, 's');
        let seen = drawn(&mut app, 130, 40);
        for risk in ["Claude Code 5h 31%", "Codex is not ready", "not signed in", "login can be read", "build it  (8 characters)"] {
            assert!(seen.contains(risk), "{risk}: {seen}");
        }
        drawn(&mut app, 60, 12);
        assert_eq!(press(&mut app, Enter), Act::None, "not everything was shown");
        drawn(&mut app, 130, 40);
        app.entered = None;
        assert!(matches!(press(&mut app, Enter), Act::Run(_)));
    }

    #[test]
    fn the_palette_finds_a_command_by_its_name() {
        let mut app = app(true);
        with(&mut app, 'p');
        words(&mut app, "go usage");
        assert!(drawn(&mut app, 100, 30).contains("> Go to Usage"));
        press(&mut app, Enter);
        assert!(app.modal.is_none() && app.tab == 3);
        with(&mut app, 'p');
        words(&mut app, "zzz");
        assert_eq!(press(&mut app, Enter), Act::None);
    }

    #[test]
    fn a_failure_offers_what_solves_it() {
        let mut app = app(false);
        app.focus = 1;
        app.done(&Job::new("start the team", &["start"]), false, "not trusted".into());
        assert!(drawn(&mut app, 120, 40).contains("[ Show what is missing ]"));
        press(&mut app, Enter);
        assert!(app.guide && app.modal.is_none());
        app.guide = false;
        app.setup = Some(setup(true));
        app.done(&Job::new("start the team", &["start"]), false, "busy".into());
        press(&mut app, Left);
        assert!(matches!(press(&mut app, Enter), Act::Run(j) if j.args == ["start"]));
    }

    #[test]
    fn a_test_command_is_asked_in_two_questions() {
        let mut app = app(true);
        let job = Job { more: Some(("--tests".into(), "which files?".into())), ..Job::new("tests", &["setup", "tests"]) };
        app.perform(Do::Ask("command?".into(), job));
        words(&mut app, "make t");
        press(&mut app, Enter);
        words(&mut app, "t/*");
        let Act::Run(job) = press(&mut app, Enter) else { panic!() };
        assert_eq!(job.args, ["setup", "tests", "make t", "--tests", "t/*"]);
        app.done(&job, false, "no report".into());
        press(&mut app, Left);
        press(&mut app, Enter);
        assert!(matches!(&app.modal, Some(Modal::Ask { text, .. }) if text == "command?"), "from its beginning");
    }

    #[test]
    fn what_is_behind_a_window_cannot_be_clicked() {
        let mut app = app(true);
        app.world.controller = Some(1);
        app.perform(Do::Confirm("sure".into(), Job::new("stop", &["stop"])));
        drawn(&mut app, 130, 40);
        assert!(app.hits.iter().all(|(_, h)| matches!(h, Hit::Key(_))));
        assert!(matches!(click(&mut app, "yes, do it"), Act::Run(_)));
    }

    #[test]
    fn a_pasted_mission_is_sent_whole_and_kept_until_it_is_accepted() {
        let mut app = app(true);
        app.paste("first\r\nq second"); // the q is text here, not the key that leaves
        press(&mut app, Enter);
        press(&mut app, Char('q'));
        let job = sent(&mut app);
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
        assert!(app.guide && app.drafts[0].len() == 5 && app.modal.is_none());
        app.learn(setup(true)); // the last question was answered: back to the text, which is still there
        assert!(!app.guide && app.tab == 0 && app.focus == 0 && app.drafts[0].text() == "do it");
    }

    #[test]
    fn stopping_asks_first_and_enter_is_not_a_yes() {
        let mut app = app(true);
        app.world.controller = Some(1);
        app.focus = 1;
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
        assert!(app.notice.is_empty() && guide::next(&app).unwrap().0.contains("needs an answer"));
        assert!(app.now().unwrap().buttons[0].0 == "Answer");
    }

    fn words(app: &mut App, text: &str) -> Vec<Act> {
        text.chars().map(|c| press(app, Char(c))).collect()
    }

    #[test]
    fn a_failure_waits_for_who_is_typing_and_letters_close_nothing() {
        let mut app = app(true);
        app.modal = Some(Modal::Compose(Purpose::Mission));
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
        let job = sent(&mut app);
        app.paste(" and two");
        app.done(&job, true, String::new());
        assert_eq!(app.drafts[0].text(), "one and two");
        for _ in 0..3 {
            assert_eq!(press(&mut app, Esc), Act::None); // escape goes back and forth, and never out
        }
        app.focus = 1;
        assert_eq!(press(&mut app, Char('q')), Act::None);
        assert!(matches!(app.modal, Some(Modal::Confirm { .. })));
        assert_eq!(press(&mut app, Char('y')), Act::Quit);
    }

    #[test]
    fn choices_and_a_mission_wait_for_the_project_to_be_read_again() {
        let mut app = app(true);
        app.stale = true;
        app.show(TEAM);
        assert_eq!(press(&mut app, Enter), Act::None);
        assert!(app.modal.is_none() && app.notice.contains("reading the project again"));
        app.paste("one");
        with(&mut app, 's');
        assert_eq!(press(&mut app, Enter), Act::None); // the review may show a team that is no longer so
        (app.stale, app.entered) = (false, None);
        assert!(matches!(press(&mut app, Enter), Act::Run(_)));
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
    fn usage_shows_every_plan_and_never_a_price() {
        let mut app = App::new(crate::demo::world(20.0, 1e9));
        let mut s = first_time();
        s["providers"][2]["state"] = "Ready".into();
        app.setup = Some(s);
        app.show(3);
        app.world.down = vec![("codex".into(), "QUOTA_EXHAUSTED".into(), Some(app.world.now + 3600.0))];
        let seen = drawn(&mut app, 150, 40);
        for shown in ["weekly", "left", "renews", "Paused 60m00s", "fullest context", "RAM", "CPU", "agy"] {
            assert!(seen.contains(shown), "{shown}: {seen}");
        }
        assert!(seen.lines().any(|l| l.contains("agy") && l.contains("Ready") && l.contains("N/A")), "{seen}");
        for tab in 0..TABS.len() {
            app.show(tab);
            let seen = drawn(&mut app, 150, 40);
            assert!(!["US$", "list price", "pending limit", "$0"].iter().any(|w| seen.contains(w)), "{seen}");
        }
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
