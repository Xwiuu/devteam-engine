//! What this project uses now, from /proc. Same attribution as `dte/telemetry.py`: the environment mark the controller
//! puts on what it launches, memory as PSS. Never signals anything.
use crate::admission::Readings;
use std::collections::HashMap;
use std::fs;
use std::time::Instant;

pub const GROUPS: [&str; 6] = ["controller", "herdr", "agents", "children", "review", "verify"];

#[derive(Clone, Debug)]
pub struct Proc {
    pub ppid: u32,
    pub start: u64,
    pub argv: Vec<String>,
    pub owner: String,
    pub unit: String,
    pub session: String,
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Used {
    pub processes: usize,
    pub mib: f64,
    pub cpu_s: f64,
    /// Percent of one core since the previous sample; None on the first.
    pub cpu: Option<f64>,
}

#[derive(Clone, Debug, Default)]
pub struct Sample {
    pub groups: HashMap<&'static str, Used>,
    pub units: HashMap<String, Used>,
    /// Independent agent trees naming their session, by unit: 0 dead, 1 healthy, 2 or more duplicated.
    pub alive: HashMap<String, usize>,
}

fn stat(pid: u32) -> Option<Vec<String>> {
    let raw = fs::read(format!("/proc/{pid}/stat")).ok()?;
    let end = raw.iter().rposition(|b| *b == b')')?;
    Some(String::from_utf8_lossy(&raw[end + 1..]).split_whitespace().map(String::from).collect())
}

fn read(pid: u32) -> Option<Proc> {
    let fields = stat(pid)?;
    if matches!(fields[0].as_str(), "Z" | "X") {
        return None;
    }
    let argv = fs::read(format!("/proc/{pid}/cmdline")).ok()?;
    let mut argv: Vec<String> = argv.split(|b| *b == 0).map(|a| String::from_utf8_lossy(a).into_owned()).collect();
    argv.pop();
    let environ = fs::read(format!("/proc/{pid}/environ")).unwrap_or_default(); // another user's process: never ours
    let var = |name: &str| environ.split(|b| *b == 0).find_map(|e| e.strip_prefix(name.as_bytes())).map(|v| String::from_utf8_lossy(v).into_owned()).unwrap_or_default();
    let launched = var("DTE_ROOT=") == pid.to_string();
    Some(Proc {
        ppid: fields.get(1)?.parse().ok()?,
        start: fields.get(19)?.parse().ok()?,
        argv,
        owner: var("DTE_OWNER="),
        unit: var("DTE_UNIT="),
        session: if launched { var("DTE_SESSION=") } else { String::new() },
    })
}

pub fn table() -> HashMap<u32, Proc> {
    let Ok(dir) = fs::read_dir("/proc") else { return HashMap::new() };
    dir.flatten().filter_map(|e| e.file_name().to_str()?.parse().ok()).filter_map(|pid| Some((pid, read(pid)?))).collect()
}

/// Start time of a live process: with the pid, a unique identity.
pub fn born(pid: u32) -> Option<u64> {
    let f = stat(pid)?;
    (!matches!(f[0].as_str(), "Z" | "X")).then(|| f.get(19)?.parse().ok())?
}

fn kib(pid: u32, file: &str, key: &str) -> Option<f64> {
    let raw = fs::read_to_string(format!("/proc/{pid}/{file}")).ok()?;
    raw.lines().find(|l| l.starts_with(key))?.split_whitespace().nth(1)?.parse().ok()
}

fn used(pid: u32, ticks: f64) -> Option<(f64, f64)> {
    let f = stat(pid)?;
    let cpu = (f.get(11)?.parse::<f64>().ok()? + f.get(12)?.parse::<f64>().ok()?) / ticks;
    let mem = kib(pid, "smaps_rollup", "Pss:").or_else(|| kib(pid, "status", "VmRSS:"))?;
    Some((mem / 1024.0, cpu))
}

fn base(p: &Proc) -> &str {
    p.argv.first().map(|a| a.rsplit('/').next().unwrap_or(a)).unwrap_or("")
}

pub struct Sampler {
    ticks: f64,
    last: HashMap<(u32, u64), f64>,
    at: Option<Instant>,
}

impl Default for Sampler {
    fn default() -> Self {
        // USER_HZ is 100 on every Linux architecture Rust and Herdr support
        Sampler { ticks: 100.0, last: HashMap::new(), at: None }
    }
}

impl Sampler {
    /// `sessions`: the session each unit should be running, to tell a live agent from a leftover shell.
    pub fn sample(&mut self, owner: &str, herdr: &str, controller: Option<u32>, reviewing: bool, sessions: &HashMap<String, String>) -> Sample {
        let table = table();
        let elapsed = self.at.map(|t| t.elapsed().as_secs_f64()).filter(|s| *s > 0.0);
        self.at = Some(Instant::now());
        let (mut out, mut now) = (Sample::default(), HashMap::new());
        for (&pid, p) in &table {
            let same = |q: &&Proc| q.owner == owner && q.unit == p.unit;
            let mut parent = table.get(&p.ppid);
            let group = if Some(pid) == controller {
                "controller"
            } else if base(p) == "herdr" && p.argv.iter().any(|a| a == herdr) {
                "herdr"
            } else if p.owner != owner {
                continue;
            } else if p.unit == "verify" {
                "verify"
            } else if p.unit == "PE" && reviewing {
                "review"
            } else {
                while let Some(q) = parent.filter(same).filter(|q| base(q) == "bwrap") {
                    parent = table.get(&q.ppid); // the confinement, not the agent
                }
                if parent.filter(same).is_some() {
                    "children"
                } else {
                    "agents"
                }
            };
            let Some((mib, cpu_s)) = used(pid, self.ticks) else { continue };
            now.insert((pid, p.start), cpu_s);
            let spent = elapsed.map(|e| (cpu_s - self.last.get(&(pid, p.start)).copied().unwrap_or(cpu_s)).max(0.0) / e * 100.0);
            let unit = matches!(group, "agents" | "children" | "review" | "verify").then(|| out.units.entry(p.unit.clone()).or_default());
            for u in [Some(out.groups.entry(group).or_default()), unit].into_iter().flatten() {
                u.processes += 1;
                u.mib += mib;
                u.cpu_s += cpu_s;
                u.cpu = spent.map(|s| s + u.cpu.unwrap_or(0.0));
            }
        }
        for (unit, session) in sessions {
            let named = |p: &Proc| p.owner == owner && p.unit == *unit && (p.session == *session || p.argv.contains(session));
            let n = table.values().filter(|p| named(p) && !table.get(&p.ppid).is_some_and(named)).count();
            out.alive.insert(unit.clone(), n);
        }
        self.last = now;
        out
    }
}

fn first(path: &str) -> String {
    fs::read_to_string(path).unwrap_or_default()
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Host {
    pub total_mib: Option<i64>,
    pub readings: Readings,
    pub cpus: usize,
}

pub fn host() -> Host {
    let info = first("/proc/meminfo");
    let mem = |key: &str| info.lines().find(|l| l.starts_with(key))?.split_whitespace().nth(1)?.parse::<i64>().ok().map(|k| k / 1024);
    let number = |path: &str| first(path).trim().parse::<i64>().ok();
    let cgroup = number("/sys/fs/cgroup/memory.max").zip(number("/sys/fs/cgroup/memory.current")).map(|(max, now)| (max - now).div_euclid(1 << 20));
    let cpus = std::thread::available_parallelism().map_or(1, |n| n.get());
    let available = mem("MemAvailable:");
    Host {
        total_mib: mem("MemTotal:"),
        cpus,
        readings: Readings {
            available_mib: available.map(|a| cgroup.map_or(a, |c| a.min(c))),
            pressure: first("/proc/pressure/memory").lines().next().and_then(|l| l.split_whitespace().find_map(|f| f.strip_prefix("avg10="))?.parse().ok()),
            load: first("/proc/loadavg").split_whitespace().next().and_then(|l| l.parse::<f64>().ok()).map(|l| l / cpus as f64),
        },
    }
}
