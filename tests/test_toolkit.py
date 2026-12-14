import contextlib, hashlib, json, tempfile, threading, unittest, urllib.request, urllib.parse, shutil, subprocess
from pathlib import Path
from http.server import ThreadingHTTPServer
import toolkit as t

class ToolkitTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.work=Path(self.temp.name);self.db=t.database(self.work)
    def tearDown(self): self.db.close();self.temp.cleanup()
    def seed(self):return t.add_recording(self.db,'/private/example.mp4','a'*64,25001)
    def observation(self,label='ACTIVE',sensor='test'):
        return {'segment':1,'sensor':sensor,'config':'v1','label':label,'note':'private note','payload':{'test':True}}
    def test_tail(self):self.assertEqual(t.intervals(25001),[(0,10000),(10000,20000),(20000,25001)])
    def test_duplicate(self):self.seed();self.seed();self.assertEqual(len(t.effective(self.db)),3)
    def test_empty_unknown(self):self.seed();self.assertTrue(all(x['label']=='UNKNOWN' for x in t.effective(self.db)))
    def test_import_replay(self):
        self.seed();x=self.observation();t.observe(self.db,x);t.observe(self.db,x);self.assertEqual(self.db.execute('SELECT count(*) FROM observations').fetchone()[0],1)
    def test_conflict(self):
        self.seed();t.observe(self.db,self.observation());t.observe(self.db,self.observation('REST_COMPATIBLE','second'));self.assertEqual(t.effective(self.db)[0]['label'],'UNKNOWN')
    def test_correction_restart(self):
        self.seed();t.observe(self.db,self.observation());t.correct(self.db,1,'REST_COMPATIBLE','private text');t.correct(self.db,1,'UNKNOWN');
        with contextlib.closing(t.database(self.work)) as c:
            r=t.effective(c)[0];self.assertEqual(r['label'],'UNKNOWN');self.assertEqual(r['machine'],'ACTIVE');self.assertEqual(c.execute('SELECT count(*) FROM corrections').fetchone()[0],2)
    def test_report_privacy(self):
        self.seed();t.observe(self.db,self.observation());t.correct(self.db,1,'ACTIVE','private text');s=t.report(self.db,self.work).read_text();self.assertNotIn('example.mp4',s);self.assertNotIn('private text',s);self.assertNotIn('private note',s);self.assertNotIn('a'*64,s)
    def test_timing(self):
        self.assertEqual(t.clamp_interval(0,10,9.99975),(0,9.99975));self.assertEqual(t.clamp_interval(0,10,9.988125),(0,9.988125));self.assertIsNone(t.clamp_interval(0,29.98,10))
    def test_parser(self):
        final='PHONE: yes\nMOVEMENT: no\nOTHER: unknown\nVOCAL: unknown';self.assertEqual(t.parse_tags('<think>PHONE: no</think>'+final)['PHONE'],'yes');self.assertIsNone(t.parse_tags('<think>'+final));self.assertIsNone(t.parse_tags(final+'\nPHONE: no'))
    def test_clock(self):
        a=[{'offset_s':0,'reading':'2000-01-01 23:59:50'},{'offset_s':20,'reading':'2000-01-02 00:00:10'}];self.assertEqual(t.clock_bounds(a,10,20)['start'],'2000-01-02 00:00:00.000');self.assertEqual(t.clock_bounds(a,10,30)['status'],'unavailable');a[1]['reading']='2000-01-02 00:05:10';self.assertEqual(t.clock_bounds(a,10,20)['status'],'unavailable')
    def test_devices(self):self.assertEqual(t.gpu_devices('Available devices:\n  (none)'),[]);self.assertEqual(t.gpu_devices('Vulkan1: Example discrete device')[0]['id'],'Vulkan1')
    def test_http_correction(self):
        self.seed();server=ThreadingHTTPServer(('127.0.0.1',0),t.handler(self.work,'fixture-token'));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();url=f'http://127.0.0.1:{server.server_port}'
        try:
            self.assertIn(b'Local review',urllib.request.urlopen(url,timeout=5).read());data=urllib.parse.urlencode({'token':'fixture-token','id':'1','label':'ACTIVE','note':'test','pending':'1'}).encode();urllib.request.urlopen(url+'/save',data=data,timeout=5).read();self.assertEqual(t.effective(self.db)[0]['label'],'ACTIVE');self.assertIn(b'Human-reviewed',urllib.request.urlopen(url+'/report',timeout=5).read())
        finally:server.shutdown();server.server_close();thread.join()
    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'Existing FFmpeg required')
    def test_real_synthetic_clip(self):
        t.demo(self.work,self.db);r=t.effective(self.db)[0];p=t.clip(self.work,r);x=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(p)]));self.assertEqual({s['codec_type'] for s in x['streams']},{'audio','video'});self.assertEqual(t.clip(self.work,r),p)

if __name__=='__main__':unittest.main()
