#!/usr/bin/env python3
"""Local video annotation starter. Standard library; FFmpeg for media operations."""
import argparse, contextlib, hashlib, html, json, os, re, secrets, shutil, sqlite3, subprocess, sys
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

LABELS = ('ACTIVE', 'REST_COMPATIBLE', 'UNKNOWN')
EXTENSIONS = {'.mp4', '.mkv', '.mov', '.avi', '.webm'}

def require(ok, msg):
    if not ok: raise ValueError(msg)

def canonical(x): return json.dumps(x, sort_keys=True, separators=(',', ':'), allow_nan=False)
def fingerprint(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024), b''): h.update(block)
    return h.hexdigest()

def intervals(duration_ms, step_ms=10000):
    require(isinstance(duration_ms,int) and duration_ms>0 and step_ms>0,'Invalid duration or step')
    return [(a,min(a+step_ms,duration_ms)) for a in range(0,duration_ms,step_ms)]

def clamp_interval(start,end,clip_len,tolerance=.05):
    """Accept tiny decoder boundary rounding, reject substantial overrun."""
    import math
    if not all(math.isfinite(x) for x in (start,end,clip_len,tolerance)): return None
    if tolerance<0 or not 0<=start<min(end,clip_len) or end>clip_len+tolerance: return None
    return (start,min(end,clip_len))

def parse_tags(raw, fields=('PHONE','MOVEMENT','OTHER','VOCAL')):
    """Ignore balanced leading reasoning blocks; reject unfinished/duplicate fields."""
    s=raw.strip()
    while re.match(r'^<think\s*>',s,re.I):
        m=re.match(r'^<think\s*>(.*?)</think\s*>',s,re.I|re.S)
        if not m or re.search(r'</?think\b',m[1],re.I): return None
        s=s[m.end():].strip()
    if re.search(r'</?think\b',s,re.I): return None
    out={}
    for line in s.splitlines():
        if not line.strip(): continue
        m=re.fullmatch(r'\s*([A-Z_]+)\s*:\s*(yes|no|unknown)\s*[.!]?\s*',line,re.I)
        if not m or m[1].upper() not in fields or m[1].upper() in out:return None
        out[m[1].upper()]=m[2].lower()
    return out if set(out)==set(fields) else None

def clock_bounds(anchors,a,b,max_gap=250):
    """Conservative estimated wall times, no filename inference or extrapolation."""
    require(0<=a<b,'Invalid time interval')
    good=sorted((float(x['offset_s']),datetime.fromisoformat(x['reading'])-timedelta(seconds=float(x['offset_s']))) for x in anchors)
    require(all(t.tzinfo is None for _,t in good),'Use naive camera wall times consistently')
    for (p,o),(q,z) in zip(good,good[1:]):
        if p<=a<b<=q and 0<q-p<=max_gap and abs((o-z).total_seconds())<=1.1:
            off=o+(z-o)/2
            return {'start':(off+timedelta(seconds=a)).isoformat(sep=' ',timespec='milliseconds'),'end':(off+timedelta(seconds=b)).isoformat(sep=' ',timespec='milliseconds'),'status':'estimated'}
    return {'start':None,'end':None,'status':'unavailable'}

def gpu_devices(text):
    """A device listing is discovery, not proof of accelerated inference."""
    return [{'id':m[1],'description':m[2]} for m in re.finditer(r'^\s*((?:Vulkan|ROCm|CUDA|HIP)\d+)\s*:\s*([^\n]+)',text,re.M|re.I)]

def executable(name):
    p=shutil.which(name); require(p,f'{name} not found. Install it yourself if desired; no download attempted.'); return p

def media_duration(path):
    r=subprocess.run([executable('ffprobe'),'-v','error','-select_streams','v:0','-show_entries','stream=duration:format=duration','-of','json',str(path)],capture_output=True,text=True,check=True,timeout=60)
    x=json.loads(r.stdout);require(x.get('streams'),'No video stream')
    v=x['streams'][0].get('duration');v=x.get('format',{}).get('duration') if v in (None,'N/A') else v
    return round(float(v)*1000)

