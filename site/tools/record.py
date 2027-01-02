# Runs the released dte-tui --demo in a pty and stores its screens as styled cells. usage: record.py DTE_TUI '[[SECOND,KEYS],...]' OUT.json SECONDS_AFTER
import os,pty,sys,time,json,select,fcntl,termios,struct,signal
import pyte
W,H=int(os.environ.get("CW",132)),int(os.environ.get("CH",38))
exe=sys.argv[1]; plan=json.loads(sys.argv[2]); out=sys.argv[3]
pid,fd=pty.fork()
if pid==0:
    os.environ.update(TERM="xterm-256color",COLORTERM="truecolor",LANG="C.UTF-8"); os.execv(exe,[exe,"--demo"])
fcntl.ioctl(fd,termios.TIOCSWINSZ,struct.pack("HHHH",H,W,0,0))
scr=pyte.Screen(W,H); st=pyte.ByteStream(scr)
def snap():
    rows=[]
    for y in range(H):
        runs=[];cur=None
        for x in range(W):
            c=scr.buffer[y][x]; fg,bg=(c.bg,c.fg) if c.reverse else (c.fg,c.bg); k=(fg,bg,int(c.bold))
            if cur and cur[0]==k: cur[1]+=c.data
            else: cur=[k,c.data]; runs.append(cur)
        rows.append([[*k,t] for k,t in runs])
    return rows
t0=time.time(); frames=[]; last=0; plan.sort()
end=plan[-1][0]+float(sys.argv[4])
while time.time()-t0<end:
    r,_,_=select.select([fd],[],[],.02)
    if r:
        try: st.feed(os.read(fd,65536))
        except OSError: break
    t=time.time()-t0
    while plan and t>=plan[0][0]: os.write(fd,plan.pop(0)[1].encode())
    if t-last>=.25: last=t; frames.append([round(t,2),snap()])
os.kill(pid,signal.SIGTERM)
json.dump(frames,open(out,"w"),ensure_ascii=False); print(len(frames),"frames")
