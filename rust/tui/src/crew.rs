//! Who is on stage and what each one is doing, derived only from the ledger, the processes and the sessions.
use dte_core::scheduler::Item;
use dte_core::world::{Task, World};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Cto,
    Pe,
    Worker,
    Devops,
    Qa,
    Security,
    Release,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mood {
    Idle,
    Think,
    Work,
    Check,
    Wait,
    Alert,
    Happy,
    Off,
}

impl Mood {
    pub fn word(self) -> &'static str {
        match self {
            Mood::Idle => "idle",
            Mood::Think => "thinking",
            Mood::Work => "working",
            Mood::Check => "checking",
            Mood::Wait => "waiting",
            Mood::Alert => "attention",
            Mood::Happy => "done",
            Mood::Off => "off duty",
        }
    }
}

#[derive(Clone, Debug)]
pub struct Member {
    /// The label of its Herdr pane, and the unit its processes are marked with.
    pub unit: String,
    pub title: String,
    pub kind: Kind,
    pub mood: Mood,
    pub doing: String,
    pub provider: String,
    pub model: String,
    pub model_note: String,
    pub session: String,
}

pub const MAX_WORKERS: usize = 6;
const CELEBRATE_S: f64 = 8.0;

fn recent(t: &Task, w: &World) -> bool {
    t.item.delivery == "INTEGRATED" && t.done_at.is_some_and(|d| (0.0..CELEBRATE_S).contains(&(w.now - d)))
}

fn worker(t: &Task, w: &World) -> (Mood, String) {
    let i: &Item = &t.item;
    let ago = |at: f64| crate::fmt::span(w.now - at);
    if recent(t, w) {
        return (Mood::Happy, "integrated".into());
    }
    if w.controller.is_none() {
        return (Mood::Off, "work is kept".into());
    }
    if !t.attention.is_empty() {
        return (Mood::Alert, t.attention.clone());
    }
    if i.held {
        return (Mood::Wait, "interrupted by the owner".into());
    }
    if let Some(until) = t.wait_until.filter(|u| *u > w.now) {
        return (Mood::Wait, format!("provider pause, {} left", crate::fmt::span(until - w.now)));
    }
    match (i.delivery.as_str(), t.review.as_str()) {
        ("SUBMITTED", _) => (Mood::Check, "delivery under verification".into()),
        ("REFUSED", _) => (Mood::Alert, "delivery refused".into()),
        ("VERIFIED", "ACCEPTED") => (Mood::Check, "accepted, integrating".into()),
        ("VERIFIED", _) if w.reviewing == i.id => (Mood::Check, "under review by the PE".into()),
        ("VERIFIED", _) => (Mood::Wait, "verified, waiting for review".into()),
        _ if w.sample.alive.get(&format!("w-{}", i.id)) == Some(&0) => (Mood::Wait, "no live process, recovering".into()),
        _ => {
            let tool = w.sessions.get(&t.session).map(|s| s.last_tool.as_str()).filter(|s| !s.is_empty());
            let last = t.progress_at.map(|p| format!("{} ago", ago(p))).unwrap_or_else(|| "N/A".into());
            (Mood::Work, tool.map_or(format!("progress {last}"), |tool| format!("{tool}, progress {last}")))
        }
    }
}

fn role(name: &str, w: &World) -> (Mood, String) {
    let Some(m) = &w.mission else {
        return match (w.controller, w.tasks.is_empty()) {
            (Some(_), _) => (Mood::Idle, "waiting for a mission".into()),
            (None, true) => (Mood::Idle, "ready for you".into()), // a team that was never needed is asleep, not broken
            (None, false) => (Mood::Off, "work is kept".into()),
        };
    };
    let phase = m.phase.as_str();
    let ended = matches!(phase, "DONE" | "BLOCKED");
    if w.controller.is_none() && !ended {
        return (Mood::Off, "work is kept".into());
    }
    let resting = if w.controller.is_some() { Mood::Idle } else { Mood::Off };
    match name {
        "CTO" => match phase {
            "SPEC" => (Mood::Think, "writing the specification".into()),
            "FINAL" => (Mood::Think, "judging the candidate".into()),
            "WAITING_OWNER" => (Mood::Alert, "needs your answer: press n".into()),
            "BLOCKED" => (Mood::Alert, m.why.clone()),
            "DONE" => (if resting == Mood::Off { Mood::Off } else { Mood::Happy }, format!("decision: {}", m.decision)),
            _ => (resting, if m.decision.is_empty() { "mission specified".into() } else { format!("last decision: {}", m.decision) }),
        },
        "PE" if !w.reviewing.is_empty() => (Mood::Check, format!("reviewing {}", w.reviewing)),
        "PE" if phase == "PLAN" => (Mood::Think, "planning the tasks".into()),
        "PE" => {
            let queue = w.tasks.iter().filter(|t| t.item.task == "RUNNING" && t.review == "PENDING").count();
            (resting, if queue > 0 { format!("{queue} review(s) queued") } else { "no review pending".into() })
        }
        _ if phase == "GATES" && name != "RELEASE" => (Mood::Check, "automatic gates running".into()),
        "RELEASE" => {
            let passed = !m.gates.is_empty() && m.gates.iter().all(|(_, s)| matches!(s.as_str(), "PASS" | "NOT_APPLICABLE"));
            (resting, if passed && matches!(phase, "FINAL" | "DONE") { "local candidate kept".into() } else { "nothing to release".into() })
        }
        _ => match m.gates.iter().find(|(g, _)| g == name).map(|(_, s)| s.as_str()) {
            Some(s @ ("PASS" | "NOT_APPLICABLE")) => (resting, format!("gate {s}")),
            Some(s) => (Mood::Alert, format!("gate {s}")),
            None => (resting, "gate not run yet".into()),
        },
    }
}

