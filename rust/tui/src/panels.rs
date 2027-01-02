//! The Team and Setup screens, and the windows that open over any screen.
use crate::app::{App, Hit, TEAM};
use crate::control::{self, list, named, Modal, Purpose};
use crate::crew::{Kind, Mood};
use crate::editor::wrapped;
use crate::sprites;
use crate::view::{field, header_row, panel, rows_hit, window, ACCENT, DIM};
use dte_core::json::{text, Value};
use ratatui::crossterm::event::{KeyCode, KeyEvent, KeyModifiers};
use ratatui::layout::{Constraint, Layout, Margin, Rect};
use ratatui::style::{Color, Modifier, Style, Stylize};
use ratatui::text::{Line, Span};
use ratatui::widgets::{Block, BorderType, Cell, Clear, Paragraph, Row, Table, Wrap};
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
    let crew = control::crew(&s);
    let rows = roles.iter().enumerate().map(|(n, r)| {
        let role = r.as_str().unwrap_or("");
        let seat = &crew[role];
        let then: Vec<String> = list(seat, "fallback").iter().map(named).collect();
        let row = Row::new(vec![
            Cell::from(role.to_lowercase().replace('_', " ")).bold(),
            Cell::from(if seat.is_null() { "not chosen".into() } else { named(seat) }),
            Cell::from(if then.is_empty() { "none".into() } else { then.join(", then ") }),
        ]);
        if n == app.row {
            row.reversed()
        } else {
            row
        }
    });
    let title = match (unset, crew.is_object() && crew != &s["team"]) {
        (true, true) => "team: your default one, used by the next mission",
        (true, _) => "team: not chosen yet, enter chooses it",
        _ => "team",
    };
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
        let color = match p["state"].as_str() {
            Some("Ready") => Color::Green,
            Some("Not installed") => DIM,
            Some("Unavailable") => Color::Red,
            _ => Color::Yellow,
        };
        let used: Vec<String> = list(p, "windows").iter().filter_map(|w| Some(format!("{} {:.0}%", text(w, "name"), w["used_percent"].as_f64()?))).collect();
        let row = Row::new(vec![
            Cell::from(text(p, "label")).bold(),
            Cell::from(text(p, "state")).style(Style::new().fg(color)),
            Cell::from(Some(text(p, "plan")).filter(|t| !t.is_empty()).unwrap_or_else(|| "N/A".into())),
            Cell::from(if used.is_empty() { "N/A".into() } else { used.join(", ") }),
            Cell::from(yes(&p["authorized"])),
            Cell::from(if text(p, "protection") == "brokered" { "hidden" } else { "visible" }),
            Cell::from(text(p, "evidence")),
            Cell::from(text(p, "why")),
        ]);
        if Some(n) == chosen {
            row.reversed()
        } else {
            row
        }
    });
    let widths = [14, 15, 6, 24, 8, 15, 10].map(Constraint::Length).into_iter().chain([Constraint::Fill(1)]);
    f.render_widget(
        Table::new(rows, widths).header(header_row(&["provider", "state", "plan", "plan used", "allowed", "login to agent", "tested", "why"])).block(panel("providers")),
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
    let why = chosen.and_then(|n| providers.get(n)).map(|p| text(p, "why")).filter(|c| !c.is_empty() && *c != about);
    let about = why.map_or(about.clone(), |c| format!("{c}. {about}"));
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
    let title = if s["ready"] == true { "project settings: ready for a mission" } else { "project settings: enter settles the selected step" };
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
        Line::from(if s["ready"] == true { "Every choice can be changed here. n writes a mission." } else { "The steps go from top to bottom. s asks them one by one." })
            .fg(DIM),
    );
    f.render_widget(Paragraph::new(lines).wrap(Wrap { trim: false }).block(panel("details")), b);
}

/// Keys with their names, in one line; a click on one is the key itself.
pub fn keys(f: &mut Frame, app: &mut App, area: Rect, hints: &[(&str, &str, KeyEvent)]) {
    let mut x = area.x + 1;
    for (key, label, press) in hints {
        let wide = (key.len() + label.len() + 1) as u16;
        if x + wide > area.right() {
            break;
        }
        let at = Rect::new(x, area.y, wide, 1);
        f.render_widget(Line::from(vec![Span::from(key.to_string()).fg(ACCENT).bold(), Span::from(format!(" {label}")).fg(DIM)]), at);
        app.hits.push((at, Hit::Key(*press)));
        x += wide + 3;
    }
}

