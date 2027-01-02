/** Recordings of `dte tui --demo`, and of a first use (screen "s"), packed by tools/tui.py. Used at build time for the still and in the page for the replay. */
export interface Recording {
  cols: number; lines: number; fps: number;
  styles: [string, string, number][]; rows: (number | string)[][];
  screens: Record<string, { title: string; frames: number[][] }>;
}
/** The terminal's basic colours, moved to the page's own range (at least 4.5:1 on black for text). */
const INK: Record<string, string> = {
  default: '#d8ded7', '7f7f7f': '#8b968e', '00cdcd': '#a9d3c0', '00cd00': '#8fc79a', cd0000: '#ee6a50', cd00cd: '#c9a9d6',
  ffffff: '#ffffff', '0000ee': '#8fb0dc', ff00ff: '#e0b3d8', cdcd00: '#dcc878', '000000': '#000000',
};
const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
export function rowHtml(r: Recording, index: number): string {
  const row = r.rows[index]; let out = '';
  for (let i = 0; i < row.length; i += 2) {
    const [fg, bg, bold] = r.styles[row[i] as number]; const text = row[i + 1] as string;
    if (!text.trim() && bg === 'default') { out += text; continue; }
    const color = bg !== 'default' && bg !== '000000' ? '#000000' : INK[fg] ?? INK.default;
    out += `<span style="color:${color}${bg !== 'default' && bg !== '000000' ? `;background:${INK[bg] ?? bg}` : ''}${bold ? ';-webkit-text-stroke:.03em' : ''}">${esc(text)}</span>`;
  }
  return out;
}
/** Row indexes of a whole frame, rebuilt from the per-frame changes. */
export function frameRows(r: Recording, screen: string, frame: number): number[] {
  const rows: number[] = new Array(r.lines).fill(0);
  const { frames } = r.screens[screen];
  for (let f = 0; f <= Math.min(frame, frames.length - 1); f++) for (let i = 0; i < frames[f].length; i += 2) rows[frames[f][i]] = frames[f][i + 1];
  return rows;
}
