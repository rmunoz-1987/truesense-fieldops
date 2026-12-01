#!/usr/bin/env python3
"""Playwright: click then type into every editor field type. Isolated demo DB only."""
import os, sys, time, threading, tempfile, unittest, urllib.request

TMP = tempfile.mkdtemp(prefix='fo-type-test-')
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

PORT = 8768
BASE = 'http://127.0.0.1:%d' % PORT
PASSWORD = 'DemoShot1234'

def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    ts = plat.upsert_company(conn, 'Type Test TS')
    conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
    cur = conn.execute(
        "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
        ('Type Test DC', 'type test dc', '', '', quote.now_iso(), quote.now_iso(), 2))
    dc_id = cur.lastrowid
    lines = [
        {'name': 'Displays', 'kind': 'group', 'scope': 'Scope'},
        {'name': '75-inch display', 'qty': 3, 'cost': 980, 'sell': 1800, 'taxable': True, 'item_type': 'material'},
        {'name': 'Display mount', 'qty': 3, 'cost': 0, 'sell': 350, 'taxable': False, 'item_type': 'labor', 'hours': 2},
        {'name': 'Trip charge', 'qty': 1, 'cost': '', 'sell': 95, 'taxable': False, 'item_type': 'service'},
        {'name': 'Remote monitoring', 'qty': 1, 'cost': '', 'sell': 49, 'taxable': False, 'item_type': 'monthly', 'unit': 'mo',
         'description': 'Billed separately'},
    ]
    ts_row, err = quote.save_quote(conn, {'title': 'TS type check', 'company_id': ts['id'], 'tax_rate': 8.25, 'lines': lines}, created_by='Roland')
    if err: raise SystemExit(err)
    conn.execute('UPDATE quotes SET org_id=1 WHERE id=?', (ts_row['id'],))
    dc_row, err = quote.save_quote(conn, {'title': 'DC type check', 'company_id': dc_id, 'tax_rate': 8.25, 'lines': lines}, created_by='Roland')
    if err: raise SystemExit(err)
    conn.execute('UPDATE quotes SET org_id=2 WHERE id=?', (dc_row['id'],))
    conn.commit(); conn.close()
    return ts_row['id'], dc_row['id']

class EditorTypingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ts_id, cls.dc_id = seed()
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

    def _open(self, page, qid):
        page.goto(BASE + '/quotes/%d' % qid, wait_until='networkidle', timeout=30000)
        self.assertNotIn('not in this company', page.content())
        page.evaluate("""() => {
          document.querySelectorAll('details.qe-sec').forEach(function (d) { d.open = true; });
          var ac = document.querySelector('.qe-ac');
          if (ac) ac.setAttribute('hidden', '');
        }""")
        page.wait_for_timeout(200)

    def _type(self, page, sel, text, label, loc=None):
        loc = loc or page.locator(sel).first
        self.assertTrue(loc.count(), 'missing ' + label + ' (' + (sel or 'locator') + ')')
        loc.click(timeout=5000)
        page.wait_for_timeout(50)
        handle = loc.element_handle()
        self.assertIsNotNone(handle, 'no handle for ' + label)
        handle.evaluate("""el => {
          el.focus();
          try { el.select(); } catch (err) {}
        }""")
        page.keyboard.type(text, delay=15)
        page.wait_for_timeout(80)
        got = handle.evaluate('el => el.value')
        self.assertIn(text, got, '%s: typed %r but value is %r' % (label, text, got))

    def _type_fields(self, page, tag):
        # Saved material description
        self._type(page,
            '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-type="material"]:not(.qe-quick-add) textarea.qe-desc-input',
            'TypedDescSaved', tag + ' saved desc')
        # Saved qty, cost, unit price (material)
        self._type(page,
            '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-type="material"]:not(.qe-quick-add) [name="line_qty"]',
            '7', tag + ' saved qty')
        self._type(page,
            '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-type="material"]:not(.qe-quick-add) [name="line_cost"]',
            '12', tag + ' saved cost')
        self._type(page,
            '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-type="material"]:not(.qe-quick-add) [name="line_sell"]',
            '34', tag + ' saved price')
        # Labor hours (qty) and rate (sell)
        self._type(page,
            '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-type="labor"]:not(.qe-quick-add) [name="line_qty"]',
            '8', tag + ' labor hours')
        self._type(page,
            '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-type="labor"]:not(.qe-quick-add) [name="line_sell"]',
            '99', tag + ' labor rate')
        # Quick-add description
        self._type(page,
            'tr.qe-quick-add textarea.qe-desc-input',
            'TypedDescQuick', tag + ' quick-add desc')
        # + Add line inserts a row and may mark it quick-add if it is empty.
        # Click the field itself (at 800px the button can sit under the sticky header).
        btn = page.locator('.qe-sec:not(#qe-after):not(#qe-monthly) .qe-add-line').first
        btn.scroll_into_view_if_needed()
        btn.click(force=True)
        page.wait_for_timeout(200)
        empty = page.locator('.qe-sec:not(#qe-after):not(#qe-monthly) textarea.qe-desc-input').evaluate_all(
            "els => els.findIndex(e => !(e.value || '').trim())"
        )
        self.assertIsInstance(empty, int)
        self.assertGreaterEqual(empty, 0, tag + ' + Add line left no empty description')
        loc = page.locator('.qe-sec:not(#qe-after):not(#qe-monthly) textarea.qe-desc-input').nth(empty)
        self._type(page, None, 'TypedDescNew', tag + ' new row desc', loc=loc)
        # Monthly name / rate
        mon = page.locator('#qe-monthly tr.qe-line:not(.qe-monthly-display) textarea.qe-desc-input')
        if mon.count():
            self._type(page, '#qe-monthly tr.qe-line:not(.qe-monthly-display) textarea.qe-desc-input',
                       'TypedMonthlyName', tag + ' monthly name')
        mon_rate = page.locator('#qe-monthly tr.qe-line:not(.qe-monthly-display) [name="line_sell"]')
        if mon_rate.count():
            self._type(page, '#qe-monthly tr.qe-line:not(.qe-monthly-display) [name="line_sell"]',
                       '55', tag + ' monthly rate')

    def test_typing_both_orgs_1280_and_800(self):
        from playwright.sync_api import sync_playwright  # noqa: F401
        for org_id, qid, org in ((1, self.ts_id, 'ts'), (2, self.dc_id, 'dc')):
            for w in (1280, 800):
                context = self.browser.new_context(viewport={'width': w, 'height': 900})
                page = context.new_page()
                try:
                    self._login_org(page, org_id)
                    self._open(page, qid)
                    self._type_fields(page, '%s-%d' % (org, w))
                finally:
                    context.close()

if __name__ == '__main__':
    unittest.main(verbosity=2)
