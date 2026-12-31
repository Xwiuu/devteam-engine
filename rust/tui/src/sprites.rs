//! The crew: small visor robots, original to this project. One body; the hat says the role, the face and the desk say
//! what is really happening. Eleven columns by five rows. The ASCII look is made from the same drawing (see `ascii`).
use crate::crew::{Kind, Mood};

pub const WIDTH: u16 = 11;
pub const HEIGHT: u16 = 5;

fn hat(kind: Kind) -> &'static str {
    match kind {
        Kind::Cto => "  ▴▲▴  ",
        Kind::Pe => "  ╲┼╱  ",
        Kind::Worker => "  ▁▃▁  ",
        Kind::Devops => "  ◂◆▸  ",
        Kind::Qa => "   ◎   ",
        Kind::Security => "  ▟█▙  ",
        Kind::Release => "   ▲   ",
    }
}

fn pick<'a>(frames: &[&'a str], n: usize) -> &'a str {
    frames[n % frames.len()]
}

pub fn sprite(kind: Kind, mood: Mood, frame: usize) -> [String; HEIGHT as usize] {
    let n = frame / 2;
    let blink = n % 13 == 12;
    let (eyes, mark, desk) = match mood {
        Mood::Work => (pick(&["● ●", "● ●", "◦ ●", "● ◦"], n), " ", pick(&["▐▂▄▂▆▂▄▌", "▐▄▂▆▂▄▂▌", "▐▂▆▂▄▂▆▌", "▐▆▂▄▂▆▂▌"], frame)),
        Mood::Think => (pick(&["◦ ●", "◦ ●", "● ◦", "● ◦"], n), pick(&["·", "∘", "○", "∘"], n), " ╰─   ─╯ "),
        Mood::Check => (pick(&["◉ ◦", "● ◉", "◦ ◉"], n), pick(&["?", " "], n), pick(&["▐■□□□□□▌", "▐□■□□□□▌", "▐□□■□□□▌", "▐□□□■□□▌", "▐□□□□■□▌", "▐□□□□□■▌"], n)),
        Mood::Wait => (pick(&["● ●", "◦ ◦"], n / 4), pick(&[".", "..", "..."], n / 2), " ╰─────╯ "),
        Mood::Alert => (pick(&["▪ ▪", "◦ ◦"], n / 2), pick(&["!", "!!"], n / 2), " ╰─╴!╶─╯ "),
        Mood::Happy => ("^ ^", pick(&["✦", "✧", "*", "✧"], n), pick(&["╲╰─────╯╱", "─╰─────╯─"], n)),
        Mood::Idle => ("─ ─", pick(&["z", "Z", " "], n / 4), " ╰─────╯ "),
        Mood::Off => ("x x", " ", " ╰─────╯ "),
    };
    let eyes = if blink && matches!(mood, Mood::Work | Mood::Think | Mood::Wait) { "─ ─" } else { eyes };
    [
        format!(" {} {mark}", hat(kind)),
        " ╭─────╮".into(),
        format!(" │ {eyes} │"),
        " ╰─┬─┬─╯".into(),
        if desk.chars().count() == 9 { desk.into() } else { format!(" {desk}") },
    ]
}

/// The nearest ASCII character, for terminals and fonts without the drawing set.
pub fn ascii(c: char) -> char {
    match c {
        c if c.is_ascii() => c,
        '━' => '=',
        '─' | '╴' | '╶' | '┄' => '-',
        '│' | '┃' | '▐' | '▌' => '|',
        '╭' | '╮' | '┌' | '┐' | '·' => '.',
        '┏' | '┓' | '┗' | '┛' => '#',
        '╰' | '╯' | '└' | '┘' => '\'',
        '┬' | '┴' | '┼' | '├' | '┤' => '+',
        '╲' => '\\',
        '╱' => '/',
        '▲' | '▴' => '^',
        '●' | '◉' | '◎' | '◆' => 'o',
        '◦' | '∘' | '○' | '✧' => '.',
        '✦' => '*',
        '■' | '█' | '▆' | '▇' | '▟' | '▙' | '▓' => '#',
        '□' | '▁' | '▂' | '░' => '_',
        '▃' | '▄' | '▅' | '▪' | '▒' => '=',
        '▸' | '▶' | '→' => '>',
        '◂' | '←' => '<',
        '✉' => '@',
        '…' => '~',
        _ => '?',
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_frame_fits_and_every_drawn_character_has_an_ascii_form() {
        for kind in [Kind::Cto, Kind::Pe, Kind::Worker, Kind::Devops, Kind::Qa, Kind::Security, Kind::Release] {
            for mood in [Mood::Idle, Mood::Think, Mood::Work, Mood::Check, Mood::Wait, Mood::Alert, Mood::Happy, Mood::Off] {
                for frame in 0..200 {
                    for line in sprite(kind, mood, frame) {
                        assert!(line.chars().count() <= WIDTH as usize + 1, "{line:?}");
                        assert!(line.chars().all(|c| c == '?' || ascii(c) != '?'), "{line:?}");
                    }
                }
            }
        }
    }
}
