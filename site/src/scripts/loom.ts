/**
 * The hero. One mission as a strand of characters: it opens into six lanes, passes a gate and leaves as one line.
 * Every mark is a point placed by the vertex shader alone, so nothing is simulated on the processor.
 * The pointer is doubt: it pulls apart whatever has not been checked. Past the gate nothing moves.
 */
import { loop, pointer } from './display';

const GLYPHS = '0123456789abcdef{}()<>=+-*/;:_.,|&!?#%$ghijklmnopqrstuvwxyz[]@~\u2588', GATE = .72;
const VS = `precision highp float;
attribute vec4 a;uniform vec2 res,ptr,shadow;uniform float T,cell,rad,vel,yaw,flat_,born,rows;
varying float ch,al,red;
float h(float n){return fract(sin(n*127.1)*43758.5453);}
void main(){
 float s=a.w,g=${GATE.toFixed(3)};vec2 p;float size=cell*1.75;al=1.;red=0.;
 if(a.z>8.){p=vec2(g*res.x+a.x*cell*.62,res.y*.5+a.y*cell*1.02);ch=63.;size=cell*1.12;p.y+=(1.-born)*(a.y<0.?-1.:1.)*res.y;}
 else{
  float x=fract(a.x+T*.012),row=a.y,sx=x*1.12-.06;
  float open=smoothstep(.10,.36,sx)*(1.-smoothstep(.46,g-.03,sx)),ok=smoothstep(g-.012,g+.004,sx);
  float ang=a.z*1.0472+sx*3.4+T*.16+yaw;
  vec2 q=mix(vec2(sin(ang),cos(ang)),vec2((a.z-2.5)*.42,0.),flat_)*rad*open;
  vec2 n=normalize(mix(vec2(1.,0.),vec2(cos(ang+.5),-sin(ang+.5)),open*(1.-flat_)));
  q+=n*(row-(rows-1.)*.5)*cell*1.5*(1.-.72*flat_*open);
  float per=1./(1.+q.y/(rad*3.6));
  p=vec2((sx-.5)*mix(1.,per,.35)*res.x+res.x*.5,res.y*.5+q.x*per);
  float c=h(a.x*917.+row*13.),loose=1.-ok;
  size*=per*mix(1.,.8+.55*h(s*3.),loose);
  p+=loose*(vec2(h(s),h(s*2.))-.5)*cell*(.3+.7*open);
  float bad=step(s,.06)*step(.5,a.z);
  float f=(sx-g+.004)/.13;
  if(bad>.5&&f>0.){p.x=(g-.012-f*.16)*res.x;p.y+=f*f*res.y*.62;red=1.;al=1.-smoothstep(.75,1.,f);loose=1.;ok=0.;size*=1.25;}
  vec2 d=p-ptr;float r=(.075+.075*vel)*res.x+40.,near=exp(-dot(d,d)/(r*r))*loose;
  p+=near*(normalize(d+.01)*(.16+vel)*r*.7+(vec2(h(s*5.),h(s*7.))-.5)*vel*r*1.1);
  float wall=(g-.014)*res.x;if(ok<.5&&p.x>wall)p.x=wall-(p.x-wall)*.4;
  float jump=floor(T*.8+s*20.)+floor(T*13.+s*9.)*step(.14,near*(vel+.1));
  ch=ok>.5?floor(c*16.):16.+floor(h(c*77.+jump)*47.);
  if(a.z>.5)al*=ok>.5?0.:smoothstep(.02,.4,open);if(bad>.5&&f>0.)al=1.-smoothstep(.75,1.,f);
  al*=mix(1.,smoothstep(0.,cell*5.,p.y)*smoothstep(0.,cell*5.,res.y-p.y),loose);
  al*=mix(.95,mix(.22,1.,smoothstep(1.25,.8,1./per)),loose);
  float b=clamp(born*2.2-sx*1.2,0.,1.);b=1.-(1.-b)*(1.-b)*(1.-b);
  p+=(1.-b)*(vec2(h(s*11.)-.5,h(s*17.)-.5))*vec2(.5,1.5)*res.y;al*=b;
 }
 p+=shadow;gl_Position=vec4(p.x/res.x*2.-1.,1.-p.y/res.y*2.,0.,1.);gl_PointSize=size;
}`;
const FS = `precision mediump float;uniform sampler2D atlas;uniform vec3 ink,bad;uniform float dim;varying float ch,al,red;
void main(){vec2 c=vec2(mod(ch,8.),floor(ch/8.));float m=texture2D(atlas,(c+gl_PointCoord)/8.).a*al*dim;if(m<.03)discard;gl_FragColor=vec4(mix(ink,bad,red)*m,m);}`;
/** A colour of the page as the browser resolves it, forced colours included. */
const rgb = (el: HTMLElement, name: string) => { el.style.color = `var(${name})`; return getComputedStyle(el).color.match(/[\d.]+/g)!.slice(0, 3).map((v) => +v / 255) as [number, number, number]; };