/// The rows a line of buttons takes at this width.
fn rows(labels: &[String], width: u16) -> u16 {
    let (mut rows, mut x) = (1, 0);
    for l in labels {
        let wide = l.chars().count() as u16 + 4;
        if x > 0 && x + wide > width {
            (rows, x) = (rows + 1, 0);
        }
        x += wide + 2;
    }
    rows
}

fn buttons(f: &mut Frame, app: &mut App, area: Rect, labels: &[String], chosen: Option<usize>) {
    let (mut x, mut y) = (area.x, area.y);
    for (n, l) in labels.iter().enumerate() {
        let wide = l.chars().count() as u16 + 4;
        if x > area.x && x + wide > area.right() {
            (x, y) = (area.x, y + 1);
        }
        let at = Rect::new(x, y, wide, 1).intersection(area);
        let style = if chosen == Some(n) { Style::new().fg(ACCENT).add_modifier(Modifier::BOLD | Modifier::REVERSED) } else { Style::new().fg(ACCENT) };
        f.render_widget(Span::styled(format!("[ {l} ]"), style), at);
        app.hits.push((at, Hit::Button(n)));
        x += wide + 2;
    }
}

fn plain(lines: Vec<String>) -> Vec<Line<'static>> {
    lines.into_iter().map(Line::from).collect()
}

/// The middle of the Overview: what to do now, and the mission's own text field when there is none at work.
pub fn now(f: &mut Frame, app: &mut App, area: Rect) {
    let Some(now) = app.now() else { return };
    let area = area.centered_horizontally(Constraint::Max(118));
    let color = if now.urgent && !now.buttons.is_empty() { Color::Yellow } else { ACCENT };
    let block = Block::bordered().border_type(BorderType::Rounded).border_style(Style::new().fg(color)).title(Span::from(format!(" {} ", now.title)).fg(color).bold());
    let inner = block.inner(area).inner(Margin::new(1, 0));
    f.render_widget(Clear, area);
    f.render_widget(block, area);
    let labels: Vec<String> = now.buttons.iter().map(|b| b.0.clone()).collect();
    let under = if labels.is_empty() { 0 } else { rows(&labels, inner.width).min((inner.height / 3).max(1)) };
    let said = wrapped(&now.text, inner.width.max(1));
    if !now.field {
        let [top, foot] = Layout::vertical([Constraint::Fill(1), Constraint::Length(under)]).areas(inner);
        f.render_widget(Paragraph::new(plain(said)), top);
        return buttons(f, app, foot, &labels, (app.tab == 0).then(|| app.focus.max(1) - 1));
    }
    // the text field gives way last
    let spare = inner.height.saturating_sub(under + 3);
    let head = (said.len() as u16).min(spare);
    let [top, text, foot] = Layout::vertical([Constraint::Length(head), Constraint::Fill(1), Constraint::Length(under)]).areas(inner);
    f.render_widget(Paragraph::new(plain(said)).fg(DIM), top);
    let writing = app.focus == 0 && app.modal.is_none() && !app.help;
    let limit = app.setup.as_ref().and_then(|s| s["max_text"].as_u64()).map(|n| format!(" of {n}")).unwrap_or_default();
    let name = if app.kind == Purpose::Research { " technical question: evidence and advice, no code " } else { " your mission " };
    let border = Style::new().fg(if writing { ACCENT } else { DIM });
    let mut edge = Block::bordered().border_type(BorderType::Rounded).border_style(border).title(name);
    if app.drafts[0].len() > 0 {
        edge = edge.title_bottom(Line::from(format!(" {}{limit} characters ", app.drafts[0].len())).right_aligned());
    }
    // without room for its border the field is the text alone
    let field = if text.height >= 3 { edge.inner(text) } else { text };
    if text.height >= 3 {
        f.render_widget(edge, text);
    }
    app.hits.push((text, Hit::Field));
    let (shown, (x, y)) = app.drafts[0].view(field.width, field.height);
    if app.drafts[0].len() == 0 {
        let such = if app.kind == Purpose::Research {
            "For example: which of these two libraries reads our files faster, and why?"
        } else {
            "For example: a command that turns a CSV file into a summary by month, with an error that names the bad line."
        };
        f.render_widget(Paragraph::new(plain(wrapped(such, field.width.max(1)))).fg(DIM), field);
    } else {
        f.render_widget(Paragraph::new(plain(shown)), field);
    }
    if writing && field.width > 0 && field.height > 0 {
        f.set_cursor_position((field.x + x.min(field.width - 1), field.y + y.min(field.height - 1)));
    }
    buttons(f, app, foot, &labels, (app.focus > 0).then(|| app.focus - 1));
}

