//! Drawing. Every figure comes from `World`; what was not measured is "N/A".
use crate::app::{App, Hit, SETUP, TABS, TEAM};
use crate::crew::{Kind, Member, Mood};
use crate::fmt::{clock, count, or_dash, span};
use crate::{guide, panels, sprites};
use dte_core::admission;
use dte_core::json::clean;
use dte_core::world::World;
use ratatui::crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::style::{Color, Modifier, Style, Stylize};
use ratatui::text::{Line, Span};
use ratatui::widgets::{Block, BorderType, Cell, Clear, Gauge, Paragraph, Row, Sparkline, Table, Wrap};
use ratatui::Frame;

pub const DIM: Color = Color::DarkGray;
pub const ACCENT: Color = Color::Cyan;

fn hue(kind: Kind) -> Color {
    match kind {
        Kind::Cto => Color::Yellow,
        Kind::Pe => Color::Magenta,
        Kind::Worker => Color::Cyan,
        Kind::Devops => Color::Blue,
        Kind::Qa => Color::Green,
        Kind::Security => Color::Red,
        Kind::Release => Color::LightMagenta,
    }
}

fn mood_color(mood: Mood) -> Color {
    match mood {
        Mood::Work | Mood::Happy => Color::Green,
        Mood::Think | Mood::Check => Color::Cyan,
        Mood::Wait => Color::Yellow,
        Mood::Alert => Color::Red,
        Mood::Idle | Mood::Off => DIM,
    }
}

fn state_color(s: &str) -> Color {
    match s {
        "PASS" | "DONE" | "INTEGRATED" | "ACCEPTED" | "GO" | "ADOPT" | "VERIFIED" => Color::Green,
        "FAIL" | "BLOCKED" | "REFUSED" | "REJECTED" | "NO_GO" | "REJECT" | "CANCELLED" => Color::Red,
        "RUNNING" | "SUBMITTED" | "EXECUTING" | "SPEC" | "PLAN" | "GATES" | "FINAL" => Color::Cyan,
        "PENDING" | "CHANGES_REQUESTED" | "WAITING_OWNER" | "UNVERIFIED" | "MORE_EVIDENCE" => Color::Yellow,
        _ => DIM,
    }
}

pub fn panel(title: &str) -> Block<'static> {
    Block::bordered().border_type(BorderType::Rounded).border_style(Style::new().fg(DIM)).title(Span::from(format!(" {title} ")).bold())
}

pub fn field(name: &str, value: impl Into<String>) -> Line<'static> {
    Line::from(vec![Span::from(format!("{name:<13}")).fg(DIM), Span::from(value.into())])
}

pub fn draw(f: &mut Frame, app: &mut App) {
    app.hits.clear();
    let all = f.area();
    if all.width < 36 || all.height < 8 {
        app.cut = true; // no window is drawn here, so no question can be answered
        f.render_widget(Paragraph::new(format!("{}{}", if app.world.demo { "DEMO " } else { "" }, phase(&app.world))).wrap(Wrap { trim: true }), all);
    } else {
        let tall = if all.height >= 20 { 2 } else { 1 };
        let [head, tabs, body, foot] = Layout::vertical([Constraint::Length(1), Constraint::Length(1), Constraint::Fill(1), Constraint::Length(tall)]).areas(all);
        header(f, app, head);
        if !app.guide {
            tab_bar(f, app, tabs);
        }
        match app.tab {
            _ if app.guide => panels::guide(f, app, tabs, body),
            0 if body.width >= 100 && body.height >= 28 => stage(f, app, body),
            0 => compact(f, app, body),
            1 => agents(f, app, body),
            2 => tasks(f, app, body),
            3 => usage(f, app, body),
            4 => research(f, app, body),
            5 => metrics(f, app, body),
            TEAM => panels::team(f, app, body),
            SETUP => panels::setup(f, app, body),
            _ => logs(f, app, body),
        }
        footer(f, app, foot);
        if app.help {
            help(f, app, body);
        }
        panels::modal(f, app, body);
    }
    if app.ascii || !app.color {
        for cell in &mut f.buffer_mut().content {
            if app.ascii && !cell.symbol().is_ascii() {
                let c = cell.symbol().chars().next().map_or(' ', sprites::ascii);
                cell.set_char(c);
            }
            if !app.color {
                let modifier = cell.modifier;
                cell.set_style(Style::reset().add_modifier(modifier));
            }
        }
    }
}

fn phase(w: &World) -> String {
    w.mission.as_ref().map_or("no mission".into(), |m| format!("{} {}{}", m.id, m.phase, if m.mode.is_empty() { String::new() } else { format!(" · {}", m.mode) }))
}

fn header(f: &mut Frame, app: &App, area: Rect) {
    let w = &app.world;
    let live = if w.demo {
        Span::from(" DEMO: simulated data ").black().on_yellow().bold()
    } else if w.controller.is_some() {
        let working = w.mission.as_ref().is_some_and(|m| !matches!(m.phase.as_str(), "DONE" | "BLOCKED" | "WAITING_OWNER"));
        Span::from(if working { "● team at work" } else { "● team ready" }).green()
    } else if app.repo.is_some() && app.setup.as_ref().is_some_and(|s| s["ready"] != true) {
        Span::from("○ setting up").fg(Color::Yellow)
    } else {
        Span::from("○ team not running").fg(DIM)
    };
    let color = w.mission.as_ref().map_or(DIM, |m| state_color(&m.phase));
    let left = Line::from(vec![
        Span::from(" ◆ DEVTEAM ENGINE ").fg(ACCENT).bold(),
        live,
        Span::from("  "),
        Span::from(phase(w)).fg(color).bold(),
        Span::from(format!("  {}", w.project)).fg(DIM),
    ]);
    let [a, b] = Layout::horizontal([Constraint::Fill(1), Constraint::Length(13)]).areas(area);
    f.render_widget(left, a);
    f.render_widget(Line::from(format!("{} UTC ", clock(w.now))).fg(DIM).right_aligned(), b);
}

fn tab_bar(f: &mut Frame, app: &mut App, area: Rect) {
    let mut x = area.x + 1;
    let short = area.width < 100;
    for (n, name) in TABS.iter().enumerate() {
        let label = if area.width < 50 && n != app.tab {
            format!("{}", n + 1)
        } else if short && n != app.tab {
            format!(" {} ", n + 1)
        } else {
            format!(" {} {name} ", n + 1)
        };
        let cell = Rect::new(x, area.y, label.len() as u16, 1).intersection(area);
        let style = if n == app.tab { Style::new().fg(ACCENT).add_modifier(Modifier::BOLD | Modifier::REVERSED) } else { Style::new().fg(DIM) };
        f.render_widget(Span::styled(label, style), cell);
        app.hits.push((cell, Hit::Tab(n)));
        x += cell.width + 1;
    }
}

