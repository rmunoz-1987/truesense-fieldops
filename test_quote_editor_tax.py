#!/usr/bin/env python3
"""Playwright real-usage pass: Tax checkboxes and Tax all lines.

Isolated demo DB and scratch quotes only. Never saves Q-107 / Q-108.
Covers both orgs at desktop 1280x800 and phone 402x874: tick/untick a Tax
box, Tax all on/off, cost and price edits, save+reload, print/proposal/client
totals. Screenshots land in /workspace/fieldops-screens/tax-after/.
"""
import os, sys, time, threading, tempfile, unittest, urllib.request
from pathlib import Path

TMP = tempfile.mkdtemp(prefix='fo-tax-test-')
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

PORT = 8774
BASE = 'http://127.0.0.1:%d' % PORT
PASSWORD = 'DemoShot1234'
SHOTS = Path('/workspace/fieldops-screens/tax-after')

PHONE_UA = (
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) '
    'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'
)

LINES = [
    {'name': 'Network Cabling', 'kind': 'group', 'scope': 'Scope'},
    {'name': 'Cable', 'qty': 1, 'cost': 80, 'sell': 100, 'taxable': True, 'item_type': 'material'},
    {'name': 'Pull labor', 'qty': 2, 'cost': '', 'sell': 75, 'taxable': False, 'item_type': 'labor', 'hours': 2},
    {'name': 'Sales tax (8.25% on materials) -- Network Cabling', 'kind': 'tax', 'amount': 9.99},
    {'name': 'Network subtotal', 'kind': 'subtotal', 'amount': 250},
]


def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    ts = plat.upsert_company(conn, 'Tax Test TS')
    conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
    cur = conn.execute(
        "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
        ('Tax Test DC', 'tax test dc', '', '', quote.now_iso(), quote.now_iso(), 2))
    dc_id = cur.lastrowid
    quotes = {}
    for org_id, company_id, org in ((1, ts['id'], 'ts'), (2, dc_id, 'dc')):
        for key in ('desktop', 'phone'):
            title = 'Tax scratch %s %s' % (org, key)
            row, err = quote.save_quote(conn, {
                'title': title, 'company_id': company_id, 'tax_rate': 8.25, 'lines': [dict(x) for x in LINES],
            }, created_by='Roland')
            if err:
                raise SystemExit(err)
            conn.execute('UPDATE quotes SET org_id=? WHERE id=?', (org_id, row['id']))
            sent = quote.ensure_token(conn, row['id'])
            qid = row['id']
            if qid in (107, 108):
                raise SystemExit('scratch quote reused production id %s' % qid)
            quotes[(org_id, key)] = {'id': qid, 'token': sent['token'], 'title': title}
    conn.commit()
    conn.close()
    return quotes


class QuoteEditorTaxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SHOTS.mkdir(parents=True, exist_ok=True)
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

    def _money(self, text):
        return (text or '').replace('$', '').replace(',', '').replace('Tax', '').strip()

    def _totals(self, page):
        return {
            'tax': self._money(page.locator('#qe-tax').inner_text()),
            'total': self._money(page.locator('#qe-total').inner_text()),
            'sec': self._money(page.locator('.qe-sec-tax').first.inner_text()),
        }

    def _assert_totals(self, page, tag, tax, total):
        got = self._totals(page)
        self.assertEqual(got['tax'], tax, tag + ' tax %s != %s' % (got['tax'], tax))
        self.assertEqual(got['sec'], tax, tag + ' section tax %s != %s' % (got['sec'], tax))
        self.assertEqual(got['total'], total, tag + ' total %s != %s' % (got['total'], total))

    def _expand(self, row):
        panel = row.locator('.qe-expand').first
        if panel.get_attribute('hidden') is not None:
            row.locator('.qe-toggle').first.click()
            page = row.page
            page.wait_for_timeout(150)

    def _tax_box(self, row):
        self._expand(row)
        return row.locator('[data-taxable-box]').first

    def _shot(self, page, name):
        page.wait_for_timeout(200)
        page.screenshot(path=str(SHOTS / (name + '.png')), full_page=False)

    def _page_total(self, page, selectors):
        for sel in selectors:
            loc = page.locator(sel)
            if loc.count():
                text = loc.first.inner_text().strip()
                if '$' in text:
                    return self._money(text)
        return ''

    def _run_usage(self, page, qid, token, tag, shot=False, phone=False):
        self.assertTrue(page.locator('#qe-tax-all').count(), tag + ' missing Tax all lines')
        self.assertIn('Tax all lines', page.content())
        self.assertNotIn('\u2014', page.locator('.qe-tax-rate').inner_text())
        tax_all = page.locator('#qe-tax-all')
        cable = self._row(page, 'Cable')
        labor = self._row(page, 'Pull labor')

        # Stale stored tax line (9.99) must not win; Cable is taxable, labor is not.
        self._assert_totals(page, tag + ' initial', '8.25', '258.25')
        self.assertFalse(tax_all.is_checked(), tag + ' Tax all should start off')
        self.assertTrue(self._tax_box(cable).is_checked(), tag + ' Cable should be taxable')
        self.assertFalse(self._tax_box(labor).is_checked(), tag + ' labor should start untaxed')

        if shot:
            if phone:
                page.locator('.qe-tax-rate').scroll_into_view_if_needed()
                page.wait_for_timeout(200)
                self._shot(page, 'phone-%s-tax-all-switch' % tag.split('-')[0])
                page.locator('.qe-sec-tax').first.scroll_into_view_if_needed()
                page.wait_for_timeout(200)
                self._shot(page, 'phone-%s-tax-before' % tag.split('-')[0])
            else:
                page.evaluate('() => window.scrollTo(0,0)')
                page.wait_for_timeout(200)
                self._shot(page, 'desktop-%s-tax-before' % tag.split('-')[0])

        # Tick Tax on labor: 250 * 8.25% = 20.63
        box = self._tax_box(labor)
        box.check()
        page.wait_for_timeout(200)
        self._assert_totals(page, tag + ' labor taxed', '20.63', '270.63')
        self.assertTrue(tax_all.is_checked(), tag + ' Tax all should turn on when every item is taxed')

        box.uncheck()
        page.wait_for_timeout(200)
        self._assert_totals(page, tag + ' labor untaxed', '8.25', '258.25')
        self.assertFalse(tax_all.is_checked(), tag + ' Tax all should turn off after one box is cleared')

        tax_all.check()
        page.wait_for_timeout(200)
        self._assert_totals(page, tag + ' tax all on', '20.63', '270.63')
        self.assertTrue(self._tax_box(cable).is_checked())
        self.assertTrue(self._tax_box(labor).is_checked())
        if shot:
            if phone:
                page.locator('.qe-sec-tax').first.scroll_into_view_if_needed()
                page.wait_for_timeout(200)
                self._shot(page, 'phone-%s-tax-all-on' % tag.split('-')[0])
                page.locator('#qe-totals').scroll_into_view_if_needed()
                page.wait_for_timeout(200)
                self._shot(page, 'phone-%s-tax-totals' % tag.split('-')[0])
            else:
                page.evaluate('() => window.scrollTo(0,0)')
                page.wait_for_timeout(200)
                self._shot(page, 'desktop-%s-tax-all-on' % tag.split('-')[0])

        tax_all.uncheck()
        page.wait_for_timeout(200)
        self._assert_totals(page, tag + ' tax all off', '0.00', '250.00')
        self.assertFalse(self._tax_box(cable).is_checked())
        self.assertFalse(self._tax_box(labor).is_checked())

        # Individual box still works after Tax all off.
        self._tax_box(cable).check()
        page.wait_for_timeout(200)
        self._assert_totals(page, tag + ' cable retaxed', '8.25', '258.25')

        tax_all.check()
        page.wait_for_timeout(200)

        # Cost sets price at 1.25x, then a typed price override.
        cost = cable.locator('input[name="line_cost"]')
        self.assertTrue(cost.count(), tag + ' missing cost field')
        cost.fill('200')
        cost.blur()
        page.wait_for_timeout(250)
        sell = cable.locator('[name="line_sell"]').first
        self.assertEqual(self._money(sell.input_value()), '250.00' if '.' in (sell.input_value() or '') else '250',
                         tag + ' cost did not set price: %r' % sell.input_value())
        # 250 + 150 labor = 400, tax 33.00, total 433.00
        self._assert_totals(page, tag + ' after cost', '33.00', '433.00')

        sell.fill('300')
        sell.blur()
        page.wait_for_timeout(250)
        # 300 + 150 = 450, tax 37.13, total 487.13
        self._assert_totals(page, tag + ' after price', '37.13', '487.13')

        page.locator('#quote-form button[type="submit"]').first.click()
        page.wait_for_load_state('networkidle', timeout=30000)
        self._open(page, qid)
        self._assert_totals(page, tag + ' after reload', '37.13', '487.13')
        self.assertEqual(self._money(self._row(page, 'Cable').locator('[name="line_sell"]').first.input_value()),
                         '300.00' if '300.00' in self._row(page, 'Cable').locator('[name="line_sell"]').first.input_value() else '300')
        self.assertTrue(self._tax_box(self._row(page, 'Cable')).is_checked(), tag + ' cable tax did not persist')
        self.assertTrue(self._tax_box(self._row(page, 'Pull labor')).is_checked(), tag + ' labor tax did not persist')
        self.assertTrue(page.locator('#qe-tax-all').is_checked(), tag + ' Tax all should stay on after reload')

        editor_total = self._money(page.locator('#qe-total').inner_text())
        page.goto(BASE + '/quotes/%d/print' % qid, wait_until='networkidle', timeout=30000)
        print_tot = self._page_total(page, ['#tot', '#sticky-tot', '.qe-grand', '.totals b'])
        self.assertEqual(print_tot, editor_total, tag + ' print total %s != editor %s' % (print_tot, editor_total))
        page.goto(BASE + '/q/%s' % token, wait_until='networkidle', timeout=30000)
        prop_tot = self._page_total(page, ['#tot', '#sticky-tot', '.totals b'])
        self.assertEqual(prop_tot, editor_total, tag + ' proposal total %s != editor %s' % (prop_tot, editor_total))
        page.goto(BASE + '/q/%s/print' % token, wait_until='networkidle', timeout=30000)
        client_print = self._page_total(page, ['#tot', '#sticky-tot', '.totals b'])
        self.assertEqual(client_print, editor_total, tag + ' client print %s != editor %s' % (client_print, editor_total))

    def test_desktop_and_phone_both_orgs(self):
        for org_id, org in ((1, 'ts'), (2, 'dc')):
            # Desktop
            info = self.quotes[(org_id, 'desktop')]
            ctx = self.browser.new_context(viewport={'width': 1280, 'height': 800})
            page = ctx.new_page()
            try:
                self._login_org(page, org_id)
                self._open(page, info['id'])
                self._run_usage(page, info['id'], info['token'], org + '-desktop',
                                shot=(org == 'ts'))
            finally:
                ctx.close()
            # Phone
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
                self._open(page, info['id'])
                self._run_usage(page, info['id'], info['token'], org + '-phone',
                                shot=(org == 'ts'), phone=True)
            finally:
                ctx.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
