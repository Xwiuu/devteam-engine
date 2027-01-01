//! A text field of many lines. What is pasted arrives whole, and no control character gets in.
use ratatui::text::Span;

#[derive(Clone, Debug, Default)]
pub struct Editor {
    text: Vec<char>,
    at: usize,
    /// Width of the last drawing: up and down move by the lines the person sees.
    width: usize,
}

fn cells(c: char) -> usize {
    Span::raw(c.encode_utf8(&mut [0; 4]) as &str).width()
}

impl Editor {
    pub fn text(&self) -> String {
        self.text.iter().collect()
    }

    pub fn len(&self) -> usize {
        self.text.len()
    }

    pub fn clear(&mut self) {
        (self.text, self.at) = (vec![], 0);
    }

    pub fn insert(&mut self, c: char) {
        if c == '\n' || !c.is_control() {
            self.text.insert(self.at, c);
            self.at += 1;
        }
    }

    /// Terminals send the line ends of a paste as CR, LF or both.
    pub fn paste(&mut self, pasted: &str) {
        let plain = pasted.replace("\r\n", "\n").replace('\r', "\n").replace('\t', "    ");
        let new: Vec<char> = plain.chars().filter(|c| *c == '\n' || !c.is_control()).collect();
        let n = new.len();
        self.text.splice(self.at..self.at, new);
        self.at += n;
    }

    pub fn backspace(&mut self) {
        if self.at > 0 {
            self.at -= 1;
            self.text.remove(self.at);
        }
    }

    pub fn delete(&mut self) {
        if self.at < self.text.len() {
            self.text.remove(self.at);
        }
    }

    pub fn sideways(&mut self, by: isize) {
        self.at = self.at.saturating_add_signed(by).min(self.text.len());
    }

    /// The lines as drawn, as ranges of characters: cut at the width, after a space when there is one.
    fn lines(&self, width: usize) -> Vec<(usize, usize)> {
        let width = width.max(2);
        let (mut out, mut start, mut used, mut space) = (vec![], 0, 0, None);
        let mut n = 0;
        while n < self.text.len() {
            let c = self.text[n];
            if c == '\n' {
                out.push((start, n));
                (start, used, space) = (n + 1, 0, None);
            } else {
                let w = cells(c);
                if used + w > width {
                    let cut = space.filter(|s| *s > start).unwrap_or(n);
                    out.push((start, cut));
                    (start, used, space, n) = (cut, 0, None, cut);
                    continue;
                }
                used += w;
                if c == ' ' {
                    space = Some(n + 1);
                }
            }
            n += 1;
        }
        out.push((start, self.text.len()));
        out
    }

    fn row(&self, lines: &[(usize, usize)]) -> usize {
        lines.iter().rposition(|(start, _)| *start <= self.at).unwrap_or(0)
    }

    pub fn vertical(&mut self, by: isize) {
        let lines = self.lines(self.width);
        let row = self.row(&lines);
        let to = row.saturating_add_signed(by).min(lines.len() - 1);
        if to != row {
            let (start, end) = lines[to];
            // the end of a wrapped line is the beginning of the next one
            let last = if lines.get(to + 1).is_some_and(|next| next.0 == end) { end.saturating_sub(1).max(start) } else { end };
            self.at = (start + self.at - lines[row].0).min(last);
        }
    }

    pub fn edge(&mut self, end: bool) {
        self.at = if end {
            self.text[self.at..].iter().position(|c| *c == '\n').map_or(self.text.len(), |n| self.at + n)
        } else {
            self.text[..self.at].iter().rposition(|c| *c == '\n').map_or(0, |n| n + 1)
        };
    }

    /// The lines that fit, around the cursor, and the cursor's column and row among them.
    pub fn view(&mut self, width: u16, height: u16) -> (Vec<String>, (u16, u16)) {
        self.width = width.saturating_sub(1) as usize; // room for the cursor after a full line
        let lines = self.lines(self.width);
        let row = self.row(&lines);
        let first = (row + 1).saturating_sub(height.max(1) as usize);
        let column: usize = self.text[lines[row].0..self.at].iter().map(|c| cells(*c)).sum();
        let shown = lines.iter().skip(first).take(height as usize).map(|(a, b)| self.text[*a..*b].iter().collect()).collect();
        (shown, (column as u16, (row - first) as u16))
    }
}

/// Text cut into the lines that fit a width.
pub fn wrapped(text: &str, width: u16) -> Vec<String> {
    let e = Editor { text: text.chars().collect(), ..Default::default() };
    e.lines(width as usize).into_iter().map(|(a, b)| e.text[a..b].iter().collect()).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_long_paste_arrives_whole_and_without_control_characters() {
        let mut e = Editor::default();
        let lines: Vec<String> = (0..3000).map(|n| format!("linha {n}: ação 漢字")).collect();
        e.paste(&lines.join("\r\n"));
        assert_eq!(e.text(), lines.join("\n"));
        e.clear();
        e.paste("a\rb\x1b[31m\x07\tc\u{9b}");
        assert_eq!(e.text(), "a\nb[31m    c");
    }

    #[test]
    fn the_cursor_moves_by_what_is_seen_and_edits_where_it_is() {
        let mut e = Editor::default();
        e.paste("one two three\n\nend");
        let (seen, at) = e.view(9, 10);
        assert_eq!((seen, at), (vec!["one two ".to_string(), "three".into(), String::new(), "end".into()], (3, 3)));
        e.vertical(-3);
        e.insert('X');
        assert_eq!(e.text(), "oneX two three\n\nend");
        e.edge(true);
        e.backspace();
        e.edge(false);
        e.delete();
        assert_eq!(e.text(), "neX two thre\n\nend");
        e.vertical(100);
        e.sideways(100);
        assert_eq!(e.view(9, 1).0, ["end"]);
    }
}
