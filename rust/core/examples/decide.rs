//! Answers JSON lines with the native rules, for the comparison with the Python originals (tests/test_s22_native.py).
//! `decide state <dir>` prints what the reader made of a recorded project.
use dte_core::{admission, prices, scheduler, world};
use serde_json::{json, Value};
use std::io::BufRead;

fn answer(q: &Value) -> Value {
    match q["rule"].as_str() {
        Some("ready") => {
            let (chosen, blocked) = scheduler::ready(&scheduler::read(&q["tasks"]));
            json!([chosen, blocked])
        }
        Some("overlap") => json!(scheduler::overlap(q["a"].as_str().unwrap(), q["b"].as_str().unwrap())),
        Some("admit") => {
            let r = admission::Readings { available_mib: q["available"].as_i64(), pressure: q["psi"].as_f64(), load: q["load"].as_f64() };
            let n = |k: &str| q[k].as_u64().unwrap() as usize;
            match admission::admit(n("running"), n("maximum"), r, q["spare"].as_i64().unwrap(), q["tight"] == true) {
                Ok(()) => json!([true, ""]),
                Err(why) => json!([false, why]),
            }
        }
        Some("cost") => {
            let n = |k: &str| q["used"][k].as_u64().unwrap_or(0);
            let u = prices::Usage {
                input: n("input_tokens"),
                output: n("output_tokens"),
                cache_write: n("cache_creation_input_tokens"),
                cache_write_5m: n("ephemeral_5m_input_tokens"),
                cache_read: n("cache_read_input_tokens"),
            };
            json!(prices::cost(q["model"].as_str().unwrap(), &u))
        }
        _ => Value::Null,
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let [what, dir] = &args[..] {
        assert_eq!(what, "state");
        let w = world::Reader::new(dir.as_ref()).read();
        let sessions: serde_json::Map<String, Value> =
            w.sessions.iter().map(|(k, s)| (k.clone(), json!([s.total.input, s.total.output, s.total.cache_write, s.total.cache_read]))).collect();
        println!(
            "{}",
            json!({"progress": w.progress(), "events": w.events.len(), "handoffs": w.handoffs.len(), "sessions": sessions,
            "phase": w.mission.map(|m| m.phase), "usd": w.api.and_then(|a| a.usd), "problems": w.problems})
        );
        return;
    }
    for line in std::io::stdin().lock().lines() {
        println!("{}", answer(&serde_json::from_str(&line.unwrap()).unwrap()));
    }
}