export function loom(figure: HTMLElement, poster: () => void) {
  const canvas = figure.querySelector('canvas')!;
  const gl = canvas.getContext('webgl', { antialias: false, premultipliedAlpha: true, powerPreference: 'low-power' });
  if (!gl || gl.isContextLost()) return null;
  const s = { flat: 0, born: 1 }, off = new AbortController(); let u: Record<string, WebGLUniformLocation | null> = {}, count = 0, ready = false, made: (() => void)[] = [];
  let px = 0, py = 0, vel = 0, yaw = 0, last = 0, lx = 0, ly = 0, seen = false;

  /** In short steps, so that a slow phone can answer a touch between them. The driver compiles the shaders meanwhile. */
  const rest = (ms = 0) => new Promise((r) => setTimeout(r, ms)), gone = () => off.signal.aborted || gl!.isContextLost();
  async function setup() {
    const g = gl!, prog = g.createProgram()!;
    for (const [type, src] of [[g.VERTEX_SHADER, VS], [g.FRAGMENT_SHADER, FS]] as const) { const sh = g.createShader(type)!; g.shaderSource(sh, src); g.compileShader(sh); g.attachShader(prog, sh); g.deleteShader(sh); }
    g.linkProgram(prog); const ext = g.getExtension('KHR_parallel_shader_compile'); // asking for the result too early would block the page
    do await rest(60); while (ext && !gone() && !g.getProgramParameter(prog, ext.COMPLETION_STATUS_KHR)); if (gone()) return false; if (!g.getProgramParameter(prog, g.LINK_STATUS)) { console.error(g.getProgramInfoLog(prog)); return false; }
    await rest(); if (gone()) return false; g.useProgram(prog); u = Object.fromEntries(['res', 'ptr', 'shadow', 'T', 'cell', 'rad', 'vel', 'yaw', 'flat_', 'born', 'rows', 'ink', 'bad', 'dim'].map((k) => [k, g.getUniformLocation(prog, k)]));
    const small = canvas.clientWidth < 700, cols = small ? 74 : 168, rows = small ? 5 : 7, pts: number[] = [];
    for (let l = 0; l < 6; l++) for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) pts.push(c / cols, r, l, Math.abs(Math.sin((c * 7 + r * 131 + l * 977 + 1) * 12.9898) * 43758.5453) % 1);
    const half = rows * .75 + 1.6; for (let y = half; y < (small ? 13 : 22); y++) for (const d of y < half + 3 ? [-1, 1] : [1]) for (const x of [-1, 1]) pts.push(x * 1.75, y * d, 9, 0);
    count = pts.length / 4; const buf = g.createBuffer(), tex = g.createTexture(); made = [() => g.deleteProgram(prog), () => g.deleteBuffer(buf), () => g.deleteTexture(tex)];
    g.bindBuffer(g.ARRAY_BUFFER, buf); g.bufferData(g.ARRAY_BUFFER, new Float32Array(pts), g.STATIC_DRAW); const loc = g.getAttribLocation(prog, 'a'); g.enableVertexAttribArray(loc); g.vertexAttribPointer(loc, 4, g.FLOAT, false, 0, 0);
    await rest(); const c = document.createElement('canvas'); c.width = c.height = 512; const x = c.getContext('2d')!; x.font = '56px "DTE Terminal", monospace'; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillStyle = x.strokeStyle = '#fff'; x.lineWidth = 2.5;
    [...GLYPHS].forEach((ch, i) => { const X = (i % 8) * 64, Y = (i >> 3) * 64; if (i === 63) x.fillRect(X + 3, Y + 3, 58, 58); else { x.fillText(ch, X + 32, Y + 34); x.strokeText(ch, X + 32, Y + 34); } });
    await rest(); if (gone()) return false; g.bindTexture(g.TEXTURE_2D, tex); g.pixelStorei(g.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, g.RGBA, g.UNSIGNED_BYTE, c); g.generateMipmap(g.TEXTURE_2D); g.texParameteri(g.TEXTURE_2D, g.TEXTURE_MIN_FILTER, g.LINEAR_MIPMAP_LINEAR);
    await rest(); if (gone()) return false; g.uniform3f(u.ink, ...rgb(canvas, '--fg')); g.uniform3f(u.bad, ...rgb(canvas, '--bad')); g.uniform1f(u.rows, rows);
    g.enable(g.BLEND); g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA); return true;
  }
  function draw(t: number, still: boolean) {
    if (!ready) return; const g = gl!, dpr = Math.min(devicePixelRatio, innerWidth < 700 ? 1.5 : 2), w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; g.viewport(0, 0, w, h); }
    const dt = Math.min(.05, t - last || .016); last = t; const r = canvas.getBoundingClientRect(), tx = pointer.x - r.left, ty = pointer.y - r.top;
    if (pointer.on && !still) { if (!seen) { px = lx = tx; py = ly = ty; seen = true; } const fast = Math.hypot(tx - lx, ty - ly) / Math.max(dt, .014) / 2600; vel += (Math.min(1, fast) - vel) * (fast > vel ? .35 : .035); px += (tx - px) * .22; py += (ty - py) * .22; yaw += ((ty / r.height - .5) * .9 - yaw) * .05; lx = tx; ly = ty; } else { vel *= .96; if (!pointer.on) seen = false; }
    const cell = Math.max(5.6, canvas.clientWidth / 168) * dpr * (innerWidth < 700 ? 1.05 : 1), away = !pointer.on || still;
    g.uniform2f(u.res, w, h); g.uniform2f(u.ptr, away ? -9999 : px * dpr, away ? -9999 : py * dpr); g.uniform1f(u.T, still ? 40 : t % 5000); g.uniform1f(u.cell, cell); g.uniform1f(u.rad, h * .35); g.uniform1f(u.vel, still ? 0 : vel); g.uniform1f(u.yaw, yaw); g.uniform1f(u.flat_, still ? 0 : s.flat); g.uniform1f(u.born, still ? 1 : s.born);
    g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT); const k = cell * .55;
    g.uniform2f(u.shadow, away ? k : k * (1 - 2 * px / canvas.clientWidth), k * 1.5); g.uniform1f(u.dim, .13); g.drawArrays(g.POINTS, 0, count);
    g.uniform2f(u.shadow, 0, 0); g.uniform1f(u.dim, 1); g.drawArrays(g.POINTS, 0, count);
  }
  const l = loop(figure, 60, draw);
  const begin = async () => { ready = await setup(); if (off.signal.aborted) { ready = false; return; } if (ready) { figure.classList.add('is-live'); l.poke(); } else poster(); };
  void document.fonts.load('56px "DTE Terminal"').catch(() => {}).then(() => { if (!off.signal.aborted) begin(); });
  canvas.addEventListener('webglcontextlost', (e) => { e.preventDefault(); ready = false; figure.classList.remove('is-live'); poster(); }, { signal: off.signal });
  canvas.addEventListener('webglcontextrestored', begin, { signal: off.signal });
  const ro = new ResizeObserver(() => l.poke()); ro.observe(canvas);
  return { s, poke: l.poke, stop() { off.abort(); l.stop(); ro.disconnect(); ready = false; figure.classList.remove('is-live'); made.forEach((d) => d()); made = []; } };
}