def database(work):
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(work/'review.sqlite',timeout=30);c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA synchronous=FULL')
    c.executescript('''CREATE TABLE IF NOT EXISTS recordings(id INTEGER PRIMARY KEY, sha TEXT UNIQUE NOT NULL, path TEXT NOT NULL, duration_ms INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS segments(id INTEGER PRIMARY KEY, recording INTEGER NOT NULL REFERENCES recordings(id), a INTEGER NOT NULL, b INTEGER NOT NULL, UNIQUE(recording,a), CHECK(a>=0 AND b>a));
    CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY, segment INTEGER NOT NULL REFERENCES segments(id), sensor TEXT NOT NULL, config TEXT NOT NULL, label TEXT NOT NULL, note TEXT NOT NULL, payload TEXT NOT NULL, digest TEXT UNIQUE NOT NULL);
    CREATE TABLE IF NOT EXISTS corrections(id INTEGER PRIMARY KEY, segment INTEGER NOT NULL REFERENCES segments(id), label TEXT NOT NULL, note TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS obs_segment ON observations(segment,sensor,config,id);
    CREATE INDEX IF NOT EXISTS corrections_segment ON corrections(segment,id);''');return c

def add_recording(c,path,sha,duration):
    require(re.fullmatch('[0-9a-f]{64}',sha) is not None,'Invalid source fingerprint')
    with c:
        row=c.execute('SELECT id,duration_ms FROM recordings WHERE sha=?',(sha,)).fetchone()
        if row:
            require(row['duration_ms']==duration,'Same source has conflicting duration');c.execute('UPDATE recordings SET path=? WHERE id=?',(str(path),row['id']));return row['id']
        rid=c.execute('INSERT INTO recordings(sha,path,duration_ms) VALUES(?,?,?)',(sha,str(path),duration)).lastrowid
        c.executemany('INSERT INTO segments(recording,a,b) VALUES(?,?,?)',[(rid,a,b) for a,b in intervals(duration)])
        return rid

def ingest(c,source):
    source=Path(source).resolve();require(source.is_dir(),'Source directory missing')
    files=sorted(p for p in source.rglob('*') if p.is_file() and p.suffix.lower() in EXTENSIONS)
    require(files,'No supported videos found')
    for p in files:
        rid=add_recording(c,p,fingerprint(p),media_duration(p));print('Indexed recording',rid,flush=True)

def observe(c,x):
    require(set(x)=={'segment','sensor','config','label','note','payload'},'Unexpected observation fields')
    require(type(x['segment']) is int and x['label'] in LABELS and isinstance(x['sensor'],str) and x['sensor'].strip() and isinstance(x['config'],str) and x['config'].strip() and isinstance(x['note'],str),'Invalid observation')
    d=hashlib.sha256(canonical(x).encode()).hexdigest()
    with c:
        c.execute('INSERT OR IGNORE INTO observations(segment,sensor,config,label,note,payload,digest) VALUES(?,?,?,?,?,?,?)',(x['segment'],x['sensor'],x['config'],x['label'],x['note'],canonical(x['payload']),d))

def correct(c,sid,label,note=''):
    require(type(sid) is int and label in LABELS and isinstance(note,str) and len(note)<=4000,'Invalid correction')
    with c:c.execute('INSERT INTO corrections(segment,label,note) VALUES(?,?,?)',(sid,label,note))

def effective(c):
    rows=[]
    # Latest result for each sensor+configuration. A conflicting result stays UNKNOWN.
    for r in c.execute('''SELECT s.*,r.path,r.sha, h.label AS human_label,h.note AS human_note
      FROM segments s JOIN recordings r ON r.id=s.recording LEFT JOIN corrections h ON h.id=(SELECT MAX(id) FROM corrections WHERE segment=s.id) ORDER BY s.recording,s.a'''):
        x=dict(r);obs=c.execute('''SELECT o.label FROM observations o WHERE o.segment=? AND o.id=(SELECT MAX(i.id) FROM observations i WHERE i.segment=o.segment AND i.sensor=o.sensor AND i.config=o.config)''',(r['id'],)).fetchall()
        labels={a[0] for a in obs};machine=next(iter(labels)) if len(labels)==1 else 'UNKNOWN'
        x.update(machine=machine,label=x['human_label'] or machine,reviewed=x['human_label'] is not None,observations=len(obs));rows.append(x)
    return rows

