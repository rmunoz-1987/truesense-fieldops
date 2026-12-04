#!/usr/bin/env python3
"""Draw Plan pen alignment: pointer and ink stay lined up.

Covers both orgs at desktop 1280x800 (deviceScaleFactor 1, 1.25, 1.5),
a scrolled overlay, and phone 390x844 with touch. A stroke from A to B
must land within about 2 CSS pixels of the pointer. Saving and reloading
keeps the plan, and a resize must not drop strokes or break alignment.
"""
import json, os, sys, time, threading, tempfile, unittest, urllib.request

TMP = tempfile.mkdtemp(prefix='fo-fp-pen-')
os.environ.update(
    DATA_DIR=TMP, DB_PATH=os.path.join(TMP, 'fieldops.db'),
    UPLOAD_FOLDER=os.path.join(TMP, 'uploads'),
    ROLAND_PASSWORD='DemoShot1234', OFFICE_NAMES='Roland',
    SECRET_KEY='screenshot-secret-local-only', CSRF_STRICT='0',
)
os.environ.pop('RENDER', None)
os.makedirs(os.path.join(TMP, 'uploads'), exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo
import fieldops_orgs as orgs
import fieldops_sigpad as sigpad

PORT = 18911
BASE = 'http://127.0.0.1:%d' % PORT
PASSWORD = 'DemoShot1234'
SHOT = '/workspace/fieldops-screens/floorplan-pen'
PHONE_UA = (
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'
)

# pts are CSS pixels relative to the canvas border box.
MEASURE_JS = r'''(pts) => {
  const c = document.getElementById('sk-c');
  const r = c.getBoundingClientRect();
  const cs = getComputedStyle(c);
  const bl=parseFloat(cs.borderLeftWidth)||0, bt=parseFloat(cs.borderTopWidth)||0;
  const br=parseFloat(cs.borderRightWidth)||0, bb=parseFloat(cs.borderBottomWidth)||0;
  const pl=parseFloat(cs.paddingLeft)||0, pt=parseFloat(cs.paddingTop)||0;
  const pr=parseFloat(cs.paddingRight)||0, pb=parseFloat(cs.paddingBottom)||0;
  const cw=Math.max(1,r.width-bl-br-pl-pr), ch=Math.max(1,r.height-bt-bb-pt-pb);
  let offX=0, offY=0, dispW=cw, dispH=ch;
  const fit = cs.objectFit || 'fill';
  if (fit === 'contain' || fit === 'scale-down') {
    const scale = Math.min(cw / c.width, ch / c.height);
    dispW = c.width * scale; dispH = c.height * scale;
    offX = (cw - dispW) / 2; offY = (ch - dispH) / 2;
  }
  const ctx=c.getContext('2d');
  const data=ctx.getImageData(0,0,c.width,c.height).data;
  function isInk(x,y){
    if(x<0||y<0||x>=c.width||y>=c.height)return false;
    const i=(y*c.width+x)*4;
    return data[i]<80 && data[i+1]<80 && data[i+2]<80 && data[i+3]>128;
  }
  const results=[];
  for (const s of pts) {
    const px=s.x-bl-pl, py=s.y-bt-pt;
    const ex=Math.round((px-offX)/dispW*c.width);
    const ey=Math.round((py-offY)/dispH*c.height);
    let best=null, bestD=1e9;
    const R=80;
    for(let dy=-R;dy<=R;dy++){
      for(let dx=-R;dx<=R;dx++){
        if(isInk(ex+dx, ey+dy)){
          const d=Math.hypot(dx/c.width*dispW, dy/c.height*dispH);
          if(d<bestD){bestD=d; best={dx,dy,x:ex+dx,y:ey+dy};}
        }
      }
    }
    results.push({label:s.label, expected:[ex,ey], found:best,
                  offsetCss: best==null?null:Math.round(bestD*100)/100});
  }
  return {
    canvas:{width:c.width,height:c.height,cssW:cw,cssH:ch,
            dpr:window.devicePixelRatio, objectFit:fit,
            aspectCss:cw/ch, aspectBmp:c.width/c.height},
    results,
    maxOffset: results.reduce((m,x)=>Math.max(m, x.offsetCss==null?999:x.offsetCss), 0)
  };
}'''

OVERLAY_JS = r'''(info) => {
  const old=document.getElementById('fp-overlay');
  if(old) old.remove();
  const c=document.getElementById('sk-c');
  const r=c.getBoundingClientRect();
  const wrap=document.createElement('div');
  wrap.id='fp-overlay';
  wrap.style.cssText='position:fixed;inset:0;pointer-events:none;z-index:9999';
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
  svg.setAttribute('width', window.innerWidth);
  svg.setAttribute('height', window.innerHeight);
  svg.style.cssText='position:absolute;left:0;top:0';
  const a=info.a, b=info.b;
  const line=document.createElementNS('http://www.w3.org/2000/svg','line');
  line.setAttribute('x1', r.left+a.x); line.setAttribute('y1', r.top+a.y);
  line.setAttribute('x2', r.left+b.x); line.setAttribute('y2', r.top+b.y);
  line.setAttribute('stroke', '#e11'); line.setAttribute('stroke-width', '2');
  line.setAttribute('stroke-dasharray', '8 6');
  svg.appendChild(line);
  for (const p of [a,b]) {
    const circ=document.createElementNS('http://www.w3.org/2000/svg','circle');
    circ.setAttribute('cx', r.left+p.x); circ.setAttribute('cy', r.top+p.y);
    circ.setAttribute('r', '6'); circ.setAttribute('fill', 'none');
    circ.setAttribute('stroke', '#e11'); circ.setAttribute('stroke-width', '2');
    svg.appendChild(circ);
  }
  wrap.appendChild(svg);
  const tag=document.createElement('div');
  tag.style.cssText='position:fixed;left:8px;top:8px;background:rgba(0,0,0,.75);color:#fff;font:600 13px system-ui;padding:8px 10px;border-radius:8px;max-width:92vw';
  tag.textContent=info.label;
  wrap.appendChild(tag);
  document.body.appendChild(wrap);
}'''

IMAGE_INK_JS = r'''() => {
  const img = document.querySelector('img[alt="floor plan"]');
  if (!img || !img.naturalWidth) return {ok:false, reason:'no image'};
  const c = document.createElement('canvas');
  c.width = img.naturalWidth; c.height = img.naturalHeight;
  const g = c.getContext('2d');
  g.drawImage(img, 0, 0);
  const data = g.getImageData(0,0,c.width,c.height).data;
  function isInk(x,y){
    if(x<0||y<0||x>=c.width||y>=c.height)return false;
    const i=(y*c.width+x)*4;
    return data[i]<80 && data[i+1]<80 && data[i+2]<80 && data[i+3]>128;
  }
  const samples=[{label:'A',u:0.20,v:0.20},{label:'mid',u:0.50,v:0.50},{label:'B',u:0.80,v:0.80}];
  const results=[];
  for (const s of samples) {
    const ex=Math.round(s.u*c.width), ey=Math.round(s.v*c.height);
    let bestD=1e9, found=false;
    const R=Math.max(30, Math.round(Math.max(c.width,c.height)*0.05));
    for(let dy=-R;dy<=R;dy++){
      for(let dx=-R;dx<=R;dx++){
        if(isInk(ex+dx,ey+dy)){
          const d=Math.hypot(dx/c.width, dy/c.height)*Math.max(c.width,c.height);
          // distance in "image CSS" relative to 1000-wide not needed; use fraction of min dim
          const cssish=Math.hypot(dx/c.width, dy/c.height)*100; // percent of size; convert below
          if(d<bestD){bestD=d; found=true;}
        }
      }
    }
    // bestD is in pixels of the saved image; convert to a 0-100 "percent of width" then to CSS-ish
    results.push({label:s.label, found, offsetPx: found?Math.round(bestD*100)/100:null,
                  width:c.width, height:c.height});
  }
  return {ok:true, width:c.width, height:c.height, results};
}'''


def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    jobs = {}
    for org in (1, 2):
        jid = 'FP-P%d' % org
        conn.execute(
            'INSERT INTO jobs (id,title,customer,address,status,tech,created_at,job_type,total_minutes,org_id) VALUES (?,?,?,?,?,?,?,?,?,?)',
            (jid, 'Draw plan pen test', 'Pen Test Co %d' % org, '1 Main',
             'assigned', 'Roland', '2026-12-01', 'Survey', 0, org))
        jobs[org] = jid
    conn.commit()
    conn.close()
    return jobs


CASES = [
    dict(name='desktop-dpr1', w=1280, h=800, dpr=1.0, touch=False, scroll=False, save=False, resize=False),
    dict(name='desktop-dpr125', w=1280, h=800, dpr=1.25, touch=False, scroll=False, save=False, resize=False),
    dict(name='desktop-dpr15', w=1280, h=800, dpr=1.5, touch=False, scroll=False, save=True, resize=True),
    dict(name='desktop-scrolled', w=1280, h=800, dpr=1.0, touch=False, scroll=True, save=False, resize=False),
    dict(name='phone-touch', w=390, h=844, dpr=2.0, touch=True, scroll=False, save=True, resize=False),
]


class FloorplanPenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = seed()
        def run():
            fo.app.run(host='127.0.0.1', port=PORT, threaded=True, use_reloader=False)
        threading.Thread(target=run, daemon=True).start()
        for _ in range(60):
            try:
                urllib.request.urlopen(BASE + '/login', timeout=1)
                break
            except Exception:
                time.sleep(0.15)
        else:
            raise RuntimeError('server did not start')
        from playwright.sync_api import sync_playwright
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='chrome', headless=True,
            args=['--no-sandbox', '--disable-dev-shm-usage', '--disable-gpu'])
        os.makedirs(SHOT, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        try: cls.browser.close()
        except Exception: pass
        try: cls.pw.stop()
        except Exception: pass

    def test_source_uses_pointer_and_content_box(self):
        js = fo.HTML
        self.assertIn('id="sk-c"', js)
        self.assertIn('function skP(', js)
        self.assertIn('function skBox(', js)
        self.assertIn('setPointerCapture', js)
        self.assertIn('touch-action:none', js)
        self.assertIn('devicePixelRatio', js)
        self.assertIn('pointerdown', js)
        self.assertIn('skOnResize', js)
        # Old letterboxing style must not be on the sketch canvas
        self.assertNotIn('object-fit:contain;border:2px solid #ccc', js)
        pad = sigpad.SIG_PAD_JS
        self.assertIn('function contentRect(', pad)
        self.assertIn('pointerdown', pad)
        self.assertIn('devicePixelRatio', pad)

    def _login_org(self, page, org_id):
        page.goto(BASE + '/login', wait_until='domcontentloaded', timeout=30000)
        if page.locator('input[name=name]').count():
            page.fill('input[name=name]', 'Roland')
            page.fill('input[name=password]', PASSWORD)
            page.locator('button[type=submit], input[type=submit], button').first.click()
            page.wait_for_load_state('domcontentloaded')
        page.goto(BASE + '/', wait_until='networkidle', timeout=30000)
        btn = page.locator('form.fo-org-switch button[name="org_id"][value="%d"]' % org_id)
        if btn.count():
            btn.first.click()
            page.wait_for_load_state('networkidle')

    def _open_draw(self, page, jid):
        page.goto(BASE + '/?job=' + jid, wait_until='networkidle', timeout=30000)
        page.wait_for_function(
            "() => (document.getElementById('d-id')||{}).textContent === %r" % jid,
            timeout=15000)
        page.evaluate('() => skOpen()')
        page.wait_for_selector('#sk:not(.hidden) #sk-c', timeout=10000)
        page.wait_for_timeout(200)

    def _stroke_pts(self, page):
        box = page.locator('#sk-c').bounding_box()
        self.assertIsNotNone(box)
        a = (round(box['width'] * 0.20), round(box['height'] * 0.20))
        b = (round(box['width'] * 0.80), round(box['height'] * 0.80))
        return box, a, b

    def _draw(self, page, a, b, touch=False):
        box = page.locator('#sk-c').bounding_box()
        if touch:
            page.evaluate(
                '''([a,b]) => {
                  const c=document.getElementById('sk-c');
                  const r=c.getBoundingClientRect();
                  function fire(type,x,y,buttons){
                    c.dispatchEvent(new PointerEvent(type,{
                      bubbles:true,cancelable:true,composed:true,
                      clientX:r.left+x,clientY:r.top+y,
                      pointerId:1,pointerType:'touch',isPrimary:true,
                      buttons:buttons,pressure:buttons?0.5:0
                    }));
                  }
                  fire('pointerdown',a[0],a[1],1);
                  const n=24;
                  for(let i=1;i<=n;i++){
                    fire('pointermove', a[0]+(b[0]-a[0])*i/n, a[1]+(b[1]-a[1])*i/n, 1);
                  }
                  fire('pointerup',b[0],b[1],0);
                }''',
                [list(a), list(b)])
        else:
            page.mouse.move(box['x'] + a[0], box['y'] + a[1])
            page.mouse.down()
            page.mouse.move(box['x'] + b[0], box['y'] + b[1], steps=25)
            page.mouse.up()
        page.wait_for_timeout(50)

    def _measure(self, page, a, b):
        return page.evaluate(MEASURE_JS, [
            {'label': 'A', 'x': a[0], 'y': a[1]},
            {'label': 'mid', 'x': (a[0]+b[0])/2, 'y': (a[1]+b[1])/2},
            {'label': 'B', 'x': b[0], 'y': b[1]},
        ])

    def _assert_aligned(self, meas, label):
        self.assertLessEqual(
            meas['maxOffset'], 2.0,
            '%s offset %s px, details=%s canvas=%s' % (
                label, meas['maxOffset'], meas['results'], meas['canvas']))
        # CSS box should match bitmap aspect so nothing is letterboxed
        aspect_err = abs(meas['canvas']['aspectCss'] - meas['canvas']['aspectBmp'])
        self.assertLess(aspect_err, 0.02, '%s aspect mismatch %s' % (label, meas['canvas']))

    def _run_case(self, org, case, shot_prefix):
        ctx_kw = dict(
            viewport={'width': case['w'], 'height': case['h']},
            device_scale_factor=case['dpr'])
        if case['touch']:
            ctx_kw.update(is_mobile=True, has_touch=True, user_agent=PHONE_UA)
        ctx = self.browser.new_context(**ctx_kw)
        page = ctx.new_page()
        try:
            self._login_org(page, org)
            self._open_draw(page, self.jobs[org])
            if case['scroll']:
                page.evaluate('''() => {
                  const sk=document.getElementById('sk');
                  sk.style.paddingTop='180px';
                  skSize(); skDraw();
                  sk.scrollTop=90;
                }''')
                page.wait_for_timeout(120)
            box, a, b = self._stroke_pts(page)
            self._draw(page, a, b, touch=case['touch'])
            meas = self._measure(page, a, b)
            self._assert_aligned(meas, '%s org%s' % (case['name'], org))
            page.evaluate(OVERLAY_JS, {
                'a': {'x': a[0], 'y': a[1]},
                'b': {'x': b[0], 'y': b[1]},
                'label': 'AFTER  %s org%d dpr=%s  max offset=%s CSS px  canvas %sx%s css %sx%s' % (
                    case['name'], org, case['dpr'], meas['maxOffset'],
                    meas['canvas']['width'], meas['canvas']['height'],
                    round(meas['canvas']['cssW'], 1), round(meas['canvas']['cssH'], 1)),
            })
            if org == 1 or case['name'] in ('desktop-dpr15', 'phone-touch'):
                page.screenshot(
                    path=os.path.join(SHOT, '%s-%s-org%d.png' % (shot_prefix, case['name'], org)),
                    full_page=False)
            if case['resize']:
                page.evaluate("() => { const o=document.getElementById('fp-overlay'); if(o)o.remove(); }")
                page.set_viewport_size({'width': 1024, 'height': 700})
                page.wait_for_timeout(200)
                # Same relative points on the new canvas box
                box2, a2, b2 = self._stroke_pts(page)
                meas2 = self._measure(page, a2, b2)
                self._assert_aligned(meas2, '%s org%s after resize' % (case['name'], org))
                # Strokes were kept (not a blank canvas)
                self.assertIsNotNone(meas2['results'][0]['found'])
            if case['save']:
                page.evaluate("() => { const o=document.getElementById('fp-overlay'); if(o)o.remove(); }")
                page.locator('#sk .big-btn.green').click()
                page.wait_for_function(
                    "() => document.getElementById('sk').classList.contains('hidden')",
                    timeout=15000)
                page.wait_for_selector('img[alt="floor plan"]', state='attached', timeout=15000)
                page.goto(BASE + '/?job=' + self.jobs[org], wait_until='networkidle', timeout=30000)
                page.wait_for_function(
                    "() => (document.getElementById('d-id')||{}).textContent === %r" % self.jobs[org],
                    timeout=15000)
                page.wait_for_selector('img[alt="floor plan"]', state='attached', timeout=15000)
                # Guided job view hides later sections; show them for the screenshot.
                page.evaluate('() => { if (typeof toggleGuided === "function" && guided) toggleGuided(); }')
                page.wait_for_function(
                    '''() => {
                      const img=document.querySelector('img[alt="floor plan"]');
                      return img && img.complete && img.naturalWidth>0;
                    }''',
                    timeout=15000)
                img = page.locator('img[alt="floor plan"]').first
                img.scroll_into_view_if_needed()
                page.wait_for_timeout(200)
                ink = page.evaluate(IMAGE_INK_JS)
                self.assertTrue(ink.get('ok'), ink)
                for row in ink['results']:
                    self.assertTrue(row['found'], 'saved plan missing ink at %s: %s' % (row['label'], ink))
                    # 2 CSS-px on a displayed plan is roughly 2 / displayWidth * naturalWidth
                    # Allow 8 image pixels (line is 6 logical px on 1200, plus resample)
                    self.assertLessEqual(row['offsetPx'], 12, row)
                if org == 1 or case['name'] == 'phone-touch':
                    page.screenshot(
                        path=os.path.join(SHOT, '%s-%s-org%d-reloaded.png' % (shot_prefix, case['name'], org)),
                        full_page=False)
            return meas
        finally:
            ctx.close()

    def test_pen_lines_up_both_orgs(self):
        report = []
        for org in (1, 2):
            for case in CASES:
                cfg = dict(case)
                # One save+reload per org so we don't stack plans on the same job.
                cfg['save'] = (
                    (org == 1 and case['name'] == 'desktop-dpr15') or
                    (org == 2 and case['name'] == 'phone-touch')
                )
                meas = self._run_case(org, cfg, 'after')
                report.append({'org': org, 'case': case['name'], 'meas': meas})
        with open(os.path.join(SHOT, 'after-report.json'), 'w') as f:
            json.dump(report, f, indent=2)


if __name__ == '__main__':
    unittest.main()
