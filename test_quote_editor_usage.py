#!/usr/bin/env python3
"""Playwright real-usage pass on the quote editor.

Uses an isolated demo DB and scratch quotes only. Never opens or saves
Q-107 / Q-108. Covers typing every line field, misc price/cost markup
conversion, type change, grip drag, section collapse, save+reload, and
proposal/print totals in both orgs at 1280 and 800.
"""
import os, sys, time, threading, tempfile, unittest, urllib.request

TMP = tempfile.mkdtemp(prefix='fo-usage-test-')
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

PORT = 8769
BASE = 'http://127.0.0.1:%d' % PORT
PASSWORD = 'DemoShot1234'
MARKUP_FALLBACK = 1.25


def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    ts = plat.upsert_company(conn, 'Usage Test TS')
    conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
    cur = conn.execute(
        "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
        ('Usage Test DC', 'usage test dc', '', '', quote.now_iso(), quote.now_iso(), 2))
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
    cur = conn.execute("INSERT INTO catalog_items (name,sku,unit,category,cost,sell,active,created_at,updated_at) VALUES (?,?,?,?,?,?,1,?,?)",
                       ('Usage catalog reader', 'UCR-1', 'ea', 'Access', 200, 250, quote.now_iso(), quote.now_iso()))
    cat_id = cur.lastrowid
    lines = lines + [
        {'name': 'Usage section 2', 'kind': 'group'},
        {'name': 'Misc priced', 'qty': 1, 'cost': 40, 'sell': 50, 'amount': 50, 'taxable': True, 'item_type': 'material'},
        {'name': 'Catalog reader', 'qty': 2, 'cost': 200, 'sell': 250, 'amount': 500, 'taxable': True, 'item_type': 'material', 'catalog_id': cat_id},
    ]
    quotes = {}
    for org_id, company_id, org in ((1, ts['id'], 'ts'), (2, dc_id, 'dc')):
        for w in (1280, 800):
            title = 'Usage scratch %s %d' % (org, w)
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
            quotes[(org_id, w)] = {'id': qid, 'token': sent['token'], 'title': title}
    conn.commit()
    conn.close()
    return quotes


