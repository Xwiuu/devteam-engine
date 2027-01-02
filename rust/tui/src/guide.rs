//! What a person meets first: the guided setup, one question at a time; what the middle of the Overview says now and the buttons
//! under it; and what is shown before a mission goes. Everything is read from `dte setup --json` and the world; nothing is decided here.
use crate::app::{App, SETUP, TEAM};
use crate::control::{self, accepted, called, candidates, list, named, standing, standings, Do, Job, Purpose};
use dte_core::json::{strings, text, Value};

pub struct Choice {
    pub label: String,
    pub about: String,
    pub what: Do,
}

/// One question of the guided setup.
pub struct Page {
    pub key: String,
    pub ask: String,
    pub why: String,
    pub now: String,
    pub choices: Vec<Choice>,
    /// The choice offered first.
    pub first: usize,
}

/// What stands in the middle of the Overview.
#[derive(Default)]
pub struct Now {
    pub title: String,
    pub text: String,
    /// The person writes the mission right there.
    pub field: bool,
    pub buttons: Vec<(String, Do)>,
    /// It waits for a person: it is shown even when developers are on the stage.
    pub urgent: bool,
}

fn choice(label: &str, about: impl Into<String>, what: Do) -> Choice {
    Choice { label: label.into(), about: about.into(), what }
}

/// `{role: "claude:opus"}` turned around: who does what, a line for each model.
pub fn grouped(seats: &[(String, String)]) -> Vec<String> {
    let mut by: Vec<(&str, Vec<String>)> = vec![];
    for (role, seat) in seats {
        let role = role.to_lowercase().replace('_', " ");
        match by.iter_mut().find(|b| b.0 == seat) {
            Some(b) => b.1.push(role),
            None => by.push((seat, vec![role])),
        }
    }
    by.into_iter().map(|(seat, roles)| format!("{seat}: {}", roles.join(", "))).collect()
}

/// What a role is for, for somebody who never had a team.
fn about(role: &str) -> &'static str {
    match role {
        "CTO" => "Understands your mission, asks you what is unclear, and decides at the end. It deserves the strongest model.",
        "PRINCIPAL_ENGINEER" => "Plans the tasks and puts the finished ones together.",
        "REVIEWER" => "Reads every delivery with fresh eyes. Another company's model sees what the author's does not.",
        "DEVELOPERS" => "Write the code, up to six at a time. They use the most of a plan, so a substitute is worth having.",
        "RESEARCH_LEAD" => "Answers technical questions with evidence. It works only when you ask one.",
        _ => "Looks and advises when you open its terminal. The gate itself is always the tests DTE runs.",
    }
}

fn words(role: &str) -> String {
    match role {
        "CTO" | "QA" => role.into(),
        "DEVOPS" => "DevOps".into(),
        _ => role.split('_').map(|w| format!("{}{}", &w[..1], w[1..].to_lowercase())).collect::<Vec<_>>().join(" "),
    }
}