/// What was just said, or what to do next; under it, when there is room, the keys that work here. Each one can be clicked.
fn footer(f: &mut Frame, app: &mut App, area: Rect) {
    let line = Rect { height: 1, ..area };
    let next = guide::next(app).filter(|_| !app.guide);
    let waits = next.as_ref().is_some_and(|n| n.1);
    let told = if let Some(now) = &app.busy {
        let took = app.began.map(|b| b.elapsed().as_secs()).filter(|s| *s > 0).map(|s| format!("  {s} s")).unwrap_or_default();
        Some(Line::from(format!(" {} working: {now} ...{took}  {}", spin(app), app.notice)).cyan())
    } else if let Some(said) = app.notice.strip_prefix("done: ") {
        // what waits for a person is never hidden by what was just done
        let rest = next.as_ref().filter(|n| n.1).map(|n| format!("   {}", n.0)).unwrap_or_default();
        Some(Line::from(vec![Span::from(format!(" {} done: {said}", if app.ascii { "+" } else { "✓" })).green(), Span::from(rest).yellow()]))
    } else if !app.notice.is_empty() {
        Some(Line::from(format!(" {}", app.notice)).yellow())
    } else {
        app.world.problems.first().map(|p| Line::from(format!(" record problem: {p}")).red())
    };
    let shown = told.is_some();
    let guidance = next.map(|(n, _)| Line::from(format!(" {n}")).fg(if waits { Color::Yellow } else { Color::Reset }));
    if area.height == 1 && !shown && !waits {
        return panels::keys(f, app, line, &here(app));
    }
    if let Some(l) = told.or(guidance) {
        f.render_widget(l, line);
    }
    if area.height > 1 {
        let hints = here(app);
        panels::keys(f, app, Rect { y: area.y + 1, ..line }, &hints);
    }
}

/// The keys that mean something where the person is.
fn here(app: &App) -> Vec<(&'static str, &'static str, KeyEvent)> {
    let plain = |c| KeyEvent::new(c, KeyModifiers::NONE);
    let ctrl = |c| KeyEvent::new(KeyCode::Char(c), KeyModifiers::CONTROL);
    let (enter, esc, palette) = (plain(KeyCode::Enter), plain(KeyCode::Esc), ("ctrl+p", "all commands", ctrl('p')));
    let help = ("?", "help", plain(KeyCode::Char('?')));
    let quit = ("q", "leave", plain(KeyCode::Char('q')));
    if app.guide {
        return vec![("up/down", "choose", plain(KeyCode::Down)), ("enter", "continue", enter), ("esc", "later", esc), help, quit];
    }
    let now = app.now().filter(|n| app.tab == 0 && !n.buttons.is_empty());
    let mut out = match &now {
        Some(n) if n.field && app.focus == 0 => {
            let other = if app.kind == crate::control::Purpose::Research { "build instead" } else { "ask a question instead" };
            return vec![
                ("ctrl+s", "continue", ctrl('s')),
                ("tab", "buttons", plain(KeyCode::Tab)),
                palette,
                ("F1", "help", plain(KeyCode::F(1))),
                ("ctrl+r", other, ctrl('r')),
                ("ctrl+c", "leave", ctrl('c')),
            ];
        }
        Some(n) if n.field => vec![("enter", "press", enter), ("esc", "write", esc)],
        Some(_) => vec![("enter", "press", enter), ("tab", "next button", plain(KeyCode::Tab))],
        None if app.tab == 0 => vec![("enter", "details", enter)],
        None => vec![("esc", "overview", esc)],
    };
    match app.tab {
        0..=2 if !app.world.demo => out.extend([("x", "actions", plain(KeyCode::Char('x'))), ("a", "its terminal", plain(KeyCode::Char('a')))]),
        TEAM => out.extend([("enter", "change", enter), ("p", "presets", plain(KeyCode::Char('p')))]),
        SETUP => out.push(("enter", "change", enter)),
        _ => {}
    }
    out.extend([palette, ("1-9", "screens", plain(KeyCode::Tab)), help, quit]);
    out
}

/// Only what concerns the screen in front, then what works everywhere.
fn help(f: &mut Frame, app: &mut App, body: Rect) {
    let here: &[(&str, &str)] = match app.tab {
        _ if app.guide => {
            &[("up/down", "go through the answers"), ("enter", "take the one selected"), ("esc", "leave it for later; nothing is lost"), ("r", "check again")]
        }
        0 if app.now().is_some_and(|n| n.field) => &[
            ("type or paste", "your mission, as long as you need; enter starts a new line"),
            ("ctrl+s", "see what it will use, then start it"),
            ("ctrl+r", "ask a technical question instead of building"),
            ("tab, esc", "from the text to the buttons, and back"),
            ("ctrl+x", "erase the text"),
        ],
        0 => &[("arrows", "select an agent"), ("enter", "its details, or the button selected"), ("a", "its real terminal, in Herdr; detach to come back")],
        1 => &[("up/down", "select an agent"), ("a", "its real terminal, in Herdr; detach to come back"), ("x", "interrupt or resume its task")],
        2 => &[("up/down", "select a task"), ("x", "interrupt or resume it")],
        6 => &[("up/down", "go back in time"), ("end", "the newest")],
        TEAM => &[("up/down", "select a role or a provider"), ("enter", "change its model or substitutes; sign in"), ("p", "presets: load, or save this team as one")],
        SETUP => &[("up/down", "select a line"), ("enter", "change it"), ("s", "the guided setup")],
        _ => &[("esc", "back to the overview")],
    };
    let all = [
        ("ctrl+p", "find any command by its name"),
        ("n", "write a mission, or the answer the CTO waits for"),
        ("x", "what can be done now: start, stop, resume, team, projects"),
        ("1-9", "change screen; esc comes back to the overview"),
        ("mouse", "click anything; right click shows what can be done with it"),
        ("m, g", "animations on or off; plain ASCII drawing"),
        ("q", "leave: the team keeps working"),
    ];
    let mut lines = vec![Line::from("here").bold()];
    lines.extend(here.iter().map(|(k, v)| field(k, *v)));
    lines.extend([Line::default(), Line::from("everywhere").bold()]);
    lines.extend(all.iter().map(|(k, v)| field(k, *v)));
    lines.extend(
        ["", "Every action is a `dte` command. N/A: the provider does not say.", "Only your plans are used: no API key, no credits.   esc closes this"].map(Line::from),
    );
    let area = body.centered(Constraint::Max(78), Constraint::Max(lines.len() as u16 + 2));
    app.hits.clear();
    app.hits.push((area, Hit::Key(KeyEvent::new(KeyCode::Esc, KeyModifiers::NONE))));
    f.render_widget(Clear, area);
    f.render_widget(Paragraph::new(lines).wrap(Wrap { trim: false }).block(panel("help").border_style(Style::new().fg(ACCENT))), area);
}

