//! Tokens, as the providers count them.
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
