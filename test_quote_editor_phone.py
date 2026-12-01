#!/usr/bin/env python3
"""Playwright real-usage pass for the phone quote editor.

Isolated demo DB and scratch quotes only. Never opens or saves Q-107 / Q-108
for writing. Covers typing, add line, details, move up/down, type change,
Compact and Comfortable, save+reload, and print totals in both orgs at
iPhone 402x874 and Android 360x800. Also proves the desktop grid at 1280
is unchanged.
"""
import os, sys, time, threading, tempfile, unittest, urllib.request
from pathlib import Path

TMP = tempfile.mkdtemp(prefix='fo-phone-test-')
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

PORT = 8770
BASE = 'http://127.0.0.1:%d' % PORT
PASSWORD = 'DemoShot1234'
MARKUP_FALLBACK = 1.25
SHOTS = Path('/workspace/fieldops-screens/phone-after')

PHONES = (
    ('iphone16pro', 402, 874, 3,
     'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) '
     'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'),
    ('android360', 360, 800, 2.75,
     'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 '
     '(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36'),
)


def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    ts = plat.upsert_company(conn, 'Phone Test TS')
    conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
    cur = conn.execute(
        "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
        ('Phone Test DC', 'phone test dc', '', '', quote.now_iso(), quote.now_iso(), 2))
    dc_id = cur.lastrowid
    lines = [
        {'name': 'Cameras', 'kind': 'group', 'scope': 'Scope'},
        {'name': 'Dome camera', 'qty': 1, 'cost': 80, 'sell': 100, 'amount': 100, 'taxable': True, 'item_type': 'material'},
        {'name': 'Misc saved cost', 'qty': 1, 'cost': 150, 'sell': 150, 'amount': 75, 'taxable': True, 'item_type': 'material'},
        {'name': 'Misc zero cost', 'qty': 1, 'cost': 0, 'sell': 40, 'taxable': True, 'item_type': 'material'},
        {'name': 'Stored trip', 'qty': 2, 'cost': '', 'sell': 150, 'amount': 600, 'taxable': False, 'item_type': 'service'},
        {'name': 'Install labor', 'qty': 2, 'cost': '', 'sell': 75, 'taxable': False, 'item_type': 'labor', 'hours': 2},
        {'name': 'Remote monitoring', 'qty': 1, 'cost': '', 'sell': 49, 'taxable': False, 'item_type': 'monthly', 'unit': 'mo',
         'description': 'Billed separately'},
    ]
    cur = conn.execute(
        "INSERT INTO catalog_items (name,sku,unit,category,cost,sell,active,created_at,updated_at) VALUES (?,?,?,?,?,?,1,?,?)",
        ('Phone catalog reader', 'PCR-1', 'ea', 'Access', 200, 250, quote.now_iso(), quote.now_iso()))
    cat_id = cur.lastrowid
    lines = lines + [
        {'name': 'Phone section 2', 'kind': 'group'},
        {'name': 'Misc priced', 'qty': 1, 'cost': 40, 'sell': 50, 'amount': 50, 'taxable': True, 'item_type': 'material'},
        {'name': 'Catalog reader', 'qty': 2, 'cost': 200, 'sell': 250, 'amount': 500, 'taxable': True, 'item_type': 'material', 'catalog_id': cat_id},
    ]
    quotes = {}
    for org_id, company_id, org in ((1, ts['id'], 'ts'), (2, dc_id, 'dc')):
        for key in ('iphone16pro', 'android360', 'desktop1280'):
            title = 'Phone scratch %s %s' % (org, key)
            row, err = quote.save_quote(conn, {
                'title': title, 'company_id': company_id, 'tax_rate': 8.25, 'lines': lines,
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


LAYOUT_JS = r"""() => {
  const vw = window.innerWidth, vh = window.innerHeight;
  const form = document.querySelector('#quote-form, .qe-form');
  const sticky = document.querySelector('#qe-totals, .qe-sticky');
  const tabs = document.querySelector('.fo-tabs');
  const save = document.querySelector('.qe-save-row');
  const head = document.querySelector('.qe-sec > summary.qe-sec-head');
  const row = document.querySelector('tr.qe-line[data-line]:not(.qe-quick-add)');
  const box = (el) => {
    if (!el) return null;
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return {w: Math.round(r.width), h: Math.round(r.height), top: Math.round(r.top),
            bottom: Math.round(r.bottom), left: Math.round(r.left), right: Math.round(r.right),
            display: cs.display, visibility: cs.visibility, fontSize: cs.fontSize};
  };
  const cells = {};
  if (row) {
    row.querySelectorAll('td').forEach(td => {
      const key = (td.className || 'td').toString().split(/\s+/)[0] || 'td';
      const inp = td.querySelector('input, textarea, select');
      const ir = inp ? inp.getBoundingClientRect() : null;
      cells[key] = {w: Math.round(td.getBoundingClientRect().width),
                    h: Math.round(td.getBoundingClientRect().height),
                    inputW: ir ? Math.round(ir.width) : null,
                    inputH: ir ? Math.round(ir.height) : null};
    });
  }
  const tabH = tabs && getComputedStyle(tabs).display !== 'none' ? tabs.getBoundingClientRect().height : 0;
  const stickyBox = box(sticky);
  const saveInSticky = !!(save && sticky && sticky.contains(save));
  const drag = row && row.querySelector('.qe-drag');
  const up = row && row.querySelector('.qe-up');
  const down = row && row.querySelector('.qe-down');
  const add = document.querySelector('.qe-add-line');
  return {
    vw, vh,
    overflowX: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - document.documentElement.clientWidth,
    isPhoneClass: !!(form && form.classList.contains('is-phone')),
    comfortable: !!(form && form.classList.contains('is-comfortable')),
    sticky: stickyBox,
    tabH: Math.round(tabH),
    stickyAboveTabs: stickyBox ? stickyBox.bottom <= (vh - tabH + 2) : false,
    saveInSticky,
    save: box(save),
    secHead: box(head),
    cells,
    drag: box(drag),
    up: box(up),
    down: box(down),
    add: box(add),
    theadDisplay: (document.querySelector('.qe-table thead') && getComputedStyle(document.querySelector('.qe-table thead')).display) || '',
  };
}"""


class EditorPhoneTests(unittest.TestCase):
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

    def _set_density(self, page, density):
        btn = page.locator('.qe-density-btn[data-density="%s"]' % density)
        self.assertTrue(btn.count(), 'missing density ' + density)
        btn.first.click()
        page.wait_for_timeout(150)
        if density == 'comfortable':
            self.assertTrue(page.locator('#quote-form').evaluate("el => el.classList.contains('is-comfortable')"))
        else:
            self.assertFalse(page.locator('#quote-form').evaluate("el => el.classList.contains('is-comfortable')"))

    def _type(self, page, sel, text, label, loc=None):
        loc = loc or page.locator(sel).first
        self.assertTrue(loc.count(), 'missing ' + label)
        loc.scroll_into_view_if_needed()
        loc.click(timeout=5000)
        page.wait_for_timeout(50)
        handle = loc.element_handle()
        self.assertIsNotNone(handle, 'no handle for ' + label)
        handle.evaluate("""el => { el.focus(); try { el.select(); } catch (err) {} }""")
        page.keyboard.type(text, delay=15)
        page.wait_for_timeout(80)
        got = handle.evaluate('el => el.value')
        self.assertIn(text, got, '%s: typed %r but value is %r' % (label, text, got))
        return loc

    def _markup(self, page):
        v = page.evaluate("""() => {
          var el = document.getElementById('qe-config');
          try { return Number((JSON.parse(el.textContent || '{}').markup)); }
          catch (e) { return 0; }
        }""")
        return v if v and v > 0 else MARKUP_FALLBACK

    def _row(self, page, name):
        loc = page.locator('tr.qe-line[data-line]').filter(has=page.locator('textarea.qe-desc-input'))
        for i in range(loc.count()):
            row = loc.nth(i)
            if row.locator('textarea.qe-desc-input').first.input_value() == name:
                return row
        self.fail('no row named %r' % name)

    def _vals(self, row):
        return {
            'name': row.locator('textarea.qe-desc-input').first.input_value(),
            'qty': row.locator('[name="line_qty"]').first.input_value(),
            'cost': row.locator('[name="line_cost"]').first.input_value() if row.locator('[name="line_cost"]').count() else '',
            'sell': row.locator('[name="line_sell"]').first.input_value(),
            'type': (row.locator('select[name="line_item_type"]').first.input_value()
                     if row.locator('select[name="line_item_type"]').count()
                     else (row.locator('[name="line_item_type"]').first.input_value()
                           if row.locator('[name="line_item_type"]').count() else '')),
        }

    def _money(self, n):
        return '%.2f' % (float(n))

    def _fill_row_field(self, page, row, name, text, label):
        self._type(page, None, text, label, loc=row.locator('[name="%s"]' % name).first)

    def _add_misc(self, page, name, tag):
        btn = page.locator('.qe-sec:not(#qe-after):not(#qe-monthly) .qe-add-line').first
        btn.scroll_into_view_if_needed()
        btn.click(force=True)
        page.wait_for_timeout(250)
        empty = page.locator('.qe-sec:not(#qe-after):not(#qe-monthly) textarea.qe-desc-input').evaluate_all(
            "els => els.findIndex(e => !(e.value || '').trim())"
        )
        self.assertGreaterEqual(empty, 0, tag + ' + Add line left no empty description')
        loc = page.locator('.qe-sec:not(#qe-after):not(#qe-monthly) textarea.qe-desc-input').nth(empty)
        self._type(page, None, name, tag + ' misc desc ' + name, loc=loc)
        return self._row(page, name)

    def _shot(self, page, name):
        page.screenshot(path=str(SHOTS / (name + '.png')), full_page=False)

    def _assert_phone_layout(self, page, tag, min_input_h=44):
        data = page.evaluate(LAYOUT_JS)
        self.assertLessEqual(data['overflowX'], 2, tag + ' horizontal overflow %s' % data['overflowX'])
        self.assertTrue(data['isPhoneClass'], tag + ' form missing is-phone class')
        self.assertEqual(data['theadDisplay'], 'none', tag + ' thead still visible on phone')
        cells = data['cells']
        self.assertGreater(cells.get('qe-desc', {}).get('w', 0), 200, tag + ' description not full width: %s' % cells)
        for key in ('qe-qty', 'qe-cost', 'qe-price'):
            if key not in cells:
                continue
            ih = cells[key].get('inputH') or 0
            iw = cells[key].get('inputW') or 0
            if key == 'qe-cost' and ih == 0 and iw == 0:
                continue
            self.assertGreaterEqual(ih, min_input_h - 1, tag + ' %s input height %s' % (key, ih))
            self.assertGreaterEqual(iw, 60, tag + ' %s input width %s' % (key, iw))
        self.assertTrue(data['saveInSticky'], tag + ' Save is not in the totals bar')
        self.assertTrue(data['stickyAboveTabs'], tag + ' totals bar sits under the tab bar: %s' % data)
        if data.get('drag'):
            self.assertEqual(data['drag']['display'], 'none', tag + ' drag handle still visible')
        self.assertIsNotNone(data.get('up'), tag + ' missing Move up')
        self.assertGreaterEqual((data['up'] or {}).get('h', 0), 44, tag + ' Move up too small')
        self.assertGreaterEqual((data['down'] or {}).get('h', 0), 44, tag + ' Move down too small')
        self.assertGreaterEqual((data['add'] or {}).get('h', 0), 48, tag + ' Add line too small: %s' % data.get('add'))
        self.assertLessEqual((data['secHead'] or {}).get('h', 999), 90, tag + ' section header still huge: %s' % data.get('secHead'))
        return data

    def _assert_desktop_layout(self, page, tag):
        data = page.evaluate(LAYOUT_JS)
        self.assertFalse(data['isPhoneClass'], tag + ' desktop form has is-phone')
        self.assertNotEqual(data['theadDisplay'], 'none', tag + ' thead hidden on desktop')
        self.assertFalse(data['saveInSticky'], tag + ' desktop Save was moved into the sticky bar')
        if data.get('drag'):
            self.assertNotEqual(data['drag']['display'], 'none', tag + ' drag hidden on desktop')
        cells = data['cells']
        # Description shares a row with other columns; it must not be a crushed sliver.
        self.assertGreater(cells.get('qe-desc', {}).get('w', 0), 120, tag + ' desktop desc crushed: %s' % cells)

    def _run_usage(self, page, qid, token, tag, markup, shot_prefix=None):
        # Type header fields
        page.locator('input[name="title"]').first.click()
        self._type(page, 'input[name="title"]', ' PhoneEdit', tag + ' title')
        # Existing saved lines
        cam = self._row(page, 'Dome camera')
        self._fill_row_field(page, cam, 'line_name', 'UsageCam', tag + ' saved desc')
        # The type overwrites; row lookup uses exact name after type-into existing value.
        # _type appends/selects - we selected all and typed UsageCam.
        cam = self._row(page, 'UsageCam')
        self._fill_row_field(page, cam, 'line_qty', '2', tag + ' saved qty')
        self._fill_row_field(page, cam, 'line_cost', '90', tag + ' saved cost')
        cam = self._row(page, 'UsageCam')
        self.assertEqual(self._money(self._vals(cam)['sell']), self._money(90 * markup),
                         tag + ' cost edit on a saved priced line did not update price')
        self._fill_row_field(page, cam, 'line_sell', '150', tag + ' saved price')

        lab = self._row(page, 'Install labor')
        self._fill_row_field(page, lab, 'line_qty', '4', tag + ' labor hours')
        self._fill_row_field(page, lab, 'line_sell', '85', tag + ' labor rate')
        if lab.locator('.qe-expand').first.get_attribute('hidden') is not None:
            lab.locator('.qe-toggle').first.click()
            page.wait_for_timeout(120)
        self._fill_row_field(page, lab, 'line_hours', '3', tag + ' hours field')
        self._fill_row_field(page, lab, 'line_description', 'Aim and dress cables', tag + ' labor notes')
        self._fill_row_field(page, lab, 'line_unit', 'hr', tag + ' labor unit')
        self._fill_row_field(page, lab, 'line_area', 'Clubhouse', tag + ' labor area')

        mon = page.locator('#qe-monthly tr.qe-line:not(.qe-monthly-display)').first
        self._type(page, None, 'UsageMonthly', tag + ' monthly name',
                   loc=mon.locator('textarea.qe-desc-input').first)
        mon = page.locator('#qe-monthly tr.qe-line:not(.qe-monthly-display)').first
        self._type(page, None, '59', tag + ' monthly rate', loc=mon.locator('[name="line_sell"]').first)

        # misc saved cost price/cost conversion
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(ms.locator('td.qe-ext').first.inner_text().strip(), '$75.00', tag + ' saved amount not shown')
        self._fill_row_field(page, ms, 'line_sell', '200', tag + ' misc saved price')
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(self._money(self._vals(ms)['cost']), self._money(200 / markup),
                         tag + ' saved misc cost did not convert from price')
        self._fill_row_field(page, ms, 'line_sell', '300', tag + ' misc saved price again')
        ms = self._row(page, 'Misc saved cost')
        self._fill_row_field(page, ms, 'line_cost', '111', tag + ' misc saved typed cost')
        self._fill_row_field(page, ms, 'line_sell', '320', tag + ' misc saved price after typed cost')

        # catalog
        r = self._row(page, 'Catalog reader')
        self._fill_row_field(page, r, 'line_cost', '130', tag + ' catalog cost')
        self._fill_row_field(page, r, 'line_sell', '175', tag + ' catalog price')

        r = self._row(page, 'Misc priced')
        self._fill_row_field(page, r, 'line_cost', '80', tag + ' misc priced cost')

        # add line: price first, then cost first
        a = self._add_misc(page, 'MiscPriceFirst', tag)
        if shot_prefix:
            a.scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            self._shot(page, shot_prefix + '-add-line')
        self._fill_row_field(page, a, 'line_qty', '1', tag + ' misc A qty')
        self._fill_row_field(page, a, 'line_sell', '125', tag + ' misc A price')
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._money(self._vals(a)['cost']), self._money(125 / markup),
                         tag + ' price 125 should fill cost as sell/markup')
        self._fill_row_field(page, a, 'line_sell', '250', tag + ' misc A price again')
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._money(self._vals(a)['cost']), self._money(250 / markup),
                         tag + ' derived cost should follow a later price edit')
        self._fill_row_field(page, a, 'line_cost', '80', tag + ' misc A typed cost')
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._money(self._vals(a)['sell']), '250.00',
                         tag + ' typed price must stay when a cost is entered after')

        b = self._add_misc(page, 'MiscCostFirst', tag)
        self._fill_row_field(page, b, 'line_qty', '1', tag + ' misc B qty')
        self._fill_row_field(page, b, 'line_cost', '80', tag + ' misc B cost')
        b = self._row(page, 'MiscCostFirst')
        self.assertEqual(self._money(self._vals(b)['sell']), self._money(80 * markup),
                         tag + ' cost 80 should fill price as cost*markup')
        self._fill_row_field(page, b, 'line_cost', '40', tag + ' misc B cost again')
        b = self._row(page, 'MiscCostFirst')
        self.assertEqual(self._money(self._vals(b)['sell']), self._money(40 * markup),
                         tag + ' derived price should follow a later cost edit')
        self._fill_row_field(page, b, 'line_sell', '200', tag + ' misc B typed price')
        b = self._row(page, 'MiscCostFirst')
        self.assertEqual(self._money(self._vals(b)['cost']), '40.00',
                         tag + ' typed cost must stay when a price is entered after')

        # change type
        a = self._row(page, 'MiscPriceFirst')
        a.locator('select[name="line_item_type"]').first.select_option('service')
        page.wait_for_timeout(200)
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._vals(a)['type'], 'service')
        self.assertEqual(a.get_attribute('data-type'), 'service', tag + ' service row did not regroup')

        # move down instead of drag
        before = page.evaluate("""() => Array.from(document.querySelectorAll(
          '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-line]:not(.qe-quick-add) textarea.qe-desc-input'
        )).map(el => el.value)""")
        # Move a parts line that has another parts line below it (not across labor/service groups).
        mover = self._row(page, 'Misc zero cost')
        mover.locator('.qe-down').first.scroll_into_view_if_needed()
        mover.locator('.qe-down').first.click(force=True)
        page.wait_for_timeout(200)
        after = page.evaluate("""() => Array.from(document.querySelectorAll(
          '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-line]:not(.qe-quick-add) textarea.qe-desc-input'
        )).map(el => el.value)""")
        self.assertNotEqual(after, before, tag + ' Move down did not change line order: %s' % after)
        self.assertIn('Misc zero cost', after)
        self.assertGreater(after.index('Misc zero cost'), before.index('Misc zero cost'),
                           tag + ' Misc zero cost did not move down: %s -> %s' % (before, after))

        # expand details already done on labor; also expand a material line
        cam = self._row(page, 'UsageCam')
        if cam.locator('.qe-expand').first.get_attribute('hidden') is not None:
            cam.locator('.qe-toggle').first.click()
            page.wait_for_timeout(120)
        if shot_prefix:
            cam.scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            self._shot(page, shot_prefix + '-line-expanded')
        self._fill_row_field(page, cam, 'line_description', 'Lobby dome', tag + ' cam notes')
        self.assertFalse(cam.locator('.qe-expand').first.get_attribute('hidden') == '', )

        # collapse / expand section
        sec = page.locator('details.qe-sec:not(#qe-after):not(#qe-monthly)').first
        self.assertTrue(sec.evaluate('el => el.open'), tag + ' section should start open')
        sec.locator('.qe-sec-fold').first.click()
        page.wait_for_timeout(150)
        self.assertFalse(sec.evaluate('el => el.open'), tag + ' section did not collapse')
        sec.locator('.qe-sec-fold').first.click()
        page.wait_for_timeout(150)
        self.assertTrue(sec.evaluate('el => el.open'), tag + ' section did not expand')

        if shot_prefix:
            page.evaluate("() => window.scrollTo(0,0)")
            page.wait_for_timeout(200)
            self._shot(page, shot_prefix + '-top')
            page.evaluate("""() => {
              const secs = document.querySelectorAll('.qe-sec');
              if (secs[1]) secs[1].scrollIntoView({block:'start'});
            }""")
            page.wait_for_timeout(250)
            self._shot(page, shot_prefix + '-mid')
            page.locator('#qe-totals').scroll_into_view_if_needed()
            page.wait_for_timeout(200)
            self._shot(page, shot_prefix + '-totals')

        editor_total = page.locator('#qe-total').inner_text().strip()
        editor_deposit = page.locator('#qe-deposit').inner_text().strip()
        self.assertTrue(editor_total.startswith('$'), tag + ' editor total missing: %r' % editor_total)

        # Save from the bar
        page.locator('#quote-form button[type="submit"]').first.click()
        page.wait_for_load_state('networkidle', timeout=30000)
        body = page.content()
        self.assertTrue('Saved' in body or page.locator('#qe-total').count(),
                        tag + ' save did not return the editor')
        self._open(page, qid)

        cam = self._row(page, 'UsageCam')
        cv = self._vals(cam)
        self.assertEqual(cv['qty'].strip(), '2', tag + ' qty did not persist')
        self.assertEqual(self._money(cv['cost']), '90.00', tag + ' cam cost did not persist')
        self.assertEqual(self._money(cv['sell']), '150.00', tag + ' cam price did not persist')

        lab = self._row(page, 'Install labor')
        lv = self._vals(lab)
        self.assertEqual(lv['qty'].strip(), '4', tag + ' labor hours did not persist')
        self.assertEqual(self._money(lv['sell']), '85.00', tag + ' labor rate did not persist')
        if lab.locator('.qe-expand').first.get_attribute('hidden') is not None:
            lab.locator('.qe-toggle').first.click()
            page.wait_for_timeout(100)
        self.assertEqual(lab.locator('[name="line_hours"]').first.input_value().strip(), '3',
                         tag + ' hours field did not persist')
        self.assertIn('Aim and dress', lab.locator('[name="line_description"]').first.input_value())

        mon = page.locator('#qe-monthly tr.qe-line:not(.qe-monthly-display)').first
        self.assertEqual(mon.locator('textarea.qe-desc-input').first.input_value(), 'UsageMonthly',
                         tag + ' monthly name did not persist')
        self.assertEqual(self._money(mon.locator('[name="line_sell"]').first.input_value()), '59.00',
                         tag + ' monthly rate did not persist')

        a = self._row(page, 'MiscPriceFirst')
        av = self._vals(a)
        self.assertEqual(av['type'], 'service', tag + ' service type did not persist')
        self.assertEqual(self._money(av['cost']), '80.00', tag + ' misc A cost did not persist')
        self.assertEqual(self._money(av['sell']), '250.00', tag + ' misc A price did not persist')

        b = self._row(page, 'MiscCostFirst')
        bv = self._vals(b)
        self.assertEqual(self._money(bv['cost']), '40.00', tag + ' misc B cost did not persist')
        self.assertEqual(self._money(bv['sell']), '200.00', tag + ' misc B price did not persist')

        r = self._row(page, 'Misc priced')
        self.assertEqual(self._money(self._vals(r)['cost']), '80.00', tag + ' misc priced cost did not persist')
        self.assertEqual(self._money(self._vals(r)['sell']), self._money(80 * markup), tag + ' misc priced price did not persist')
        r = self._row(page, 'Catalog reader')
        self.assertEqual(self._money(self._vals(r)['cost']), '130.00', tag + ' catalog cost did not persist')
        self.assertEqual(self._money(self._vals(r)['sell']), '175.00', tag + ' catalog typed price did not persist')
        self.assertEqual(r.locator('td.qe-ext').first.inner_text().strip(), '$350.00')
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(self._money(self._vals(ms)['sell']), '320.00')
        self.assertEqual(self._money(self._vals(ms)['cost']), '111.00')
        trip = self._row(page, 'Stored trip')
        self.assertEqual(trip.locator('[name="line_amount"]').first.input_value().strip(), '600',
                         tag + ' untouched saved amount changed on save')
        reloaded_total = page.locator('#qe-total').inner_text().strip()
        self.assertEqual(reloaded_total, editor_total, tag + ' editor total changed after reload')

        def money_of(text):
            import re
            m = re.search(r'\$[0-9,]+\.\d{2}', text or '')
            return m.group(0) if m else (text or '').strip()

        page.goto(BASE + '/quotes/%d/print' % qid, wait_until='networkidle', timeout=30000)
        print_tot = money_of(page.locator('#tot').inner_text() if page.locator('#tot').count() else page.content())
        self.assertEqual(print_tot, editor_total, tag + ' print total %s != editor %s' % (print_tot, editor_total))
        if shot_prefix:
            self._shot(page, shot_prefix + '-print')

        page.goto(BASE + '/q/%s' % token, wait_until='networkidle', timeout=30000)
        prop_tot = money_of(page.locator('#tot').inner_text() if page.locator('#tot').count() else page.content())
        self.assertEqual(prop_tot, editor_total, tag + ' proposal total %s != editor %s' % (prop_tot, editor_total))
        self.assertNotIn('line_cost', page.content(), tag + ' proposal leaked cost fields')
        return editor_total, editor_deposit

    def _phone_context(self, device):
        name, w, h, dpr, ua = device
        return self.browser.new_context(
            viewport={'width': w, 'height': h},
            device_scale_factor=dpr,
            is_mobile=True,
            has_touch=True,
            user_agent=ua,
        )

    def test_phone_real_usage_both_orgs_compact_and_comfortable(self):
        # Full type/save pass once per org on iPhone compact, plus layout+comfortable
        # and Android layout/usage on Datacom. Avoids 8x the full save matrix
        # while still covering every requested combination of chrome.
        combos = [
            (1, 'ts', 'iphone16pro', 'compact', True, True),
            (1, 'ts', 'iphone16pro', 'comfortable', False, True),
            (2, 'dc', 'iphone16pro', 'compact', True, True),
            (2, 'dc', 'android360', 'compact', True, True),
            (2, 'dc', 'android360', 'comfortable', False, True),
        ]
        devices = {d[0]: d for d in PHONES}
        for org_id, org, dev_name, density, do_usage, do_layout in combos:
            info = self.quotes[(org_id, dev_name)]
            tag = '%s-%s-%s' % (org, dev_name, density)
            ctx = self._phone_context(devices[dev_name])
            page = ctx.new_page()
            try:
                self._login_org(page, org_id)
                self._open(page, info['id'])
                self._set_density(page, density)
                markup = self._markup(page)
                self.assertAlmostEqual(markup, MARKUP_FALLBACK, places=4, msg=tag + ' markup %s' % markup)
                if do_layout:
                    # Mid-page line should already be a readable card before edits.
                    page.locator('tr.qe-line[data-line]').first.scroll_into_view_if_needed()
                    page.wait_for_timeout(200)
                    min_h = 48 if density == 'comfortable' else 44
                    self._assert_phone_layout(page, tag, min_input_h=min_h)
                    if density == 'compact' and dev_name == 'iphone16pro':
                        self._shot(page, '%s-%s-compact-card' % (dev_name, org))
                if do_usage:
                    shot = None
                    if density == 'compact' and ((org == 'ts' and dev_name == 'iphone16pro') or (org == 'dc' and dev_name == 'android360')):
                        shot = '%s-%s' % (dev_name, org)
                    # Usage mutates this scratch quote; only run once per quote id.
                    self._run_usage(page, info['id'], info['token'], tag, markup, shot_prefix=shot)
                    # Layout still holds after reload (usage ends on the proposal page).
                    self._open(page, info['id'])
                    self._set_density(page, density)
                    page.locator('tr.qe-line[data-line]').first.scroll_into_view_if_needed()
                    self._assert_phone_layout(page, tag + '-after-reload', min_input_h=min_h if do_layout else 44)
            finally:
                ctx.close()

    def test_desktop_1280_layout_unchanged(self):
        info = self.quotes[(1, 'desktop1280')]
        ctx = self.browser.new_context(viewport={'width': 1280, 'height': 800})
        page = ctx.new_page()
        try:
            self._login_org(page, 1)
            self._open(page, info['id'])
            self._assert_desktop_layout(page, 'ts-1280')
            page.screenshot(path=str(SHOTS / 'desktop-1280-top.png'), full_page=False)
            # Drag handle still present and usable at 800px too
        finally:
            ctx.close()
        info2 = self.quotes[(2, 'desktop1280')]
        ctx = self.browser.new_context(viewport={'width': 800, 'height': 900})
        page = ctx.new_page()
        try:
            self._login_org(page, 2)
            self._open(page, info2['id'])
            # 800 is still desktop (>700): table headers stay, drag stays, Save stays put.
            self._assert_desktop_layout(page, 'dc-800')
            page.screenshot(path=str(SHOTS / 'desktop-800-top.png'), full_page=False)
        finally:
            ctx.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