class EditorUsageTests(unittest.TestCase):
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
        page.wait_for_timeout(200)

    def _type(self, page, sel, text, label, loc=None):
        loc = loc or page.locator(sel).first
        self.assertTrue(loc.count(), 'missing ' + label + ' (' + (sel or 'locator') + ')')
        loc.scroll_into_view_if_needed()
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
        return loc

    def _markup(self, page):
        v = page.evaluate("""() => {
          var el = document.getElementById('qe-config');
          try { return Number((JSON.parse(el.textContent || '{}').markup)); }
          catch (e) { return 0; }
        }""")
        return v if v and v > 0 else MARKUP_FALLBACK

    def _row(self, page, name):
        loc = page.locator('tr.qe-line[data-line]').filter(
            has=page.locator('textarea.qe-desc-input')
        )
        # Match exact description value.
        count = loc.count()
        for i in range(count):
            row = loc.nth(i)
            val = row.locator('textarea.qe-desc-input').first.input_value()
            if val == name:
                return row
        self.fail('no row named %r' % name)

    def _vals(self, row):
        return {
            'name': row.locator('textarea.qe-desc-input').first.input_value(),
            'qty': row.locator('[name="line_qty"]').first.input_value(),
            'cost': row.locator('[name="line_cost"]').first.input_value() if row.locator('[name="line_cost"]').count() else '',
            'sell': row.locator('[name="line_sell"]').first.input_value(),
            'type': row.locator('[name="line_item_type"]').first.input_value() if row.locator('select[name="line_item_type"]').count() else row.locator('[name="line_item_type"]').first.input_value() if row.locator('[name="line_item_type"]').count() else '',
            'hours': row.locator('[name="line_hours"]').first.input_value() if row.locator('[name="line_hours"]').count() else '',
        }

    def _money(self, n):
        return '%.2f' % (float(n))

    def _add_misc(self, page, name, tag):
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
        self._type(page, None, name, tag + ' misc desc ' + name, loc=loc)
        return self._row(page, name)

    def _fill_row_field(self, page, row, name, text, label):
        loc = row.locator('[name="%s"]' % name).first
        self._type(page, None, text, label, loc=loc)

    def _drag_grip(self, page, src_name, dst_name, tag):
        src = self._row(page, src_name).locator('.qe-drag').first
        dst = self._row(page, dst_name).locator('.qe-drag').first
        self.assertTrue(src.count(), tag + ' missing src grip')
        self.assertTrue(dst.count(), tag + ' missing dst grip')
        src.scroll_into_view_if_needed()
        dst.scroll_into_view_if_needed()
        src.drag_to(dst, force=True)
        page.wait_for_timeout(300)
        names = page.evaluate("""() => Array.from(document.querySelectorAll(
          '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-line]:not(.qe-quick-add) textarea.qe-desc-input'
        )).map(el => el.value)""")
        if names.index(src_name) == names.index(dst_name):
            self.fail(tag + ' drag left rows in the same place: %s' % names)
        # If HTML5 drag was a no-op (order unchanged from start), try a JS fallback
        # that still goes through the editor's drag events.
        # We only fail later if order did not change from the pre-drag snapshot.
        return names

    def _drag_via_events(self, page, src_name, dst_name):
        return page.evaluate("""([srcName, dstName]) => {
          const box = document.getElementById('quote-lines');
          const rowOf = name => Array.from(box.querySelectorAll('tr.qe-line[data-line]')).find(r => {
            const t = r.querySelector('textarea.qe-desc-input');
            return t && t.value === name;
          });
          const srcRow = rowOf(srcName);
          const dstRow = rowOf(dstName);
          if (!srcRow || !dstRow) return { ok: false, why: 'missing row' };
          const handle = srcRow.querySelector('.qe-drag');
          if (!handle) return { ok: false, why: 'missing grip' };
          const dt = new DataTransfer();
          handle.dispatchEvent(new DragEvent('dragstart', { bubbles: true, cancelable: true, dataTransfer: dt }));
          const r = dstRow.getBoundingClientRect();
          const ev = { bubbles: true, cancelable: true, dataTransfer: dt, clientX: r.left + 8, clientY: r.top + 2 };
          dstRow.dispatchEvent(new DragEvent('dragover', ev));
          dstRow.dispatchEvent(new DragEvent('drop', ev));
          handle.dispatchEvent(new DragEvent('dragend', { bubbles: true, cancelable: true, dataTransfer: dt }));
          const names = Array.from(document.querySelectorAll(
            '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-line]:not(.qe-quick-add) textarea.qe-desc-input'
          )).map(el => el.value);
          return { ok: true, names: names };
        }""", [src_name, dst_name])

    def _run_usage(self, page, qid, token, tag, markup):
        # --- an untouched saved amount (qty x sell would be 300) shows as saved ---
        trip = self._row(page, 'Stored trip')
        self.assertEqual(trip.locator('td.qe-ext').first.inner_text().strip(), '$600.00',
                         tag + ' editor ignored the saved line amount')
        server_total = page.locator('#qe-total').inner_text().strip()
        import re as _re
        _p = page.request.get(BASE + '/quotes/%d/print' % qid).text()
        _m = _re.search(r'id="tot">([^<]*)<', _p)
        self.assertEqual(server_total, _m.group(1).strip() if _m else None,
                         tag + ' editor total on load differs from print before any edit')
        # --- Q-107 case: saved misc line with a saved cost; editing price recalcs cost ---
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(ms.locator('td.qe-ext').first.inner_text().strip(), '$75.00', tag + ' saved amount not shown')
        self._fill_row_field(page, ms, 'line_sell', '200', tag + ' misc saved price')
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(self._money(self._vals(ms)['cost']), self._money(200 / markup),
                         tag + ' saved misc cost did not convert from price')
        self.assertEqual(ms.locator('td.qe-ext').first.inner_text().strip(), '$200.00',
                         tag + ' edited misc line still shows the old saved amount')
        self._fill_row_field(page, ms, 'line_sell', '300', tag + ' misc saved price again')
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(self._money(self._vals(ms)['cost']), self._money(300 / markup),
                         tag + ' derived misc cost did not follow the next price edit')
        self._fill_row_field(page, ms, 'line_cost', '111', tag + ' misc saved typed cost')
        self._fill_row_field(page, ms, 'line_sell', '320', tag + ' misc saved price after typed cost')
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(self._money(self._vals(ms)['cost']), '111.00',
                         tag + ' hand-typed cost was overwritten by a price edit')
        mz = self._row(page, 'Misc zero cost')
        self._fill_row_field(page, mz, 'line_sell', '50', tag + ' misc zero-cost price')
        mz = self._row(page, 'Misc zero cost')
        self.assertEqual(self._money(self._vals(mz)['cost']), self._money(50 / markup),
                         tag + ' zero-cost misc line did not convert')
        # --- Roland: enter COST, price follows at markup, even over a saved price ---
        for rname, start_ext in (('Misc priced', '$50.00'), ('Catalog reader', '$500.00')):
            r = self._row(page, rname)
            self.assertEqual(r.locator('td.qe-ext').first.inner_text().strip(), start_ext,
                             tag + ' ' + rname + ' saved amount changed before any edit')
            self._fill_row_field(page, r, 'line_cost', '100', tag + ' ' + rname + ' cost 100')
            r = self._row(page, rname)
            self.assertEqual(self._money(self._vals(r)['sell']), self._money(100 * markup),
                             tag + ' ' + rname + ' price did not follow cost')
            self._fill_row_field(page, r, 'line_cost', '120', tag + ' ' + rname + ' cost 120')
            r = self._row(page, rname)
            self.assertEqual(self._money(self._vals(r)['sell']), self._money(120 * markup),
                             tag + ' ' + rname + ' price did not follow a second cost edit')
            q = float(self._vals(r)['qty'])
            self.assertEqual(r.locator('td.qe-ext').first.inner_text().strip(),
                             '$%s' % format(q * 120 * markup, ',.2f'), tag + ' ' + rname + ' total is not qty x price')
            # Typed price is a session override.
            self._fill_row_field(page, r, 'line_sell', '175', tag + ' ' + rname + ' typed price')
            self._fill_row_field(page, r, 'line_cost', '130', tag + ' ' + rname + ' cost after typed price')
            r = self._row(page, rname)
            self.assertEqual(self._money(self._vals(r)['sell']), '175.00',
                             tag + ' ' + rname + ' typed price was overwritten by a cost edit')
            self.assertEqual(self._money(self._vals(r)['cost']), '130.00')
        # Clearing the typed price ends the override.
        r = self._row(page, 'Misc priced')
        sl = r.locator('[name="line_sell"]').first
        sl.click(); sl.press('Control+a'); sl.press('Delete'); page.wait_for_timeout(80)
        self._fill_row_field(page, r, 'line_cost', '80', tag + ' cost after clearing price')
        r = self._row(page, 'Misc priced')
        self.assertEqual(self._money(self._vals(r)['sell']), self._money(80 * markup),
                         tag + ' clearing the price did not end the override')
        # Labor rate is not driven by cost (no cost box on labor without cost).
        lab0 = self._row(page, 'Install labor')
        self.assertEqual(lab0.locator('input[name="line_cost"]:not([type="hidden"])').count(), 0)
        # --- type every field on the seeded lines ---
        cam = self._row(page, 'Dome camera')
        self._type(page, None, 'UsageCam', tag + ' saved desc',
                   loc=cam.locator('textarea.qe-desc-input').first)
        cam = self._row(page, 'UsageCam')
        self._fill_row_field(page, cam, 'line_qty', '2', tag + ' saved qty')
        # Typing a new cost on a saved priced line must not overwrite the saved unit price.
        self._fill_row_field(page, cam, 'line_cost', '90', tag + ' saved cost')
        cam = self._row(page, 'UsageCam')
        self.assertEqual(self._money(self._vals(cam)['sell']), self._money(90 * markup),
                         tag + ' cost edit on a saved priced line did not update price')
        # Typing a new unit price must not overwrite the cost just typed.
        self._fill_row_field(page, cam, 'line_sell', '150', tag + ' saved price')
        cam = self._row(page, 'UsageCam')
        self.assertEqual(self._money(self._vals(cam)['cost']), '90.00',
                         tag + ' typed cost was overwritten when price was edited')

        lab = self._row(page, 'Install labor')
        self._fill_row_field(page, lab, 'line_qty', '4', tag + ' labor hours')
        self._fill_row_field(page, lab, 'line_sell', '85', tag + ' labor rate')
        toggle = lab.locator('.qe-toggle').first
        toggle.scroll_into_view_if_needed()
        if lab.locator('.qe-expand').first.get_attribute('hidden') is not None:
            toggle.click()
            page.wait_for_timeout(150)
        self._fill_row_field(page, lab, 'line_hours', '3', tag + ' labor hours field')

        mon = page.locator('#qe-monthly tr.qe-line:not(.qe-monthly-display)').first
        self.assertTrue(mon.count(), tag + ' missing monthly row')
        self._type(page, None, 'UsageMonthly', tag + ' monthly name',
                   loc=mon.locator('textarea.qe-desc-input').first)
        mon = page.locator('#qe-monthly tr.qe-line:not(.qe-monthly-display)').first
        self._fill_row_field(page, mon, 'line_sell', '59', tag + ' monthly rate')

        # --- misc line: price first, cost is derived, later typed cost is kept ---
        a = self._add_misc(page, 'MiscPriceFirst', tag)
        self._fill_row_field(page, a, 'line_qty', '1', tag + ' misc A qty')
        self._fill_row_field(page, a, 'line_sell', '125', tag + ' misc A price')
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._money(self._vals(a)['cost']), self._money(125 / markup),
                         tag + ' price 125 should fill cost as sell/markup')
        # Changing an auto-derived cost when the price is later edited again.
        self._fill_row_field(page, a, 'line_sell', '250', tag + ' misc A price again')
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._money(self._vals(a)['cost']), self._money(250 / markup),
                         tag + ' derived cost should follow a later price edit')
        self._fill_row_field(page, a, 'line_cost', '80', tag + ' misc A typed cost')
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._money(self._vals(a)['sell']), '250.00',
                         tag + ' typed price must stay when a cost is entered after')

        # --- misc line: cost first, price is derived, later typed price is kept ---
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

        # --- change row type ---
        a = self._row(page, 'MiscPriceFirst')
        typ = a.locator('select[name="line_item_type"]').first
        typ.select_option('service')
        page.wait_for_timeout(200)
        a = self._row(page, 'MiscPriceFirst')
        self.assertEqual(self._vals(a)['type'], 'service')
        self.assertEqual(a.get_attribute('data-type'), 'service',
                         tag + ' service row did not regroup')

        # --- drag via the grip (two material lines share the Parts group) ---
        before = page.evaluate("""() => Array.from(document.querySelectorAll(
          '.qe-sec:not(#qe-after):not(#qe-monthly) tr.qe-line[data-line]:not(.qe-quick-add) textarea.qe-desc-input'
        )).map(el => el.value)""")
        after = self._drag_grip(page, 'MiscCostFirst', 'UsageCam', tag)
        if after == before:
            ev = self._drag_via_events(page, 'MiscCostFirst', 'UsageCam')
            self.assertTrue(ev.get('ok'), tag + ' drag events failed: %s' % ev)
            after = ev.get('names') or before
        self.assertNotEqual(after, before, tag + ' grip drag did not change line order: %s' % after)
        self.assertIn('MiscCostFirst', after)
        self.assertIn('UsageCam', after)

        # --- collapse / expand the section ---
        sec = page.locator('details.qe-sec:not(#qe-after):not(#qe-monthly)').first
        self.assertTrue(sec.evaluate('el => el.open'), tag + ' section should start open')
        fold = sec.locator('.qe-sec-fold').first
        fold.click()
        page.wait_for_timeout(150)
        self.assertFalse(sec.evaluate('el => el.open'), tag + ' section did not collapse')
        fold.click()
        page.wait_for_timeout(150)
        self.assertTrue(sec.evaluate('el => el.open'), tag + ' section did not expand')

        editor_total = page.locator('#qe-total').inner_text().strip()
        editor_deposit = page.locator('#qe-deposit').inner_text().strip()
        self.assertTrue(editor_total.startswith('$'), tag + ' editor total missing: %r' % editor_total)

        # --- save, reload, values persist ---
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
        self.assertEqual(r.locator('td.qe-ext').first.inner_text().strip(), '$%.2f' % (80 * markup))
        r = self._row(page, 'Catalog reader')
        self.assertEqual(self._money(self._vals(r)['cost']), '130.00', tag + ' catalog cost did not persist')
        self.assertEqual(self._money(self._vals(r)['sell']), '175.00', tag + ' catalog typed price did not persist')
        self.assertEqual(r.locator('td.qe-ext').first.inner_text().strip(), '$350.00', tag + ' catalog total is not qty x price')
        ms = self._row(page, 'Misc saved cost')
        self.assertEqual(self._money(self._vals(ms)['sell']), '320.00', tag + ' misc price did not persist')
        self.assertEqual(self._money(self._vals(ms)['cost']), '111.00', tag + ' misc cost did not persist')
        self.assertEqual(ms.locator('td.qe-ext').first.inner_text().strip(), '$320.00', tag + ' misc amount did not save as qty x price')
        trip = self._row(page, 'Stored trip')
        self.assertEqual(trip.locator('[name="line_amount"]').first.input_value().strip(), '600',
                         tag + ' untouched saved amount changed on save')
        self.assertEqual(trip.locator('td.qe-ext').first.inner_text().strip(), '$600.00')
        reloaded_total = page.locator('#qe-total').inner_text().strip()
        self.assertEqual(reloaded_total, editor_total, tag + ' editor total changed after reload')

        # --- proposal / print totals ---
        def money_of(text):
            import re
            m = re.search(r'\$[0-9,]+\.\d{2}', text or '')
            return m.group(0) if m else (text or '').strip()

        page.goto(BASE + '/quotes/%d/print' % qid, wait_until='networkidle', timeout=30000)
        print_tot = money_of(page.locator('#tot').inner_text() if page.locator('#tot').count() else page.content())
        self.assertEqual(print_tot, editor_total, tag + ' print total %s != editor %s' % (print_tot, editor_total))

        page.goto(BASE + '/q/%s' % token, wait_until='networkidle', timeout=30000)
        prop_tot = money_of(page.locator('#tot').inner_text() if page.locator('#tot').count() else page.content())
        self.assertEqual(prop_tot, editor_total, tag + ' proposal total %s != editor %s' % (prop_tot, editor_total))
        self.assertNotIn('line_cost', page.content(), tag + ' proposal leaked cost fields')
        self.assertNotIn('$90.00', page.content(), tag + ' proposal showed camera cost')
        return editor_total, editor_deposit

    def test_real_usage_both_orgs_1280_and_800(self):
        for org_id, org in ((1, 'ts'), (2, 'dc')):
            for w in (1280, 800):
                info = self.quotes[(org_id, w)]
                tag = '%s-%d' % (org, w)
                context = self.browser.new_context(viewport={'width': w, 'height': 900})
                page = context.new_page()
                try:
                    self._login_org(page, org_id)
                    self._open(page, info['id'])
                    markup = self._markup(page)
                    self.assertAlmostEqual(markup, MARKUP_FALLBACK, places=4,
                                           msg=tag + ' unexpected org markup %s' % markup)
                    self._run_usage(page, info['id'], info['token'], tag, markup)
                finally:
                    context.close()


if __name__ == '__main__':
    unittest.main(verbosity=2)
