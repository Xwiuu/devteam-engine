//! `dte tui`: the Command Center. Reads one project's state directory, and asks `dte` itself for everything that changes it. The only
//! other program it starts is Herdr's client, for the agents' terminals.
mod app;
mod control;
mod crew;
mod demo;
mod editor;
mod fmt;
mod guide;
mod panels;
mod sprites;
mod view;

use app::{Act, App, TABS};
use control::News;
use dte_core::json::{self, clean};
use dte_core::world::{self, Reader, World};
use ratatui::backend::TestBackend;
use ratatui::crossterm::event::{self, DisableBracketedPaste, DisableMouseCapture, EnableBracketedPaste, EnableMouseCapture, Event, KeyEventKind};
use ratatui::crossterm::execute;
use ratatui::{DefaultTerminal, Terminal};
use signal_hook::consts::{SIGINT, SIGQUIT};
use std::io::{self, IsTerminal, Write};
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{mpsc, Arc};
use std::time::{Duration, Instant};

const USAGE: &str = "usage: dte-tui (--repo DIR [--state DIR] | --state DIR | --demo) [--ascii] [--no-motion] [--no-mouse] [--tab NAME]
               [--once [--size COLSxROWS] [--at SECOND]]
  --repo DIR    the folder to work in (`dte tui` fills this in); without it the screen only looks
  --state DIR   the state directory of a project 
  --demo        a simulated mission, marked as such on every screen
  --once        print one screen as text and leave";

struct Options {
    state: Option<PathBuf>,
    repo: Option<PathBuf>,
    demo: bool,
    ascii: bool,
    motion: bool,
    mouse: bool,
    tab: usize,
    once: bool,
    size: (u16, u16),
    at: f64,
}

fn options(mut args: impl Iterator<Item = String>) -> Result<Options, String> {
    let locale = ["LC_ALL", "LC_CTYPE", "LANG"].iter().filter_map(|k| std::env::var(k).ok()).find(|v| !v.is_empty()).unwrap_or_default().to_lowercase();
    let mut o = Options {
        state: None,
        repo: None,
        demo: false,
        ascii: !(locale.contains("utf-8") || locale.contains("utf8")) || std::env::var("TERM").is_ok_and(|t| t == "linux" || t == "dumb"),
        motion: true,
        mouse: true,
        tab: 0,
        once: false,
        size: (120, 40),
        at: 20.0,
    };
    while let Some(a) = args.next() {
        let mut value = || args.next().ok_or(format!("{a} needs a value"));
        match a.as_str() {
            "--state" => o.state = Some(value()?.into()),
            "--repo" => o.repo = Some(value()?.into()),
            "--demo" => o.demo = true,
            "--ascii" => o.ascii = true,
            "--no-motion" => o.motion = false,
            "--no-mouse" => o.mouse = false,
            "--once" => o.once = true,
            "--tab" => {
                let v = value()?.to_lowercase();
                o.tab = TABS.iter().position(|t| t.to_lowercase() == v).ok_or(format!("no screen {v}"))?;
            }
            "--size" => {
                let v = value()?;
                o.size = v
                    .split_once('x')
                    .and_then(|(w, h)| Some((w.parse().ok()?, h.parse().ok()?)))
                    .filter(|(w, h)| (1..=500).contains(w) && (1..=200).contains(h))
                    .ok_or(format!("bad size {v}"))?;
            }
            "--at" => o.at = value()?.parse().ok().filter(|n: &f64| n.is_finite()).ok_or("bad second")?,
            _ => return Err(format!("unknown option {a}")),
        }
    }
    let given: Vec<&PathBuf> = o.state.iter().chain(&o.repo).collect();
    if given.is_empty() != o.demo {
        return Err("either --demo, or --repo or --state".into());
    }
    match given.iter().find(|d| !d.is_dir()) {
        Some(dir) => Err(format!("{} is not a directory", dir.display())),
        None => Ok(o),
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("--version") => return println!("dte-tui {}", env!("CARGO_PKG_VERSION")),
        Some("--help") => return println!("{USAGE}"),
        _ => {}
    }
    let o = options(args.into_iter()).unwrap_or_else(|e| {
        eprintln!("dte-tui: {e}\n{USAGE}");
        std::process::exit(2)
    });
    if let Err(e) = run(o) {
        eprintln!("dte-tui: {e}");
        std::process::exit(1);
    }
}

/// A folder without a project yet: nothing to read, and a name.
fn nowhere(repo: Option<&Path>) -> World {
    World { now: world::now(), project: repo.and_then(Path::file_name).map(|n| clean(&n.to_string_lossy())).unwrap_or_default(), ..Default::default() }
}