// ---- overview
fn stage(f: &mut Frame, app: &mut App, body: Rect) {
    let [top, wire, middle, ops, bottom] =
        Layout::vertical([Constraint::Length(7), Constraint::Length(1), Constraint::Fill(1), Constraint::Length(7), Constraint::Length(6)]).areas(body);
    let count = app.members.len();
    for (n, area) in Layout::horizontal([Constraint::Fill(1); 2]).split(top).iter().enumerate() {
        card(f, app, n, *area);
    }
    courier(f, app, wire);
    let workers = count - 6;
    if app.now().is_some() {
        panels::now(f, app, middle);
    } else if workers == 0 {
        let why = if !app.world.admission.is_empty() {
            format!("no worker admitted: {}", app.world.admission)
        } else {
            "no developer at work: the scheduler opens zero to six, as tasks allow".into()
        };
        let [mid] = Layout::vertical([Constraint::Length(1)]).flex(ratatui::layout::Flex::Center).areas(middle);
        f.render_widget(Line::from(why).fg(DIM).centered(), mid);
    } else {
        for (n, area) in Layout::horizontal(vec![Constraint::Fill(1); workers]).split(middle).iter().enumerate() {
            card(f, app, 2 + n, *area);
        }
    }
    for (n, area) in Layout::horizontal([Constraint::Fill(1); 4]).split(ops).iter().enumerate() {
        card(f, app, count - 4 + n, *area);
    }
    let [a, b] = Layout::horizontal([Constraint::Percentage(45), Constraint::Fill(1)]).areas(bottom);
    summary(f, app, a);
    recent(f, app, b);
}

fn card(f: &mut Frame, app: &mut App, n: usize, area: Rect) {
    app.hits.push((area, Hit::Agent(n)));
    let m = &app.members[n];
    let color = if m.mood == Mood::Off { DIM } else { hue(m.kind) };
    let selected = app.agent == n;
    let block = Block::bordered()
        .border_type(if selected { BorderType::Thick } else { BorderType::Rounded })
        .border_style(Style::new().fg(if selected {
            Color::White
        } else if m.mood == Mood::Alert {
            Color::Red
        } else {
            color
        }))
        .title(Span::from(format!(" {} ", m.title)).fg(color).bold());
    let inner = block.inner(area);
    f.render_widget(block, area);
    let drawing: Vec<Line> = sprites::sprite(m.kind, m.mood, if app.motion { app.frame + n * 5 } else { 0 }).into_iter().map(|l| Line::from(l).fg(color)).collect();
    let text = about(&app.world, m);
    let (draw, words) = if inner.width >= sprites::WIDTH + 14 {
        let [d, _, t] = Layout::horizontal([Constraint::Length(sprites::WIDTH), Constraint::Length(1), Constraint::Fill(1)]).areas(inner);
        (d, t)
    } else if inner.height >= sprites::HEIGHT + 3 {
        let [d, t] = Layout::vertical([Constraint::Length(sprites::HEIGHT), Constraint::Fill(1)]).areas(inner);
        (d.centered_horizontally(Constraint::Length(sprites::WIDTH)), t)
    } else {
        (Rect::ZERO, inner)
    };
    f.render_widget(Paragraph::new(drawing), draw);
    let spare = words.height.saturating_sub(text.len() as u16 + 1);
    f.render_widget(Paragraph::new(text), words);
    if let Some(t) = m.unit.strip_prefix("w-").and_then(|id| app.world.task(id)).filter(|_| spare > 0) {
        let below = Rect::new(inner.x, inner.bottom() - spare, inner.width, spare);
        f.render_widget(Paragraph::new(t.prompt.clone()).fg(DIM).wrap(Wrap { trim: true }), below);
    }
}

fn context(w: &World, m: &Member) -> String {
    let Some(s) = w.sessions.get(&m.session) else { return "N/A".into() };
    match (s.context, s.context_percent) {
        (Some(c), Some(p)) => format!("{} ({p:.0}%)", count(c)),
        (Some(c), None) => count(c),
        _ => "N/A".into(),
    }
}

fn about(w: &World, m: &Member) -> Vec<Line<'static>> {
    let used = w.sample.units.get(&m.unit);
    vec![
        Line::from(vec![Span::from(m.mood.word()).fg(mood_color(m.mood)).bold()]),
        Line::from(m.doing.clone()),
        Line::from(vec![
            Span::from(format!("{} ", m.provider)).fg(DIM),
            Span::from(short(&m.model)),
            Span::from(if m.model_note == "configured" { " (set)" } else { "" }).fg(DIM),
        ]),
        Line::from(vec![Span::from("ctx ").fg(DIM), Span::from(context(w, m))]),
        Line::from(vec![
            Span::from("ram ").fg(DIM),
            Span::from(or_dash(used, |u| format!("{:.0}M", u.mib))),
            Span::from(" cpu ").fg(DIM),
            Span::from(or_dash(used.and_then(|u| u.cpu), |c| format!("{c:.0}%"))),
        ]),
    ]
}

fn short(model: &str) -> String {
    if model.is_empty() {
        "N/A".into()
    } else {
        model.trim_start_matches("claude-").into()
    }
}

/// The latest real handoff: a letter that crosses the stage once, then the record of it.
fn courier(f: &mut Frame, app: &App, area: Rect) {
    let Some(h) = app.world.handoffs.back() else { return };
    let age = app.world.now - h.ts;
    let place = |s: &str| s.to_lowercase().replace('_', " ");
    let (from, to, what) = (place(&h.source), place(&h.target), format!(" {} {}", h.task, h.state));
    const CROSSING_S: f64 = 4.0;
    let room = (area.width as usize).saturating_sub(from.len() + to.len() + what.len() + 8);
    let mut line = vec![Span::from(format!(" {from} ")).fg(DIM)];
    if app.motion && (0.0..CROSSING_S).contains(&age) && room > 4 {
        // between readings the frame counter carries it: a reading a second, eight frames
        let at = ((age / CROSSING_S * room as f64) as usize + app.frame % 8 * room / 32).min(room - 1);
        line.extend([Span::from("┄".repeat(at)).fg(DIM), Span::from("✉").yellow().bold(), Span::from("┄".repeat(room - 1 - at)).fg(DIM), Span::from("▶ ").fg(DIM)]);
    } else {
        line.push(Span::from("→ ").fg(DIM));
    }
    line.extend([Span::from(to).fg(DIM), Span::from(what).fg(state_color(&h.state))]);
    if age >= CROSSING_S {
        line.push(Span::from(format!("  {} ago", span(age))).fg(DIM));
    }
    f.render_widget(Line::from(line), area);
}