def duration(ms): return f'{ms//3600000}h {(ms//60000)%60:02}m {(ms//1000)%60:02}s'
def e(x): return html.escape(str(x),quote=True)
STYLE='body{font:16px system-ui,sans-serif;max-width:1050px;margin:32px auto;padding:0 16px;color:#17212b;background:#fff}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:10px;text-align:left}button,select,input,textarea{font:inherit;padding:8px}video{width:min(100%,760px);background:#222}a{color:#145a94}.notice{background:#f0f3f6;padding:12px}section{margin:20px 0}.scroll{overflow:auto}small{color:#465361}'
def page(title,body):return '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+e(title)+'</title><style>'+STYLE+'</style><h1>'+e(title)+'</h1>'+body+'</html>'

def report(c,work):
    rr=effective(c);tot={k:0 for k in LABELS};reviewed=0;examined=0
    for r in rr:
        d=r['b']-r['a'];tot[r['label']]+=d;reviewed+=d*r['reviewed'];examined+=d*bool(r['observations'])
    body='<p class="notice">Behavioural observation only. Rest-compatible footage is not proof of sleep. Unknown includes missing or conflicting observations. Recorded duration may double-count overlapping recordings.</p><table><tr><th>Observation</th><th>Recorded duration</th></tr>'
    for k,v in tot.items():body+=f'<tr><td>{e(k)}</td><td>{duration(v)}</td></tr>'
    body+=f'</table><p>{len(rr)} intervals. Human-reviewed: {duration(reviewed)}. Machine observations available: {duration(examined)}.</p><h2>Timeline (playback offsets, not camera clock)</h2><div class="scroll"><table><tr><th>Recording</th><th>From</th><th>To</th><th>Label</th><th>Human reviewed</th></tr>'
    for r in rr:body+=f'<tr><td>{r["recording"]}</td><td>{r["a"]/1000:.3f}s</td><td>{r["b"]/1000:.3f}s</td><td>{e(r["label"])}</td><td>{"Yes" if r["reviewed"] else "No"}</td></tr>'
    target=Path(work)/'report.html';tmp=target.with_name('report.'+secrets.token_hex(6)+'.tmp');tmp.write_text(page('Video observation report',body+'</table></div>'),encoding='utf-8');os.replace(tmp,target);return target

