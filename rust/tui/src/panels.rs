//! The Team and Setup screens, and the windows that open over any screen.
use crate::app::{App, Hit, SETUP, TEAM};
use crate::control::{list, named, Modal, Purpose};
use crate::editor::wrapped;
use crate::view::{field, header_row, panel, rows_hit, window, ACCENT, DIM};
use dte_core::json::{text, Value};
use ratatui::layout::{Constraint, Layout, Rect};
use ratatui::style::{Color, Style, Stylize};
use ratatui::text::{Line, Span};
use ratatui::widgets::{Cell, Clear, Paragraph, Row, Table, Wrap};
use ratatui::Frame;

fn nothing(f: &mut Frame, app: &App, body: Rect) {
    let said = if app.repo.is_some() { "reading ..." } else { "N/A: open this with `dte tui` in the project" };
    f.render_widget(Paragraph::new(said).fg(DIM).block(panel(if app.tab == TEAM { "team" } else { "setup" })), body);
}

fn yes(v: &Value) -> &'static str {
    match v.as_bool() {
        Some(true) => "yes",
        Some(false) => "no",
        None => "N/A",
    }
}

pub fn team(f: &mut Frame, app: &mut App, body: Rect) {
    let Some(s) = app.setup.clone() else { return nothing(f, app, body) };
    let (roles, providers) = (list(&s, "roles"), list(&s, "providers"));
    let [a, b, c] = Layout::vertical([Constraint::Length(roles.len() as u16 + 3), Constraint::Min(4), Constraint::Length(4)]).areas(body);
    let unset = s["team"].as_object().is_none_or(|t| t.is_empty());
    let rows = roles.iter().enumerate().map(|(n, r)| {
        let role = r.as_str().unwrap_or("");
        let seat = &s["team"][role];
        let then: Vec<String> = list(seat, "fallback").iter().map(named).collect();
        let row = Row::new(vec![
            Cell::from(role.to_lowercase().replace('_', " ")).bold(),
            Cell::from(if unset { "claude".into() } else { named(seat) }),
            Cell::from(if then.is_empty() { "none".into() } else { then.join(", then ") }),
        ]);
        if n == app.row {
            row.reversed()
        } else {
            row
        }
    });
    let title = if unset { "team: Claude in every role (enter changes one; x has the presets)" } else { "team (enter changes a role; x has the presets)" };
    f.render_widget(
        Table::new(rows, [Constraint::Length(20), Constraint::Length(34), Constraint::Fill(1)])
            .header(header_row(&["role", "provider and model", "substitutes, in order"]))
            .block(panel(title)),
        a,
    );
    rows_hit(app, a, 0, roles.len(), Hit::Row);
    let chosen = app.row.checked_sub(roles.len());
    let first = window(chosen.unwrap_or(0), b.height);
    let rows = providers.iter().enumerate().skip(first).map(|(n, p)| {
        let ready = p["ready"] == true;
        let row = Row::new(vec![
            Cell::from(text(p, "label")).bold(),
            Cell::from(if ready { "ready" } else { "not ready" }).style(Style::new().fg(if ready { Color::Green } else { Color::Yellow })),
            Cell::from(yes(&p["signed_in"])),
            Cell::from(yes(&p["authorized"])),
            Cell::from(if text(p, "protection") == "brokered" { "hidden" } else { "visible" }),
            Cell::from(text(p, "evidence")),
            Cell::from(text(p, "spending")),
            Cell::from(text(p, "why")),
        ]);
        if Some(n) == chosen {
            row.reversed()
        } else {
            row
        }
    });
    let widths = [14, 10, 10, 8, 15, 10, 27].map(Constraint::Length).into_iter().chain([Constraint::Fill(1)]);
    f.render_widget(
        Table::new(rows, widths).header(header_row(&["provider", "state", "signed in", "allowed", "login to agent", "tested", "cost", ""])).block(panel("providers")),
        b,
    );
    rows_hit(app, b, first, providers.len(), Hit::Row);
    // the second table's rows come after the roles
    for (r, hit) in &mut app.hits {
        if let Hit::Row(n) = hit {
            if r.y > b.y {
                *n += roles.len();
            }
        }
    }
    let about = match chosen.and_then(|n| providers.get(n)) {
        Some(p) if !text(p, "attended").is_empty() => text(p, "attended"),
        Some(p) if text(p, "evidence") == "simulated" => "simulated: DTE was tested with a stand-in for this provider, not yet with the real one".into(),
        Some(_) => "tested with the real provider".into(),
        None => "DevOps, QA, Security and Release may look and advise; their gates are always the tests the controller runs itself.".into(),
    };
    let cost = chosen.and_then(|n| providers.get(n)).map(|p| text(p, "spending")).filter(|c| !c.is_empty());
    let about = cost.map_or(about.clone(), |c| format!("cost: {c}. {about}"));
    f.render_widget(Paragraph::new(about).fg(DIM).wrap(Wrap { trim: true }).block(panel("note")), c);
}

