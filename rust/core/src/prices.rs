//! What tokens cost at the public list price. Port of `dte/prices.py`: an estimate, never a bill.
//! USD per million tokens: input, 5-minute cache write, 1-hour cache write, cache read, output.
const PRICES: &[(&str, [f64; 5])] = &[
    ("fable-5-2", [8.0, 10.0, 16.0, 0.20, 40.0]),
    ("mythos-5-2", [8.0, 10.0, 16.0, 0.20, 40.0]),
    ("fable-5-1", [10.0, 12.5, 20.0, 0.25, 50.0]),
    ("mythos-5-1", [10.0, 12.5, 20.0, 0.25, 50.0]),
    ("fable-5", [10.0, 12.5, 20.0, 1.0, 50.0]),
    ("mythos-5", [10.0, 12.5, 20.0, 1.0, 50.0]),
    ("opus-5-6", [4.0, 5.0, 8.0, 0.20, 20.0]),
    ("opus-5-5", [4.0, 5.0, 8.0, 0.20, 20.0]),
    ("opus-5", [5.0, 6.25, 10.0, 0.50, 25.0]),
    ("opus-4-5", [5.0, 6.25, 10.0, 0.50, 25.0]),
    ("opus-4-6", [5.0, 6.25, 10.0, 0.50, 25.0]),
    ("opus-4-7", [5.0, 6.25, 10.0, 0.50, 25.0]),
    ("opus-4-8", [5.0, 6.25, 10.0, 0.50, 25.0]),
    ("sonnet-5-6", [2.0, 2.5, 4.0, 0.10, 10.0]),
    ("sonnet-5-5", [2.0, 2.5, 4.0, 0.10, 10.0]),
    ("sonnet-5", [2.0, 2.5, 4.0, 0.20, 10.0]),
    ("sonnet-4-6", [3.0, 3.75, 6.0, 0.30, 15.0]),
    ("sonnet-4-5", [3.0, 3.75, 6.0, 0.30, 15.0]),
    ("haiku-5-5", [0.10, 0.125, 0.20, 0.01, 0.50]),
    ("haiku-4-5", [1.0, 1.25, 2.0, 0.10, 5.0]),
];
const UNKNOWN: [f64; 5] = [15.0, 18.75, 30.0, 1.5, 75.0]; // the dearest ever listed: never underestimate
const LONG: (&str, u64, f64) = ("haiku-5-5", 100_000, 5.0); // above this prompt every price is multiplied

/// The usage of one API response.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Usage {
    pub input: u64,
    pub output: u64,
    pub cache_write: u64,
    pub cache_write_5m: u64,
    pub cache_read: u64,
}

impl Usage {
    pub fn prompt(&self) -> u64 {
        self.input + self.cache_write + self.cache_read
    }
}

pub fn cost(model: &str, u: &Usage) -> f64 {
    let found = PRICES.iter().filter(|(k, _)| model.contains(k)).max_by_key(|(k, _)| k.len());
    let short = u.cache_write_5m.min(u.cache_write);
    let counts = [u.input, short, u.cache_write - short, u.cache_read, u.output];
    let long = found.is_some_and(|(k, _)| *k == LONG.0) && u.prompt() > LONG.1;
    let prices = found.map_or(&UNKNOWN, |(_, p)| p);
    counts.iter().zip(prices).map(|(n, p)| *n as f64 * p).sum::<f64>() * if long { LONG.2 } else { 1.0 } / 1e6
}