/// One question at a time: what is asked, why, and the answers.
pub fn guide(f: &mut Frame, app: &mut App, top: Rect, body: Rect) {
    let Some((page, place, total)) = crate::guide::page(app) else { return };
    let filled = (place * 20 / total.max(1)).min(20);
    let bar = format!(" Setup  {}{}  {place} of {total}", "━".repeat(filled), "─".repeat(20 - filled));
    f.render_widget(Line::from(bar).fg(ACCENT), top);
    let [side, main] = Layout::horizontal([Constraint::Length(if body.width >= 100 && body.height >= 16 { 34 } else { 0 }), Constraint::Fill(1)]).areas(body);
    if side.width > 0 {
        let steps = app.setup.as_ref().map(|s| list(s, "steps").to_vec()).unwrap_or_default();
        let named = |s: &&Value| !matches!(text(s, "id").as_str(), "plan" | "budget");
        let mut lines: Vec<Line> = vec![Line::default()];
        let mut mark = |title: String, done: bool, now: bool| {
            let (sign, style) = match (done, now) {
                (_, true) => ("▶", Style::new().fg(ACCENT).bold()),
                (true, _) => ("✓", Style::new().fg(Color::Green)),
                _ => ("·", Style::new().fg(DIM)),
            };
            lines.push(Line::styled(format!("  {sign} {title}"), style));
        };
        for s in steps.iter().filter(named) {
            mark(text(s, "title"), s["state"] == "done", text(s, "id") == page.key);
        }
        lines.push(Line::default());
        let mood = if app.busy.is_some() { Mood::Work } else { Mood::Wait };
        lines.extend(sprites::sprite(Kind::Cto, mood, if app.motion { app.frame } else { 0 }).map(|l| Line::from(format!("          {l}")).yellow()));
        f.render_widget(Paragraph::new(lines).block(panel("getting ready")), side);
    }
    let block =
        panel(&if app.world.project.is_empty() { "welcome".to_string() } else { format!("welcome: {}", app.world.project) }).border_style(Style::new().fg(ACCENT));
    let inner = block.inner(main).inner(Margin::new(2, if main.height >= 16 { 1 } else { 0 }));
    f.render_widget(block, main);
    let width = inner.width.clamp(1, 96);
    let mut head: Vec<Line> = wrapped(&page.ask, width).into_iter().map(|l| Line::from(l).bold()).collect();
    head.extend(wrapped(&page.why, width).into_iter().filter(|_| !page.why.is_empty()).map(|l| Line::from(l).fg(DIM)));
    if !page.now.is_empty() {
        head.push(Line::default());
        head.extend(plain(wrapped(&page.now, width)));
    }
    let about: Vec<Line> = page.choices.get(app.choice).map(|c| c.about.as_str()).filter(|a| !a.is_empty()).map(|a| plain(wrapped(a, width))).unwrap_or_default();
    // the answers are never pushed out: what explains them is cut first
    let count = page.choices.len() as u16;
    let list_h = count.min(inner.height.saturating_sub(2).max(1));
    let head_h = (head.len() as u16 + 1).min(inner.height.saturating_sub(list_h));
    let [say, answers, _, more] = Layout::vertical([Constraint::Length(head_h), Constraint::Length(list_h), Constraint::Length(1), Constraint::Fill(1)]).areas(inner);
    f.render_widget(Paragraph::new(head), say);
    let first = (app.choice + 1).saturating_sub(answers.height.max(1) as usize);
    for (row, (n, c)) in page.choices.iter().enumerate().skip(first).take(answers.height as usize).enumerate() {
        let at = Rect::new(answers.x, answers.y + row as u16, answers.width, 1);
        let line = if n == app.choice { Line::from(format!(" > {} ", c.label)).fg(ACCENT).bold().reversed() } else { Line::from(format!("   {} ", c.label)) };
        f.render_widget(line, at);
        app.hits.push((at, Hit::Choice(n)));
    }
    f.render_widget(Paragraph::new(about).fg(DIM), more);
}

