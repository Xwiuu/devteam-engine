//! Which tasks may run: dependency graph, scope conflicts and order. Port of `dte/scheduler.py`.
use serde_json::Value;
use std::collections::{HashMap, HashSet};

#[derive(Clone, Debug, Default)]
pub struct Item {
    pub id: String,
    pub task: String,
    pub delivery: String,
    pub scope: Vec<String>,
    pub deps: Vec<String>,
    pub priority: i64,
    pub held: bool,
    pub stuck: bool,
}

/// Python's truth value of a recorded field.
pub fn truthy(v: &Value) -> bool {
    match v {
        Value::Null | Value::Bool(false) => false,
        Value::String(s) => !s.is_empty(),
        Value::Number(n) => n.as_f64() != Some(0.0),
        Value::Array(a) => !a.is_empty(),
        Value::Object(o) => !o.is_empty(),
        Value::Bool(true) => true,
    }
}

impl Item {
    pub fn read(id: &str, t: &Value) -> Item {
        let list = |k: &str| t[k].as_array().map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect()).unwrap_or_default();
        let word = |k: &str| t[k].as_str().unwrap_or("").to_string();
        Item {
            id: id.into(),
            task: word("task"),
            delivery: word("delivery"),
            scope: list("scope"),
            deps: list("deps"),
            priority: t["priority"].as_i64().unwrap_or(0),
            held: truthy(&t["held"]),
            stuck: truthy(&t["stuck"]),
        }
    }

    /// Has (or should have) a worker: the ones that use capacity.
    pub fn working(&self) -> bool {
        self.task == "RUNNING" && matches!(self.delivery.as_str(), "NONE" | "SUBMITTED") && !self.held && !self.stuck
    }
}

pub fn read(tasks: &Value) -> Vec<Item> {
    tasks.as_object().map(|o| o.iter().map(|(k, v)| Item::read(k, v)).collect()).unwrap_or_default()
}

fn tokens(p: &str) -> Vec<char> {
    let p: Vec<char> = p.chars().collect();
    let (mut out, mut i) = (Vec::new(), 0);
    while i < p.len() {
        let end = if p[i] == '[' { (i + 2..p.len()).find(|&k| p[k] == ']') } else { None };
        out.push(if end.is_some() { '?' } else { p[i] });
        i = end.unwrap_or(i) + 1;
    }
    out
}

/// Can one path match both globs? `*` also crosses `/`; `[...]` counts as any character.
pub fn overlap(a: &str, b: &str) -> bool {
    let (x, y) = (tokens(a), tokens(b));
    let mut meets = vec![vec![false; y.len() + 1]; x.len() + 1];
    for i in (0..=x.len()).rev() {
        for j in (0..=y.len()).rev() {
            meets[i][j] = if i == x.len() || j == y.len() {
                x[i..].iter().chain(&y[j..]).all(|&c| c == '*')
            } else if x[i] == '*' || y[j] == '*' {
                meets[i + 1][j] || meets[i][j + 1]
            } else {
                (x[i] == y[j] || x[i] == '?' || y[j] == '?') && meets[i + 1][j + 1]
            };
        }
    }
    meets[0][0]
}

fn conflicts(a: &[String], b: &[String]) -> bool {
    a.iter().any(|x| b.iter().any(|y| overlap(x, y)))
}

fn listed(ids: &[&String]) -> String {
    format!("[{}]", ids.iter().map(|i| format!("'{i}'")).collect::<Vec<_>>().join(", "))
}

/// Tasks that can never run as recorded: missing dependency, cycle, or depending on one of those.
pub fn problems(tasks: &[Item]) -> HashMap<String, String> {
    let by: HashMap<&str, &Item> = tasks.iter().map(|t| (t.id.as_str(), t)).collect();
    let mut bad = HashMap::new();
    for t in tasks {
        let missing: Vec<_> = t.deps.iter().filter(|d| !by.contains_key(d.as_str())).collect();
        let cancelled: Vec<_> = t.deps.iter().filter(|d| by.get(d.as_str()).is_some_and(|x| x.task == "CANCELLED")).collect();
        if !missing.is_empty() {
            bad.insert(t.id.clone(), format!("unknown dependencies: {}", listed(&missing)));
        } else if !cancelled.is_empty() {
            bad.insert(t.id.clone(), format!("depends on a cancelled task: {}", listed(&cancelled)));
        }
    }
    let mut sound: HashSet<&str> = HashSet::new();
    loop {
        let more: Vec<&str> = tasks
            .iter()
            .filter(|t| !sound.contains(t.id.as_str()) && !bad.contains_key(&t.id) && t.deps.iter().all(|d| sound.contains(d.as_str())))
            .map(|t| t.id.as_str())
            .collect();
        if more.is_empty() {
            break;
        }
        sound.extend(more);
    }
    let unsound: Vec<&Item> = tasks.iter().filter(|t| !sound.contains(t.id.as_str()) && !bad.contains_key(&t.id)).collect();
    for t in unsound {
        let (mut stack, mut seen) = (t.deps.clone(), HashSet::new());
        while let Some(d) = stack.pop() {
            if let Some(x) = by.get(d.as_str()) {
                if seen.insert(d) {
                    stack.extend(x.deps.iter().cloned());
                }
            }
        }
        let why = if seen.contains(&t.id) { "dependency cycle" } else { "depends on a task that can never run" };
        bad.insert(t.id.clone(), why.into());
    }
    bad
}

fn dependents(tasks: &[Item], id: &str) -> usize {
    let mut found: HashSet<&str> = HashSet::new();
    let mut frontier: HashSet<&str> = HashSet::from([id]);
    while !frontier.is_empty() {
        frontier = tasks.iter().filter(|t| !found.contains(t.id.as_str()) && t.deps.iter().any(|d| frontier.contains(d.as_str()))).map(|t| t.id.as_str()).collect();
        found.extend(&frontier);
    }
    found.len()
}

/// (ids that may start now, in order; why not, for pending ones held back by the graph or scope).
pub fn ready(tasks: &[Item]) -> (Vec<String>, HashMap<String, String>) {
    let mut blocked = problems(tasks);
    let done: HashSet<&str> = tasks.iter().filter(|t| t.task == "DONE").map(|t| t.id.as_str()).collect();
    let mut held: Vec<&Item> = tasks.iter().filter(|t| t.task == "RUNNING").collect();
    let mut candidates: Vec<(&Item, usize)> = tasks
        .iter()
        .filter(|t| t.task == "PENDING" && !blocked.contains_key(&t.id) && t.deps.iter().all(|d| done.contains(d.as_str())))
        .map(|t| (t, dependents(tasks, &t.id)))
        .collect();
    candidates.sort_by_key(|(t, n)| (-t.priority, std::cmp::Reverse(*n))); // stable: ledger order breaks ties
    let mut chosen = Vec::new();
    for (t, _) in candidates {
        if let Some(other) = held.iter().find(|h| conflicts(&t.scope, &h.scope)) {
            blocked.insert(t.id.clone(), format!("scope conflicts with {}", other.id));
        } else {
            chosen.push(t.id.clone());
            held.push(t);
        }
    }
    (chosen, blocked)
}