pub fn setup(f: &mut Frame, app: &mut App, body: Rect) {
    let Some(s) = app.setup.clone() else { return nothing(f, app, body) };
    let steps = list(&s, "steps");
    let [a, b] = Layout::vertical([Constraint::Length(steps.len() as u16 + 3), Constraint::Fill(1)]).areas(body);
    let rows = steps.iter().enumerate().map(|(n, step)| {
        let (mark, color) = match step["state"].as_str() {
            Some("done") => ("ok", Color::Green),
            Some("todo") => ("->", Color::Yellow),
            _ => ("  ", DIM),
        };
        let row = Row::new(vec![Cell::from(mark).style(Style::new().fg(color).bold()), Cell::from(text(step, "title")).bold(), Cell::from(text(step, "detail"))]);
        if n == app.row {
            row.reversed()
        } else {
            row
        }
    });
    let title = if s["ready"] == true { "setup: ready for a mission" } else { "setup: enter settles the selected step" };
    f.render_widget(
        Table::new(rows, [Constraint::Length(3), Constraint::Length(16), Constraint::Fill(1)]).header(header_row(&["", "step", "now"])).block(panel(title)),
        a,
    );
    rows_hit(app, a, 0, steps.len(), Hit::Row);
    let step = steps.get(app.row).unwrap_or(&Value::Null);
    let mut lines = vec![field("folder", text(&s, "repo")), field("step", text(step, "title")), field("now", text(step, "detail"))];
    lines.extend(list(step, "actions").iter().map(|a| field("enter", text(a, "label"))));
    lines.push(Line::default());
    lines.push(
        Line::from(if s["ready"] == true {
            "n writes a mission. Long texts can be pasted whole."
        } else {
            "The steps go from top to bottom. n already lets you write the mission; it is kept until you can send it."
        })
        .fg(DIM),
    );
    f.render_widget(Paragraph::new(lines).wrap(Wrap { trim: false }).block(panel("details")), b);
}