/// Who should be on the team: every role with its provider, model and substitute, as they will be used. Enter on one changes it.
fn team(app: &App, setup: &Value) -> Page {
    let (crew, roles) = (&app.crew, strings(setup, "roles"));
    let mut choices = vec![];
    if crew.as_object().is_some_and(|t| !t.is_empty()) {
        let agreed = accepted(setup, crew);
        let agreed = if agreed.is_empty() { String::new() } else { format!("\n{}", agreed.join("\n")) };
        choices.push(choice("Use this team", format!("For this project.{agreed}"), Do::Use(false)));
        choices.push(choice("Save as default team", format!("For this project, and every new one begins with it.{agreed}"), Do::Use(true)));
        for role in &roles {
            let seat = &crew[role.as_str()];
            let id = text(seat, "provider");
            let then: Vec<String> = list(seat, "fallback").iter().map(|f| format!(", then {}", called(setup, f))).collect();
            let state = Some(standing(setup, &id)).filter(|s| s != "Ready").map(|s| format!("  [{s}]")).unwrap_or_default();
            let label = format!("{:<19} {}{}{state}", words(role), called(setup, seat), then.concat());
            choices.push(choice(&label, about(role), Do::Menu(format!("{}: who does it?", words(role)), candidates(setup, role, seat))));
        }
    }
    let mut from = vec![];
    if setup["proposal"].as_object().is_some_and(|t| !t.is_empty()) {
        from.push(("What DTE proposes for this computer".to_string(), Do::Crew(setup["proposal"].clone())));
    }
    from.extend(control::teams(setup).into_iter().map(|(_, label, t)| (label, Do::Crew(t))));
    let none = choices.is_empty();
    if !none {
        choices.push(choice(
            "Start from another team ...",
            "The teams you saved, and the ones DTE comes with. Nothing is used before you say so.",
            Do::Menu("start from which team?".into(), from),
        ));
    }
    choices.push(choice("Look again at this computer", "After you installed or signed in to one of them.", Do::Refresh));
    let why = if none {
        "No provider here can work on a plan you already pay. Install one of them or sign in to it, then look again."
    } else {
        "A proposal from what this computer has. Press enter on a role to change its provider, model or substitute."
    };
    Page { key: "team".into(), ask: "Who should be on your team?".into(), why: why.into(), now: standings(setup).join("\n"), choices, first: 0 }
}

/// The question the person is at, and its place among all of them. None: nothing is left to ask.
pub fn page(app: &App) -> Option<(Page, usize, usize)> {
    let s = app.setup.as_ref()?;
    let steps: Vec<&Value> = list(s, "steps").iter().filter(|x| text(x, "id") != "budget" && text(x, "id") != "plan").collect();
    let (origin, total) = (text(s, "origin"), steps.len());
    if app.picking {
        return Some((team(app, s), total, total));
    }
    if let Some(n) = steps.iter().position(|x| x["state"] == "todo") {
        let step = steps[n];
        if text(step, "id") == "team" {
            return Some((team(app, s), n + 1, total));
        }
        let mut choices: Vec<Choice> = control::offers(step).into_iter().map(|(label, what)| choice(&label, "", what)).collect();
        if step["elsewhere"] == true {
            choices.push(choice("Create a folder for a new project ...", "", Do::NewProject));
            let known = control::projects(s);
            if known.len() > 1 {
                choices.push(choice("Open a project I already have", "", Do::Menu("projects".into(), known)));
            }
        }
        if choices.is_empty() {
            choices.push(choice("Check again", "", Do::Refresh));
        } else if text(step, "id") == "tests" {
            choices.insert(0, choice("Look again", "After you installed what is missing, or changed the files.", Do::Refresh));
        }
        let page = Page { key: text(step, "id"), ask: text(step, "asks"), why: text(step, "why"), now: text(step, "detail"), choices, first: 0 };
        return Some((page, n + 1, total));
    }
    if origin == "earlier" {
        let kept = list(s, "steps").iter().filter(|x| matches!(text(x, "id").as_str(), "trust" | "tests" | "team"));
        let kept: Vec<String> = kept.map(|x| format!("{}: {}", text(x, "title"), text(x, "detail"))).collect();
        let mut choices = vec![choice("Keep everything and continue", "", Do::Job(Job::new("keep the settings", &["setup", "seen"])))];
        choices.push(choice("Choose who does what", "", Do::Pick));
        let page = Page {
            key: "earlier".into(),
            ask: "Welcome back. This project comes from an earlier version".into(),
            why: "Everything it had was kept, and nothing has to be set up again. If you want, each role can have its own provider and model.".into(),
            now: kept.join("\n"),
            choices,
            first: 0,
        };
        return Some((page, total, total));
    }
    None
}

