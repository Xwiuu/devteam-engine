//! What the native side of DEVTEAM ENGINE knows. Nothing here writes: the Python controller is the only authority
//! over a project. The rules in `scheduler`, `admission` and `prices` are ports, held equal to the Python originals by
//! `tests/test_s22_native.py`, which runs both on the same generated cases.
pub mod admission;
pub mod json;
pub mod prices;
pub mod procs;
pub mod scheduler;
pub mod sessions;
pub mod world;