pub fn modal(f: &mut Frame, app: &mut App, body: Rect) {
    let questions = app.world.mission.as_ref().map(|m| m.questions.clone()).unwrap_or_default();
    let limit = app.setup.as_ref().and_then(|s| s["max_text"].as_u64());
    let Some(modal) = &mut app.modal else { return };
    let boxed = |f: &mut Frame, w: u16, h: u16, title: &str| {
        let area = body.centered(Constraint::Max(w), Constraint::Max(h));
        let block = panel(title).border_style(Style::new().fg(ACCENT));
        let inner = block.inner(area);
        f.render_widget(Clear, area);
        f.render_widget(block, area);
        inner
    };
    match modal {
        Modal::Compose(purpose) => {
            let (title, asked, color) = match purpose {
                Purpose::Mission => ("new mission", "What should exist when it is done, in your own words. Paste as much as you need.".to_string(), DIM),
                Purpose::Research => ("research question", "A technical question: checked evidence and a recommendation, no product code.".into(), DIM),
                Purpose::Answer => ("the CTO asks", questions.iter().map(|q| format!("? {q}")).collect::<Vec<_>>().join("\n"), Color::Yellow),
            };
            let inner = boxed(f, 110, body.height, title);
            let asked = wrapped(&asked, inner.width);
            let tall = (asked.len() as u16).min(inner.height / 2);
            let head = Paragraph::new(asked.into_iter().map(Line::from).collect::<Vec<_>>()).fg(color);
            let [top, text, foot] = Layout::vertical([Constraint::Length(tall), Constraint::Fill(1), Constraint::Length(1)]).areas(inner);
            f.render_widget(head, top);
            let draft = &mut app.drafts[purpose.draft()];
            let (shown, (x, y)) = draft.view(text.width, text.height);
            f.render_widget(Paragraph::new(shown.into_iter().map(Line::from).collect::<Vec<_>>()), text);
            if text.width > 0 && text.height > 0 {
                f.set_cursor_position((text.x + x.min(text.width - 1), text.y + y.min(text.height - 1)));
            }
            let most = limit.filter(|_| *purpose != Purpose::Answer).map(|n| format!(" of {n}")).unwrap_or_default();
            let keys = if *purpose == Purpose::Answer {
                "ctrl+s send  esc keep for later  ctrl+x erase"
            } else {
                "ctrl+s send  esc keep for later  ctrl+r mission/research  ctrl+x erase"
            };
            let line = if app.notice.is_empty() { format!("{keys}  {}{most} characters", draft.len()) } else { app.notice.clone() };
            f.render_widget(Line::from(line).fg(DIM), foot);
        }
        Modal::Menu { title, items, at } => {
            let inner = boxed(f, 100, items.len() as u16 + 2, title);
            let first = (*at + 1).saturating_sub(inner.height.max(1) as usize);
            let lines: Vec<Line> = (items.iter().enumerate().skip(first))
                .map(|(n, (label, _))| if n == *at { Line::from(format!("> {label}")).reversed() } else { Line::from(format!("  {label}")) })
                .collect();
            f.render_widget(Paragraph::new(lines), inner);
        }
        Modal::Confirm { text, .. } => {
            // a long path is shown whole, and the keys stay in sight
            let said = wrapped(text, body.width.min(110).saturating_sub(4).max(1));
            let inner = boxed(f, 110, said.len() as u16 + 5, "are you sure?");
            app.cut = said.len() as u16 + 2 > inner.height;
            let said = if app.cut { vec!["Too small to show it all: enlarge the window.".to_string()] } else { said };
            let mut lines: Vec<Line> = said.into_iter().map(Line::from).collect();
            let keys = Line::from(vec![Span::from("y").bold(), Span::from(" yes   "), Span::from("n").bold(), Span::from(" no")]);
            lines.extend([Line::default(), keys]);
            f.render_widget(Paragraph::new(lines).wrap(Wrap { trim: true }), inner);
        }
        Modal::Ask { text, line, .. } => {
            let inner = boxed(f, 90, 6, "type it, then enter");
            let [say, at] = Layout::vertical([Constraint::Fill(1), Constraint::Length(1)]).areas(inner);
            f.render_widget(Paragraph::new(text.clone()).fg(DIM).wrap(Wrap { trim: true }), say);
            let (shown, (x, _)) = line.view(at.width, 1);
            f.render_widget(Line::from(shown.into_iter().next().unwrap_or_default()), at);
            if at.width > 0 && at.height > 0 {
                f.set_cursor_position((at.x + x.min(at.width - 1), at.y));
            }
        }
        Modal::Output { title, text, scroll } => {
            let inner = boxed(f, 100, body.height.min(20), title);
            let [say, foot] = Layout::vertical([Constraint::Fill(1), Constraint::Length(1)]).areas(inner);
            let lines = wrapped(text, say.width);
            *scroll = (*scroll).min((lines.len() as u16).saturating_sub(say.height));
            f.render_widget(Paragraph::new(lines.into_iter().map(Line::from).collect::<Vec<_>>()).scroll((*scroll, 0)), say);
            f.render_widget(Line::from("up/down scroll  enter or esc closes").fg(DIM), foot);
        }
    }
}

/// What the person should do next, when something waits for them.
pub fn next(app: &App) -> Option<String> {
    app.repo.as_ref()?;
    let m = app.world.mission.as_ref();
    match m.map_or("", |m| m.phase.as_str()) {
        "WAITING_OWNER" => Some("the CTO needs an answer: press n".into()),
        "BLOCKED" => Some(format!("blocked: {}: press x to continue after fixing it", m.map_or("", |m| m.why.as_str()))),
        "" | "DONE" if app.tab != SETUP && app.setup.as_ref().is_some_and(|s| s["ready"] == false) => Some("something is missing before a mission: press 9".into()),
        "" if app.setup.as_ref().is_some_and(|s| s["ready"] == true) => Some("ready: press n to write a mission".into()),
        _ => None,
    }
}
