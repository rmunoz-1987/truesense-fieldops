#!/usr/bin/env python3
"""Playwright real-usage pass: computed totals and empty sections.

Isolated demo DB and scratch quotes only. Never opens or saves Q-107 / Q-108.
Covers both orgs at desktop 1280x800 and phone 402x874: the client page
hides an empty Travel section and refreshes the scope total without a
save; then remove a line, edit cost/price, remove a section, save+reload,
and check editor, print, proposal, and client totals match.
"""
import copy, json, os, sys, time, threading, tempfile, unittest, urllib.request

TMP = tempfile.mkdtemp(prefix='fo-totals-test-')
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

PORT = 8776
BASE = 'http://127.0.0.1:%d' % PORT
PASSWORD = 'DemoShot1234'

PHONE_UA = (
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'
)

NOTES = (
    'Trades bid: Network Cabling, Access Controls and Travel (low voltage).\n\n'
    'Total proposal: $9,999.00, including sales tax on materials.\n\n'
    'Package totals:\n'
    '• Network Cabling $1,111.11\n'
    '• Access Controls $2,222.22\n'
    '• Travel $2,850.00\n'
)

LINES = [
    {'name': 'Network Cabling', 'kind': 'group', 'scope': 'Scope'},
    {'name': 'Cable', 'qty': 1, 'cost': 80, 'sell': 100, 'taxable': True, 'item_type': 'material'},
    {'name': 'Pull labor', 'qty': 2, 'cost': '', 'sell': 75, 'taxable': False, 'item_type': 'labor', 'hours': 2},
    {'name': 'Sales tax (8.25% on materials) -- Network Cabling', 'kind': 'tax', 'amount': 9.99},
    {'name': 'Network Cabling total', 'kind': 'subtotal', 'amount': 1111.11},
    {'name': 'Access Controls', 'kind': 'group'},
    {'name': 'Reader', 'qty': 1, 'cost': 160, 'sell': 200, 'taxable': True, 'item_type': 'material'},
    {'name': 'Sales tax (8.25% on materials) -- Access Controls', 'kind': 'tax', 'amount': 9.99},
    {'name': 'Access Controls total', 'kind': 'subtotal', 'amount': 2222.22},
    {'name': 'Travel', 'kind': 'group'},
    {'name': 'Sales tax (8.25% on materials) -- Travel', 'kind': 'tax', 'amount': 0},
    {'name': 'Travel total', 'kind': 'subtotal', 'amount': 2850},
    {'name': 'Brivo cloud service', 'qty': 1, 'cost': '', 'sell': 72, 'taxable': False,
     'item_type': 'monthly', 'unit': 'mo', 'description': 'Billed separately'},
]


def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    ts = plat.upsert_company(conn, 'Totals Test TS')
    conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
    cur = conn.execute(
        "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
        ('Totals Test DC', 'totals test dc', '', '', quote.now_iso(), quote.now_iso(), 2))
    dc_id = cur.lastrowid
    quotes = {}
    for org_id, company_id, org in ((1, ts['id'], 'ts'), (2, dc_id, 'dc')):
        for key in ('desktop', 'phone'):
            title = 'Totals scratch %s %s' % (org, key)
            row, err = quote.save_quote(conn, {
                'title': title, 'company_id': company_id, 'tax_rate': 8.25,
                'notes': NOTES, 'lines': copy.deepcopy(LINES),
            }, created_by='Roland')
            if err:
                raise SystemExit(err)
            # Restore stale stored amounts and the empty Travel section so
            # the client page is tested before any later save.
            conn.execute(
                'UPDATE quotes SET notes=?, lines_json=?, qbo_tax_rate=? WHERE id=?',
                (NOTES, json.dumps(copy.deepcopy(LINES)), 0.0825, row['id']))
            conn.execute('UPDATE quotes SET org_id=? WHERE id=?', (org_id, row['id']))
            sent = quote.ensure_token(conn, row['id'])
            qid = row['id']
            if qid in (107, 108):
                raise SystemExit('scratch quote reused production id %s' % qid)
            quotes[(org_id, key)] = {'id': qid, 'token': sent['token'], 'title': title}
    conn.commit()
    conn.close()
    return quotes


class QuoteEditorTotalsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.quotes = seed()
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
        self.assertNotIn(qid, (107, 108))
        page.goto(BASE + '/quotes/%d' % qid, wait_until='networkidle', timeout=30000)
        self.assertNotIn('not in this company', page.content())
        page.evaluate("""() => {
          document.querySelectorAll('details.qe-sec').forEach(function (d) { d.open = true; });
          var ac = document.querySelector('.qe-ac');
          if (ac) ac.setAttribute('hidden', '');
        }""")
        page.wait_for_timeout(250)

    def _row(self, page, name):
        return page.locator('tr.qe-line[data-line]').filter(has_text=name).first

    def _section(self, page, name):
        return page.locator('details.qe-sec').filter(
            has=page.locator('input[name="line_name"][value="%s"]' % name)
        ).first

    def _money(self, text):
        return (text or '').replace('$', '').replace(',', '').replace('Tax', '').strip()

    def _page_total(self, page, selectors):
        for sel in selectors:
            loc = page.locator(sel)
            if loc.count():
                text = loc.first.inner_text().strip()
                if '$' in text:
                    return self._money(text)
        return ''

    def _assert_client_view(self, page, tag, total, packages, hidden):
        html = page.content()
        self.assertIn('Total proposal: $%s' % total, html, tag + ' stale or missing Total proposal')
        self.assertEqual(self._page_total(page, ['#sticky-tot', '#tot']), total.replace(',', ''),
                         tag + ' Total Due mismatch')
        for name, amt in packages:
            self.assertIn('%s $%s' % (name, amt), html, tag + ' missing package ' + name)
        for name in hidden:
            self.assertNotIn(name, html, tag + ' still shows ' + name)
        self.assertNotIn('9,999.00', html, tag + ' stale top total')
        self.assertNotIn('2,850', html, tag + ' stale Travel amount')
        self.assertNotIn('\u2014', html, tag + ' em dash in client page')

    def _run_usage(self, page, qid, token, tag):
        # First priority: the public client page, no editor save.
        page.goto(BASE + '/q/%s' % token, wait_until='networkidle', timeout=30000)
        self._assert_client_view(
            page, tag + ' client before edit', '474.75',
            [('Network Cabling', '258.25'), ('Access Controls', '216.50')],
            ['Travel'])
        self.assertIn('Brivo cloud service', page.content())

        page.goto(BASE + '/q/%s/print' % token, wait_until='networkidle', timeout=30000)
        self._assert_client_view(
            page, tag + ' print before edit', '474.75',
            [('Network Cabling', '258.25'), ('Access Controls', '216.50')],
            ['Travel'])

        self._open(page, qid)
        page.on('dialog', lambda d: d.accept())
        editor_total = self._money(page.locator('#qe-total').inner_text())
        self.assertEqual(editor_total, '474.75', tag + ' editor initial total %s' % editor_total)

        # Remove a line (labor). Cabling becomes 100 + 8.25 tax = 108.25,
        # plus Access 216.50 = 324.75.
        labor = self._row(page, 'Pull labor')
        self.assertTrue(labor.count(), tag + ' missing Pull labor')
        labor.locator('.qe-del-row').first.click()
        page.wait_for_timeout(200)
        self.assertEqual(self._money(page.locator('#qe-total').inner_text()), '324.75',
                         tag + ' after removing labor')

        # Cost sets price at 1.25x, then a typed price override.
        cable = self._row(page, 'Cable')
        panel = cable.locator('.qe-expand').first
        if panel.count() and panel.get_attribute('hidden') is not None:
            cable.locator('.qe-toggle').first.click()
            page.wait_for_timeout(150)
        cost = cable.locator('input[name="line_cost"]')
        self.assertTrue(cost.count(), tag + ' missing cost field')
        cost.fill('200')
        cost.blur()
        page.wait_for_timeout(250)
        sell = cable.locator('[name="line_sell"]').first
        self.assertIn(self._money(sell.input_value()).split('.')[0], ('250', '250.00'),
                      tag + ' cost did not set price: %r' % sell.input_value())
        # 250 + 20.63 tax + Access 216.50 = 487.13
        self.assertEqual(self._money(page.locator('#qe-total').inner_text()), '487.13',
                         tag + ' after cost')

        sell.fill('300')
        sell.blur()
        page.wait_for_timeout(250)
        # 300 + 24.75 tax + Access 216.50 = 541.25
        self.assertEqual(self._money(page.locator('#qe-total').inner_text()), '541.25',
                         tag + ' after price')

        access = self._section(page, 'Access Controls')
        self.assertTrue(access.count(), tag + ' missing Access Controls section')
        access.locator('.qe-del-sec').first.click()
        page.wait_for_timeout(250)
        self.assertEqual(self._money(page.locator('#qe-total').inner_text()), '324.75',
                         tag + ' after removing Access')
        self.assertFalse(self._section(page, 'Access Controls').count(),
                         tag + ' Access section still in the editor')

        travel = self._section(page, 'Travel')
        if travel.count():
            travel.locator('.qe-del-sec').first.click()
            page.wait_for_timeout(200)

        page.locator('#quote-form button[type="submit"]').first.click()
        page.wait_for_load_state('networkidle', timeout=30000)
        self._open(page, qid)
        self.assertEqual(self._money(page.locator('#qe-total').inner_text()), '324.75',
                         tag + ' after reload')
        self.assertFalse(self._section(page, 'Access Controls').count(),
                         tag + ' Access came back after save')
        self.assertFalse(self._section(page, 'Travel').count(),
                         tag + ' Travel came back after save')
        self.assertFalse(self._row(page, 'Pull labor').count(),
                         tag + ' labor came back after save')

        editor_total = self._money(page.locator('#qe-total').inner_text())
        page.goto(BASE + '/quotes/%d/print' % qid, wait_until='networkidle', timeout=30000)
        print_tot = self._page_total(page, ['#tot', '#sticky-tot', '.qe-grand', '.totals b'])
        self.assertEqual(print_tot, editor_total, tag + ' office print %s != editor %s' % (print_tot, editor_total))
        self.assertNotIn('Access Controls', page.content())
        self.assertNotIn('Travel', page.content())
        self.assertNotIn('Pull labor', page.content())

        page.goto(BASE + '/q/%s' % token, wait_until='networkidle', timeout=30000)
        self._assert_client_view(
            page, tag + ' client after save', '324.75',
            [('Network Cabling', '324.75')],
            ['Travel', 'Access Controls', 'Pull labor'])
        self.assertEqual(self._page_total(page, ['#sticky-tot', '#tot']), editor_total)

        page.goto(BASE + '/q/%s/print' % token, wait_until='networkidle', timeout=30000)
        self._assert_client_view(
            page, tag + ' client print after save', '324.75',
            [('Network Cabling', '324.75')],
            ['Travel', 'Access Controls', 'Pull labor'])

    def test_desktop_and_phone_both_orgs(self):
        for org_id, org in ((1, 'ts'), (2, 'dc')):
            info = self.quotes[(org_id, 'desktop')]
            ctx = self.browser.new_context(viewport={'width': 1280, 'height': 800})
            page = ctx.new_page()
            try:
                self._login_org(page, org_id)
                self._run_usage(page, info['id'], info['token'], org + '-desktop')
            finally:
                ctx.close()
            info = self.quotes[(org_id, 'phone')]
            ctx = self.browser.new_context(
                viewport={'width': 402, 'height': 874},
                device_scale_factor=3,
                is_mobile=True,
                has_touch=True,
                user_agent=PHONE_UA,
            )
            page = ctx.new_page()
            try:
                self._login_org(page, org_id)
                self._run_usage(page, info['id'], info['token'], org + '-phone')
            finally:
                ctx.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
