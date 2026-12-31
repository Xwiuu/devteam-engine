"""The checks that matter most, in the system's WebKitGTK (the engine family of Safari), for hosts where Playwright's own WebKit does not run.
usage: python3 qa/webkit.py [URL]      Needs PyGObject and WebKit2GTK 4.1. The window is off-screen. This is not Safari itself."""
import json, os, sys
os.environ["GDK_BACKEND"] = "x11"
import gi
gi.require_version("Gtk", "3.0"); gi.require_version("WebKit2", "4.1")
from gi.repository import Gtk, GLib, WebKit2
URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4321/devteam-engine/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out"); os.makedirs(OUT, exist_ok=True)
HELP = """const $=q=>document.querySelector(q),wait=ms=>new Promise(r=>setTimeout(r,ms)),ok=(v,m)=>{if(!v)throw new Error(m)};
const to=y=>scrollTo({top:y,behavior:'instant'}),press=n=>$(`[data-do="${n}"]`).click(),state=()=>$('[data-gate]').dataset.state;
const sweep=async()=>{for(let y=0;y<document.documentElement.scrollHeight;y+=600){to(y);await wait(70)}};"""
CASES = [
 ("load: fonts, images, title", 1440, 0, "await wait(500);await document.fonts.ready;for(const f of ['Format 1452','B612'])ok(document.fonts.check(`20px \"${f}\"`),f);return document.title"),
 ("hero is live", 1440, 0, "await wait(600);ok($('.loom.is-live'),'no WebGL');to(850);await wait(1200);return 'canvas '+$('.loom canvas').width+'x'+$('.loom canvas').height"),
 ("gate: refused, failure, fix, pass, edit", 1440, 0, "$('.verdict').scrollIntoView();press('claim');ok(state()==='no','claim');press('run');await wait(1700);ok(state()==='no'&&document.querySelectorAll('[data-result=fail]').length===1,'failure');press('fix');press('run');await wait(1700);ok(state()==='go','pass '+state());press('edit');ok(state()==='no','edit');await wait(800)"),
 ("gate: rapid clicks never open it", 1440, 0, "for(let i=0;i<12;i++){press(i%3?'claim':'run');await wait(50)}await wait(1700);ok(state()==='no',state())"),
 ("command center: plays, changes screen, pauses", 1440, 0, "$('[data-term=wide]').scrollIntoView();await wait(900);ok($('[data-play]').textContent==='Pause','plays');for(const [k,w] of [['2','agents'],['3','tasks:'],['6','engineering']]){$(`[data-screen=\"${k}\"]`).click();await wait(150);ok($('[data-term=wide]').innerText.includes(w),k)}$('[data-play]').click();const f=$('[data-seek]').value;await wait(1100);ok($('[data-seek]').value===f,'pause');$('[data-screen=\"1\"]').click();await wait(300)"),
 ("after a full scroll every heading is in place", 1440, 0, "await sweep();await wait(1600);const h=[...document.querySelectorAll('h2 .line')].filter(l=>Math.abs(new DOMMatrix(getComputedStyle(l).transform).m42)>1).map(l=>l.textContent);ok(!h.length,h.join());ok([...document.images].filter(i=>i.src&&i.complete&&!i.naturalWidth).length===0,'broken image')"),
 ("motion switched off and on while running", 1440, 0, "to(2600);await wait(200);$('[data-motion-toggle]').click();await wait(400);ok(!$('.loom.is-live'),'still live');ok(!$('.poster').hidden,'no still');$('[data-motion-toggle]').click();await wait(900);ok($('.loom.is-live'),'did not return');localStorage.removeItem('motion')"),
 ("bar follows the section", 1440, 0, "for(const i of ['gate','record']){$(`nav a[href=\"#${i}\"]`).click();await wait(1700);ok($('nav [aria-current]')?.hash==='#'+i,i)}"),
 ("reduced motion: still, complete, replay by choice", 1440, 1, "await sweep();ok(document.documentElement.dataset.motion==='reduce','not reduced');ok(!$('.loom.is-live'),'canvas');ok($('.poster').naturalWidth>0,'still');ok($('[data-play]').textContent==='Play','autoplay');$('[data-term=wide]').scrollIntoView();$('[data-play]').click();await wait(700);ok($('[data-play]').textContent==='Pause','choice')"),
 *[(f"reflow at {w}", w, 0, f"await sweep();const w={w};ok(innerWidth===w,'width '+innerWidth);const o=document.documentElement.scrollWidth-w;ok(o<=0,'overflow '+o);const c=[...document.querySelectorAll('h1 .l > span,h2,h3,.plate,.verdict,.top a')].filter(e=>e.getBoundingClientRect().right>w+1).map(e=>e.textContent.slice(0,30));ok(!c.length,c.join());to(0);await wait(500)") for w in (320, 390, 820, 1920)],
 ("Portuguese: chosen by click, in the same section, and remembered", 1440, 0, "to($('#record').getBoundingClientRect().top+scrollY-64);await wait(500);$('[data-lang=pt-BR]').click();return 'NEXT'"),
 ("crew, mission and glass draw", 1440, 0, "await sweep();for(const q of ['[data-big]','[data-stage]','[data-door]','[data-glass]','[data-asleep]']){const c=$(q),d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let n=0;for(let i=3;i<d.length;i+=4)n+=d[i]>200;ok(n>300,q+' is empty')}$('[data-role=qa]').click();ok($('[data-name]').textContent==='QA','role')"),
]
results = []
def run(case, then):
    name, width, still, body = case
    Gtk.Settings.get_default().set_property("gtk-enable-animations", not still)      # what prefers-reduced-motion follows; this process only
    context = WebKit2.WebContext.new_ephemeral(); context.set_preferred_languages(['en-US']); seen = []
    win = Gtk.OffscreenWindow(); win.set_default_size(width, 844 if width < 900 else 900)
    view = WebKit2.WebView.new_with_context(context); view.set_size_request(width, 844 if width < 900 else 900); win.add(view); win.show_all()
    def finished(v, res):
        try: r = json.loads(v.call_async_javascript_function_finish(res).to_string()); results.append((r["ok"], name, r["info"]))
        except Exception as e: results.append((False, name, str(e)[:300]))
        def shot(v2, res2):
            try: v2.get_snapshot_finish(res2).write_to_png(f"{OUT}/webkit-{''.join(c if c.isalnum() else '-' for c in name)}.png")
            except Exception as e: print("no screenshot:", e)
            win.destroy(); then()
        if name.startswith('Portuguese') and not seen: seen.append(results.pop()); return
        v.get_snapshot(WebKit2.SnapshotRegion.VISIBLE, WebKit2.SnapshotOptions.NONE, None, shot)
    def loaded(v, event):
        if event == WebKit2.LoadEvent.FINISHED:
            if name.startswith('Portuguese') and seen: js = HELP + "await wait(500);const r=$('#record').getBoundingClientRect();return JSON.stringify({ok:document.documentElement.lang==='pt-BR'&&Math.abs(r.top-64)<60&&localStorage.getItem('lang')==='pt-BR',info:location.pathname+' at '+Math.round(r.top)})"; return v.call_async_javascript_function(js, -1, None, None, None, None, finished)
            js = HELP + "const errs=[];addEventListener('error',e=>errs.push(e.message));try{await wait(700);const info=await(async()=>{" + body + "})();if(errs.length)throw new Error(errs.join());return JSON.stringify({ok:true,info:info??''})}catch(e){return JSON.stringify({ok:false,info:e.message})}"
            v.call_async_javascript_function(js, -1, None, None, None, None, finished)
    view.connect("load-changed", loaded); view.load_uri(URL)
queue = list(CASES)
def step():
    if queue: run(queue.pop(0), step)
    else: Gtk.main_quit()
GLib.timeout_add_seconds(100, lambda: (results.append((False, "time limit", "")), Gtk.main_quit()))
for _ in range(1): step()
Gtk.main()
for good, name, info in results: print("PASS" if good else "FAIL", name, f"- {info}" if info else "")
print(f"webkitgtk {WebKit2.get_major_version()}.{WebKit2.get_minor_version()}.{WebKit2.get_micro_version()}\n{sum(r[0] for r in results)}/{len(CASES)} passed")
sys.exit(0 if len(results) == len(CASES) and all(r[0] for r in results) else 1)