/// Command roles, up to six workers, operations roles; and how many running tasks did not fit.
pub fn members(w: &World) -> (Vec<Member>, usize) {
    let model = |session: &str| w.sessions.get(session).map(|s| s.model.clone()).filter(|m| !m.is_empty());
    // who really holds the session; before one exists, who it was given to
    let provider = |session: &str, given: &str| {
        let held = w.sessions.get(session).map(|s| s.provider.as_str()).or_else(|| w.seats.get(session).map(|s| s.provider.as_str()));
        held.into_iter().chain([given]).find(|p| !p.is_empty()).unwrap_or("claude").to_string()
    };
    let fixed = |name: &str, title: &str, kind| {
        let (mood, doing) = role(name, w);
        let reviewing = name == "PE" && !w.reviewing.is_empty();
        let session = if reviewing { w.review_session.clone() } else { w.roles.get(name).cloned().unwrap_or_default() };
        let used = model(&session);
        let role = match name {
            "PE" if reviewing => "REVIEWER",
            "PE" => "PRINCIPAL_ENGINEER",
            other => other,
        };
        let seat = w.team.get(role);
        Member {
            unit: name.into(),
            title: title.into(),
            kind,
            mood,
            doing,
            provider: provider(&session, seat.map_or("", |s| &s.provider)),
            model_note: if used.is_some() { "in use" } else { "configured" }.into(),
            model: used.unwrap_or_else(|| seat.map_or_else(|| w.configured_model.clone(), |s| s.model.clone())),
            session,
        }
    };
    let mut on: Vec<&Task> = w.tasks.iter().filter(|t| t.item.task == "RUNNING" || recent(t, w)).collect();
    on.sort_by_key(|t| !t.item.working()); // those with a worker first; the ledger's order otherwise
    let extra = on.len().saturating_sub(MAX_WORKERS);
    let mut out = vec![fixed("CTO", "CTO", Kind::Cto), fixed("PE", "PRINCIPAL ENGINEER", Kind::Pe)];
    out.extend(on.into_iter().take(MAX_WORKERS).map(|t| {
        let (mood, doing) = worker(t, w);
        let used = model(&t.session);
        Member {
            unit: format!("w-{}", t.item.id),
            title: format!("DEV {}", t.item.id),
            kind: Kind::Worker,
            mood,
            doing,
            provider: provider(&t.session, &t.provider),
            model_note: if !t.model_why.is_empty() {
                t.model_why.clone()
            } else if used.is_some() {
                "in use".into()
            } else {
                "configured".into()
            },
            // the configured model is Claude's: it is never claimed for another provider
            model: used.unwrap_or_else(|| if t.model.is_empty() && matches!(t.provider.as_str(), "" | "claude") { w.configured_model.clone() } else { t.model.clone() }),
            session: t.session.clone(),
        }
    }));
    out.extend([
        fixed("DEVOPS", "DEVOPS", Kind::Devops),
        fixed("QA", "QA", Kind::Qa),
        fixed("SECURITY", "SECURITY", Kind::Security),
        fixed("RELEASE", "RELEASE", Kind::Release),
    ]);
    (out, extra)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn world(delivery: &str, review: &str) -> World {
        let mut t = Task { review: review.into(), ..Default::default() };
        t.item = Item { id: "T1".into(), task: "RUNNING".into(), delivery: delivery.into(), ..Default::default() };
        World { tasks: vec![t], controller: Some(1), now: 100.0, ..Default::default() }
    }

    fn mood(w: &World) -> Mood {
        members(w).0.into_iter().find(|m| m.kind == Kind::Worker).unwrap().mood
    }

    #[test]
    fn a_worker_is_shown_as_the_ledger_says() {
        assert_eq!(mood(&world("NONE", "")), Mood::Work);
        assert_eq!(mood(&world("SUBMITTED", "")), Mood::Check);
        assert_eq!(mood(&world("VERIFIED", "PENDING")), Mood::Wait);
        let mut w = world("NONE", "");
        w.sample.alive.insert("w-T1".into(), 0);
        assert_eq!(mood(&w), Mood::Wait);
        w.tasks[0].attention = "stalled".into();
        assert_eq!(mood(&w), Mood::Alert);
        w.controller = None; // nothing moves without a controller, whatever the last record says
        assert_eq!(mood(&w), Mood::Off);
        assert!(members(&w).0.iter().all(|m| m.mood == Mood::Off));
    }

    #[test]
    fn a_worker_is_named_by_the_provider_it_was_given_to_before_it_says_anything() {
        let mut w = world("NONE", "");
        (w.tasks[0].session, w.tasks[0].provider) = ("s".into(), "codex".into());
        assert_eq!(members(&w).0[2].provider, "codex");
        assert_eq!(members(&w).0[0].provider, "claude");
    }

    #[test]
    fn a_role_that_has_not_worked_yet_shows_the_owner_s_choice() {
        let mut w = world("NONE", "");
        w.configured_model = "haiku".into();
        w.team.insert("QA".into(), dte_core::world::Seat { provider: "codex".into(), ..Default::default() });
        let qa = members(&w).0.into_iter().find(|m| m.kind == Kind::Qa).unwrap();
        assert_eq!((qa.provider.as_str(), qa.model.as_str()), ("codex", "")); // another provider's model is not claimed for it
    }

    #[test]
    fn no_more_than_six_workers_and_the_rest_is_counted() {
        let mut w = world("NONE", "");
        w.tasks = (0..8)
            .map(|n| {
                let mut t = w.tasks[0].clone();
                t.item.id = format!("T{n}");
                t
            })
            .collect();
        let (all, extra) = members(&w);
        assert_eq!((all.len(), extra), (12, 2));
    }
}