fn run(o: Options) -> io::Result<()> {
    let first = match &o.state {
        Some(dir) => Reader::new(dir).read(),
        None if o.demo => demo::world(if o.once { o.at } else { 0.0 }, world::now()),
        None => nowhere(o.repo.as_deref()),
    };
    let mut app = App::new(first);
    (app.ascii, app.motion, app.tab) = (o.ascii, o.motion, o.tab);
    app.repo = o.repo.clone();
    if o.demo {
        app.setup = Some(control::simulated());
    } else if let Some(repo) = o.repo.as_ref().filter(|_| o.once) {
        app.learn(control::setup(repo).map_err(io::Error::other)?);
        app.guide &= o.tab == 0;
    }
    app.color = std::env::var_os("NO_COLOR").is_none_or(|v| v.is_empty());
    if o.once {
        let mut t = Terminal::new(TestBackend::new(o.size.0, o.size.1)).map_err(io::Error::other)?;
        t.draw(|f| view::draw(f, &mut app)).map_err(io::Error::other)?;
        let b = t.backend().buffer();
        let mut text = String::new();
        for row in b.content.chunks(b.area.width as usize) {
            text += row.iter().map(|c| c.symbol()).collect::<String>().trim_end();
            text.push('\n');
        }
        return match io::stdout().write_all(text.as_bytes()) {
            Err(e) if e.kind() == io::ErrorKind::BrokenPipe => Ok(()), // `| head` had enough
            done => done,
        };
    }
    if !io::stdout().is_terminal() || !io::stdin().is_terminal() {
        return Err(io::Error::other("this needs a terminal; --once prints one screen"));
    }
    let interrupted = Arc::new(AtomicBool::new(false));
    for signal in [SIGINT, SIGQUIT] {
        signal_hook::flag::register(signal, interrupted.clone())?; // a program started from here gets the default back
    }
    let mut screen = Screen { terminal: ratatui::init(), mouse: o.mouse, interrupted }; // its panic hook restores the terminal
    screen.extras();
    let result = looped(&mut screen, &mut app, &o);
    leave();
    match result? {
        None => Ok(()),
        // the other project gets a screen of its own, and this one ends
        Some(repo) => {
            let mut args = vec!["tui".to_string()];
            args.extend([(app.ascii, "--ascii"), (!app.motion, "--no-motion"), (!o.mouse, "--no-mouse")].into_iter().filter(|f| f.0).map(|f| f.1.into()));
            Err(control::command(&repo, &args).exec())
        }
    }
}

struct Screen {
    terminal: DefaultTerminal,
    mouse: bool,
    /// Ctrl+C reaches every program of the terminal: while it is lent, it is meant for the other one.
    interrupted: Arc<AtomicBool>,
}

fn leave() {
    let _ = execute!(io::stdout(), DisableBracketedPaste, DisableMouseCapture);
    ratatui::restore();
}

impl Screen {
    fn extras(&self) {
        let _ = execute!(io::stdout(), EnableBracketedPaste);
        if self.mouse {
            let _ = execute!(io::stdout(), EnableMouseCapture);
        }
    }

    /// Gives the terminal to another program and takes it back.
    fn lend<T>(&mut self, work: impl FnOnce() -> T) -> T {
        leave();
        let out = work();
        self.interrupted.store(false, Ordering::Relaxed);
        self.terminal = ratatui::init(); // a new, empty screen; `clear` would ask the terminal where its cursor is, and fail without an answer
        self.extras();
        out
    }
}

/// Readings happen on their own thread: a slow disk never freezes the keyboard.
fn follow(state: PathBuf) -> mpsc::Receiver<World> {
    let (tx, rx) = mpsc::sync_channel(1);
    std::thread::spawn(move || {
        let mut reader = Reader::new(&state);
        while tx.send(reader.read()).is_ok() {
            std::thread::sleep(Duration::from_secs(1));
        }
    });
    rx
}

