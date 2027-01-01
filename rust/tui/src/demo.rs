//! A made-up mission for people who want to see the screens without paying for one. Everything here is invented and the
//! interface says so on every screen (`World::demo`).
use dte_core::prices::Usage;
use dte_core::procs::{Host, Used};
use dte_core::scheduler::Item;
use dte_core::sessions::{Limit, Session};
use dte_core::world::{Api, Event, Handoff, Mission, Task, World};

pub const LENGTH: f64 = 64.0;

struct Part {
    id: &'static str,
    prompt: &'static str,
    /// started, handed off, review begins, integrated
    at: [f64; 4],
    model: &'static str,
    why: &'static str,
}

const PARTS: [Part; 5] = [
    Part { id: "parser", prompt: "Parse the new configuration format", at: [12.0, 22.0, 24.0, 28.0], model: "claude-haiku-5-5", why: "low risk: first rung" },
    Part { id: "cache", prompt: "Cache resolved settings by digest", at: [12.5, 27.0, 29.0, 33.0], model: "claude-haiku-5-5", why: "low risk: first rung" },
    Part { id: "auth", prompt: "Reject expired session tokens", at: [13.0, 32.0, 34.0, 39.0], model: "claude-sonnet-5-6", why: "raised after a refused delivery" },
    Part { id: "cli", prompt: "Add the --explain option", at: [13.5, 30.0, 35.0, 41.0], model: "claude-haiku-5-5", why: "low risk: first rung" },
    Part { id: "docs", prompt: "Document the format and the option", at: [28.5, 37.0, 39.5, 43.0], model: "claude-haiku-5-5", why: "documentation: first rung" },
];
const REFUSED: f64 = 21.0; // auth is refused once and moves up the ladder