pub fn modal(f: &mut Frame, app: &mut App, body: Rect) {
    let questions = app.world.mission.as_ref().map(|m| m.questions.clone()).unwrap_or_default();
    let limit = app.setup.as_ref().and_then(|s| s["max_text"].as_u64());
    let busy = app.busy.is_some() || app.stale;
    let (facts, risks) = if matches!(app.modal, Some(Modal::Review { .. })) { crate::guide::review(app) } else { Default::default() };
    if app.modal.is_some() {
        app.hits.clear(); // what is behind a window cannot be pressed
    }
    let answers = match &app.modal {
        Some(Modal::Output { again, at, .. }) => {
            let all = app.answers(again);
            let at = app.answer(&all, *at);
            (all.into_iter().map(|b| b.0).collect::<Vec<_>>(), at)
        }
        _ => (vec![], 0),
    };
    let stopped = app.world.controller.is_none();
    let plain_key = |c| KeyEvent::new(c, KeyModifiers::NONE);
    let ctrl = |c| KeyEvent::new(KeyCode::Char(c), KeyModifiers::CONTROL);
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
            let count = format!("{}{most} characters", draft.len());
            let answer = *purpose == Purpose::Answer;
            if !app.notice.is_empty() {
                f.render_widget(Line::from(app.notice.clone()).yellow(), foot);
            } else {
                let send = if answer && stopped {
                    "send, and start the team"
                } else if answer {
                    "send"
                } else {
                    "continue"
                };
                let mut hints = vec![("ctrl+s", send, ctrl('s')), ("esc", "keep for later", plain_key(KeyCode::Esc)), ("ctrl+x", "erase", ctrl('x'))];
                if !answer {
                    hints.push(("ctrl+r", "mission/research", ctrl('r')));
                }
                let [left, right] = Layout::horizontal([Constraint::Fill(1), Constraint::Length(count.len() as u16)]).areas(foot);
                keys(f, app, left, &hints);
                f.render_widget(Line::from(count).fg(DIM), right);
            }
        }
        Modal::Menu { title, items, at, find } => {
            let top = find.is_some() as u16;
            let inner = boxed(f, 110, items.len() as u16 + 4 + top, title);
            let shown = control::found(items, find.as_deref());
            let small = inner.height < 4 + top; // then the list takes it all
            let [search, body, _, foot] =
                Layout::vertical([Constraint::Length(top), Constraint::Fill(1), Constraint::Length(0), Constraint::Length(if small { 0 } else { 1 })]).areas(inner);
            if let Some(words) = find {
                f.render_widget(Line::from(vec![Span::from("type to search: ").fg(DIM), Span::from(words.clone()).bold()]), search);
                f.set_cursor_position((search.x + (16 + Span::raw(words.as_str()).width() as u16).min(search.width.saturating_sub(1)), search.y));
            }
            let first = (*at + 1).saturating_sub(body.height.max(1) as usize);
            for (row, (n, (label, _))) in shown.iter().enumerate().skip(first).take(body.height as usize).enumerate() {
                let place = Rect::new(body.x, body.y + row as u16, body.width, 1);
                f.render_widget(if n == *at { Line::from(format!("> {label}")).fg(ACCENT).bold().reversed() } else { Line::from(format!("  {label}")) }, place);
                app.hits.push((place, Hit::Item(n)));
            }
            let tip = match shown.get(*at) {
                None => "nothing has that name: erase a letter".into(),
                Some((_, what)) => Some(control::tip(what)).filter(|t| !t.is_empty()).unwrap_or_else(|| "enter chooses, esc closes".into()),
            };
            f.render_widget(Line::from(tip).fg(DIM), foot);
        }
        Modal::Review { at } => {
            let at = *at;
            let mut labels: Vec<String> = App::REVIEW.iter().map(|b| b.0.to_string()).collect();
            if app.kind == Purpose::Research {
                labels[0] = "Send question".into();
            }
            let wide = body.width.min(110).saturating_sub(4).max(1);
            let mut lines: Vec<Line> = vec![];
            for (name, value) in facts {
                for (n, part) in wrapped(&value, wide.saturating_sub(13).max(1)).into_iter().take(3).enumerate() {
                    lines.push(field(if n == 0 { name } else { "" }, part));
                }
            }
            if !risks.is_empty() {
                lines.extend([Line::default(), Line::from("Starting it, you accept this:").yellow().bold()]);
                lines.extend(risks.iter().flat_map(|r| wrapped(&format!("! {r}"), wide)).map(|l| Line::from(l).yellow()));
            }
            let under = rows(&labels, wide);
            let inner = boxed(f, 110, lines.len() as u16 + under + 4, "ready to start?");
            let [say, _, note, foot] = Layout::vertical([Constraint::Fill(1), Constraint::Length(0), Constraint::Length(1), Constraint::Length(under)]).areas(inner);
            app.cut = lines.len() as u16 > say.height;
            f.render_widget(Paragraph::new(lines), say);
            let told = if app.cut {
                "Too small to show it all: enlarge the window.".to_string()
            } else if busy {
                "reading the project again ...".into()
            } else {
                app.notice.clone()
            };
            f.render_widget(Line::from(told).yellow(), note);
            buttons(f, app, foot, &labels, Some(at));
        }
        Modal::Confirm { text, .. } => {
            // a long path is shown whole, and the keys stay in sight
            let said = wrapped(text, body.width.min(110).saturating_sub(4).max(1));
            let inner = boxed(f, 110, said.len() as u16 + 5, "please confirm");
            app.cut = said.len() as u16 + 2 > inner.height;
            let said = if app.cut { vec!["Too small to show it all: enlarge the window.".to_string()] } else { said };
            let mut lines: Vec<Line> = said.into_iter().map(Line::from).collect();
            lines.push(Line::default());
            let row = Rect { y: inner.y + lines.len() as u16, height: 1, ..inner }.intersection(inner);
            f.render_widget(Paragraph::new(lines), inner);
            if row.height > 0 {
                let hints = [("y", "yes, do it", plain_key(KeyCode::Char('y'))), ("n", "no, go back", plain_key(KeyCode::Char('n')))];
                keys(f, app, row, &hints[app.cut as usize..]);
            }
        }
        Modal::Ask { text, line, .. } => {
            let inner = boxed(f, 90, 8, "one more thing");
            let [say, at, _, foot] = Layout::vertical([Constraint::Fill(1), Constraint::Length(1), Constraint::Length(0), Constraint::Length(1)]).areas(inner);
            f.render_widget(Paragraph::new(text.clone()).wrap(Wrap { trim: true }), say);
            f.render_widget(Line::from("> ").fg(ACCENT), at);
            let at = Rect { x: at.x + 2, width: at.width.saturating_sub(2), ..at };
            let (shown, (x, _)) = line.view(at.width, 1);
            f.render_widget(Line::from(shown.into_iter().next().unwrap_or_default()), at);
            if at.width > 0 && at.height > 0 {
                f.set_cursor_position((at.x + x.min(at.width - 1), at.y));
            }
            if app.notice.is_empty() {
                keys(f, app, foot, &[("enter", "continue", plain_key(KeyCode::Enter)), ("esc", "go back", plain_key(KeyCode::Esc))]);
            } else {
                f.render_widget(Line::from(app.notice.clone()).yellow(), foot);
            }
        }
        Modal::Output { title, text, scroll, .. } => {
            let inner = boxed(f, 100, body.height.min(20), title);
            let [say, foot] = Layout::vertical([Constraint::Fill(1), Constraint::Length(1)]).areas(inner);
            let lines = wrapped(text, say.width);
            *scroll = (*scroll).min((lines.len() as u16).saturating_sub(say.height));
            f.render_widget(Paragraph::new(lines.into_iter().map(Line::from).collect::<Vec<_>>()).scroll((*scroll, 0)), say);
            buttons(f, app, foot, &answers.0, Some(answers.1));
        }
    }
}