def clip(work,r):
    p=Path(r['path']);require(p.is_file() and fingerprint(p)==r['sha'],'Source changed or unavailable')
    folder=Path(work)/'clips';folder.mkdir(exist_ok=True);out=folder/f'{r["id"]}.mp4'
    if out.exists():return out
    tmp=folder/f'{r["id"]}.{secrets.token_hex(6)}.tmp.mp4'
    try:
        subprocess.run([executable('ffmpeg'),'-nostdin','-v','error','-y','-ss',str(r['a']/1000),'-i',str(p),'-t',str((r['b']-r['a'])/1000),'-map','0:v:0','-map','0:a:0?','-c:v','libx264','-preset','veryfast','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(tmp)],check=True,timeout=180,capture_output=True);os.replace(tmp,out)
    finally:tmp.unlink(missing_ok=True)
    return out

def handler(work,token):
    class H(BaseHTTPRequestHandler):
        def send(self,data,kind='text/html; charset=utf-8',status=200):
            if isinstance(data,str):data=data.encode()
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(data)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; media-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'");self.end_headers();self.wfile.write(data)
        def host_ok(self):return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
        def do_GET(self):
            if not self.host_ok():return self.send('Invalid host',status=403)
            try:
                u=urlsplit(self.path);q=parse_qs(u.query);sid=int(q.get('id',['0'])[0]);pending=q.get('pending',['1'])[0]=='1'
                with contextlib.closing(database(work)) as c:
                    if u.path=='/report':return self.send(report(c,work).read_bytes())
                    rr=effective(c)
                    if u.path=='/clip':
                        r=next(x for x in rr if x['id']==sid);return self.send(clip(work,r).read_bytes(),'video/mp4')
                    if u.path!='/':return self.send('Not found',status=404)
                    visible=[x for x in rr if not pending or not x['reviewed']];r=next((x for x in rr if x['id']==sid),visible[0] if visible else None)
                    body=f'<p><a href="/report" target="_blank">Report</a> | <a href="/?pending={int(not pending)}">{"Show all" if pending else "Show pending"}</a></p><p>{len(visible)} matching intervals; {sum(x["reviewed"] for x in rr)} reviewed.</p>'
                    if r:
                        body+=f'<h2>Recording {r["recording"]} | {r["a"]/1000:.3f}s - {r["b"]/1000:.3f}s</h2><video controls preload="none" src="/clip?id={r["id"]}"></video><p>Machine: {e(r["machine"])} | Current: {e(r["label"])}</p><form method="post" action="/save"><input type="hidden" name="token" value="{token}"><input type="hidden" name="id" value="{r["id"]}"><input type="hidden" name="pending" value="{int(pending)}"><label>Optional note <input name="note" maxlength="4000" value="{e(r["human_note"] or "")}"></label><p>'
                        for label in LABELS:body+=f'<button name="label" value="{label}">{label}</button> '
                        body+='</p></form>'
                    body+='<h2>Intervals</h2><table><tr><th>Recording</th><th>Playback</th><th>Current label</th></tr>'
                    # Bounded page; direct links allow choosing earlier reviewed intervals.
                    offset=max(0,int(q.get('offset',['0'])[0]));
                    for x in visible[offset:offset+100]:body+=f'<tr><td>{x["recording"]}</td><td><a href="/?id={x["id"]}&amp;pending={int(pending)}&amp;offset={offset}">{x["a"]/1000:.3f}s</a></td><td>{e(x["label"])}</td></tr>'
                    body+='</table>'
                    if offset:body+=f'<a href="/?pending={int(pending)}&amp;offset={max(0,offset-100)}">Previous page</a> '
                    if offset+100<len(visible):body+=f'<a href="/?pending={int(pending)}&amp;offset={offset+100}">Next page</a>'
                    self.send(page('Local review',body))
            except (ValueError,StopIteration,KeyError,FileNotFoundError,subprocess.SubprocessError):self.send('Request or media unavailable. Check the local source and tools.',status=400)
        def do_POST(self):
            if not self.host_ok() or self.path!='/save':return self.send('Forbidden',status=403)
            try:
                size=int(self.headers.get('Content-Length','0'));require(0<size<=20000,'Bad request size');q=parse_qs(self.rfile.read(size).decode(),keep_blank_values=True);require(secrets.compare_digest(q['token'][0],token),'Invalid token')
                with contextlib.closing(database(work)) as c:correct(c,int(q['id'][0]),q['label'][0],q.get('note',[''])[0]);report(c,work)
                self.send_response(303);self.send_header('Location','/?pending='+('0' if q.get('pending',['1'])[0]=='0' else '1'));self.end_headers()
            except (ValueError,KeyError,sqlite3.Error):self.send('Correction rejected',status=400)
    return H

def demo(work,c):
    folder=work/'synthetic';folder.mkdir(exist_ok=True);p=folder/'demo.mp4'
    if not p.exists():
        subprocess.run([executable('ffmpeg'),'-nostdin','-v','error','-y','-f','lavfi','-i','testsrc2=size=320x180:rate=10','-f','lavfi','-i','sine=frequency=440:sample_rate=16000','-t','25','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(p)],check=True,timeout=90)
    ingest(c,folder)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True,help='Private working directory outside repository');sp=p.add_subparsers(dest='cmd',required=True)
    a=sp.add_parser('index');a.add_argument('source',type=Path);sp.add_parser('demo');sp.add_parser('report');sp.add_parser('serve');a=sp.add_parser('import');a.add_argument('jsonl',type=Path);sp.add_parser('list');a=sp.add_parser('devices');a.add_argument('server',type=Path)
    x=p.parse_args();os.umask(0o077);work=x.work.resolve()
    if x.cmd=='devices':
        r=subprocess.run([str(x.server.resolve()),'--list-devices'],capture_output=True,text=True,timeout=30);require(r.returncode==0,'Device discovery failed');print(json.dumps(gpu_devices(r.stdout+'\n'+r.stderr),indent=2));print('Discovery only: verify actual GPU execution separately.');return
    with contextlib.closing(database(work)) as c:
        if x.cmd=='index':ingest(c,x.source)
        elif x.cmd=='demo':demo(work,c)
        elif x.cmd=='import':
            with x.jsonl.open() as f:
                for line in f:
                    if line.strip():observe(c,json.loads(line))
        elif x.cmd=='list':
            for r in effective(c):print(canonical({k:r[k] for k in ('id','recording','a','b','label','reviewed')}))
        if x.cmd!='list':print(report(c,work))
    if x.cmd=='serve':
        with ThreadingHTTPServer(('127.0.0.1',0),handler(work,secrets.token_urlsafe(32))) as s:
            print(f'Open http://127.0.0.1:{s.server_port}/ in your browser. Ctrl+C to stop.',flush=True)
            try:s.serve_forever()
            except KeyboardInterrupt:pass
if __name__=='__main__':main()