pub fn world(t: f64, now: f64) -> World {
    let t = t.rem_euclid(LENGTH);
    let at = |x: f64| now - (t - x);
    let phase = match t {
        t if t < 6.0 => "SPEC",
        t if t < 12.0 => "PLAN",
        t if t < 43.0 => "EXECUTING",
        t if t < 48.0 => "GATES",
        t if t < 56.0 => "FINAL",
        _ => "DONE",
    };
    let mut w = World {
        demo: true,
        now,
        project: "demo-project".into(),
        repo: "(no repository: simulated)".into(),
        controller: Some(0),
        ceiling: 6,
        configured_model: "haiku".into(),
        lessons: Some(3),
        ..Default::default()
    };
    let mut log: Vec<(f64, &str, &str, String)> = vec![(0.0, "project", "mission", "M1: simulated mission".into())];
    let mut sent: Vec<(f64, &str, &str, &str, &str)> =
        vec![(6.0, "CTO", "PRINCIPAL_ENGINEER", "M1", "SPECIFIED"), (12.0, "PRINCIPAL_ENGINEER", "WORKERS", "M1", "PLANNED")];
    for p in &PARTS {
        let [start, handed, review, done] = p.at;
        if t >= 12.0 {
            let (task, delivery, verdict) = match t {
                t if t < start => ("PENDING", "NONE", ""),
                t if t < handed => ("RUNNING", "NONE", ""),
                t if t < handed + 1.5 => ("RUNNING", "SUBMITTED", ""),
                t if t < done - 1.0 => ("RUNNING", "VERIFIED", "PENDING"),
                t if t < done => ("RUNNING", "VERIFIED", "ACCEPTED"),
                _ => ("DONE", "INTEGRATED", "ACCEPTED"),
            };
            let raised = p.id == "auth" && t >= REFUSED;
            let used = if p.id == "auth" && !raised { ("claude-haiku-5-5", "medium risk: first rung") } else { (p.model, p.why) };
            w.tasks.push(Task {
                item: Item {
                    id: p.id.into(),
                    task: task.into(),
                    delivery: delivery.into(),
                    scope: vec![format!("src/{}/**", p.id)],
                    deps: if p.id == "docs" { vec!["parser".into()] } else { vec![] },
                    ..Default::default()
                },
                prompt: p.prompt.into(),
                review: verdict.into(),
                provider: "claude".into(),
                model: used.0.into(),
                model_why: used.1.into(),
                session: format!("demo-{}", p.id),
                sessions: vec![format!("demo-{}", p.id)],
                executions: 1 + raised as usize,
                refusals: raised as u64,
                first_started: (t >= start).then(|| at(start)),
                done_at: (t >= done).then(|| at(done)),
                progress_at: Some(now - t.rem_euclid(3.0)),
                gates: if t >= handed + 1.5 { ["SCOPE", "ACCEPTANCE", "TDD", "QA"].iter().map(|g| (g.to_string(), "PASS".into())).collect() } else { vec![] },
                tests: (t >= handed + 1.5).then_some(42),
                ..Default::default()
            });
            if t >= review && t < done - 1.0 {
                w.reviewing = p.id.into();
                w.review_session = "demo-PE".into();
            }
            log.extend([
                (start, p.id, "started", String::new()),
                (handed + 1.5, p.id, "delivery", "VERIFIED".into()),
                (done - 1.0, p.id, "review", "ACCEPTED".into()),
                (done, p.id, "delivery", "INTEGRATED".into()),
            ]);
            sent.extend([
                (handed + 1.5, "WORKER", "PRINCIPAL_ENGINEER", p.id, "VERIFIED"),
                (done - 1.0, "PRINCIPAL_ENGINEER", "INTEGRATION", p.id, "ACCEPTED"),
                (done, "INTEGRATION", "DEVOPS", p.id, "INTEGRATED"),
            ]);
        }
        let steps = (t.min(handed) - start).max(0.0);
        if steps > 0.0 {
            session(&mut w, &format!("demo-{}", p.id), if p.id == "auth" && t < REFUSED { "claude-haiku-5-5" } else { p.model }, steps);
            if t < handed {
                w.sample
                    .units
                    .insert(format!("w-{}", p.id), Used { processes: 3, mib: 180.0 + steps * 4.0, cpu_s: steps, cpu: Some(18.0 + 12.0 * (t * 2.0 + start).sin()) });
            }
        }
    }
    log.extend([
        (REFUSED, "auth", "refused", "one criterion failed".into()),
        (REFUSED + 0.2, "auth", "model", "sonnet: raised after a refused delivery".into()),
        (43.0, "project", "gates", "running".into()),
        (56.0, "project", "decision", "GO".into()),
    ]);
    sent.extend([(REFUSED, "PRINCIPAL_ENGINEER", "WORKER", "auth", "REFUSED"), (48.0, "RELEASE", "CTO", "M1", "LOCAL_RELEASE")]);
    log.retain(|e| e.0 <= t);
    sent.retain(|h| h.0 <= t);
    log.sort_by(|a, b| a.0.total_cmp(&b.0));
    sent.sort_by(|a, b| a.0.total_cmp(&b.0));
    w.events = log.into_iter().map(|(x, task, what, detail)| Event { ts: at(x), task: task.into(), what: what.into(), detail }).collect();
    w.handoffs =
        sent.into_iter().map(|(x, s, d, task, state)| Handoff { ts: at(x), source: s.into(), target: d.into(), task: task.into(), state: state.into() }).collect();
    for (role, from, to) in [("CTO", 0.0, 6.0), ("PE", 6.0, 41.0)] {
        w.roles.insert(role.into(), format!("demo-{role}"));
        if t > from {
            session(&mut w, &format!("demo-{role}"), "claude-haiku-5-5", (t.min(to) - from) / 2.0);
        }
    }
    let total = w.sessions.values().fold(Usage::default(), |a, s| Usage {
        input: a.input + s.total.input,
        output: a.output + s.total.output,
        cache_write: a.cache_write + s.total.cache_write,
        cache_read: a.cache_read + s.total.cache_read,
        ..a
    });
    w.api = Some(Api {
        requests: w.sessions.values().map(|s| s.responses as u64).sum(),
        tokens: total.prompt() + total.output,
        input: Some(total.input),
        output: Some(total.output),
        cache_read: Some(total.cache_read),
        cache_write: Some(total.cache_write),
        usd: Some(w.sessions.values().filter_map(|s| s.usd).sum()),
        unpriced: 0,
    });
    w.caps = (Some(500), Some(20_000_000), Some(0.50));
    w.limits = [("five hour", 31.0 + t / 8.0, 7200.0), ("seven day", 12.0, 300_000.0)]
        .map(|(n, used, left)| Limit { provider: "claude".into(), name: n.into(), used_percent: used, resets_at: Some(now + left), source: "simulated", at: now })
        .into();
    w.host = Host {
        total_mib: Some(16_000),
        cpus: 8,
        readings: dte_core::admission::Readings { available_mib: Some(9_000 - 200 * w.sample.units.len() as i64), pressure: Some(0.0), load: Some(0.4) },
    };
    w.sample.groups.insert("controller", Used { processes: 1, mib: 18.0, cpu_s: t / 50.0, cpu: Some(1.5) });
    w.sample.groups.insert("herdr", Used { processes: 1, mib: 21.0, cpu_s: t / 90.0, cpu: Some(0.8) });
    let agents = w.sample.units.values().fold(Used::default(), |a, u| Used {
        processes: a.processes + u.processes,
        mib: a.mib + u.mib,
        cpu_s: a.cpu_s + u.cpu_s,
        cpu: Some(a.cpu.unwrap_or(0.0) + u.cpu.unwrap_or(0.0)),
    });
    w.sample.groups.insert("agents", agents);
    let gates = |s: &str| ["DEVOPS", "QA", "SECURITY"].iter().map(|g| (g.to_string(), s.to_string())).collect();
    w.mission = Some(Mission {
        id: "M1".into(),
        kind: "build".into(),
        text: "Simulated mission: a new configuration format".into(),
        phase: phase.into(),
        mode: if t >= 12.0 { "ELASTIC".into() } else { String::new() },
        mode_why: "5 task(s), 4 at once".into(),
        branch: "mission/M1".into(),
        tasks: PARTS.iter().filter(|_| t >= 12.0).map(|p| p.id.into()).collect(),
        gates: if t >= 48.0 { gates("PASS") } else { vec![] },
        decision: if t >= 56.0 { "GO".into() } else { String::new() },
        objective: "Read the new format, explain it and document it".into(),
        ..Default::default()
    });
    w.next = dte_core::scheduler::ready(&w.tasks.iter().map(|t| t.item.clone()).collect::<Vec<_>>()).0;
    w
}

fn session(w: &mut World, id: &str, model: &str, steps: f64) {
    let n = steps.ceil().max(1.0) as u64;
    let total = Usage { input: 20 * n, output: 420 * n, cache_write: 1_900 * n, cache_read: 21_000 * n, ..Default::default() };
    let context = 18_000 + 1_900 * n;
    w.sessions.insert(
        id.into(),
        Session {
            provider: "claude".into(),
            model: model.into(),
            context: Some(context),
            window: Some(200_000),
            context_percent: Some(context as f64 / 2_000.0),
            total,
            counted: true,
            responses: n as usize,
            usd: Some(dte_core::prices::cost(model, &Usage { input: 20, output: 420, cache_write: 1_900, cache_read: 21_000, ..Default::default() }) * n as f64),
            last_tool: ["Read", "Edit", "Bash"][n as usize % 3].into(),
            tools: vec![("Read".into(), n as usize), ("Edit".into(), n as usize / 2), ("Bash".into(), n as usize / 3)],
            ..Default::default()
        },
    );
}