fn bar(f: &mut Frame, area: Rect, label: String, ratio: f64, color: Color) {
    f.render_widget(Gauge::default().ratio(ratio.clamp(0.0, 1.0)).label(label).gauge_style(Style::new().fg(color).bg(Color::Black)), area);
}

fn summary(f: &mut Frame, app: &App, area: Rect) {
    let w = &app.world;
    if let (None, Some(s)) = (&w.mission, &app.setup) {
        // nothing to report yet: what the first mission will start with
        let said = |id: &str| crate::control::list(s, "steps").iter().find(|x| x["id"] == id).map(|x| dte_core::json::text(x, "detail")).unwrap_or_default();
        let lines = [("team", "team"), ("tests", "tests"), ("plan", "plan"), ("trust", "trust")].map(|(name, id)| field(name, said(id)));
        return f.render_widget(Paragraph::new(lines.to_vec()).block(panel("this project")), area);
    }
    let block = panel("mission");
    let inner = block.inner(area);
    f.render_widget(block, area);
    let rows: [Rect; 4] = Layout::vertical([Constraint::Length(1); 4]).areas(inner);
    let (done, total) = w.progress();
    if total > 0 {
        bar(f, rows[0], format!("{done} of {total} tasks integrated"), done as f64 / total as f64, Color::Green);
    } else {
        f.render_widget(Line::from("no task planned yet").fg(DIM), rows[0]);
    }
    let m = w.mission.as_ref();
    let mut gates: Vec<Span> = vec![Span::from("gates ").fg(DIM)];
    match m.filter(|m| !m.gates.is_empty()) {
        Some(m) => gates.extend(m.gates.iter().map(|(g, s)| Span::from(format!("{g}:{s} ")).fg(state_color(s)))),
        None => gates.push(Span::from("not run yet").fg(DIM)),
    }
    if let Some(m) = m.filter(|m| !m.decision.is_empty()) {
        gates.push(Span::from(format!("CTO:{}", m.decision)).fg(state_color(&m.decision)).bold());
    }
    f.render_widget(Line::from(gates), rows[1]);
    f.render_widget(Line::from(vec![Span::from("tokens ").fg(DIM), Span::from(or_dash(w.api.as_ref(), |a| format!("{} by Claude", count(a.tokens))))]), rows[2]);
    f.render_widget(Line::from(vec![Span::from("plans ").fg(DIM), Span::from(limits_line(w))]), rows[3]);
}

/// One figure for each window of each plan, the latest: the API's headers and Claude Code's status line name the same two differently.
fn plans(w: &World) -> Vec<dte_core::sessions::Limit> {
    let mut shown: Vec<dte_core::sessions::Limit> = vec![];
    for l in &w.limits {
        let mut l = l.clone();
        l.name = match l.name.as_str() {
            "five hour" => "5h".into(),
            "seven day" | "7d" => "weekly".into(),
            _ => l.name,
        };
        match shown.iter_mut().find(|s| s.provider == l.provider && s.name == l.name) {
            Some(s) if l.at > s.at => *s = l,
            Some(_) => {}
            None => shown.push(l),
        }
    }
    shown
}

fn limits_line(w: &World) -> String {
    let shown: Vec<String> = plans(w).iter().map(|l| format!("{} {} {:.0}%", l.provider, l.name, l.used_percent)).collect();
    if shown.is_empty() {
        "N/A (no provider said how much is used)".into()
    } else {
        shown.join("  ")
    }
}

fn event_line(e: &dte_core::world::Event) -> Line<'static> {
    let color = match e.what.as_str() {
        "refused" | "tick-error" | "mission-blocked" | "provider-down" | "attention" | "role-failed" => Color::Red,
        "fallback" => Color::Yellow,
        "delivery" | "review" | "task" => state_color(&e.detail),
        "model" => Color::Magenta,
        _ => Color::Reset,
    };
    Line::from(vec![
        Span::from(format!("{} ", clock(e.ts))).fg(DIM),
        Span::from(format!("{:<10} ", e.task)),
        Span::from(format!("{:<13} ", e.what)).fg(color),
        Span::from(e.detail.clone()),
    ])
}

fn recent(f: &mut Frame, app: &App, area: Rect) {
    let n = area.height.saturating_sub(2) as usize;
    let ev = &app.world.events;
    let lines: Vec<Line> = ev.iter().skip(ev.len().saturating_sub(n)).map(event_line).collect();
    f.render_widget(Paragraph::new(lines).block(panel("latest events")), area);
}

const SPIN: [&str; 4] = ["◐", "◓", "◑", "◒"];

fn spin(app: &App) -> &'static str {
    let n = if app.motion { app.frame / 2 % 4 } else { 0 };
    if app.ascii {
        ["|", "/", "-", "\\"][n]
    } else {
        SPIN[n]
    }
}

/// For small terminals: one line for each agent, the same facts, no stage.
fn compact(f: &mut Frame, app: &mut App, body: Rect) {
    let mut body = body;
    if let Some(now) = app.now() {
        // the crew stays when there is room for both
        let crew = if body.height >= 18 { app.members.len() as u16 } else { 0 };
        let most = if now.field { body.height - crew } else { 11.min(body.height - crew) };
        let [rest, place] = Layout::vertical([Constraint::Fill(1), Constraint::Length(most)]).areas(body);
        panels::now(f, app, place);
        body = rest;
    }
    let lines = app.members.len() as u16;
    let [list, rest] = Layout::vertical([Constraint::Length(lines), Constraint::Fill(1)]).areas(body);
    // when they do not all fit, what is working or needs a person comes first
    let mut order: Vec<usize> = (0..app.members.len()).collect();
    if lines > list.height {
        order.sort_by_key(|n| matches!(app.members[*n].mood, Mood::Idle | Mood::Off));
    }
    for (row, n) in order.into_iter().enumerate().take(list.height as usize) {
        let m = &app.members[n];
        let area = Rect::new(list.x, list.y + row as u16, list.width, 1);
        let busy = matches!(m.mood, Mood::Work | Mood::Think | Mood::Check);
        let mark = match m.mood {
            _ if busy && app.motion => spin(app),
            Mood::Alert => "!",
            _ if busy => "*",
            _ => "·",
        };
        let line = Line::from(vec![
            Span::from(format!(" {mark} ")).fg(mood_color(m.mood)),
            Span::from(format!("{:<12.12} ", if m.kind == Kind::Pe { "PE" } else { &m.title })).fg(hue(m.kind)).bold(),
            Span::from(format!("{:<9} ", m.mood.word())).fg(mood_color(m.mood)),
            Span::from(format!("{:<10.10} ", short(&m.model))).fg(DIM),
            Span::from(m.doing.clone()),
        ]);
        f.render_widget(if app.agent == n { line.reversed() } else { line }, area);
        app.hits.push((area, Hit::Agent(n)));
    }
    if rest.height >= 6 {
        let [a, b] = Layout::vertical([Constraint::Length(6), Constraint::Fill(1)]).areas(rest);
        summary(f, app, a);
        if b.height > 2 {
            recent(f, app, b);
        }
    }
}

