//! `dte tui`: the Command Center. Reads one project's state directory; the only programs it starts are Herdr's own
//! client and, for that, Herdr's pane listing.
mod app;
mod crew;
mod demo;
mod fmt;
mod sprites;
mod view;

use app::{Act, App, TABS};
use dte_core::json::{self, clean};
use dte_core::world::{self, Reader, World};
use ratatui::backend::TestBackend;
use ratatui::crossterm::event::{self, DisableMouseCapture, EnableMouseCapture, Event, KeyEventKind};
use ratatui::crossterm::execute;
use ratatui::{DefaultTerminal, Terminal};
use std::io::{self, IsTerminal, Write};
use std::path::PathBuf;
use std::process::Command;
use std::sync::mpsc;
use std::time::{Duration, Instant};

const USAGE: &str = "usage: dte-tui (--state DIR | --demo) [--ascii] [--no-motion] [--no-mouse] [--tab NAME]
               [--once [--size COLSxROWS] [--at SECOND]]
  --state DIR   the state directory of a project (`dte tui` fills this in)
  --demo        a simulated mission, marked as such on every screen
  --once        print one screen as text and leave";

struct Options {
    state: Option<PathBuf>,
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
    match (&o.state, o.demo) {
        (Some(_), true) | (None, false) => Err("one of --state and --demo is needed".into()),
        (Some(dir), _) if !dir.is_dir() => Err(format!("{} is not a directory", dir.display())),
        _ => Ok(o),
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

fn run(o: Options) -> io::Result<()> {
    let first = match &o.state {
        Some(dir) => Reader::new(dir).read(),
        None => demo::world(if o.once { o.at } else { 0.0 }, world::now()),
    };
    let mut app = App::new(first);
    (app.ascii, app.motion, app.tab) = (o.ascii, o.motion, o.tab);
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
    let worlds = o.state.clone().map(follow);
    let mut terminal = ratatui::init(); // its panic hook restores the terminal
    if o.mouse {
        let _ = execute!(io::stdout(), EnableMouseCapture);
    }
    let result = looped(&mut terminal, &mut app, worlds, o.mouse);
    let _ = execute!(io::stdout(), DisableMouseCapture);
    ratatui::restore();
    result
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

fn looped(terminal: &mut DefaultTerminal, app: &mut App, worlds: Option<mpsc::Receiver<World>>, mouse: bool) -> io::Result<()> {
    const FRAME: Duration = Duration::from_millis(125);
    let began = Instant::now();
    let mut due = Instant::now();
    loop {
        match &worlds {
            Some(rx) => {
                if let Some(w) = rx.try_iter().last() {
                    app.update(w);
                }
            }
            None => app.update(demo::world(began.elapsed().as_secs_f64(), world::now())),
        }
        terminal.draw(|f| view::draw(f, app))?;
        due = (due + if app.motion { FRAME } else { Duration::from_millis(500) }).max(Instant::now());
        // input is answered at once; the next frame waits for its time
        while event::poll(due.saturating_duration_since(Instant::now()))? {
            let act = match event::read()? {
                Event::Key(k) if k.kind != KeyEventKind::Release => app.key(k),
                Event::Mouse(m) => app.mouse(m),
                _ => Act::None,
            };
            match act {
                Act::Quit => return Ok(()),
                Act::Attach(unit) => attach(terminal, app, &unit, mouse)?,
                Act::None => {}
            }
            terminal.draw(|f| view::draw(f, app))?;
        }
        app.frame = app.frame.wrapping_add(1);
    }
}

/// The agents' real terminals, in Herdr's own client. The Command Center waits underneath and comes back.
fn attach(terminal: &mut DefaultTerminal, app: &mut App, unit: &str, mouse: bool) -> io::Result<()> {
    let session = format!("dte-{}", app.world.project);
    // zoom is what focuses any pane by its id; `agent focus` only knows the agents Herdr itself recognised
    let zoom = |pane: &str, how: &str| {
        let done = Command::new("herdr").args(["pane", "zoom", pane, how, "--session", &session]).output();
        done.is_ok_and(|o| o.status.success())
    };
    let Some(pane) = pane(&session, unit).filter(|p| zoom(p, "--on")) else {
        app.notice = format!("{unit} has no terminal open now");
        return Ok(());
    };
    let _ = execute!(io::stdout(), DisableMouseCapture);
    ratatui::restore();
    let status = Command::new("herdr").args(["--session", &session]).status();
    zoom(&pane, "--off");
    *terminal = ratatui::init(); // a new, empty screen; `clear` would ask the terminal where its cursor is, and fail without an answer
    if mouse {
        execute!(io::stdout(), EnableMouseCapture)?;
    }
    app.notice = match status {
        Ok(s) if s.success() => String::new(),
        Ok(s) => format!("herdr ended with {s}"),
        Err(e) => format!("herdr did not start: {e}"),
    };
    Ok(())
}

fn pane(session: &str, unit: &str) -> Option<String> {
    let out = Command::new("herdr").args(["pane", "list", "--session", session]).output().ok()?;
    let listed: json::Value = serde_json::from_slice(&out.stdout).ok()?;
    listed["result"]["panes"].as_array()?.iter().find(|p| p["label"] == unit)?["pane_id"].as_str().map(clean)
}