/// What continues a mission that stopped.
pub fn resume(app: &App) -> Vec<(String, Do)> {
    let Some(m) = app.world.mission.as_ref() else { return vec![] };
    let (stopped, mut out) = (app.world.controller.is_none(), vec![]);
    let start = Job::new("start the team", &["start", "--isolation", "strict"]);
    match m.phase.as_str() {
        "DONE" => {}
        "BLOCKED" => {
            let retry = Job { then: stopped.then(|| Box::new(start)), ..Job::new("continue the mission", &["retry"]) };
            out.push(("Resume mission".into(), Do::Job(retry)));
            if m.gates.iter().any(|(g, s)| g == "DEVOPS" && s == "NOT_RUN") {
                let job = Job::new("set the build check", &["release", "check", "DEVOPS"]);
                out.insert(0, ("Say how this project is built ...".into(), Do::Ask("build or syntax check; it must fail when the project is broken".into(), job)));
            }
        }
        "WAITING_OWNER" => out.push(("Answer".into(), Do::Compose(Purpose::Answer))),
        _ if stopped => out.push(("Resume mission".into(), Do::Job(start))),
        _ => {}
    }
    out
}

pub fn now(app: &App) -> Option<Now> {
    let acting = app.repo.is_some() && !app.world.demo;
    let none = Value::Null;
    if acting && app.setup.is_none() {
        let failed = !app.trouble.is_empty();
        return Some(Now {
            title: if failed { "This folder could not be read" } else { "Looking at this folder ..." }.into(),
            text: app.trouble.clone(),
            buttons: if failed { vec![("Try again".into(), Do::Refresh)] } else { vec![] },
            urgent: true,
            ..Default::default()
        });
    }
    let (w, setup) = (&app.world, app.setup.as_ref().unwrap_or(&none));
    let mut out = Now::default();
    let m = w.mission.as_ref();
    let (id, phase) = m.map_or(("", ""), |m| (m.id.as_str(), m.phase.as_str()));
    let team = ("Configure team".to_string(), Do::Show(TEAM));
    let others = [("Project settings".to_string(), Do::Show(SETUP)), ("Help".into(), Do::Press('?'))];
    out.buttons = resume(app);
    match phase {
        "" | "DONE" if !acting => return None,
        "" | "DONE" => {
            out.title = "What are we building today?".into();
            out.field = true;
            let left = list(setup, "steps").iter().filter(|s| s["state"] != "done").count();
            out.text = if left > 0 {
                format!("You can write now. {left} step(s) of the setup are left before it can start.")
            } else if let Some(m) = m {
                format!("{id} is finished{}. Describe what comes next.", if m.decision.is_empty() { String::new() } else { format!(", with the CTO's {}", m.decision) })
            } else {
                "Describe it in your own words, or paste a whole specification. The CTO asks when something is unclear.".into()
            };
            out.buttons.push(if left > 0 { ("Finish the setup".into(), Do::Guide) } else { ("Start mission".into(), Do::Review) });
            if control::projects(setup).len() > 1 {
                out.buttons.push(("Other projects".into(), Do::Menu("projects".into(), control::projects(setup))));
            }
        }
        "WAITING_OWNER" => {
            (out.title, out.urgent) = ("The CTO has a question for you".into(), true);
            out.text = m.map(|m| m.questions.join("\n")).unwrap_or_default();
        }
        "BLOCKED" => {
            (out.title, out.urgent) = (format!("Mission {id} stopped and needs you"), true);
            out.text = format!("{}\nIts work is kept. Fix the cause, then resume it.", m.map_or("", |m| m.why.as_str()));
            out.buttons.push(("New mission".into(), Do::Compose(Purpose::Mission)));
        }
        _ if w.controller.is_none() => {
            let (done, total) = w.progress();
            (out.title, out.urgent) = (format!("Mission {id} was interrupted. Your team is ready to start"), true);
            let kept = if total > 0 { format!("{done} of {total} tasks are integrated") } else { "it was still being prepared".into() };
            out.text = format!("All work is kept: {kept}. The team goes on from there, and uses your account again.\n{}", m.map_or("", |m| m.text.as_str()));
        }
        _ if !w.down.is_empty() => {
            let said = |(n, class, until): &(String, String, Option<f64>)| {
                let left = until.map_or("until you try again".into(), |u| format!("for {} more", crate::fmt::span(u - w.now)));
                format!("{n} is paused {left}: {class}")
            };
            out.title = "A provider is paused".into();
            out.text = format!("{}\nWork goes on with the substitutes you chose, if there are any.", w.down.iter().map(said).collect::<Vec<_>>().join("\n"));
            out.buttons = w.down.iter().map(|d| (format!("Try {} again", d.0), again(&d.0))).collect();
            if w.down.iter().any(|d| d.1.contains("PROJECT_LIMIT")) {
                out.urgent = true;
                out.text += "\nThis project's own limit of requests or tokens was reached: raise it, then try again. Your plan may have room left.";
                out.buttons.insert(0, ("Raise the limit ...".into(), Do::Menu("the limit of this project".into(), ceilings(w.caps))));
            }
        }
        _ => {
            let (title, text) = match phase {
                "SPEC" => ("The CTO is writing the specification", "You are asked here if something is unclear."),
                "PLAN" => ("The Principal Engineer is planning the tasks", "Developers start as soon as the plan passes its checks."),
                "GATES" => ("The whole delivery is being tested", "DTE runs every check again, itself."),
                "FINAL" => ("The CTO is judging the result", "Your words are compared, one by one, with the evidence."),
                _ => ("The next developers are on their way", "The scheduler opens zero to six, as tasks allow."),
            };
            out.title = title.into();
            out.text = if w.admission.is_empty() { format!("{text} Nothing is needed from you now.") } else { format!("No developer can start now: {}", w.admission) };
        }
    }
    if !acting {
        out.buttons.clear();
        return Some(out);
    }
    if out.field || out.urgent {
        out.buttons.push(team);
        out.buttons.extend(others);
    }
    Some(out)
}