/// Until the person leaves: None, or the folder they want to work in instead.
fn looped(screen: &mut Screen, app: &mut App, o: &Options) -> io::Result<Option<PathBuf>> {
    const FRAME: Duration = Duration::from_millis(125);
    let (tell, news) = mpsc::channel();
    let mut worlds = o.state.clone().map(follow);
    let mut asked = 0;
    let mut refresh = |app: &App| {
        if let Some(repo) = &app.repo {
            asked += 1;
            control::ask_setup(repo, asked, &tell);
        }
        asked
    };
    let mut latest = refresh(app);
    let began = Instant::now();
    let mut due = Instant::now();
    loop {
        if screen.interrupted.load(Ordering::Relaxed) {
            return Ok(None);
        }
        match &worlds {
            Some(rx) => {
                if let Some(w) = rx.try_iter().last() {
                    app.update(w);
                }
            }
            None if o.demo => app.update(demo::world(began.elapsed().as_secs_f64(), world::now())),
            None => app.update(nowhere(app.repo.as_deref())),
        }
        for n in news.try_iter().collect::<Vec<_>>() {
            match n {
                News::Setup(number, _) if number != latest => {}
                News::Setup(_, Ok(s)) => {
                    app.stale = false;
                    let state = PathBuf::from(s["state"].as_str().unwrap_or(""));
                    if worlds.is_none() && state.is_dir() {
                        worlds = Some(follow(state)); // the folder has just become a project
                    }
                    app.learn(s);
                }
                News::Setup(_, Err(e)) => {
                    app.stale = false;
                    app.trouble = clean(&e).trim().to_string();
                    app.notice = format!("the project could not be read: {}", app.trouble);
                }
                News::Done(job, ok, said) => {
                    let next = app.done(&job, ok, said);
                    latest = refresh(app);
                    app.stale = true; // the next choice is built from what this one changed
                    match next {
                        Act::Open(path) => return Ok(Some(path)),
                        Act::Run(job) => begin(app, job, &tell),
                        _ => {}
                    }
                }
            }
        }
        screen.terminal.draw(|f| view::draw(f, app))?;
        due = (due + if app.motion { FRAME } else { Duration::from_millis(500) }).max(Instant::now());
        // input is answered at once; the next frame waits for its time
        while event::poll(due.saturating_duration_since(Instant::now()))? {
            let act = match event::read()? {
                Event::Key(k) if k.kind != KeyEventKind::Release => app.key(k),
                Event::Mouse(m) => app.mouse(m),
                Event::Paste(words) => {
                    app.paste(&words);
                    Act::None
                }
                _ => Act::None,
            };
            match act {
                Act::Quit => return Ok(None),
                Act::Open(path) if app.busy.is_none() => return Ok(Some(path)),
                Act::Open(_) => app.notice = "a command is still at work here".into(),
                Act::Attach(unit) => attach(screen, app, &unit),
                Act::Refresh => {
                    latest = refresh(app);
                    app.stale = app.repo.is_some();
                }
                Act::Run(job) => {
                    let Some(repo) = app.repo.clone() else { continue };
                    if job.terminal {
                        let status = screen.lend(|| {
                            let status = control::command(&repo, &job.args).status();
                            // 130, or a signal: the person stopped it, and knows why
                            if !status.as_ref().is_ok_and(|s| matches!(s.code(), Some(0 | 130) | None)) {
                                // what it said is on this terminal, and would be gone with it
                                eprint!("\nIt did not work: the reason is above. Press Enter to go back to the Command Center. ");
                                let _ = io::stdin().read_line(&mut String::new());
                            }
                            status
                        });
                        let (ok, said) = match status {
                            Ok(s) => (s.success(), if s.success() { String::new() } else { format!("it ended with {s}") }),
                            Err(e) => (false, format!("dte did not start: {e}")),
                        };
                        app.done(&job, ok, said);
                        latest = refresh(app);
                        app.stale = true;
                    } else {
                        begin(app, job, &tell);
                    }
                }
                Act::None => {}
            }
            screen.terminal.draw(|f| view::draw(f, app))?;
        }
        app.frame = app.frame.wrapping_add(1);
    }
}

fn begin(app: &mut App, job: control::Job, tell: &mpsc::Sender<News>) {
    if let Some(repo) = app.repo.clone() {
        app.begin(&job.label);
        control::start(&repo, job, tell);
    }
}

/// The agents' real terminals, in Herdr's own client. The Command Center waits underneath and comes back.
fn attach(screen: &mut Screen, app: &mut App, unit: &str) {
    let session = format!("dte-{}", app.world.project);
    // zoom is what focuses any pane by its id; `agent focus` only knows the agents Herdr itself recognised
    let zoom = |pane: &str, how: &str| {
        let done = Command::new("herdr").args(["pane", "zoom", pane, how, "--session", &session]).output();
        done.is_ok_and(|o| o.status.success())
    };
    let Some(pane) = pane(&session, unit).filter(|p| zoom(p, "--on")) else {
        app.notice = format!("{unit} has no terminal open now");
        return;
    };
    let status = screen.lend(|| {
        let status = Command::new("herdr").args(["--session", &session]).status();
        zoom(&pane, "--off");
        status
    });
    app.notice = match status {
        Ok(s) if s.success() => String::new(),
        Ok(s) => format!("herdr ended with {s}"),
        Err(e) => format!("herdr did not start: {e}"),
    };
}

fn pane(session: &str, unit: &str) -> Option<String> {
    let out = Command::new("herdr").args(["pane", "list", "--session", session]).output().ok()?;
    let listed: json::Value = serde_json::from_slice(&out.stdout).ok()?;
    listed["result"]["panes"].as_array()?.iter().find(|p| p["label"] == unit)?["pane_id"].as_str().map(clean)
}
