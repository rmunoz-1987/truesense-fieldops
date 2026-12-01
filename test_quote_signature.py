#!/usr/bin/env python3
"""Client approval signature pad: mouse, touch, clear, and save.

Uses an isolated demo DB and scratch quotes only. Never opens or saves
Q-107 / Q-108. Covers True Sense and Datacom at 1280 and 800.
"""
import os, sys, time, threading, tempfile, unittest, urllib.request

TMP = tempfile.mkdtemp(prefix='fo-sig-test-')
os.environ['DATA_DIR'] = TMP
os.environ['DB_PATH'] = os.path.join(TMP, 'fieldops.db')
os.environ['UPLOAD_FOLDER'] = os.path.join(TMP, 'uploads')
os.environ['ROLAND_PASSWORD'] = 'DemoShot1234'
os.environ['OFFICE_NAMES'] = 'Roland'
os.environ['SECRET_KEY'] = 'screenshot-secret-local-only'
os.environ['CSRF_STRICT'] = '0'
os.environ.pop('RENDER', None)
os.makedirs(os.path.join(TMP, 'uploads'), exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo
import fieldops_quote as quote
import fieldops_orgs as orgs
import fieldops_platform as plat
import fieldops_sigpad as sigpad

PORT = 8773
BASE = 'http://127.0.0.1:%d' % PORT
PASSWORD = 'DemoShot1234'
RESERVED = (107, 108)


def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    ts = plat.upsert_company(conn, 'Sig Test TS')
    conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
    cur = conn.execute(
        "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
        ('Sig Test DC', 'sig test dc', '', '', quote.now_iso(), quote.now_iso(), 2))
    dc_id = cur.lastrowid
    lines = [
        {'name': 'Cameras', 'kind': 'group', 'scope': 'Scope'},
        {'name': 'Dome camera', 'qty': 1, 'cost': 80, 'sell': 100, 'amount': 100, 'taxable': True, 'item_type': 'material'},
        {'name': 'Install labor', 'qty': 2, 'cost': '', 'sell': 75, 'taxable': False, 'item_type': 'labor', 'hours': 2},
    ]
    quotes = {}
    for org_id, company_id, org in ((1, ts['id'], 'ts'), (2, dc_id, 'dc')):
        for w in (1280, 800):
            title = 'Sig scratch %s %d' % (org, w)
            row, err = quote.save_quote(conn, {
                'title': title, 'company_id': company_id, 'tax_rate': 8.25, 'lines': lines,
            }, created_by='Roland')
            if err:
                raise SystemExit(err)
            conn.execute('UPDATE quotes SET org_id=? WHERE id=?', (org_id, row['id']))
            sent = quote.ensure_token(conn, row['id'])
            qid = row['id']
            if qid in RESERVED:
                raise SystemExit('scratch quote reused production id %s' % qid)
            quotes[(org_id, w)] = {'id': qid, 'token': sent['token'], 'title': title, 'org': org}
    conn.commit()
    conn.close()
    return quotes


def ink_count(page, selector='#est-pad'):
    return page.evaluate("""(sel) => {
      const c = document.querySelector(sel);
      if (!c) return -1;
      const ctx = c.getContext('2d');
      const {data} = ctx.getImageData(0, 0, c.width, c.height);
      let n = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i+3] > 20 && (data[i] < 200 || data[i+1] < 200 || data[i+2] < 200)) n++;
      }
      return n;
    }""", selector)


def draw_mouse(page, selector='#est-pad'):
    box = page.locator(selector).bounding_box()
    assert box and box['width'] > 20 and box['height'] > 20, box
    x, y = box['x'] + 40, box['y'] + 40
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 80, y + 25, steps=8)
    page.mouse.move(x + 130, y + 55, steps=8)
    page.mouse.up()


def draw_touch(page, selector='#est-pad'):
    page.evaluate("""(sel) => {
      const c = document.querySelector(sel);
      const r = c.getBoundingClientRect();
      const fire = (type, x, y) => {
        c.dispatchEvent(new PointerEvent(type, {
          pointerId: 7, pointerType: 'touch', isPrimary: true,
          clientX: r.left + x, clientY: r.top + y,
          bubbles: true, cancelable: true,
          buttons: (type === 'pointerup' || type === 'pointercancel') ? 0 : 1
        }));
      };
      fire('pointerdown', 50, 45);
      fire('pointermove', 95, 70);
      fire('pointermove', 150, 95);
      fire('pointerup', 150, 95);
    }""", selector)


class SignaturePadHtmlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.quotes = seed()

    def test_shared_js_has_pointer_and_scale(self):
        js = sigpad.SIG_PAD_JS
        self.assertIn('setPointerCapture', js)
        self.assertIn('devicePixelRatio', js)
        self.assertIn('getBoundingClientRect', js)
        self.assertIn('preventDefault', js)
        self.assertIn('touchAction', js)
        self.assertIn('pointerdown', js)
        self.assertIn('pointermove', js)
        self.assertIn('pointerup', js)
        self.assertIn('pointercancel', js)
        self.assertIn('dragstart', js)

    def test_other_pads_use_shared_helper(self):
        base = os.path.dirname(__file__)
        with open(os.path.join(base, 'fieldops_app.py'), encoding='utf-8') as f:
            app_src = f.read()
        with open(os.path.join(base, 'fieldops_ops.py'), encoding='utf-8') as f:
            ops_src = f.read()
        self.assertIn('foBindSigPad', app_src)
        self.assertIn('foBindSigPad', ops_src)
        self.assertIn('inject_sig_js(HTML)', app_src)
        self.assertIn('inject_sig_js(HUB_HTML)', app_src)
        self.assertIn('inject_sig_js(CO_HTML)', ops_src)
        self.assertIn('foJobPad=foBindSigPad', app_src)
        self.assertIn('foFastPad=foBindSigPad', app_src)
        self.assertIn("agrPad=foBindSigPad", app_src)
        self.assertIn('abPad=foBindSigPad', app_src)
        self.assertNotIn('__SIG_PAD_JS__', fo.HTML)
        self.assertNotIn('__SIG_PAD_JS__', fo.HUB_HTML)
        self.assertNotIn('__SIG_PAD_JS__', fo.SIG_JS)
        self.assertIn('foBindSigPad', fo.HTML)
        self.assertIn('foBindSigPad', fo.HUB_HTML)
        self.assertIn('foBindSigPad', fo.SIG_JS)

    def test_client_page_html_both_orgs(self):
        c = fo.app.test_client()
        for org_id, w in ((1, 1280), (2, 800)):
            info = self.quotes[(org_id, w)]
            self.assertNotIn(info['id'], RESERVED)
            r = c.get('/q/' + info['token'])
            self.assertEqual(r.status_code, 200, r.status)
            body = r.get_data(as_text=True)
            self.assertIn('foBindSigPad', body)
            self.assertIn('setPointerCapture', body)
            self.assertIn('devicePixelRatio', body)
            self.assertIn('id="est-accept"', body)
            self.assertIn('disabled', body)
            self.assertIn('est-clear', body)
            self.assertNotIn('__SIG_PAD_JS__', body)
            self.assertIn('Sign below with your mouse, finger, or stylus', body)
            self.assertNotIn('\u2014', body)


class SignaturePadPlaywrightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse the same isolated DB/quotes from the first class if tests run
        # together; seed is idempotent only if tables are empty, so read
        # whatever quotes exist, or seed if needed.
        conn = fo.get_db()
        rows = list(conn.execute("SELECT id, token, title, org_id FROM quotes WHERE title LIKE 'Sig scratch %'"))
        conn.close()
        if len(rows) < 4:
            cls.quotes = seed()
        else:
            quotes = {}
            for row in rows:
                title = row['title']
                org = 'ts' if ' ts ' in ' %s ' % title else 'dc'
                w = 1280 if title.endswith('1280') else 800
                org_id = int(row['org_id'] or (1 if org == 'ts' else 2))
                if row['id'] in RESERVED:
                    raise SystemExit('scratch quote reused production id %s' % row['id'])
                quotes[(org_id, w)] = {'id': row['id'], 'token': row['token'], 'title': title, 'org': org}
            cls.quotes = quotes

        def run():
            fo.app.run(host='127.0.0.1', port=PORT, threaded=True, use_reloader=False)
        threading.Thread(target=run, daemon=True).start()
        for _ in range(50):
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

    @classmethod
    def tearDownClass(cls):
        try: cls.browser.close()
        except Exception: pass
        try: cls.pw.stop()
        except Exception: pass

    def _open(self, page, info):
        self.assertNotIn(info['id'], RESERVED)
        page.goto(BASE + '/q/' + info['token'], wait_until='networkidle', timeout=30000)
        self.assertIn('Accept and Sign', page.content())
        self.assertEqual(page.locator('#est-pad').count(), 1)
        page.evaluate("document.getElementById('est-pad').scrollIntoView({block:'center'})")

    def test_mouse_touch_clear_and_approve_both_orgs(self):
        from playwright.sync_api import expect
        for org_id, org in ((1, 'ts'), (2, 'dc')):
            for w in (1280, 800):
                info = self.quotes[(org_id, w)]
                with self.subTest(org=org, width=w, qid=info['id']):
                    context = self.browser.new_context(
                        viewport={'width': w, 'height': 900},
                        has_touch=True)
                    page = context.new_page()
                    try:
                        self._open(page, info)
                        page.evaluate("document.getElementById('est-pad').scrollIntoView({block:'center'})")
                        page.wait_for_timeout(100)
                        accept = page.locator('#est-accept')
                        self.assertTrue(accept.is_disabled())
                        self.assertEqual(ink_count(page), 0)

                        draw_mouse(page)
                        mouse_ink = ink_count(page)
                        self.assertGreater(mouse_ink, 20, 'mouse left no ink at %s %s' % (org, w))
                        self.assertFalse(accept.is_disabled())

                        page.locator('#est-clear').click()
                        self.assertEqual(ink_count(page), 0)
                        self.assertTrue(accept.is_disabled())

                        draw_touch(page)
                        touch_ink = ink_count(page)
                        self.assertGreater(touch_ink, 20, 'touch left no ink at %s %s' % (org, w))
                        self.assertFalse(accept.is_disabled())

                        page.fill('input[name=name]', 'Sig Test Client')
                        if page.locator('input[name=agree_terms]').count():
                            page.locator('input[name=agree_terms]').check()
                        page.locator('input[name=agree]').check()
                        accept.click()
                        page.wait_for_load_state('networkidle')
                        body = page.content()
                        self.assertIn('Approved by Sig Test Client', body)
                        self.assertEqual(page.locator('#est-pad').count(), 0)
                    finally:
                        context.close()
        # Confirm saved signatures in the isolated DB only, never 107/108
        conn = fo.get_db()
        for info in self.quotes.values():
            self.assertNotIn(info['id'], RESERVED)
            row = conn.execute('SELECT status, accepted_name, signature FROM quotes WHERE id=?', (info['id'],)).fetchone()
            self.assertEqual(row['status'], 'accepted')
            self.assertEqual(row['accepted_name'], 'Sig Test Client')
            self.assertTrue((row['signature'] or '').startswith('data:image/png;base64,'))
        leftover = conn.execute('SELECT id FROM quotes WHERE id IN (107,108)').fetchone()
        self.assertIsNone(leftover)
        conn.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