/// A project's own ceilings, which keep a loop from eating a whole plan: twice as high, or none.
fn ceilings((requests, tokens): (Option<u64>, Option<u64>)) -> Vec<(String, Do)> {
    let set = |r: u64, t: u64| {
        let then = Job::new("raise the limit of tokens", &["policy", "set", "api_max_tokens", &t.to_string()]);
        Do::Job(Job { then: Some(Box::new(then)), ..Job::new("raise the limit of requests", &["policy", "set", "api_max_requests", &r.to_string()]) })
    };
    let (r, t) = (requests.unwrap_or(0) * 2, tokens.unwrap_or(0) * 2);
    let shown = |n: u64| if n == 0 { "no limit of".to_string() } else { crate::fmt::count(n) };
    vec![(format!("Twice as much: {} requests, {} tokens", shown(r), shown(t)), set(r, t)), ("None of its own: only your plan's limits".into(), set(0, 0))]
}

pub fn again(provider: &str) -> Do {
    Do::Job(Job::new(&format!("clear the pause of {provider}"), &["provider", "reset", provider]))
}

/// What the person agrees to when the mission goes: (facts, what deserves a second look).
pub fn review(app: &App) -> (Vec<(&'static str, String)>, Vec<String>) {
    let none = Value::Null;
    let setup = app.setup.as_ref().unwrap_or(&none);
    let words = app.drafts[0].text();
    let first = words.trim().lines().next().unwrap_or("").to_string();
    let roles: Vec<String> = list(setup, "roles").iter().filter_map(|r| r.as_str().map(str::to_string)).collect();
    let crew = control::crew(setup);
    let seats: Vec<(String, String)> = roles.iter().map(|r| (r.clone(), named(&crew[r.as_str()]))).collect();
    let used: Vec<String> = roles
        .iter()
        .flat_map(|r| {
            let seat = &crew[r.as_str()];
            std::iter::once(named(seat)).chain(list(seat, "fallback").iter().map(named)).collect::<Vec<_>>()
        })
        .map(|s| s.split(':').next().unwrap_or("").to_string())
        .collect();
    let research = app.kind == Purpose::Research;
    let mut facts = vec![(if research { "question" } else { "mission" }, format!("{first}  ({} characters)", words.chars().count()))];
    facts.extend(grouped(&seats).into_iter().enumerate().map(|(n, l)| (if n == 0 { "team" } else { "" }, l)));
    let plans = list(setup, "providers").iter().filter(|p| used.contains(&text(p, "id")) && !list(p, "windows").is_empty());
    let plans: Vec<String> = plans
        .map(|p| {
            let left = list(p, "windows").iter().filter_map(|w| Some(format!("{} {:.0}%", text(w, "name"), w["used_percent"].as_f64()?)));
            format!("{} {}", text(p, "label"), left.collect::<Vec<_>>().join(", "))
        })
        .collect();
    facts.push(("used so far", if plans.is_empty() { "N/A: no provider of this team says how much of its plan is used".into() } else { plans.join("; ") }));
    let state = if app.world.controller.is_some() { "is running and takes it at once" } else { "starts now" };
    let what = if research { "to find an answer; no code is written" } else { "in a branch of its own; nothing is published" };
    facts.push(("then", format!("your team {state}, {what}")));
    let mut risks = vec![];
    for p in list(setup, "providers").iter().filter(|p| used.contains(&text(p, "id"))) {
        let label = text(p, "label");
        if p["ready"] != true {
            risks.push(format!("{label} is not ready ({}): {}.", text(p, "state").to_lowercase(), text(p, "why").trim_end_matches('.')));
        }
        if text(p, "protection") != "brokered" {
            risks.push(format!("{label}: its login can be read by the agents that use it."));
        }
    }
    (facts, risks)
}

/// The next step, in one line, for the screen in front.
pub fn next(app: &App) -> Option<(String, bool)> {
    let acting = app.repo.is_some() && !app.world.demo;
    let phase = app.world.mission.as_ref().map_or("", |m| m.phase.as_str());
    if acting {
        let waits = match phase {
            "WAITING_OWNER" => "The CTO needs an answer: press n",
            "BLOCKED" => "The mission stopped and needs you: press x to see what can be done",
            "" | "DONE" if app.setup.as_ref().is_some_and(|s| s["ready"] == false) && app.tab == 0 && app.focus == 0 => {
                "Something is missing before a mission can start: ctrl+s shows what"
            }
            "" | "DONE" if app.setup.as_ref().is_some_and(|s| s["ready"] == false) => "Something is missing before a mission can start: press s to finish the setup",
            p if !matches!(p, "" | "DONE") && app.world.controller.is_none() && app.setup.is_some() => {
                if app.tab == 0 {
                    "The mission was interrupted: Resume mission goes on from where it stopped"
                } else {
                    "The mission was interrupted: press x to resume it"
                }
            }
            _ if app.world.down.iter().any(|d| d.2.is_none()) => "A provider is paused until you decide: press x",
            _ => "",
        };
        if !waits.is_empty() {
            return Some((waits.into(), true));
        }
    }
    if acting && app.setup.is_none() && !app.trouble.is_empty() {
        return Some(("The project could not be read: press r to try again".into(), true));
    }
    if acting && app.setup.is_none() {
        return Some(("One moment: reading the project".into(), false));
    }
    let said = match app.tab {
        0 if acting && matches!(phase, "" | "DONE") && app.setup.is_some() => {
            if app.world.controller.is_some() {
                "Your team is ready. Describe what you want to build"
            } else {
                "Your team is ready to start: it begins when you send a mission"
            }
        }
        0 => "Select an agent with the arrows; enter shows what it is doing",
        1 => "Your team, one line each. Press a to open the real terminal of the selected one",
        2 if app.world.tasks.is_empty() => "Tasks appear here once the Principal Engineer has planned a mission",
        2 => "Select a task to see its tests, attempts and review",
        3 => "How much of each plan is used, and when it renews",
        4 => "To ask a technical question instead of building: press n, then ctrl+r",
        5 => "How the work went, and what this computer has left",
        6 => "Everything that happened, newest at the bottom. Arrows go back in time",
        TEAM => "Select a role and press enter to choose its model, or a provider to sign in. p shows saved teams",
        _ => "Select a line and press enter to change it",
    };
    Some((said.into(), false))
}