// ---- agents
pub fn header_row(names: &[&'static str]) -> Row<'static> {
    Row::new(names.iter().map(|n| Cell::from(*n)).collect::<Vec<_>>()).style(Style::new().fg(DIM).add_modifier(Modifier::BOLD))
}

/// Clickable rows of a table with a border and a header, `first` being the first one shown.
pub fn rows_hit(app: &mut App, area: Rect, first: usize, len: usize, hit: fn(usize) -> Hit) {
    for n in 0..(area.height.saturating_sub(3) as usize).min(len.saturating_sub(first)) {
        app.hits.push((Rect::new(area.x, area.y + 2 + n as u16, area.width, 1), hit(first + n)));
    }
}

pub fn window(selected: usize, height: u16) -> usize {
    (selected + 1).saturating_sub(height.saturating_sub(3).max(1) as usize)
}

fn agents(f: &mut Frame, app: &mut App, body: Rect) {
    let [list, detail] = Layout::vertical([Constraint::Length((app.members.len() as u16 + 3).min(body.height * 3 / 5)), Constraint::Fill(1)]).areas(body);
    let first = window(app.agent, list.height);
    let w = &app.world;
    let rows = app.members.iter().enumerate().skip(first).map(|(n, m)| {
        let (s, u) = (w.sessions.get(&m.session), w.sample.units.get(&m.unit));
        let row = Row::new(vec![
            Cell::from(m.title.clone()).style(Style::new().fg(hue(m.kind)).bold()),
            Cell::from(m.mood.word()).style(Style::new().fg(mood_color(m.mood))),
            Cell::from(format!("{}/{}", m.provider, short(&m.model))),
            Cell::from(context(w, m)),
            Cell::from(or_dash(s.filter(|s| s.counted), |s| count(s.total.output))),
            Cell::from(or_dash(u, |u| format!("{:.0}", u.mib))),
            Cell::from(or_dash(u.and_then(|u| u.cpu), |c| format!("{c:.0}"))),
            Cell::from(m.doing.clone()),
        ]);
        if n == app.agent {
            row.reversed()
        } else {
            row
        }
    });
    let widths = [18, 10, 24, 12, 8, 6, 5].map(Constraint::Length).into_iter().chain([Constraint::Fill(1)]);
    let title = if app.extra > 0 { format!("agents (+{} task(s) not on stage)", app.extra) } else { "agents".into() };
    f.render_widget(
        Table::new(rows, widths).header(header_row(&["agent", "state", "provider/model", "context", "out tok", "MiB", "CPU%", "doing"])).block(panel(&title)),
        list,
    );
    let Some(m) = app.members.get(app.agent) else { return };
    let block = panel(&m.title);
    let inner = block.inner(detail);
    f.render_widget(block, detail);
    let [art, text] = Layout::horizontal([Constraint::Length(if inner.width > 60 { sprites::WIDTH + 2 } else { 0 }), Constraint::Fill(1)]).areas(inner);
    f.render_widget(Paragraph::new(sprites::sprite(m.kind, m.mood, if app.motion { app.frame } else { 0 }).map(|l| Line::from(l).fg(hue(m.kind))).to_vec()), art);
    let s = w.sessions.get(&m.session);
    let alive = w.sample.alive.get(&m.unit);
    let mut lines = vec![
        field("doing", m.doing.clone()),
        field("provider", m.provider.clone()),
        field("model", format!("{} ({})", if m.model.is_empty() { "N/A" } else { &m.model }, m.model_note)),
        field(
            "process",
            match alive {
                None => "N/A".into(),
                Some(0) => "none".into(),
                Some(1) => "alive".into(),
                Some(n) => format!("{n} (duplicated)"),
            },
        ),
        field("session", if m.session.is_empty() { "N/A".into() } else { m.session.clone() }),
        field(
            "context",
            s.map_or("N/A".into(), |s| {
                format!(
                    "{} tokens in the last prompt; window {}; {} used, as the CLI reports it",
                    or_dash(s.context, count),
                    or_dash(s.window, count),
                    or_dash(s.context_percent, |p| format!("{p:.0}%"))
                )
            }),
        ),
        field(
            "tokens",
            s.filter(|s| s.counted).map_or("N/A".into(), |s| {
                format!(
                    "in {}  out {}  cache read {}  cache write {}  in {} responses",
                    count(s.total.input),
                    count(s.total.output),
                    count(s.total.cache_read),
                    count(s.total.cache_write),
                    s.responses
                )
            }),
        ),
        field("tools", s.map_or("N/A".into(), |s| s.tools.iter().map(|(n, c)| format!("{n} {c}")).collect::<Vec<_>>().join("  "))),
    ];
    if let Some(t) = m.unit.strip_prefix("w-").and_then(|id| w.task(id)) {
        lines.push(field("task", t.prompt.clone()));
        lines.push(field("attempts", format!("{} execution(s), {} refusal(s), {} review round(s), {} crash(es)", t.executions, t.refusals, t.rounds, t.crashes)));
    }
    f.render_widget(Paragraph::new(lines).wrap(Wrap { trim: false }), text);
    let len = app.members.len();
    rows_hit(app, list, first, len, Hit::Agent);
}

// ---- tasks
fn tasks(f: &mut Frame, app: &mut App, body: Rect) {
    let len = app.world.tasks.len();
    if len == 0 {
        f.render_widget(Paragraph::new("no task recorded in this project").fg(DIM).block(panel("tasks")), body);
        return;
    }
    let [list, detail] = Layout::vertical([Constraint::Fill(1), Constraint::Length(12.min(body.height / 2))]).areas(body);
    let first = window(app.task, list.height);
    let w = &app.world;
    let rows = w.tasks.iter().enumerate().skip(first).map(|(n, t)| {
        let state = |s: &str| Cell::from(if s.is_empty() { "none".to_string() } else { s.to_string() }).style(Style::new().fg(state_color(s)));
        let took = t.first_started.map(|s| span(t.done_at.unwrap_or(w.now) - s));
        let note = if !t.attention.is_empty() {
            t.attention.clone()
        } else if w.next.contains(&t.item.id) {
            "ready to start".into()
        } else if t.waiting.is_empty() {
            t.prompt.clone()
        } else {
            t.waiting.clone()
        };
        let row = Row::new(vec![
            Cell::from(t.item.id.clone()).bold(),
            state(&t.item.task),
            state(&t.item.delivery),
            state(&t.review),
            Cell::from(or_dash(took, |s| s)),
            Cell::from(if t.item.deps.is_empty() { "none".into() } else { clean(&t.item.deps.join(",")) }),
            Cell::from(note),
        ]);
        if n == app.task {
            row.reversed()
        } else {
            row
        }
    });
    let widths = [12, 10, 11, 18, 8, 14].map(Constraint::Length).into_iter().chain([Constraint::Fill(1)]);
    let (done, total) = w.progress();
    f.render_widget(
        Table::new(rows, widths)
            .header(header_row(&["task", "state", "delivery", "review", "time", "depends on", "now"]))
            .block(panel(&format!("tasks: {done} of {total} integrated"))),
        list,
    );
    let t = &w.tasks[app.task];
    let mut gates = vec![Span::from(format!("{:<13}", "gates")).fg(DIM)];
    gates.extend(t.gates.iter().map(|(g, s)| Span::from(format!("{g}:{s} ")).fg(state_color(s))));
    let lines = vec![
        Line::from(gates),
        field("tests", or_dash(t.tests, |n| format!("{n} executed by the controller on the candidate"))),
        field("model", if t.model.is_empty() { "N/A".into() } else { format!("{} ({})", t.model, t.model_why) }),
        field("attempts", format!("{} execution(s), {} refusal(s), {} review round(s), {} crash(es)", t.executions, t.refusals, t.rounds, t.crashes)),
        field("attention", if t.attention.is_empty() { "none".into() } else { t.attention.clone() }),
        field("review", if t.review_note.is_empty() { "none".into() } else { t.review_note.clone() }),
        field("summary", if t.summary.is_empty() { "N/A".into() } else { t.summary.clone() }),
        field("scope", clean(&t.item.scope.join(" "))),
        field("what", t.prompt.clone()),
    ];
    f.render_widget(Paragraph::new(lines).wrap(Wrap { trim: false }).block(panel(&t.item.id)), detail);
    rows_hit(app, list, first, len, Hit::Task);
}

// ---- usage
/// The plans first: how much of each is used, what is left and when it renews; then the tokens, and what this computer gives.
fn usage(f: &mut Frame, app: &App, body: Rect) {
    let w = &app.world;
    let none = serde_json::Value::Null;
    let known = crate::control::list(app.setup.as_ref().unwrap_or(&none), "providers");
    let limits = plans(w);
    let mut who: Vec<(String, String, String)> = known
        .iter()
        .filter(|p| p["state"] != "Not installed")
        .map(|p| ["id", "state", "plan"].map(|k| dte_core::json::text(p, k)))
        .map(|[id, state, plan]| (id, state, plan))
        .collect();
    for l in &limits {
        if !who.iter().any(|p| p.0 == l.provider) {
            who.push((l.provider.clone(), String::new(), String::new()));
        }
    }
    let na = |t: &str| if t.is_empty() { "N/A".to_string() } else { t.to_string() };
    let mut rows = vec![];
    for (id, state, plan) in &who {
        let paused = w.down.iter().find(|d| d.0 == *id);
        let state = paused.map_or(na(state), |d| format!("Paused{}", d.2.map_or(String::new(), |u| format!(" {}", span(u - w.now)))));
        let color = if paused.is_some() || state == "Unavailable" { Color::Red } else { Color::Reset };
        let mine: Vec<_> = limits.iter().filter(|l| l.provider == *id).collect();
        let first = |n: usize, t: &str| if n == 0 { t.to_string() } else { String::new() };
        if mine.is_empty() {
            rows.push(
                Row::new([id.clone(), state.clone(), na(plan), "N/A".into(), String::new(), "N/A".into(), "N/A".into(), "N/A".into(), "N/A".into()])
                    .style(Style::new().fg(color)),
            );
        }
        for (n, l) in mine.into_iter().enumerate() {
            let filled = (l.used_percent.clamp(0.0, 100.0) / 5.0).round() as usize;
            let hue = match l.used_percent {
                p if p >= 90.0 => Color::Red,
                p if p >= 70.0 => Color::Yellow,
                _ => Color::Green,
            };
            rows.push(Row::new(vec![
                Cell::from(first(n, id)),
                Cell::from(first(n, &state)).style(Style::new().fg(color)),
                Cell::from(first(n, &na(plan))),
                Cell::from(l.name.clone()),
                Cell::from(format!("{}{}", "█".repeat(filled), "░".repeat(20 - filled))).style(Style::new().fg(hue)),
                Cell::from(format!("{:.0}%", l.used_percent)),
                Cell::from(format!("{:.0}%", (100.0 - l.used_percent).max(0.0))),
                Cell::from(or_dash(l.resets_at, |r| format!("in {}", span(r - w.now)))),
                Cell::from(format!("{} ago, {}", span(w.now - l.at), l.source)),
            ]));
        }
    }
    let [top, tokens, middle, bottom] =
        Layout::vertical([Constraint::Length(rows.len().max(1) as u16 + 3), Constraint::Length(5), Constraint::Min(4), Constraint::Length(4)]).areas(body);
    if rows.is_empty() {
        f.render_widget(Paragraph::new("N/A: no provider said how much of its plan is used").fg(DIM).block(panel("your plans")), top);
    } else {
        let widths = [10, 15, 6, 14, 21, 6, 6, 12].map(Constraint::Length).into_iter().chain([Constraint::Fill(1)]);
        f.render_widget(
            Table::new(rows, widths)
                .header(header_row(&["provider", "state", "plan", "limit", "used", "", "left", "renews", "told"]))
                .block(panel("your plans, as each provider tells it")),
            top,
        );
    }
    let block = panel("Claude's tokens in this project, counted by DTE");
    let inner = block.inner(tokens);
    f.render_widget(block, tokens);
    let rows: [Rect; 3] = Layout::vertical([Constraint::Length(1); 3]).areas(inner);
    match &w.api {
        None => f.render_widget(Line::from("N/A: no request recorded").fg(DIM), rows[0]),
        Some(a) => {
            let capped = |f: &mut Frame, at: Rect, what: String, used: u64, cap: Option<u64>| match cap {
                Some(c) => {
                    let part = used as f64 / c as f64;
                    let color = if part >= 1.0 {
                        Color::Red
                    } else if part >= 0.8 {
                        Color::Yellow
                    } else {
                        Color::Green
                    };
                    bar(f, at, format!("{what} of the {} this project allows itself", count(c)), part, color)
                }
                None => f.render_widget(Line::from(what), at),
            };
            capped(f, rows[0], format!("{} requests", a.requests), a.requests, w.caps.0);
            capped(f, rows[1], format!("{} tokens", count(a.tokens)), a.tokens, w.caps.1);
            let [input, output, read, write] = [a.input, a.output, a.cache_read, a.cache_write].map(|n| or_dash(n, count));
            f.render_widget(Line::from(format!("input {input}  output {output}  cache read {read}  cache write {write}")).fg(DIM), rows[2]);
        }
    }
    let mut by: Vec<(String, dte_core::usage::Usage, usize, Option<f64>, bool)> = vec![];
    for s in w.sessions.values() {
        let name = format!("{}/{}", s.provider, if s.model.is_empty() { "N/A" } else { &s.model });
        let at = by.iter().position(|b| b.0 == name).unwrap_or_else(|| {
            by.push((name, Default::default(), 0, None, false));
            by.len() - 1
        });
        let b = &mut by[at];
        b.1.input += s.total.input;
        b.1.output += s.total.output;
        b.1.cache_read += s.total.cache_read;
        b.1.cache_write += s.total.cache_write;
        b.2 += 1;
        b.3 = s.context_percent.map(|p| b.3.unwrap_or(0.0).max(p)).or(b.3);
        b.4 |= s.counted;
    }
    by.sort_by(|a, b| b.1.output.cmp(&a.1.output).then(a.0.cmp(&b.0)));
    let rows = by.into_iter().map(|(m, u, n, context, counted)| {
        let told = |n: u64| or_dash(counted.then_some(n), count);
        Row::new([m, n.to_string(), told(u.input), told(u.output), told(u.cache_read), told(u.cache_write), or_dash(context, |p| format!("{p:.0}%"))])
    });
    let widths = [34, 9, 10, 10, 12, 12, 16].map(Constraint::Length);
    f.render_widget(
        Table::new(rows, widths)
            .header(header_row(&["model", "sessions", "input", "output", "cache read", "cache write", "fullest context"]))
            .block(panel("tokens and context by model, from the sessions' own records")),
        middle,
    );
    let r = w.host.readings;
    let team = w.sample.groups.get("agents");
    let lines = vec![
        field(
            "RAM",
            format!(
                "agents {}; {} of {} MiB of this computer free",
                or_dash(team, |u| format!("{:.0} MiB", u.mib)),
                or_dash(r.available_mib, |n| n.to_string()),
                or_dash(w.host.total_mib, |n| n.to_string())
            ),
        ),
        field(
            "CPU",
            format!(
                "agents {}; load {}",
                or_dash(team.and_then(|u| u.cpu), |c| format!("{c:.0}%")),
                or_dash(r.load, |l| format!("{l:.2} per CPU, {} CPUs", w.host.cpus))
            ),
        ),
    ];
    f.render_widget(Paragraph::new(lines).block(panel("this computer")), bottom);
}

// ---- research
fn research(f: &mut Frame, app: &App, body: Rect) {
    let w = &app.world;
    let mut lines = vec![];
    match w.mission.as_ref().filter(|m| m.kind == "research") {
        Some(m) => {
            lines.extend([
                field("question", m.text.clone()),
                field("phase", m.phase.clone()),
                field("decision", if m.decision.is_empty() { "none yet".into() } else { format!("{}: {}", m.decision, m.note) }),
                Line::default(),
            ]);
            for c in &m.claims {
                lines.push(Line::from(vec![
                    Span::from(format!("{:<8} ", c.id)).bold(),
                    Span::from(format!("{:<11} ", c.state)).fg(state_color(&c.state)),
                    Span::from(format!("{:<7} ", c.confidence)).fg(DIM),
                    Span::from(c.claim.clone()),
                ]));
            }
            if m.claims.is_empty() {
                lines.push(Line::from("claims appear here when the CTO decides on them").fg(DIM));
            }
            lines.push(Line::default());
            lines.push(Line::from("VERIFIED: its quotes and experiments were checked by the controller; whether they prove the claim is a judgement.").fg(DIM));
        }
        None => lines.push(Line::from("the current mission is not research: `dte research \"question\"` starts one").fg(DIM)),
    }
    if let Some(m) = &w.mission {
        lines.extend([Line::default(), Line::from("earlier missions").bold()]);
        lines.extend(m.history.iter().rev().map(|(id, phase, text)| {
            Line::from(vec![Span::from(format!("{id:<5} ")).bold(), Span::from(format!("{phase:<9} ")).fg(state_color(phase)), Span::from(text.clone())])
        }));
        if m.history.is_empty() {
            lines.push(Line::from("none").fg(DIM));
        }
    }
    lines.extend([Line::default(), field("memory", or_dash(w.lessons, |n| format!("{n} lesson(s) recorded: `dte memory list`")))]);
    f.render_widget(Paragraph::new(lines).wrap(Wrap { trim: false }).block(panel("research and memory")), body);
}

// ---- metrics
fn metrics(f: &mut Frame, app: &App, body: Rect) {
    let w = &app.world;
    let [left, right] = Layout::horizontal([Constraint::Fill(1); 2]).areas(body);
    let [quality, machine] = Layout::vertical([Constraint::Length(12), Constraint::Fill(1)]).areas(left);
    let [cpu, ram] = Layout::vertical([Constraint::Fill(1); 2]).areas(right);
    let done: Vec<_> = w.tasks.iter().filter(|t| t.item.delivery == "INTEGRATED").collect();
    let clean = done.iter().filter(|t| t.refusals == 0 && t.rounds == 0).count();
    let mut times: Vec<f64> = done.iter().filter_map(|t| Some(t.done_at? - t.first_started?)).collect();
    times.sort_by(f64::total_cmp);
    let median = (!times.is_empty()).then(|| (times[(times.len() - 1) / 2] + times[times.len() / 2]) / 2.0);
    let sum = |get: fn(&dte_core::world::Task) -> u64| w.tasks.iter().map(get).sum::<u64>().to_string();
    let lines = vec![
        field("integrated", format!("{} of {} task(s)", done.len(), w.tasks.len())),
        field("first pass", if done.is_empty() { "N/A".into() } else { format!("{clean} of {}, by the ledger's counters", done.len()) }),
        field("median time", or_dash(median, |m| format!("{} from start to done (n={})", span(m), times.len()))),
        field("refusals", sum(|t| t.refusals)),
        field("review rounds", sum(|t| t.rounds)),
        field("crashes", sum(|t| t.crashes)),
        field("workers", format!("{} at work, ceiling {}", w.tasks.iter().filter(|t| t.item.working()).count(), w.ceiling)),
        field(
            "next worker",
            match admission::admit(w.tasks.iter().filter(|t| t.item.working()).count(), w.ceiling, w.host.readings, admission::PER_WORKER_MIB, false) {
                Ok(()) => "the machine and the ceiling allow it".into(),
                Err(why) => why,
            },
        ),
        Line::from("full figures and their definitions: dte insights").fg(DIM),
    ];
    f.render_widget(Paragraph::new(lines).block(panel("engineering")), quality);
    let r = w.host.readings;
    let mut lines = vec![
        field("host memory", format!("{} of {} MiB available", or_dash(r.available_mib, |n| n.to_string()), or_dash(w.host.total_mib, |n| n.to_string()))),
        field("pressure", or_dash(r.pressure, |p| format!("{p:.1}% (PSI, 10 s)"))),
        field("load", or_dash(r.load, |l| format!("{l:.2} per CPU, {} CPUs", w.host.cpus))),
        Line::default(),
    ];
    for g in dte_core::procs::GROUPS {
        lines.push(field(
            g,
            or_dash(w.sample.groups.get(g), |u| format!("{:>3} proc  {:>6.0} MiB  {:>5} CPU", u.processes, u.mib, or_dash(u.cpu, |c| format!("{c:.0}%")))),
        ));
    }
    f.render_widget(Paragraph::new(lines).block(panel("machine")), machine);
    let last = app.history.back();
    for (area, name, value, data) in [
        (cpu, "CPU, percent of one core", or_dash(last, |h| format!("{:.0}%", h.0)), app.history.iter().map(|h| h.0 as u64).collect::<Vec<_>>()),
        (ram, "memory, MiB (PSS)", or_dash(last, |h| format!("{:.0}", h.1)), app.history.iter().map(|h| h.1 as u64).collect()),
    ] {
        let block = panel(&format!("{name}: {value}, since this screen opened"));
        let skip = data.len().saturating_sub(block.inner(area).width as usize);
        f.render_widget(Sparkline::default().data(&data[skip..]).style(Style::new().fg(ACCENT)).block(block), area);
    }
}

// ---- logs
fn logs(f: &mut Frame, app: &App, body: Rect) {
    let (n, len) = (body.height.saturating_sub(2) as usize, app.world.events.len());
    let end = len.saturating_sub(app.scroll).max(n.min(len));
    let lines: Vec<Line> = app.world.events.iter().skip(end.saturating_sub(n)).take(n).map(event_line).collect();
    let title = if app.scroll > 0 { format!("events: {} newer below (end key)", len - end) } else { "events, newest at the bottom".into() };
    f.render_widget(Paragraph::new(lines).block(panel(&title)), body);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::demo;
    use ratatui::backend::TestBackend;
    use ratatui::Terminal;

    fn screen(app: &mut App, w: u16, h: u16) -> String {
        let mut t = Terminal::new(TestBackend::new(w, h)).unwrap();
        t.draw(|f| draw(f, app)).unwrap();
        t.backend().to_string()
    }

    #[test]
    fn the_same_window_from_two_sources_is_one_figure_the_latest() {
        let mut w = demo::world(20.0, 1e9);
        let like = w.limits[0].clone();
        w.limits = [("5h", 28.0, 10.0), ("tokens", 3.0, 10.0), ("five hour", 31.0, 20.0), ("seven day", 17.0, 5.0)]
            .map(|(name, used_percent, at)| dte_core::sessions::Limit { name: name.into(), used_percent, at, ..like.clone() })
            .to_vec();
        assert_eq!(limits_line(&w), "claude 5h 31%  claude tokens 3%  claude weekly 17%");
    }

    #[test]
    fn every_screen_draws_at_every_size_and_says_it_is_a_demo() {
        for second in (0..64).step_by(5) {
            let mut app = App::new(demo::world(second as f64, 1e6));
            app.setup = Some(crate::control::simulated());
            for tab in 0..TABS.len() {
                app.show(tab);
                for (w, h) in [(1, 1), (20, 5), (36, 8), (60, 15), (80, 24), (99, 40), (120, 34), (240, 70)] {
                    app.frame += 7;
                    let s = screen(&mut app, w, h);
                    assert!(w < 36 || s.contains("DEMO"), "{s}");
                    assert!(app.hits.iter().all(|(r, _)| r.right() <= w && r.bottom() <= h));
                }
            }
        }
    }

    #[test]
    fn every_window_draws_at_every_size() {
        use crate::control::{simulated, Job, Modal, Purpose};
        use crate::editor::Editor;
        for n in 0..6 {
            for (w, h) in [(1, 1), (36, 8), (60, 15), (130, 40)] {
                let mut app = App::new(demo::world(20.0, 1e6));
                app.setup = Some(simulated());
                app.drafts[0].paste(&"word ".repeat(2000));
                let line = Editor::default();
                app.modal = Some(match n {
                    0 => Modal::Compose(Purpose::Mission),
                    1 => Modal::Menu { title: "m".into(), items: (0..60).map(|i| (format!("item {i}"), crate::control::Do::Refresh)).collect(), at: 59, find: None },
                    2 => Modal::Confirm { text: "sure".into(), what: crate::control::Do::Job(Job::default()) },
                    3 => Modal::Ask { text: "what".into(), job: None, line },
                    4 => Modal::Output { title: "o".into(), text: "line\n".repeat(100), scroll: 999, again: None, at: None },
                    _ => Modal::Review { at: 0 },
                });
                let s = screen(&mut app, w, h);
                assert!(n != 1 || w < 36 || s.contains("> item 59"), "{s}");
            }
        }
    }

    #[test]
    fn an_empty_project_draws_and_claims_nothing() {
        let mut app = App::new(World::default());
        for tab in 0..TABS.len() {
            app.show(tab);
            let s = screen(&mut app, 120, 40);
            assert!(!s.contains("DEMO") && !s.contains("NaN") && !s.contains("$0"), "{s}");
        }
    }

    #[test]
    fn ascii_is_only_ascii_and_without_motion_nothing_moves() {
        let mut app = App::new(demo::world(20.0, 1e6));
        (app.ascii, app.motion) = (true, false);
        for tab in 0..TABS.len() {
            app.show(tab);
            let before = screen(&mut app, 130, 40);
            app.frame += 13;
            assert_eq!(before, screen(&mut app, 130, 40));
            assert!(before.is_ascii(), "{before}");
            assert!(!before.replace("? help", "").replace("? press", "").contains('?'), "{before}");
        }
        app.motion = true;
        app.show(0);
        let before = screen(&mut app, 130, 40);
        app.frame += 5;
        assert_ne!(before, screen(&mut app, 130, 40));
    }

    #[test]
    fn a_click_selects_the_card_and_a_second_one_opens_it() {
        use ratatui::crossterm::event::{KeyModifiers, MouseButton, MouseEvent, MouseEventKind};
        let mut app = App::new(demo::world(20.0, 1e6));
        screen(&mut app, 130, 40);
        let (r, _) = *app.hits.iter().find(|(_, h)| *h == Hit::Agent(1)).unwrap();
        let click = MouseEvent { kind: MouseEventKind::Down(MouseButton::Left), column: r.x + 1, row: r.y + 1, modifiers: KeyModifiers::NONE };
        app.mouse(click);
        assert_eq!((app.agent, app.tab), (1, 0));
        app.mouse(click);
        assert_eq!(app.tab, 1);
    }
}
