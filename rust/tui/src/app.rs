//! What the person is looking at. Keys and clicks only ever change this; nothing here can change the project.
use crate::crew::{self, Member};
use dte_core::world::World;
use ratatui::crossterm::event::{KeyCode, KeyEvent, KeyModifiers, MouseButton, MouseEvent, MouseEventKind};
use ratatui::layout::{Position, Rect};
use std::collections::VecDeque;

pub const TABS: [&str; 7] = ["Overview", "Agents", "Tasks", "Usage", "Research", "Metrics", "Logs"];
pub const HISTORY: usize = 240;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Hit {
    Tab(usize),
    Agent(usize),
    Task(usize),
}

#[derive(Debug, PartialEq)]
pub enum Act {
    None,
    Quit,
    /// Hand the terminal to Herdr, on this unit's pane.
    Attach(String),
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
        self.world = world;
    }

    fn step(&mut self, by: isize) {
        let to = |now: usize, len: usize| now.saturating_add_signed(by).min(len.saturating_sub(1));
        match self.tab {
            0 | 1 => self.agent = to(self.agent, self.members.len()),
            2 => self.task = to(self.task, self.world.tasks.len()),
            // the log is read from its end: up goes back in time
            6 => self.scroll = self.scroll.saturating_add_signed(-by).min(self.world.events.len().saturating_sub(1)),
            _ => {}
        }
    }

    pub fn show(&mut self, tab: usize) {
        self.tab = tab % TABS.len();
        self.help = false;
    }

    pub fn key(&mut self, k: KeyEvent) -> Act {
        self.notice.clear();
        if k.code == KeyCode::Char('c') && k.modifiers.contains(KeyModifiers::CONTROL) {
            return Act::Quit;
        }
        match k.code {
            KeyCode::Esc if self.help => self.help = false,
            KeyCode::Char('q') | KeyCode::Esc => return Act::Quit,
            KeyCode::Char('?') | KeyCode::Char('h') => self.help = !self.help,
            KeyCode::Char(c @ '1'..='7') => self.show(c as usize - '1' as usize),
            KeyCode::Tab | KeyCode::Right => self.show(self.tab + 1),
            KeyCode::BackTab | KeyCode::Left => self.show(self.tab + TABS.len() - 1),
            KeyCode::Down | KeyCode::Char('j') => self.step(1),
            KeyCode::Up | KeyCode::Char('k') => self.step(-1),
            KeyCode::PageDown => self.step(10),
            KeyCode::PageUp => self.step(-10),
            KeyCode::End => self.scroll = 0,
            KeyCode::Enter if self.tab == 0 => self.show(1),
            KeyCode::Char('m') => self.motion = !self.motion,
            KeyCode::Char('g') => self.ascii = !self.ascii,
            KeyCode::Char('a') => return self.attach(),
            _ => {}
        }
        Act::None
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

    pub fn mouse(&mut self, m: MouseEvent) -> Act {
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
                    None => {}
                }
            }
            _ => {}
        }
        Act::None
    }
}
