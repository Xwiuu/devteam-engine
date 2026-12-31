//! May one more worker start? Port of `dte/resources.py:admit`. A ceiling is not a target; missing readings deny.
use serde_json::Value;

pub const PER_WORKER_MIB: i64 = 600;
pub const RESERVE_MIB: i64 = 2048;
const PRESSURE_LIMIT: f64 = 20.0;
const LOAD_LIMIT: f64 = 1.5;
const PRESSURE_MARGIN: f64 = 10.0;
const LOAD_MARGIN: f64 = 0.3;
const MEMORY_MARGIN_MIB: i64 = 300;

#[derive(Clone, Copy, Debug, Default)]
pub struct Readings {
    pub available_mib: Option<i64>,
    pub pressure: Option<f64>,
    pub load: Option<f64>,
}

/// `spare` must remain for someone else (the reviewer); `tight` means the last answer was no.
pub fn admit(running: usize, maximum: usize, r: Readings, spare: i64, tight: bool) -> Result<(), String> {
    if running >= maximum {
        return Err(format!("worker ceiling reached ({maximum})"));
    }
    let (Some(available), Some(psi)) = (r.available_mib, r.pressure) else {
        return Err("memory readings unknown".into());
    };
    let margin = if tight { 1.0 } else { 0.0 };
    let limit = PRESSURE_LIMIT - PRESSURE_MARGIN * margin;
    if psi > limit {
        return Err(format!("memory pressure {psi:.0}% > {limit:.0}%"));
    }
    let limit = LOAD_LIMIT - LOAD_MARGIN * margin;
    if let Some(load) = r.load.filter(|l| *l > limit) {
        return Err(format!("cpu load {load:.1} per core > {limit:.1}"));
    }
    let need = RESERVE_MIB + PER_WORKER_MIB + spare + if tight { MEMORY_MARGIN_MIB } else { 0 };
    if available < need {
        return Err(format!("memory low: {available} MiB available, need {need}"));
    }
    Ok(())
}

/// The controller's hysteresis: after a refusal that was not the ceiling, admission reopens further inside the limits.
pub fn tight(last_refusal: &Value) -> bool {
    last_refusal.as_str().is_some_and(|s| !s.is_empty() && !s.starts_with("worker ceiling"))
}
