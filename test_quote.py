"""Phase 2 quote catalog, frozen prices, add-ons, versions, and accept flow."""
import os, tempfile, unittest, shutil, sys, csv, io, json

TMP = tempfile.mkdtemp(prefix='fo-quote-test-')
os.environ['DATA_DIR'] = TMP
os.environ['DB_PATH'] = os.path.join(TMP, 'fieldops.db')
os.environ['UPLOAD_FOLDER'] = os.path.join(TMP, 'uploads')
os.environ['ROLAND_PASSWORD'] = 'TestPass1234'
os.environ['OFFICE_NAMES'] = 'Roland'
os.environ['WOODY_RODRIGUEZ_PASSWORD'] = 'TestPass1234'
os.environ['SECRET_KEY'] = 'test-secret-local-only'
os.environ.pop('RENDER', None)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo
import fieldops_quote as quote
import fieldops_platform as plat

SIG = 'data:image/png;base64,aaa'


class QuoteTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.c = fo.app.test_client()

    def login(self, name='Roland', pw='TestPass1234'):
        r = self.c.post('/login', data={'name': name, 'password': pw}, follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))

    def test_catalog_default_markup_and_csv(self):
        conn = fo.get_db()
        self.assertAlmostEqual(quote.sell_from_cost(100), 125.0)
        added, updated, errors = quote.import_catalog_csv(conn, 'name,cost,sku\n4MP dome,80,CAM-4\nNVR 8ch,200,NVR-8\n')
        self.assertEqual(errors, [])
        self.assertEqual(added, 2)
        cam = conn.execute("SELECT * FROM catalog_items WHERE sku='CAM-4'").fetchone()
        self.assertEqual(cam['cost'], 80)
        self.assertEqual(cam['sell'], 100)  # 80 * 1.25
        # update via second import with explicit sell
        added, updated, errors = quote.import_catalog_csv(conn, 'name,cost,sell,sku\n4MP dome,80,110,CAM-4\n')
        self.assertEqual(updated, 1)
        cam = conn.execute("SELECT * FROM catalog_items WHERE sku='CAM-4'").fetchone()
        self.assertEqual(cam['sell'], 110)
        conn.commit(); conn.close()
        self.login()
        r = self.c.get('/catalog')
        self.assertEqual(r.status_code, 200)
        self.assertIn('4MP dome', r.get_data(as_text=True))
        self.c.get('/logout')
        self.login('Woody Rodriguez', 'TestPass1234')
        r = self.c.get('/catalog', follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))

    def test_quote_freezes_prices_and_versions(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Quote Co')
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
            (co['id'], 'Lobby cameras', 'lead', 0, 'Roland', '2026-01-01', '2026-01-01'))
        oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute(
            'INSERT INTO catalog_items (name,cost,sell,active,created_at,updated_at) VALUES (?,?,?,1,?,?)',
            ('Dome', 80, 100, '2026-01-01', '2026-01-01'))
        cat_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        row, err = quote.save_quote(conn, {
            'title': 'Lobby cameras', 'company_id': co['id'], 'opportunity_id': oid,
            'lines': [
                {'name': 'Dome', 'qty': 4, 'cost': 80, 'sell': 100, 'catalog_id': cat_id},
                {'name': 'Extra monitor', 'qty': 1, 'cost': 120, 'sell': 150, 'optional': True},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        qid = row['id']
        # catalog price changes should not change the frozen quote
        conn.execute('UPDATE catalog_items SET sell=999 WHERE id=?', (cat_id,))
        again = conn.execute('SELECT * FROM quotes WHERE id=?', (qid,)).fetchone()
        lines = quote.lines_of(again)
        self.assertEqual(lines[0]['sell'], 100)
        self.assertEqual(quote.quote_totals(lines, set())['total'], 400)
        self.assertEqual(quote.quote_totals(lines, {1})['total'], 550)
        # version
        neu, err = quote.save_quote(conn, {
            'title': 'Lobby cameras', 'company_id': co['id'], 'opportunity_id': oid,
            'parent_id': qid, 'lines': lines,
        }, created_by='Roland')
        self.assertIsNone(err)
        self.assertEqual(neu['version'], 2)
        self.assertEqual(neu['parent_id'], qid)
        conn.commit(); conn.close()

    def test_accept_creates_job_and_wins_opportunity(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Accept Co')
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
            (co['id'], 'Front door', 'proposal', 0, 'Roland', '2026-01-01', '2026-01-01'))
        oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        row, err = quote.save_quote(conn, {
            'title': 'Front door access', 'company_id': co['id'], 'opportunity_id': oid,
            'lines': [
                {'name': 'Maglock', 'qty': 2, 'cost': 100, 'sell': 200},
                {'name': 'Video doorbell', 'qty': 1, 'cost': 80, 'sell': 120, 'optional': True},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        quote.set_default_terms(conn, quote.DEFAULT_TERMS)
        row = quote.ensure_token(conn, row['id'])
        token = row['token']
        self.assertTrue(token)
        conn.commit(); conn.close()
        # open tracking (no login)
        r = self.c.get('/q/' + token)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('Front door access', html)
        self.assertIn('Video doorbell', html)
        self.assertIn('License B31163401', html)
        self.assertIn('I agree to the terms and conditions', html)
        self.assertIn('10. Warranty', html)
        self.assertIn('Valid until', html)
        self.assertNotIn('Deposit due to schedule', html)  # total is under the $1,000 deposit minimum
        self.assertNotIn('Cost $', html)
        self.assertNotIn('$100', html)
        self.assertNotIn('Cost', html)
        r = self.c.get('/q/' + token)
        conn = fo.get_db()
        qrow = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        self.assertEqual(qrow['open_count'], 2)
        self.assertTrue(qrow['opened_at'])
        conn.close()
        # accept with the add-on ticked
        r = self.c.post('/q/%s/accept' % token, data={
            'name': 'Pat Client', 'signature': SIG, 'agree': '1', 'agree_terms': '1', 'addon': '1',
        }, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Approved by Pat Client', r.get_data(as_text=True))
        conn = fo.get_db()
        qrow = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        self.assertEqual(qrow['status'], 'accepted')
        self.assertEqual(qrow['total'], 520)  # 400 + 120
        self.assertTrue(qrow['job_id'])
        job = conn.execute('SELECT * FROM jobs WHERE id=?', (qrow['job_id'],)).fetchone()
        self.assertEqual(job['sale_amount'], 520)
        self.assertEqual(job['customer'], 'Accept Co')
        self.assertEqual(job['company_id'], co['id'])
        opp = conn.execute('SELECT * FROM opportunities WHERE id=?', (oid,)).fetchone()
        self.assertEqual(opp['stage'], 'won')
        self.assertEqual(opp['job_id'], qrow['job_id'])
        conn.close()

    def test_start_quote_button_and_pages(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Button Co')
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
            (co['id'], 'Warehouse cameras', 'qualified', 0, 'Roland', '2026-01-01', '2026-01-01'))
        oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.commit(); conn.close()
        html = self.c.get('/opportunities/%d' % oid).get_data(as_text=True)
        self.assertIn('Start quote', html)
        self.assertIn('/quotes/new?opportunity_id=%d' % oid, html)
        r = self.c.get('/quotes/new?opportunity_id=%d' % oid)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Warehouse cameras', r.get_data(as_text=True))
        r = self.c.get('/quote')
        self.assertEqual(r.status_code, 200)
        html=r.get_data(as_text=True)
        self.assertIn('Catalog', html)
        self.assertIn('class="on">Quote</a>', html)
        html=self.c.get('/catalog').get_data(as_text=True)
        self.assertIn('class="on">Quote</a>', html)

    def test_client_lines_stack_on_phones_and_stay_tabular_for_print(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Phone Layout Co')
        long_desc = (
            'Labor - Alarm Service: Replace CR123A batteries in five (5) DSC Neo wireless '
            'motion sensors, relocate up to two (2) motion sensors obstructed by shelving '
            'to an optimal coverage location, remount, test sensor communication and walk-test '
            'all serviced zones.'
        )
        row, err = quote.save_quote(conn, {
            'title': 'Service call', 'company_id': co['id'],
            'lines': [
                {'name': 'Materials:Consumables', 'qty': 5, 'cost': 2, 'sell': 3.85,
                 'description': 'Materials - CR123A 3V lithium battery for wireless motion sensors'},
                {'name': 'Labor:T&M Labor Standard', 'qty': 1, 'cost': 80, 'sell': 150,
                 'description': long_desc},
                {'name': 'Subtotal', 'kind': 'subtotal', 'amount': 169.25},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        sent = quote.ensure_token(conn, row['id'])
        token = sent['token']
        conn.commit(); conn.close()
        html = self.c.get('/q/' + token).get_data(as_text=True)
        printed = self.c.get('/q/' + token + '/print').get_data(as_text=True)
        self.login()
        office = self.c.get('/quotes/%d/print' % row['id'])
        self.assertEqual(office.status_code, 200)
        office_html = office.get_data(as_text=True)
        for page in (html, printed, office_html):
            self.assertIn('est-block', page)
            self.assertIn('ln-foot', page)
            self.assertIn('Qty 5 x $3.85', page)
            self.assertIn('Qty 1 x $150.00', page)
            self.assertIn(long_desc, page)
            self.assertIn('@media screen and (max-width:600px)', page)
            self.assertIn('.ln-foot{display:none !important}', page)
            self.assertNotIn('—', page)
        # The stacked layout is screen-only; the print page still has the table columns.
        self.assertIn('<th class="qty">Qty</th>', printed)
        self.assertIn('<th class="rate">Rate</th>', printed)

    def test_hides_trailing_matching_subtotal_and_keeps_group_subtotals(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Subtotal Layout Co')
        # Trailing QBO-style subtotal equal to the summary should be hidden
        # on the client page, print/PDF, and office print.
        row, err = quote.save_quote(conn, {
            'title': 'Trailing subtotal', 'company_id': co['id'],
            'lines': [
                {'name': 'Materials:Consumables', 'qty': 5, 'cost': 2, 'sell': 3.85,
                 'description': 'CR123A batteries'},
                {'name': 'Labor:T&M Labor Standard', 'qty': 1, 'cost': 80, 'sell': 150},
                {'name': 'Fees:Trip Charge', 'qty': 1, 'cost': 40, 'sell': 75},
                {'name': 'Subtotal', 'kind': 'subtotal', 'amount': 244.25, 'qbo_line_id': 'st-1'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        sent = quote.ensure_token(conn, row['id'])
        token = sent['token']
        # Mid-list group subtotals stay, even when a later trailing subtotal matches the summary.
        grouped, err = quote.save_quote(conn, {
            'title': 'Grouped subtotals', 'company_id': co['id'],
            'lines': [
                {'name': 'Lobby cameras', 'qty': 2, 'cost': 100, 'sell': 200},
                {'name': 'Lobby labor', 'qty': 1, 'cost': 80, 'sell': 150},
                {'name': 'Lobby subtotal', 'kind': 'subtotal', 'amount': 550},
                {'name': 'Gate reader', 'qty': 1, 'cost': 80, 'sell': 120},
                {'name': 'Subtotal', 'kind': 'subtotal', 'amount': 670},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        grouped_tok = quote.ensure_token(conn, grouped['id'])['token']
        conn.commit(); conn.close()

        lines, totals, _ = quote.decorate_client_lines(row)
        self.assertEqual(totals['subtotal'], 244.25)
        self.assertFalse(any((ln.get('kind') == 'subtotal') for ln in lines))

        html = self.c.get('/q/' + token).get_data(as_text=True)
        printed = self.c.get('/q/' + token + '/print').get_data(as_text=True)
        self.login()
        office = self.c.get('/quotes/%d/print' % row['id']).get_data(as_text=True)
        for page in (html, printed, office):
            self.assertNotIn('class="kind-subtotal"', page)
            self.assertIn('<span>Subtotal</span>', page)
            self.assertIn('$244.25', page)
            self.assertNotIn('—', page)

        g_lines, g_tot, _ = quote.decorate_client_lines(grouped)
        self.assertEqual(g_tot['subtotal'], 670)
        kinds = [(ln.get('name'), ln.get('kind'), ln.get('amount_label')) for ln in g_lines]
        self.assertEqual(
            [k for k in kinds if k[1] == 'subtotal'],
            [('Lobby subtotal', 'subtotal', '$550.00')])
        self.assertFalse(any(k[0] == 'Subtotal' and k[1] == 'subtotal' for k in kinds))
        ghtml = self.c.get('/q/' + grouped_tok).get_data(as_text=True)
        gprint = self.c.get('/q/' + grouped_tok + '/print').get_data(as_text=True)
        goffice = self.c.get('/quotes/%d/print' % grouped['id']).get_data(as_text=True)
        for page in (ghtml, gprint, goffice):
            self.assertIn('class="kind-subtotal"', page)
            self.assertIn('Lobby subtotal', page)
            self.assertIn('$550.00', page)
            self.assertIn('<span>Subtotal</span>', page)
            self.assertIn('$670.00', page)
            # The trailing duplicate summary line is gone; mid-list group subtotal remains.
            self.assertEqual(page.count('class="kind-subtotal"'), 1)

    def test_auto_tax_and_manual_tax_do_not_double(self):
        # Materials taxable, labor not. Auto tax is 8.25% per section, half-up.
        lines = [
            {'name': 'Network Cabling', 'kind': 'group'},
            {'name': 'Cable', 'qty': 1, 'sell': 1000, 'taxable': True, 'item_type': 'material'},
            {'name': 'Pull labor', 'qty': 2, 'sell': 75, 'unit': '1.0 h/ea', 'taxable': False, 'item_type': 'labor'},
        ]
        tot = quote.quote_totals(lines, tax_rate=0.0825)
        self.assertEqual(tot['subtotal'], 1150.00)
        self.assertEqual(tot['tax'], 82.50)
        self.assertEqual(tot['total'], 1232.50)
        # Manual tax lines are used as-is and not added on top of auto tax.
        manual = lines + [
            {'name': 'Sales tax (8.25% on materials)', 'kind': 'tax', 'amount': 82.50},
        ]
        # Flag materials taxable AND include a tax line; total must stay the same.
        tot2 = quote.quote_totals(manual, tax_rate=0.0825)
        self.assertEqual(tot2['tax'], 82.50)
        self.assertEqual(tot2['total'], 1232.50)
        # Optional and monthly items stay out of the total.
        extra = lines + [
            {'name': 'Each additional gate', 'qty': 1, 'sell': 1128.39, 'optional': True, 'taxable': False},
            {'name': 'Brivo cloud service (billed separately)', 'kind': 'text',
             'description': 'Brivo cloud service, $45.75 per month'},
        ]
        tot3 = quote.quote_totals(extra, tax_rate=0.0825)
        self.assertEqual(tot3['total'], 1232.50)
        tot4 = quote.quote_totals(extra, {3}, tax_rate=0.0825)
        self.assertEqual(tot4['addons'], 1128.39)
        self.assertEqual(tot4['total'], 2360.89)
        # A stored tax line amount is ignored; tax follows the Tax checkboxes.
        stale = lines + [
            {'name': 'Sales tax (8.25% on materials) -- wrong', 'kind': 'tax', 'amount': 9.99},
        ]
        tot_stale = quote.quote_totals(stale, tax_rate=0.0825)
        self.assertEqual(tot_stale['tax'], 82.50)
        self.assertEqual(tot_stale['total'], 1232.50)
        # Unticking Tax on the material line drops section tax to 0.
        untaxed = [
            {'name': 'Network Cabling', 'kind': 'group'},
            {'name': 'Cable', 'qty': 1, 'sell': 1000, 'taxable': False, 'item_type': 'material'},
            {'name': 'Pull labor', 'qty': 2, 'sell': 75, 'unit': '1.0 h/ea', 'taxable': False, 'item_type': 'labor'},
            {'name': 'Sales tax (8.25% on materials)', 'kind': 'tax', 'amount': 82.50},
        ]
        tot_off = quote.quote_totals(untaxed, tax_rate=0.0825)
        self.assertEqual(tot_off['tax'], 0.0)
        self.assertEqual(tot_off['total'], 1150.00)

    def test_section_tax_lines_follow_checkboxes_on_save(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Tax Boxes Co')
        lines = [
            {'name': 'Network Cabling', 'kind': 'group'},
            {'name': 'Cable', 'qty': 1, 'sell': 1000, 'taxable': True, 'item_type': 'material'},
            {'name': 'Pull labor', 'qty': 2, 'sell': 75, 'taxable': False, 'item_type': 'labor'},
            {'name': 'Sales tax (8.25% on materials) -- Network Cabling', 'kind': 'tax', 'amount': 9.99},
            {'name': 'Network subtotal', 'kind': 'subtotal', 'amount': 1150},
        ]
        row, err = quote.save_quote(conn, {
            'title': 'Tax boxes', 'company_id': co['id'],
            'tax_rate': 8.25, 'lines': lines,
        }, created_by='Roland')
        self.assertIsNone(err)
        saved = quote.lines_of(row)
        tax_lines = [ln for ln in saved if (ln.get('kind') or '') == 'tax']
        self.assertEqual(len(tax_lines), 1)
        self.assertEqual(tax_lines[0]['amount'], 82.50)
        self.assertEqual(tax_lines[0]['name'], 'Sales tax (8.25%)')
        self.assertNotIn('on materials', tax_lines[0]['name'])
        self.assertNotIn('\u2014', tax_lines[0]['name'])
        self.assertNotIn('--', tax_lines[0]['name'])
        self.assertEqual(quote.quote_totals(saved, tax_rate=8.25)['total'], 1232.50)
        # Tick tax on labor too; next save updates the tax line.
        for ln in saved:
            if ln.get('name') == 'Pull labor':
                ln['taxable'] = True
        row2, err = quote.save_quote(conn, {
            'title': 'Tax boxes', 'company_id': co['id'],
            'tax_rate': 8.25, 'lines': saved,
        }, quote_id=row['id'], created_by='Roland')
        self.assertIsNone(err)
        saved2 = quote.lines_of(row2)
        tax2 = [ln for ln in saved2 if (ln.get('kind') or '') == 'tax'][0]
        self.assertEqual(tax2['amount'], 94.88)  # half-up 1150 * 0.0825
        self.assertEqual(quote.quote_totals(saved2, tax_rate=8.25)['tax'], 94.88)
        # Quotes with no tax lines still use auto-tax and do not grow a tax line.
        plain, err = quote.save_quote(conn, {
            'title': 'Auto tax only', 'company_id': co['id'],
            'tax_rate': 8.25,
            'lines': [
                {'name': 'Cable', 'qty': 1, 'sell': 1000, 'taxable': True, 'item_type': 'material'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        plain_lines = quote.lines_of(plain)
        self.assertFalse(any((ln.get('kind') or '') == 'tax' for ln in plain_lines))
        self.assertEqual(quote.quote_totals(plain_lines, tax_rate=8.25)['tax'], 82.50)
        tok = quote.ensure_token(conn, row2['id'])['token']
        conn.commit(); conn.close()
        self.login()
        editor = self.c.get('/quotes/%d' % row2['id']).get_data(as_text=True)
        self.assertIn('id="qe-tax-all"', editor)
        self.assertIn('Tax all lines', editor)
        self.assertNotIn('\u2014', editor.split('Tax all lines')[0][-200:] + 'Tax all lines')
        prop = self.c.get('/q/' + tok).get_data(as_text=True)
        printed = self.c.get('/q/' + tok + '/print').get_data(as_text=True)
        self.assertIn('$94.88', editor)
        self.assertIn('$94.88', prop)
        self.assertIn('$94.88', printed)

    def test_valid_until_defaults_and_manual_override(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Date Co')
        row, err = quote.save_quote(conn, {
            'title': 'Dated quote', 'company_id': co['id'],
            'lines': [{'name': 'Camera', 'qty': 1, 'sell': 100, 'cost': 40}],
            'quote_date': '2026-11-30',
            'valid_until': '2026-12-15',
            'valid_until_manual': 0,
        }, created_by='Roland')
        self.assertIsNone(err)
        self.assertEqual(quote.estimate_date(row), '2026-11-30')
        self.assertEqual(quote.valid_until(row), '2026-12-15')
        row, err = quote.save_quote(conn, {
            'title': 'Dated quote', 'company_id': co['id'],
            'lines': [{'name': 'Camera', 'qty': 1, 'sell': 100, 'cost': 40}],
            'quote_date': '2026-11-30',
            'valid_until': '2026-12-20',
            'valid_until_manual': 1,
        }, quote_id=row['id'])
        self.assertIsNone(err)
        self.assertEqual(quote.valid_until(row), '2026-12-20')
        conn.commit(); conn.close()

    def test_line_csv_import_and_cost_stays_off_print(self):
        lines, errors = quote.parse_quote_lines_csv(
            'qty,desc,unit,sell,taxable,section,cost\n'
            '2,Cat6 drop,ea,100,Y,Network Cabling,80\n'
            '4,Pull labor,1.0 h/ea,75,N,Network Cabling,\n'
        )
        self.assertEqual(errors, [])
        kinds = [ln['kind'] for ln in lines]
        self.assertEqual(kinds[0], 'group')
        self.assertEqual(lines[0]['name'], 'Network Cabling')
        self.assertEqual(lines[1]['cost'], 80)
        self.assertEqual(lines[1]['taxable'], True)
        self.assertEqual(lines[2]['taxable'], False)
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Print Cost Co')
        row, err = quote.save_quote(conn, {
            'title': 'Hide cost', 'company_id': co['id'],
            'lines': [
                {'name': 'Cable', 'qty': 1, 'cost': 80, 'sell': 100, 'taxable': True, 'item_type': 'material'},
                {'name': 'Labor', 'qty': 1, 'cost': 50, 'sell': 75, 'taxable': False, 'item_type': 'labor'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        sent = quote.ensure_token(conn, row['id'])
        conn.commit(); conn.close()
        printed = self.c.get('/q/%s/print' % sent['token']).get_data(as_text=True)
        self.assertIn('$100.00', printed)
        self.assertIn('$75.00', printed)
        self.assertNotIn('$80.00', printed)
        self.assertNotIn('$50.00', printed)
        self.assertNotIn('Cost $', printed)
        office = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('quote-editor.js', office)
        self.assertIn('name="line_cost"', office)
        self.assertIn('Clarifications and exclusions', office)

    def test_estimates_list_shows_and_searches_q_number(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'List Co')
        row, err = quote.save_quote(conn, {
            'title': 'Searchable lobby cameras', 'company_id': co['id'],
            'lines': [{'name': 'Camera', 'qty': 1, 'sell': 100}],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit(); conn.close()
        number = quote.quote_number(row)
        page = self.c.get('/quote').get_data(as_text=True)
        self.assertIn(number, page)
        self.assertIn('Searchable lobby cameras', page)
        alt = self.c.get('/quotes').get_data(as_text=True)
        self.assertIn(number, alt)
        found = self.c.get('/quote?q=' + number).get_data(as_text=True)
        self.assertIn('Searchable lobby cameras', found)
        found2 = self.c.get('/quote?q=' + str(row['id'])).get_data(as_text=True)
        self.assertIn('Searchable lobby cameras', found2)
        miss = self.c.get('/quote?q=zz-no-such-quote').get_data(as_text=True)
        self.assertNotIn('Searchable lobby cameras', miss)
        search = self.c.get('/search?q=' + number).get_data(as_text=True)
        self.assertIn(number, search)
        self.assertIn('/quotes/%d' % row['id'], search)

    def test_optional_toggle_and_monthly_excluded_from_totals(self):
        lines = [
            {'name': 'Network', 'kind': 'group'},
            {'name': 'Cable', 'qty': 1, 'cost': 200, 'sell': 1000, 'taxable': False, 'kind': 'item',
             'item_type': 'material'},
            {'name': 'Labor hours', 'qty': 2, 'cost': 0, 'sell': 150, 'taxable': False, 'kind': 'item',
             'item_type': 'labor', 'hours': 2},
            {'name': 'Extra gate', 'qty': 1, 'cost': 80, 'sell': 500, 'optional': True, 'taxable': False,
             'kind': 'item', 'item_type': 'material'},
            {'name': 'Brivo access', 'qty': 1, 'cost': 0, 'sell': 80, 'kind': 'item', 'item_type': 'monthly',
             'description': 'Billed separately per month', 'unit': 'mo'},
        ]
        base = quote.quote_totals(lines, set())
        self.assertEqual(base['subtotal'], 1300)  # 1000 + 300 labor, no option, no monthly
        self.assertEqual(base['total'], 1300)
        with_opt = quote.quote_totals(lines, {3})
        self.assertEqual(with_opt['subtotal'], 1800)
        self.assertEqual(with_opt['total'], 1800)
        still = quote.quote_totals(lines, {3, 4})
        self.assertEqual(still['subtotal'], 1800)
        self.assertEqual(quote.deposit_of(base['total'], min_amount=1000), 650)
        self.assertEqual(quote.deposit_of(with_opt['total'], min_amount=1000), 900)

    def test_optional_section_toggles_total(self):
        lines = [
            {'name': 'Base', 'kind': 'group'},
            {'name': 'Cameras', 'qty': 1, 'cost': 0, 'sell': 2000, 'taxable': False, 'kind': 'item'},
            {'name': 'Extra location', 'kind': 'group', 'optional': True, 'scope': 'Second gate and reader'},
            {'name': 'Gate kit', 'qty': 1, 'cost': 0, 'sell': 800, 'taxable': False, 'kind': 'item'},
        ]
        self.assertEqual(quote.quote_totals(lines)['subtotal'], 2000)
        self.assertEqual(quote.quote_totals(lines, set())['subtotal'], 2000)
        self.assertEqual(quote.quote_totals(lines, {2})['subtotal'], 2800)
        secs, after = quote.section_groups(lines)
        self.assertEqual(len(secs), 2)
        self.assertTrue(secs[1]['optional'])
        self.assertEqual(len(secs[1]['items']), 1)
        self.assertFalse(any((e['line'].get('name') == 'Gate kit') for e in after))

    def test_client_proposal_hides_cost_and_shows_product_labor(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Proposal Co')
        row, err = quote.save_quote(conn, {
            'title': 'Pool bath proposal', 'company_id': co['id'],
            'lines': [
                {'name': 'Access control', 'kind': 'group', 'scope': 'Front door hardware and wiring'},
                {'name': 'Reader', 'qty': 1, 'cost': 90, 'sell': 200, 'taxable': False, 'kind': 'item',
                 'item_type': 'material'},
                {'name': 'Install labor', 'qty': 2, 'cost': 40, 'sell': 150, 'taxable': False, 'kind': 'item',
                 'item_type': 'labor', 'hours': 2},
                {'name': 'Extra gate', 'qty': 1, 'cost': 50, 'sell': 400, 'optional': True, 'taxable': False,
                 'kind': 'item', 'item_type': 'material'},
                {'name': 'Brivo monthly', 'qty': 1, 'cost': 10, 'sell': 80, 'kind': 'item', 'item_type': 'monthly',
                 'description': 'Billed separately per month', 'unit': 'mo'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        row = quote.ensure_token(conn, row['id'])
        token = row['token']
        conn.commit(); conn.close()
        totals = quote.quote_totals(quote.lines_of(row), set())
        self.assertEqual(totals['subtotal'], 500)  # 200 + 300, option and monthly out
        html = self.c.get('/q/' + token).get_data(as_text=True)
        self.assertIn('Pool bath proposal', html)
        self.assertIn('Product', html)
        self.assertIn('Labor', html)
        self.assertIn('Front door hardware and wiring', html)
        self.assertIn('Extra gate', html)
        self.assertIn('Monthly', html)
        self.assertIn('Brivo monthly', html)
        self.assertIn('id="sticky-tot"', html)
        self.assertIn('id="sticky-tot">' + quote.money(totals['total']), html)
        self.assertNotIn('Cost', html)
        self.assertNotIn('markup', html)
        self.assertNotIn('Markup', html)
        self.assertNotIn('$90.00', html)
        self.assertNotIn('$40.00', html)
        self.assertNotIn('$50.00', html)
        self.assertNotIn('$10.00', html)
        self.assertNotIn('line_cost', html)
        self.assertNotIn('name="line_hours"', html)
        self.assertIn('Accept and Sign', html)
        self.assertIn('name="addon"', html)
        self.login()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('name="line_hours"', editor)
        self.assertIn('name="line_scope"', editor)
        self.assertNotIn('data-section-optional', editor)
        self.assertIn('Add optional section', editor)
        self.assertIn('Add monthly item', editor)
        self.assertIn('Parts ', editor)
        self.assertNotIn('Mat $', editor)
        self.assertNotIn('Svc $', editor)
        self.assertIn('id="qe-total">' + quote.money(totals['total']), editor)
        self.assertIn('id="qe-monthly"', editor)

    def test_accept_saves_selected_options(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Select Co')
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
            (co['id'], 'Gate job', 'proposal', 0, 'Roland', '2026-01-01', '2026-01-01'))
        oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        row, err = quote.save_quote(conn, {
            'title': 'Gate job', 'company_id': co['id'], 'opportunity_id': oid,
            'lines': [
                {'name': 'Maglock', 'qty': 1, 'cost': 100, 'sell': 2000, 'taxable': False},
                {'name': 'Video doorbell', 'qty': 1, 'cost': 80, 'sell': 120, 'optional': True, 'taxable': False},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        quote.set_default_terms(conn, quote.DEFAULT_TERMS)
        row = quote.ensure_token(conn, row['id'])
        token = row['token']
        qid = row['id']
        conn.commit(); conn.close()
        r = self.c.post('/q/%s/accept' % token, data={
            'name': 'Pat Client', 'signature': SIG, 'agree': '1', 'agree_terms': '1', 'addon': '1',
        }, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        conn = fo.get_db()
        qrow = conn.execute('SELECT * FROM quotes WHERE id=?', (qid,)).fetchone()
        self.assertEqual(qrow['status'], 'accepted')
        self.assertEqual(qrow['total'], 2120)
        raw = qrow['accepted_selected_json']
        self.assertTrue(raw)
        import json
        selected = json.loads(raw)
        self.assertIn(1, selected)
        conn.close()

    def test_deposit_rounds_half_up_to_the_cent(self):
        # 8,123.33 x 0.5 = 4,061.665, half-up is 4,061.67 (not banker's 4,061.66).
        self.assertEqual(quote.deposit_of(8123.33, min_amount=1000), 4061.67)
        self.assertEqual(quote.money(quote.deposit_of(8123.33, min_amount=1000)), '$4,061.67')
        self.assertEqual(quote.deposit_of(999, min_amount=1000), 0)

    def test_monthly_text_line_shows_rate_from_description(self):
        import json
        row = {
            'lines_json': json.dumps([
                {'name': 'Cable', 'qty': 1, 'cost': 0, 'sell': 100, 'kind': 'item', 'taxable': False},
                {'name': 'Brivo access', 'kind': 'text', 'sell': 0, 'cost': 0,
                 'description': 'Cloud license billed separately at $149.00/mo'},
            ]),
            'status': 'draft',
        }
        lines, totals, _ = quote.decorate_client_lines(row)
        brivo = [ln for ln in lines if ln.get('name') == 'Brivo access'][0]
        self.assertTrue(brivo['monthly'])
        self.assertEqual(brivo['rate'], 149.0)
        self.assertEqual(brivo['amount_label'], '$149.00/mo')
        self.assertEqual(brivo['qty_rate_label'], '$149.00/mo')
        self.assertTrue(brivo['show_rate'])
        self.assertEqual(totals['subtotal'], 100)
        self.assertEqual(quote.monthly_rate_of({'description': 'Billed $1,234.50 per month'}), 1234.50)
        # Existing sell is preferred; description is display-only fallback.
        self.assertEqual(quote.monthly_rate_of({'sell': 80, 'description': '$149.00/mo'}), 80)

    def test_section_optional_toggle_only_on_optional_sections(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Opt Sec Co')
        row, err = quote.save_quote(conn, {
            'title': 'Optional section check', 'company_id': co['id'],
            'lines': [
                {'name': 'Base work', 'kind': 'group'},
                {'name': 'Cameras', 'qty': 1, 'cost': 0, 'sell': 2000, 'taxable': False, 'kind': 'item'},
                {'name': 'Extra location', 'kind': 'group', 'optional': True, 'scope': 'Second gate'},
                {'name': 'Gate kit', 'qty': 1, 'cost': 0, 'sell': 800, 'taxable': False, 'kind': 'item'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertEqual(editor.count('data-section-optional'), 1)
        self.assertIn('Parts ', editor)
        self.assertIn('Labor ', editor)
        self.assertNotIn('Mat $', editor)
        self.assertNotIn('Hrs 0', editor)
    def test_milestone_math_half_up_last_absorbs(self):
        default = quote.default_milestones()
        sched = quote.milestone_schedule(default, 8123.33)
        self.assertEqual(len(sched), 2)
        self.assertEqual(sched[0]['name'], 'Deposit')
        self.assertEqual(sched[0]['amount'], 4061.67)
        self.assertEqual(sched[1]['name'], 'Completion')
        self.assertEqual(sched[1]['amount'], 4061.66)
        self.assertEqual(round(sched[0]['amount'] + sched[1]['amount'], 2), 8123.33)
        self.assertEqual(quote.deposit_of(8123.33), 4061.67)
        self.assertEqual(quote.deposit_of(8123.33, milestones=default), 4061.67)
        self.assertEqual(quote.deposit_of(8123.33, milestones=[]), 4061.67)
        self.assertEqual(quote.deposit_heading(default), 'Deposit (50%)')
        # Empty stored JSON uses the same default as the 50% deposit bar.
        self.assertEqual(quote.milestones_of({'milestones_json': ''}), default)
        self.assertEqual(quote.milestones_of({'milestones_json': None}), default)
        thirds = [
            {'name': 'One', 'mode': 'percent', 'value': 100 / 3},
            {'name': 'Two', 'mode': 'percent', 'value': 100 / 3},
            {'name': 'Three', 'mode': 'percent', 'value': 100 / 3},
        ]
        sched = quote.milestone_schedule(thirds, 100)
        self.assertEqual(sched[0]['amount'], 33.33)
        self.assertEqual(sched[1]['amount'], 33.33)
        self.assertEqual(sched[2]['amount'], 33.34)
        mixed = [
            {'name': 'Deposit', 'mode': 'amount', 'value': 1000},
            {'name': 'Mid', 'mode': 'percent', 'value': 40},
            {'name': 'Final', 'mode': 'percent', 'value': 40},
        ]
        sched = quote.milestone_schedule(mixed, 5000)
        self.assertEqual(sched[0]['amount'], 1000.00)
        self.assertEqual(sched[1]['amount'], 2000.00)
        self.assertEqual(sched[2]['amount'], 2000.00)

    def test_archive_guard_restore_and_number_kept(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Archive Co')
        row, err = quote.save_quote(conn, {
            'title': 'Archive draft cameras', 'company_id': co['id'],
            'lines': [{'name': 'Camera', 'qty': 1, 'sell': 1500, 'taxable': False}],
        }, created_by='Roland')
        self.assertIsNone(err)
        qid = row['id']
        number = quote.quote_number(row)
        conn.commit(); conn.close()
        # Direct archive of a draft works; signed quotes are tested below.
        r = self.c.post('/quotes/%d' % qid, data={'action': 'archive'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('archived', html.lower())
        conn = fo.get_db()
        saved = conn.execute('SELECT * FROM quotes WHERE id=?', (qid,)).fetchone()
        self.assertTrue(quote.quote_is_archived(saved))
        self.assertEqual(quote.quote_number(saved), number)
        conn.close()
        active = self.c.get('/quote').get_data(as_text=True)
        self.assertNotIn('Archive draft cameras', active)
        found = self.c.get('/quote?q=' + number).get_data(as_text=True)
        self.assertNotIn('Archive draft cameras', found)
        search = self.c.get('/search?q=' + number).get_data(as_text=True)
        self.assertNotIn('/quotes/%d' % qid, search)
        archived = self.c.get('/quote?view=archived').get_data(as_text=True)
        self.assertIn('Archive draft cameras', archived)
        self.assertIn('Restore', archived)
        # Q number is not reused after archive.
        conn = fo.get_db()
        newer, err = quote.save_quote(conn, {
            'title': 'Next after archive', 'company_id': co['id'],
            'lines': [{'name': 'Panel', 'qty': 1, 'sell': 200, 'taxable': False}],
        }, created_by='Roland')
        self.assertIsNone(err)
        self.assertNotEqual(newer['id'], qid)
        self.assertNotEqual(quote.quote_number(newer), number)
        still = conn.execute('SELECT * FROM quotes WHERE id=?', (qid,)).fetchone()
        self.assertTrue(quote.quote_is_archived(still))
        self.assertEqual(quote.quote_number(still), number)
        conn.commit(); conn.close()
        # Restore brings it back to the active list.
        r = self.c.post('/quotes/%d' % qid, data={'action': 'restore'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        active = self.c.get('/quote').get_data(as_text=True)
        self.assertIn('Archive draft cameras', active)
        # Signed / accepted quotes require typing DELETE.
        conn = fo.get_db()
        signed, err = quote.save_quote(conn, {
            'title': 'Signed archive check', 'company_id': co['id'],
            'lines': [{'name': 'Labor', 'qty': 1, 'sell': 2000, 'taxable': False}],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.execute(
            "UPDATE quotes SET status='accepted', accepted_at=?, accepted_name=? WHERE id=?",
            ('2026-11-30T12:00:00', 'Test Client', signed['id']))
        conn.commit()
        sid = signed['id']
        conn.close()
        r = self.c.post('/quotes/%d' % sid, data={'action': 'archive'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn('Type DELETE', r.get_data(as_text=True))
        conn = fo.get_db()
        self.assertFalse(quote.quote_is_archived(conn.execute('SELECT * FROM quotes WHERE id=?', (sid,)).fetchone()))
        conn.close()
        r = self.c.post('/quotes/%d' % sid, data={'action': 'archive', 'confirm': 'delete'}, follow_redirects=True)
        self.assertIn('Type DELETE', r.get_data(as_text=True))
        conn = fo.get_db()
        self.assertFalse(quote.quote_is_archived(conn.execute('SELECT * FROM quotes WHERE id=?', (sid,)).fetchone()))
        conn.close()
        r = self.c.post('/quotes/%d' % sid, data={'action': 'archive', 'confirm': 'DELETE'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        self.assertIn('archived', r.get_data(as_text=True).lower())
        conn = fo.get_db()
        self.assertTrue(quote.quote_is_archived(conn.execute('SELECT * FROM quotes WHERE id=?', (sid,)).fetchone()))
        conn.close()

    def test_estimator_cannot_archive_and_client_link_hides_archived(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Link Archive Co')
        row, err = quote.save_quote(conn, {
            'title': 'Client link archive', 'company_id': co['id'],
            'lines': [{'name': 'Kit', 'qty': 1, 'sell': 2200, 'taxable': False}],
        }, created_by='Roland')
        self.assertIsNone(err)
        qid = row['id']
        conn.commit(); conn.close()
        r = self.c.post('/quotes/%d' % qid, data={'action': 'link'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        editor = self.c.get('/quotes/%d' % qid).get_data(as_text=True)
        self.assertIn(quote.quote_number(row), editor)
        self.assertIn('Print / Save as PDF', editor)
        self.assertIn('Payment schedule', editor)
        self.assertIn('Archive quote', editor)
        conn = fo.get_db()
        token = conn.execute('SELECT token FROM quotes WHERE id=?', (qid,)).fetchone()['token']
        conn.close()
        self.assertTrue(token)
        # Estimator cannot archive.
        add = self.c.post('/users', data={
            'name': 'Pat Estimator', 'role': 'estimator', 'password': 'Estimator9!p',
        }, follow_redirects=True)
        self.assertIn('User added', add.get_data(as_text=True))
        self.c.get('/logout')
        self.login('Pat Estimator', 'Estimator9!p')
        page = self.c.get('/quotes/%d' % qid).get_data(as_text=True)
        self.assertNotIn('Archive quote', page)
        r = self.c.post('/quotes/%d' % qid, data={'action': 'archive'}, follow_redirects=False)
        self.assertEqual(r.status_code, 403)
        r = self.c.post('/quotes/%d' % qid, data={'action': 'restore'}, follow_redirects=False)
        self.assertEqual(r.status_code, 403)
        self.c.get('/logout')
        self.login()
        # Office archives; the client link goes away with branded copy.
        r = self.c.post('/quotes/%d' % qid, data={'action': 'archive'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        gone = self.c.get('/q/' + token)
        self.assertEqual(gone.status_code, 410)
        body = gone.get_data(as_text=True)
        self.assertIn('no longer available', body)
        self.assertIn('True Sense', body)
        printp = self.c.get('/q/' + token + '/print')
        self.assertEqual(printp.status_code, 410)
        accept = self.c.post('/q/' + token + '/accept', data={
            'name': 'Nope', 'signature': SIG, 'agree': '1', 'agree_terms': '1',
        }, follow_redirects=False)
        self.assertEqual(accept.status_code, 410)
        r = self.c.post('/quotes/%d' % qid, data={'action': 'restore'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        live = self.c.get('/q/' + token)
        self.assertEqual(live.status_code, 200)
        self.assertIn('Client link archive', live.get_data(as_text=True))
        # Proposal and office print show the Q number, print button, and schedule.
        html = live.get_data(as_text=True)
        self.assertIn(quote.quote_number(row), html)
        self.assertIn('Print / Save as PDF', html)
        self.assertIn('Payment schedule', html)
        self.assertIn('Deposit (50%)', html)
        office_print = self.c.get('/quotes/%d/print' % qid).get_data(as_text=True)
        self.assertIn('Print / Save as PDF', office_print)
        self.assertIn(quote.quote_number(row), office_print)
        self.assertIn('Payment schedule', office_print)
        self.assertIn('@media print', office_print)

    def test_datacom_archive_link_uses_datacom_brand(self):
        self.login()
        r = self.c.post('/org/switch', data={'org_id': 2, 'next': '/quote'}, follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Datacom Archive Co')
        conn.execute('UPDATE companies SET org_id=2 WHERE id=?', (co['id'],))
        row, err = quote.save_quote(conn, {
            'title': 'Datacom archive proposal', 'company_id': co['id'],
            'lines': [{'name': 'Access panel', 'qty': 1, 'sell': 1800, 'taxable': False}],
        }, created_by='Roland')
        self.assertIsNone(err)
        qid = row['id']
        conn.execute('UPDATE quotes SET org_id=2 WHERE id=?', (qid,))
        conn.commit(); conn.close()
        self.c.post('/quotes/%d' % qid, data={'action': 'link'}, follow_redirects=True)
        editor = self.c.get('/quotes/%d' % qid).get_data(as_text=True)
        self.assertIn(quote.quote_number(row), editor)
        preview = self.c.get('/quotes/%d/print' % qid).get_data(as_text=True)
        self.assertIn('Datacom', preview)
        self.assertIn('Payment schedule', preview)
        self.assertIn(quote.quote_number(row), preview)
        conn = fo.get_db()
        token = conn.execute('SELECT token, org_id FROM quotes WHERE id=?', (qid,)).fetchone()
        self.assertEqual(int(token['org_id']), 2)
        tok = token['token']
        conn.close()
        self.c.post('/quotes/%d' % qid, data={'action': 'archive'}, follow_redirects=True)
        gone = self.c.get('/q/' + tok)
        self.assertEqual(gone.status_code, 410)
        body = gone.get_data(as_text=True)
        self.assertIn('no longer available', body)
        self.assertIn('Datacom', body)
        # Leave Roland in True Sense so later tests in this class stay on org 1.
        self.c.post('/org/switch', data={'org_id': 1, 'next': '/quote'}, follow_redirects=False)

    def test_custom_milestones_save_and_drive_deposit(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Milestone Co')
        row, err = quote.save_quote(conn, {
            'title': 'Custom schedule', 'company_id': co['id'],
            'lines': [{'name': 'Job', 'qty': 1, 'sell': 1000, 'taxable': False}],
            'milestones': [
                {'name': 'Start', 'mode': 'percent', 'value': 40},
                {'name': 'Finish', 'mode': 'percent', 'value': 60},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit()
        saved = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        miles = quote.milestones_of(saved)
        self.assertEqual(miles[0]['name'], 'Start')
        self.assertEqual(miles[0]['value'], 40)
        self.assertEqual(quote.deposit_of(saved['total'], milestones=miles), 400.00)
        conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('Start', editor)
        self.assertIn('Finish', editor)
        self.assertIn('Start (40%)', editor)
        self.c.post('/quotes/%d' % row['id'], data={'action': 'link'}, follow_redirects=True)
        conn = fo.get_db()
        token = conn.execute('SELECT token FROM quotes WHERE id=?', (row['id'],)).fetchone()['token']
        conn.close()
        prop = self.c.get('/q/' + token).get_data(as_text=True)
        self.assertIn('Start (40%)', prop)
        self.assertIn('$400.00', prop)
        self.assertIn('Finish (60%)', prop)
        self.assertIn('$600.00', prop)


    def test_accepted_archived_quote_hidden_from_active_list_and_search(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Hidden Accepted Co')
        row, err = quote.save_quote(conn, {
            'title': 'Accepted then archived cameras', 'company_id': co['id'],
            'lines': [{'name': 'Camera', 'qty': 1, 'sell': 1500, 'taxable': False}],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.execute(
            "UPDATE quotes SET status='accepted', accepted_at=?, accepted_name=? WHERE id=?",
            ('2026-11-30T12:00:00', 'Client', row['id']))
        conn.commit()
        qid = row['id']
        number = quote.quote_number(row)
        conn.close()
        r = self.c.post('/quotes/%d' % qid, data={'action': 'archive', 'confirm': 'DELETE'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        active = self.c.get('/quote').get_data(as_text=True)
        self.assertNotIn('Accepted then archived cameras', active)
        self.assertNotIn('/quotes/%d"' % qid, active.replace("'", '"'))
        search = self.c.get('/search?q=' + number).get_data(as_text=True)
        self.assertNotIn('/quotes/%d' % qid, search)
        archived = self.c.get('/quote?view=archived').get_data(as_text=True)
        self.assertIn('Accepted then archived cameras', archived)
        self.assertIn('Archived', archived)

    def test_list_total_excludes_monthly_like_the_editor(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Stale Total Co')
        row, err = quote.save_quote(conn, {
            'title': 'Imported stale total job', 'company_id': co['id'],
            'lines': [
                {'name': 'Cameras', 'kind': 'group'},
                {'name': 'Dome camera', 'qty': 1, 'sell': 47465, 'taxable': False, 'item_type': 'material'},
                {'name': 'Door Reader', 'qty': 16, 'sell': 295, 'taxable': False, 'item_type': 'monthly', 'unit': 'mo'},
                {'name': 'Door Reader license', 'qty': 1, 'sell': 120, 'taxable': False, 'item_type': 'monthly', 'unit': 'mo'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        # Stored total still includes monthly, the way a QBO import left 1022.
        conn.execute('UPDATE quotes SET total=52305 WHERE id=?', (row['id'],))
        conn.commit()
        saved = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        self.assertEqual(float(saved['total']), 52305)
        self.assertEqual(quote.quote_list_total(saved), 47465)
        self.assertEqual(quote.quote_display_totals(saved)['tax'], 0)
        conn.close()
        page = self.c.get('/quote').get_data(as_text=True)
        self.assertIn('Imported stale total job', page)
        self.assertIn('$47,465.00', page)
        self.assertNotIn('$52,305.00', page)
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('id="qe-total">$47,465.00', editor)
        self.assertIn('id="qe-tax">$0.00', editor)


    def test_catalog_bundle_expands_children(self):
        item = {
            'id': 9, 'name': 'Camera kit', 'cost': 180, 'sell': 325, 'unit': 'ea',
            'bundle_json': json.dumps([
                {'name': 'Camera install', 'qty_ratio': 1, 'sell': 185, 'cost': 0, 'item_type': 'labor'},
                {'name': 'Mount', 'qty_ratio': 1, 'sell': 25, 'cost': 8, 'item_type': 'material'},
            ]),
        }
        lines = quote.expand_catalog_pick(item, qty=3)
        self.assertEqual(len(lines), 3)
        self.assertEqual(lines[0]['name'], 'Camera kit')
        self.assertEqual(lines[0]['qty'], 3)
        self.assertEqual(lines[1]['name'], 'Camera install')
        self.assertEqual(lines[1]['qty'], 3)
        self.assertEqual(lines[1]['item_type'], 'labor')
        self.assertEqual(lines[1]['bundle_parent'], 9)
        self.assertEqual(lines[2]['sell'], 25)

    def test_package_totals_use_recommended_and_require_a_pick(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Package Co')
        lines = [
            {'name': 'Base rack', 'qty': 1, 'sell': 1000, 'taxable': False, 'item_type': 'material'},
            {'name': 'Good', 'kind': 'group', 'package_group': 'plan', 'package_tier': 'good', 'scope': 'One year'},
            {'name': '1-year plan', 'qty': 1, 'sell': 400, 'taxable': False, 'item_type': 'service'},
            {'name': 'Better', 'kind': 'group', 'package_group': 'plan', 'package_tier': 'better',
             'package_recommended': True, 'scope': 'Two years'},
            {'name': '2-year plan', 'qty': 1, 'sell': 700, 'taxable': False, 'item_type': 'service'},
            {'name': 'Best', 'kind': 'group', 'package_group': 'plan', 'package_tier': 'best', 'scope': 'Three years'},
            {'name': '3-year plan', 'qty': 1, 'sell': 900, 'taxable': False, 'item_type': 'service'},
        ]
        row, err = quote.save_quote(conn, {'title': 'Package pick demo', 'company_id': co['id'], 'lines': lines}, created_by='Roland')
        self.assertIsNone(err)
        frozen = quote.lines_of(row)
        # Recommended Better (700) + base 1000. Good and Best stay out.
        self.assertEqual(quote.quote_totals(frozen)['total'], 1700)
        self.assertEqual(quote.quote_totals(frozen, {1})['total'], 1400)  # Good header idx 1
        self.assertEqual(quote.missing_package_picks(frozen, []), ['plan'])
        self.assertEqual(quote.missing_package_picks(frozen, [3]), [])
        row = quote.ensure_token(conn, row['id'])
        token = row['token']
        conn.commit(); conn.close()
        page = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('plat-form qe-form', page)
        self.assertIn('id="quote-form"', page)
        self.assertIn('+ Add line', page)
        self.assertIn('Unit price', page)
        self.assertIn('Recommended', page)
        client = self.c.get('/q/' + token).get_data(as_text=True)
        self.assertIn('Choose a package', client)
        self.assertIn('Recommended', client)
        self.assertIn('id="sticky-tot"', client)
        self.assertIn('$400.00', client)
        self.assertIn('$700.00', client)
        self.assertIn('$900.00', client)
        # Accept without a package field is rejected.
        r = self.c.post('/q/' + token + '/accept', data={
            'name': 'Pat Client', 'signature': SIG, 'agree_terms': '1',
        }, follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))
        self.assertIn('err=package', r.headers.get('Location') or '')
        # Accept Better.
        r = self.c.post('/q/' + token + '/accept', data={
            'name': 'Pat Client', 'signature': SIG, 'agree_terms': '1',
            'package_plan': '3',
        }, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        conn = fo.get_db()
        accepted = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        conn.close()
        self.assertEqual(accepted['status'], 'accepted')
        kept_names = [ln.get('name') for ln in quote.lines_of(accepted)]
        self.assertIn('2-year plan', kept_names)
        self.assertNotIn('1-year plan', kept_names)
        self.assertNotIn('3-year plan', kept_names)
        self.assertEqual(float(accepted['total']), 1700)

    def test_area_group_and_section_total_only_on_proposal(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Area Co')
        lines = [
            {'name': 'Video', 'kind': 'group', 'scope': 'Cameras around the building.',
             'hide_qty': True, 'section_total_only': True},
            {'name': 'Dome camera', 'qty': 2, 'sell': 300, 'taxable': False, 'item_type': 'material', 'area': 'Warehouse'},
            {'name': 'Install', 'qty': 2, 'sell': 150, 'taxable': False, 'item_type': 'labor', 'area': 'Office'},
        ]
        row, err = quote.save_quote(conn, {
            'title': 'Area view demo', 'company_id': co['id'], 'lines': lines,
            'proposal_group_by': 'system',
        }, created_by='Roland')
        self.assertIsNone(err)
        row = quote.ensure_token(conn, row['id'])
        conn.commit()
        req, opts, ol, monthly, notes, pkgs = quote.proposal_model(row, quote.decorate_client_lines(row, None)[0])
        self.assertEqual(len(req), 1)
        self.assertTrue(req[0]['section_total_only'])
        self.assertTrue(req[0]['hide_qty'])
        system_page = self.c.get('/q/' + row['token']).get_data(as_text=True)
        self.assertIn('prop-total-only', system_page)
        self.assertIn('prop-hide-qty', system_page)
        # Switch the quote to area grouping.
        conn.execute("UPDATE quotes SET proposal_group_by='area' WHERE id=?", (row['id'],))
        conn.commit()
        row = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        req, opts, ol, monthly, notes, pkgs = quote.proposal_model(row, quote.decorate_client_lines(row, None)[0])
        names = [s['name'] for s in req]
        self.assertIn('Warehouse', names)
        self.assertIn('Office', names)
        area_page = self.c.get('/q/' + row['token']).get_data(as_text=True)
        self.assertIn('Warehouse', area_page)
        self.assertIn('Office', area_page)
        conn.close()

    def test_parse_lines_keeps_area_and_package_fields(self):
        class F(dict):
            def getlist(self, key):
                return self.get(key, [])
        form = F({
            'line_name': ['Cameras', 'Dome'],
            'line_qty': ['0', '2'],
            'line_cost': ['', '80'],
            'line_sell': ['', '100'],
            'line_optional': ['0', '0'],
            'line_catalog_id': ['', ''],
            'line_unit': ['', 'ea'],
            'line_description': ['Scope here', ''],
            'line_kind': ['group', 'item'],
            'line_amount': ['', ''],
            'line_taxable': ['0', '0'],
            'line_item_type': ['', 'material'],
            'line_hours': ['', ''],
            'line_scope': ['Scope here', ''],
            'line_area': ['', 'Lobby'],
            'line_package_group': ['tier', ''],
            'line_package_tier': ['better', ''],
            'line_package_recommended': ['1', '0'],
            'line_hide_qty': ['1', '0'],
            'line_hide_price': ['0', '0'],
            'line_hide_lines': ['0', '0'],
            'line_section_total_only': ['1', '0'],
            'line_bundle_parent': ['', ''],
        })
        lines = quote.parse_lines_from_form(form)
        self.assertEqual(lines[0]['package_group'], 'tier')
        self.assertEqual(lines[0]['package_tier'], 'better')
        self.assertTrue(lines[0]['package_recommended'])
        self.assertTrue(lines[0]['hide_qty'])
        self.assertTrue(lines[0]['section_total_only'])
        self.assertEqual(lines[1]['area'], 'Lobby')


    def test_editor_is_compact_and_proposal_folds_terms(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Compact Co')
        row, err = quote.save_quote(conn, {
            'title': 'Compact editor job', 'company_id': co['id'],
            'notes': 'Shown on the link.',
            'clarifications': 'Owner supplies power.',
            'lines': [
                {'name': 'Cameras', 'kind': 'group', 'scope': 'Cover the lobby.'},
                {'name': 'Dome', 'qty': 2, 'sell': 300, 'taxable': False, 'item_type': 'material'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        row = quote.ensure_token(conn, row['id'])
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('plat-form qe-form', editor)
        self.assertIn('id="quote-form"', editor)
        self.assertIn('name="action" value="save"', editor)
        self.assertLess(editor.find('class="qe-header"'), editor.find('id="quote-lines"'))
        self.assertLess(editor.find('id="quote-lines"'), editor.find('Clarifications and exclusions'))
        self.assertLess(editor.find('id="quote-lines"'), editor.find('Payment schedule'))
        self.assertLess(editor.find('id="quote-lines"'), editor.find('Cost, markup and margin'))
        self.assertLess(editor.find('id="quote-lines"'), editor.find('Versions'))
        self.assertLess(editor.find('id="quote-lines"'), editor.find('Schedule this job'))
        self.assertIn('+ Add', editor)
        self.assertIn('Add optional section', editor)
        self.assertIn('id="qe-notes-panel"', editor)
        self.assertNotIn('id="qe-notes-panel" open', editor)
        self.assertNotIn('class="qe-toggle" aria-expanded="true"', editor)
        client = self.c.get('/q/' + row['token']).get_data(as_text=True)
        self.assertIn('View full terms', client)
        self.assertNotIn('class="terms" open', client)
        self.assertIn('I agree to the terms and conditions', client)


    def test_line_notes_live_in_details(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Notes Co')
        row, err = quote.save_quote(conn, {
            'title': 'Notes stay in details', 'company_id': co['id'],
            'lines': [
                {'name': 'Dome', 'qty': 1, 'sell': 100, 'taxable': False,
                 'item_type': 'material', 'description': 'Indoor camera notes'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        desc_td = editor.split('<td class="qe-desc">', 1)[1].split('</td>', 1)[0]
        self.assertIn('name="line_name"', desc_td)
        self.assertIn('placeholder="Description"', desc_td)
        self.assertNotIn('name="line_description"', desc_td)
        expand = editor.split('class="qe-expand"', 1)[1].split('</td>', 1)[0]
        self.assertIn('name="line_description"', expand)
        self.assertIn('Indoor camera notes', expand)
        grip = editor.split('<td class="qe-grip"', 1)[1].split('</td>', 1)[0]
        self.assertIn('class="qe-up"', grip)
        self.assertNotIn('>Up</button>', grip)
        self.assertIn('aria-label="Move up"', grip)


    def test_editor_sections_start_open(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Open Sec Co')
        row, err = quote.save_quote(conn, {
            'title': 'Several sections', 'company_id': co['id'],
            'lines': [
                {'name': 'Network Cabling', 'kind': 'group'},
                {'name': 'Cat6 drop', 'qty': 10, 'sell': 85, 'taxable': False, 'item_type': 'labor'},
                {'name': 'Video', 'kind': 'group'},
                {'name': 'Dome', 'qty': 4, 'sell': 325, 'taxable': True, 'item_type': 'material'},
                {'name': 'License plate camera', 'qty': 1, 'sell': 650, 'optional': True,
                 'taxable': True, 'item_type': 'material'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        # Item sections are in the HTML already open so lines show without JS.
        self.assertIn('Cat6 drop', editor)
        self.assertIn('Dome', editor)
        import re
        item_secs = re.findall(
            r'<details class="qe-sec(?: qe-sec-optional)?"([^>]*)>', editor)
        # Options/Monthly use id= and are not this class-only pattern if they have id first...
        # section_block is <details class="qe-sec%s"%s> so class then maybe open.
        named = re.findall(
            r'<details class="qe-sec(?: qe-sec-optional)?"([^>]*)>\s*<summary class="qe-sec-head">[\s\S]*?<input name="line_name" value="([^"]*)" placeholder="Section name"',
            editor)
        names = [n[1] for n in named]
        self.assertIn('Network Cabling', names)
        self.assertIn('Video', names)
        for attrs, name in named:
            self.assertIn(' open', ' ' + attrs + ' ', msg='%s should start open: %s' % (name, attrs))
        self.assertIn('class="qe-sec-fold"', editor)
        # Options / Monthly may start open when they have rows, and must still have a fold control.
        self.assertIn('id="qe-after"', editor)
        self.assertRegex(editor, r'<details class="qe-sec" id="qe-after"[^>]*>[\s\S]*?class="qe-sec-fold"')


    def test_editor_gutter_grid_and_remove_section(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Grid Co')
        row, err = quote.save_quote(conn, {
            'title': 'Grid controls', 'company_id': co['id'],
            'lines': [
                {'name': 'Network Cabling', 'kind': 'group',
                 'scope': 'Pull and terminate a long run of Cat6 that should show in full in the editor header.'},
                {'name': 'Cat6 drop to the reception desk and conference room west wall',
                 'qty': 10, 'sell': 85, 'taxable': False, 'item_type': 'labor'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('name="action" value="save"', editor)
        self.assertIn('class="qe-sec-fold"', editor)
        self.assertIn('class="qe-grip-icon"', editor)
        self.assertNotIn('>:</button>', editor)
        self.assertNotIn('>::</button>', editor)
        self.assertIn('qe-del-sec', editor)
        self.assertIn('Remove section', editor)
        self.assertIn('class="qe-desc-input"', editor)
        self.assertIn('<textarea name="line_name"', editor)
        self.assertIn('Cat6 drop to the reception desk and conference room west wall', editor)
        self.assertIn('data-density="compact"', editor)
        self.assertIn('data-density="comfortable"', editor)
        self.assertIn('class="qe-col-resizer"', editor)
        self.assertIn('"userId": "Roland"', editor)
        self.assertIn('Pull and terminate a long run of Cat6', editor)

    def test_cost_column_and_autofill_preserves_saved_price(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Cost Col Co')
        row, err = quote.save_quote(conn, {
            'title': 'Cost column and autofill', 'company_id': co['id'],
            'lines': [
                {'name': 'Dome', 'qty': 1, 'cost': 80, 'sell': 100,
                 'taxable': True, 'item_type': 'material'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        sent = quote.ensure_token(conn, row['id'])
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('has-cost', editor)
        self.assertIn('data-col="cost">Cost', editor)
        self.assertLess(editor.find('data-col="cost">Cost'), editor.find('data-col="price">Unit price'))
        cost_td = editor.split('<td class="qe-cost">', 1)[1].split('</td>', 1)[0]
        self.assertIn('name="line_cost"', cost_td)
        self.assertIn('value="80"', cost_td)
        expand = editor.split('<td class="qe-expand"', 1)[1].split('</td>', 1)[0]
        self.assertNotIn('name="line_cost"', expand)
        self.assertNotIn('Cost <input', expand)
        # Saved unit price is marked so typing cost cannot overwrite it.
        import re
        sells = re.findall(r'<input name="line_sell"[^>]*>', editor)
        priced = [s for s in sells if 'value="100"' in s]
        self.assertEqual(len(priced), 1)
        self.assertIn('data-manual="1"', priced[0])
        # Clients and print never see the cost column or values.
        client = self.c.get('/q/' + sent['token']).get_data(as_text=True)
        self.assertNotIn('line_cost', client)
        self.assertNotIn('data-col="cost"', client)
        self.assertNotIn('$80.00', client)
        printed = self.c.get('/q/%s/print' % sent['token']).get_data(as_text=True)
        self.assertNotIn('line_cost', printed)
        self.assertNotIn('data-col="cost"', printed)
        self.assertNotIn('$80.00', printed)
        # Cost edits drive the unit price unless a price was typed this session.
        js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'quote-editor.js')).read()
        self.assertIn("sell.getAttribute('data-typed') !== '1'", js)
        # Typing a sell price on a misc line with no cost fills cost from the org markup.
        # A catalog, saved, or typed cost is not overwritten.
        self.assertIn('function canAutofillCost', js)
        self.assertIn('function applySellToCost', js)
        self.assertIn("if (costInp.getAttribute('data-typed') === '1') return false;", js)
        self.assertIn("return String(val(row, 'line_catalog_id') || '').trim() === '';", js)
        self.assertIn('costInp.value = costFromSell(s).toFixed(2)', js)

    def test_saved_line_amount_kept_on_editor_print_and_list(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Stored Amount Co')
        row, err = quote.save_quote(conn, {
            'title': 'Stored amount', 'company_id': co['id'], 'tax_rate': 8.25,
            'lines': [
                {'name': 'Cabling', 'kind': 'group'},
                {'name': 'Cat6 drop', 'qty': 10, 'sell': 275, 'amount': 3050, 'item_type': 'labor'},
                {'name': 'Trip charges', 'qty': 2, 'sell': 150, 'amount': 600, 'item_type': 'service'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        sent = quote.ensure_token(conn, row['id'])
        conn.commit(); conn.close()
        self.assertEqual(quote.quote_display_totals(row)['total'], 3650.0)
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('$3,650.00', editor.split('id="qe-total"', 1)[1][:40])
        self.assertIn('name="line_amount" value="3050"', editor)
        printed = self.c.get('/quotes/%d/print' % row['id']).get_data(as_text=True)
        self.assertIn('$3,650.00', printed.split('id="tot"', 1)[1][:40])
        client = self.c.get('/q/' + sent['token']).get_data(as_text=True)
        self.assertIn('$3,650.00', client.split('id="tot"', 1)[1][:40])
        lst = self.c.get('/quotes').get_data(as_text=True)
        self.assertIn('$3,650.00', lst)
        js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'quote-editor.js')).read()
        self.assertIn('function clearSavedAmount', js)
        self.assertIn("if (t.name === 'line_qty' && row) clearSavedAmount(row);", js)

    def test_editor_polish_controls_in_both_orgs(self):
        self.login()
        conn = fo.get_db()
        ts = plat.upsert_company(conn, 'Polish TS Co')
        ts_row, err = quote.save_quote(conn, {
            'title': 'Polish true sense', 'company_id': ts['id'],
            'lines': [
                {'name': 'Video', 'kind': 'group'},
                {'name': 'Dome', 'qty': 2, 'cost': 180, 'sell': 325, 'taxable': True, 'item_type': 'material'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        # Catalog item so autocomplete/templates have something to read.
        conn.execute(
            'INSERT INTO catalog_items (name,sku,unit,category,cost,sell,active,created_at,updated_at) VALUES (?,?,?,?,?,?,1,?,?)',
            ('4MP camera kit', 'CAM-KIT', 'ea', 'Video', 180, 325, '2026-01-01', '2026-01-01'))
        dc_co = plat.upsert_company(conn, 'Polish DC Co')
        conn.execute('UPDATE companies SET org_id=2 WHERE id=?', (dc_co['id'],))
        dc_row, err = quote.save_quote(conn, {
            'title': 'Polish datacom', 'company_id': dc_co['id'],
            'lines': [
                {'name': 'Network', 'kind': 'group'},
                {'name': 'Switch', 'qty': 1, 'cost': 310, 'sell': 620, 'taxable': True, 'item_type': 'material'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.execute('UPDATE quotes SET org_id=2 WHERE id=?', (dc_row['id'],))
        ts_tok = quote.ensure_token(conn, ts_row['id'])['token']
        dc_tok = quote.ensure_token(conn, dc_row['id'])['token']
        conn.commit(); conn.close()

        def check_editor(html, org_slug=None):
            self.assertIn('name="action" value="save"', html)
            self.assertIn('has-cost', html)
            self.assertIn('id="qe-undo"', html)
            self.assertIn('data-sec-template="access-door"', html)
            self.assertIn('Access control door', html)
            self.assertIn('data-sec-template="camera-drop"', html)
            self.assertIn('Camera drop', html)
            self.assertIn('data-sec-template="data-drop"', html)
            self.assertIn('Data drop', html)
            self.assertIn('qe-margin-chip', html)
            self.assertIn('data-col="cost">Cost', html)
            self.assertIn('"catalog"', html)
            self.assertIn('4MP camera kit', html)
            self.assertIn('qe-del-sec', html)

        ts_editor = self.c.get('/quotes/%d' % ts_row['id']).get_data(as_text=True)
        check_editor(ts_editor)
        self.c.post('/org/switch', data={'org_id': 2, 'next': '/quote'}, follow_redirects=False)
        dc_editor = self.c.get('/quotes/%d' % dc_row['id']).get_data(as_text=True)
        check_editor(dc_editor)
        # Client proposal: no cost column, no margin chip, no editor templates.
        for tok in (ts_tok, dc_tok):
            client = self.c.get('/q/' + tok).get_data(as_text=True)
            self.assertNotIn('qe-margin-chip', client)
            self.assertNotIn('line_cost', client)
            self.assertNotIn('data-sec-template', client)
            self.assertNotIn('id="qe-undo"', client)
        self.c.post('/org/switch', data={'org_id': 1, 'next': '/quote'}, follow_redirects=False)

    def test_polish_review_fixes(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Polish Review Co')
        row, err = quote.save_quote(conn, {
            'title': 'Polish review', 'company_id': co['id'],
            'lines': [
                {'name': 'Video', 'kind': 'group',
                 'scope': 'Cover warehouse aisles, docks, and the office entry with 4MP cameras recorded on site.'},
                {'name': 'Dome', 'qty': 2, 'cost': 180, 'sell': 325, 'taxable': True, 'item_type': 'material'},
                {'name': 'Warranty', 'kind': 'group', 'package_group': 'warranty',
                 'package_tier': 'good', 'package_recommended': True},
                {'name': '1-year warranty', 'qty': 1, 'cost': 0, 'sell': 450, 'taxable': False, 'item_type': 'labor'},
                {'name': 'Warranty', 'kind': 'group', 'package_group': 'warranty',
                 'package_tier': 'better'},
                {'name': '2-year warranty', 'qty': 1, 'cost': 0, 'sell': 750, 'taxable': False, 'item_type': 'labor'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        tok = quote.ensure_token(conn, row['id'])['token']
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        css = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'quote-editor.css')).read()
        js = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'quote-editor.js')).read()
        app_css = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fieldops_app.py')).read()
        self.assertIn('var(--qe-col-desc-track,minmax(12rem,1fr))', css)
        self.assertIn('grid-column:1 / -1', css)
        self.assertIn('min-width:28px', css)
        self.assertIn('min-height:28px', css)
        self.assertIn('.qe-quick-add .qe-row-actions .qe-toggle', css)
        self.assertIn('qe-sec-opts-toggle', editor)
        self.assertIn('Section options', editor)
        self.assertIn('white-space:nowrap', app_css[app_css.find('a.fo-help-btn'):app_css.find('a.fo-help-btn')+400])
        self.assertIn("bits.push((sellAmt / costSum).toFixed(2) + 'x')", js)
        self.assertIn("promoteQuickAdd", js)
        client = self.c.get('/q/' + tok).get_data(as_text=True)
        # Labor-only warranty cards must not show Product $0.00 or "Warranty · 1".
        cards = client.split('prop-gbb-card')
        self.assertGreater(len(cards), 2)
        self.assertIn('1-year warranty', client)
        self.assertNotIn('Product <b>$0.00</b>', client)
        self.assertNotIn('&middot; 1</li>', client)
        self.assertNotIn('· 1</li>', client)
        self.assertIn('Labor <b>$450.00</b>', client)

    def test_editor_grid_alignment_monthly_and_defaults(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Align Co')
        row, err = quote.save_quote(conn, {
            'title': 'Align and monthly', 'company_id': co['id'],
            'lines': [
                {'name': 'Video', 'kind': 'group'},
                {'name': 'Dome', 'qty': 2, 'cost': 180, 'sell': 325, 'taxable': True, 'item_type': 'material'},
                {'name': 'Labor aim', 'qty': 2, 'cost': 0, 'sell': 185, 'taxable': False, 'item_type': 'labor'},
                {'name': 'Remote monitoring', 'qty': 1, 'cost': '', 'sell': 49, 'taxable': False,
                 'item_type': 'monthly', 'unit': 'mo'},
                {'name': 'Brivo Mobile Pass', 'kind': 'text', 'qty': 0, 'cost': 0, 'sell': 0,
                 'description': 'Access licenses at $45.75/mo. Billed separately each month.'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        tok = quote.ensure_token(conn, row['id'])['token']
        conn.commit(); conn.close()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('>Actions</th>', editor)
        self.assertIn('data-col="cost">Cost', editor)
        self.assertIn('class="qe-num"', editor)
        self.assertIn('class="qe-line-no">1.1</span>', editor)
        self.assertIn('class="qe-line-no">1.2</span>', editor)
        self.assertIn('class="qe-line-no">2.1</span>', editor)
        self.assertIn('class="qe-line-no">2.2</span>', editor)
        # Header cells match row cells (expand stays hidden and is not a column).
        import re
        table = editor.split('id="qe-monthly"', 1)[0]
        # first item table is in the Video section
        head = re.search(r'<thead><tr>(.*?)</tr></thead>', table, re.S).group(1)
        ths = re.findall(r'<th class="([^"]+)"', head)
        # first item row
        tr = re.search(r'<tr class="qe-line" data-line data-kind="item"[^>]*>(.*?)</tr>', table, re.S).group(1)
        tds = re.findall(r'<td class="([^"]+)"', tr)
        tds_cols = [c for c in tds if c != 'qe-expand']
        self.assertEqual(ths, tds_cols)
        # Null/zero cost renders blank, a real catalog cost stays filled.
        labor = editor.split('Labor aim', 1)[1].split('</tr>', 1)[0]
        self.assertIn('name="line_cost"', labor)
        self.assertRegex(labor, r'name="line_cost"[^>]*value=""')
        self.assertNotRegex(labor, r'name="line_cost"[^>]*value="0"')
        dome = editor.split('Dome', 1)[1].split('</tr>', 1)[0]
        self.assertIn('value="180"', dome)
        # Display-only monthly text is not auto-converted and shows no qty.
        self.assertIn('data-kind="text"', editor)
        self.assertIn('Convert to monthly line', editor)
        mon = editor.split('id="qe-monthly"', 1)[1]
        self.assertIn('Brivo Mobile Pass', mon)
        import re as _re
        brivo_tr = _re.search(r'<tr class="qe-line qe-monthly-display"[^>]*>.*?</tr>', mon, _re.S)
        self.assertIsNotNone(brivo_tr)
        brivo = brivo_tr.group(0)
        self.assertIn('Brivo Mobile Pass', brivo)
        self.assertNotIn('qe-readonly">0', brivo)
        qty_inp = _re.search(r'<input type="hidden" name="line_qty" value="([^"]*)">', brivo)
        self.assertIsNotNone(qty_inp)
        self.assertEqual(qty_inp.group(1), '')
        self.assertIn('Rate / mo', mon)
        self.assertIn('qe-ext-input', mon)
        self.assertIn('$45.75/mo', mon)
        _root = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(_root, 'static', 'quote-editor.js')) as _f: js = _f.read()
        with open(os.path.join(_root, 'static', 'quote-editor.css')) as _f: css = _f.read()
        self.assertIn("fieldops-qe-grid:v2:", js)
        self.assertNotIn("return 'fieldops-qe-grid:' +", js)
        self.assertIn('--qe-col-qty:48px', css)
        self.assertIn('--qe-col-cost:80px', css)
        self.assertIn('--qe-col-price:80px', css)
        self.assertIn('--qe-col-actions:13rem', css)
        self.assertNotIn('--qe-col-actions:max-content', css)
        self.assertIn('top:calc(var(--fo-head, 0px) + env(safe-area-inset-top, 0px))', css)
        self.assertIn('word-break:normal', css)
        self.assertIn('overflow-wrap:break-word', css)
        self.assertNotIn('overflow-wrap:anywhere', css)
        self.assertNotIn('min-width:100%', css)
        self.assertRegex(css, r'tr\.qe-group-head\s*\{[^}]*position:\s*sticky')
        app_css = open(os.path.join(_root, 'fieldops_app.py')).read()
        self.assertIn('max-width:160px', app_css)
        self.assertIn('(max-width:1360px)', app_css)
        self.assertIn('fo-link-wide', app_css)
        self.assertIn('fo-more-wide', app_css)
        self.assertIn('(max-width:1199px)', app_css)
        self.assertIn('@media(max-width:900px)', css)
        self.assertIn('aria-label="Details"', editor)
        self.assertIn('aria-label="Duplicate this row"', editor)
        self.assertIn('aria-label="Remove this row"', editor)
        # Scope lives in the body, not the sticky title row.
        self.assertIn('qe-sec-body', editor)
        self.assertRegex(editor, r'</summary>\s*<div class="qe-sec-body">\s*<textarea name="line_scope" class="qe-scope"')
        _heads = re.findall(r'<summary class="qe-sec-head">.*?</summary>', editor, re.S)
        self.assertTrue(_heads)
        for _h in _heads:
            self.assertNotIn('class="qe-scope"', _h)
        # Headers stay visible at 800px; labeled reflow starts at 700px.
        self.assertIn('@media(max-width:700px)', css)
        self.assertIn('content:"Qty"', css)
        _css_no_phone_thead = (css
            .replace('.qe-form.qe-form .qe-table thead{display:none !important}', '')
            .replace('.qe-form .qe-table thead{display:none !important}', ''))
        self.assertNotIn('.qe-table thead{display:none}', _css_no_phone_thead)
        self.assertIn('function convertMonthlyTextRow', js)
        self.assertIn('qe-drop-line', js)
        self.assertIn('function renumberLines', js)
        # Half-up line amounts: 3 x 5.835 = 17.505 -> 17.51, not banker's 17.50.
        self.assertEqual(quote.line_amount({'qty': 3, 'sell': 5.835, 'kind': 'item'}), 17.51)
        # A saved line amount is kept (QBO-imported quotes like Q-107 rely on it).
        self.assertEqual(quote.line_amount({'qty': 10, 'sell': 275, 'kind': 'item', 'amount': 3050}), 3050)
        frozen = quote.freeze_line('Cat6 drop', 10, '', 275, amount=3050, item_type='labor')
        self.assertEqual(frozen['amount'], 3050)
        self.assertEqual(quote.line_amount({'qty': 2, 'sell': 150, 'kind': 'item'}), 300)
        self.assertEqual(quote.cost_input_value(0), '')
        self.assertEqual(quote.cost_input_value(None), '')
        self.assertEqual(quote.cost_input_value(180), '180')
        # Estimator sees the same columns.
        add = self.c.post('/users', data={
            'name': 'Quinn Estimator', 'role': 'estimator', 'password': 'Estimator9!q',
        }, follow_redirects=True)
        self.assertIn('User added', add.get_data(as_text=True))
        self.c.get('/logout')
        self.login('Quinn Estimator', 'Estimator9!q')
        est = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('has-cost', est)
        self.assertIn('data-col="cost">Cost', est)
        self.assertIn('>Actions</th>', est)
        self.assertIn('Convert to monthly line', est)
        self.assertIn('class="qe-line-no">1.1</span>', est)
        self.c.get('/logout')
        self.login()
        prop = self.c.get('/q/' + tok).get_data(as_text=True)
        printed = self.c.get('/q/' + tok + '/print').get_data(as_text=True)
        self.assertIn('class="ln-no">1.1</span>', prop)
        self.assertIn('class="ln-no">1.2</span>', prop)
        self.assertIn('class="ln-no">2.1</span>', prop)
        self.assertIn('class="ln-no">1.1</span>', printed)
        self.assertNotIn('line_cost', prop)

    def test_grouping_preserves_q107_style_totals(self):
        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Group Totals Co')
        lines = [
            {'name': 'Video Surveillance', 'kind': 'group',
             'scope': 'Cover aisles, docks, and the office entry.'},
            {'name': '4MP dome camera', 'qty': 8, 'cost': 180, 'sell': 325, 'taxable': True, 'item_type': 'material', 'unit': 'ea'},
            {'name': '16-channel NVR', 'qty': 1, 'cost': 900, 'sell': 1450, 'taxable': True, 'item_type': 'material', 'unit': 'ea'},
            {'name': 'Camera install and aim', 'qty': 8, 'cost': 0, 'sell': 185, 'taxable': False, 'item_type': 'labor', 'unit': 'ea'},
            {'name': 'Trip charge', 'qty': 1, 'cost': 0, 'sell': 95, 'taxable': False, 'item_type': 'service', 'unit': 'trip'},
            {'name': 'Access control', 'kind': 'group',
             'scope': 'Card access at the warehouse man door.'},
            {'name': 'Door reader', 'qty': 4, 'cost': 140, 'sell': 295, 'taxable': True, 'item_type': 'material', 'unit': 'ea'},
            {'name': 'Access install', 'qty': 1, 'cost': 0, 'sell': 1200, 'taxable': False, 'item_type': 'labor', 'unit': 'lot'},
            {'name': 'Remote monitoring', 'qty': 1, 'cost': 0, 'sell': 49, 'taxable': False, 'item_type': 'monthly', 'unit': 'mo'},
        ]
        before = quote.quote_totals(lines, tax_rate=8.25)
        grouped = []
        for typ in quote.LINE_GROUP_ORDER:
            grouped.extend(quote.group_lines_by_type(lines).get(typ) or [])
        # Grouping reorders item lines only; totals must not change.
        after_order = []
        for ln in lines:
            if (ln.get('kind') or 'item') not in ('item', '', 'monthly') or quote.is_monthly_line(ln):
                after_order.append(ln)
        # rebuild in section order with items grouped inside each section
        rebuilt = []
        bucket = []
        def flush():
            if not bucket:
                return
            for typ in quote.LINE_GROUP_ORDER:
                rebuilt.extend(quote.group_lines_by_type(bucket).get(typ) or [])
            bucket.clear()
        for ln in lines:
            kind = ln.get('kind') or 'item'
            if kind == 'group':
                flush()
                rebuilt.append(ln)
            elif quote.is_monthly_line(ln):
                flush()
                rebuilt.append(ln)
            else:
                bucket.append(ln)
        flush()
        after = quote.quote_totals(rebuilt, tax_rate=8.25)
        self.assertEqual(before, after)
        row, err = quote.save_quote(conn, {
            'title': 'Q-107 style grouping', 'company_id': co['id'],
            'tax_rate': 8.25, 'lines': lines,
        }, created_by='Roland')
        self.assertIsNone(err)
        tok = quote.ensure_token(conn, row['id'])['token']
        conn.commit()
        saved = quote.quote_totals(quote.lines_of(conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()), tax_rate=8.25)
        self.assertEqual(before, saved)
        # Re-save in displayed (grouped) order, as the editor would on Save.
        row2, err = quote.save_quote(conn, {
            'id': row['id'], 'title': 'Q-107 style grouping', 'company_id': co['id'],
            'tax_rate': 8.25, 'lines': rebuilt,
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit(); conn.close()
        self.assertEqual(before, quote.quote_totals(quote.lines_of(row2), tax_rate=8.25))
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        self.assertIn('qe-group-head', editor)
        self.assertIn('qe-group-label">Parts</td>', editor)
        self.assertIn('qe-group-label">Labor</td>', editor)
        self.assertIn('qe-group-label">Services</td>', editor)
        self.assertIn('class="qe-type-sel"', editor)
        self.assertIn('>Part</option>', editor)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'quote-editor.css')) as _f:
            self.assertIn('content:"Hours"', _f.read())
        labor = editor.split('Camera install and aim', 1)[1].split('</tr>', 1)[0]
        self.assertIn('qe-cost-hidden', labor)
        self.assertNotIn('<label>Type <select name="line_item_type">', editor)
        self.assertIn('Hours ', editor)
        self.assertIn('Parts ', editor)
        prop = self.c.get('/q/' + tok).get_data(as_text=True)
        printed = self.c.get('/q/' + tok + '/print').get_data(as_text=True)
        self.assertIn('kind-grouphead', prop)
        self.assertIn('Parts', prop)
        self.assertIn('Labor', prop)
        self.assertIn('Services', prop)
        self.assertNotIn('line_cost', prop)
        self.assertIn('kind-grouphead', printed)
        self.assertIn('Product <b>', prop)
        self.assertIn('Labor <b>$1,480.00</b>', prop)
        self.assertIn('Services <b>$95.00</b>', prop)
        self.assertIn('Labor <b>$1,200.00</b>', prop)
        self.assertNotIn('Labor <b>$1,575.00</b>', prop)
        self.assertNotIn('Services <b>$0.00</b>', prop)
        self.assertIn('qty-hrs">Hrs</span> 8', prop)
        self.assertIn('qty-hrs">Hrs</span> 1', prop)
        self.assertIn('Hrs 8 x', prop)
        self.assertIn('id="sub">', prop)
        self.assertIn('id="tax">', prop)
        self.assertIn('id="tot">', prop)
        # Monthly stays out of job groups.
        mon = editor.split('id="qe-monthly"', 1)[1]
        job = editor.split('id="qe-monthly"', 1)[0]
        self.assertIn('Remote monitoring', mon)
        self.assertNotIn('Remote monitoring', job)

    def test_monthly_text_rows_show_in_editor_monthly_table(self):





        self.login()
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Monthly Text Co')
        row, err = quote.save_quote(conn, {
            'title': 'Brivo text monthly', 'company_id': co['id'],
            'lines': [
                {'name': 'Cameras', 'kind': 'group'},
                {'name': 'Dome', 'qty': 2, 'sell': 300, 'taxable': False, 'item_type': 'material'},
                {'name': 'Brivo Mobile Pass', 'kind': 'text', 'sell': 0, 'cost': 0,
                 'description': 'Cloud service billed separately at $45.75 per month'},
                {'name': 'Brivo ACS', 'kind': 'text', 'sell': 0, 'cost': 0,
                 'description': 'Access cloud, $23.25/mo'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.commit()
        editor = self.c.get('/quotes/%d' % row['id']).get_data(as_text=True)
        mon = editor.split('id="qe-monthly"', 1)[1].split('id="', 1)[0] if 'id="qe-monthly"' in editor else ''
        self.assertIn('Brivo Mobile Pass', mon)
        self.assertIn('$45.75/mo', mon)
        self.assertIn('Brivo ACS', mon)
        self.assertIn('$23.25/mo', mon)
        self.assertIn('name="line_kind" value="text"', mon)
        self.assertIn('name="line_sell" value="0"', mon)
        # Display only: saved lines stay kind=text with sell 0.
        conn2 = fo.get_db()
        raw = conn2.execute('SELECT lines_json FROM quotes WHERE id=?', (row['id'],)).fetchone()['lines_json']
        conn2.close(); conn.close()
        import json
        lines = json.loads(raw)
        texts = [ln for ln in lines if (ln.get('kind') or '') == 'text']
        self.assertEqual(len(texts), 2)
        self.assertEqual(float(texts[0].get('sell') or 0), 0)
        self.assertEqual(float(texts[1].get('sell') or 0), 0)



    def _stale_section_quote(self, conn, title='Stale sections'):
        co = plat.upsert_company(conn, title + ' Co')
        notes = (
            'Trades bid: Network Cabling and Travel (low voltage).\n\n'
            'Total proposal: $4,111.11, including sales tax on materials.\n\n'
            'Package totals:\n'
            '• Network Cabling $1,111.11\n'
            '• Travel $2,850.00\n'
        )
        lines = [
            {'name': 'Network Cabling', 'kind': 'group'},
            {'name': 'Cable', 'qty': 1, 'cost': 80, 'sell': 1000, 'taxable': True, 'item_type': 'material'},
            {'name': 'Pull labor', 'qty': 2, 'cost': 80, 'sell': 75, 'taxable': False, 'item_type': 'labor'},
            {'name': 'Sales tax (8.25% on materials)', 'kind': 'tax', 'amount': 99.99},
            {'name': 'Network Cabling total', 'kind': 'subtotal', 'amount': 1111.11},
            {'name': 'Travel', 'kind': 'group'},
            {'name': 'Sales tax (8.25% on materials)', 'kind': 'tax', 'amount': 0},
            {'name': 'Travel total', 'kind': 'subtotal', 'amount': 2850},
            {'name': 'Brivo cloud service', 'qty': 1, 'sell': 72, 'item_type': 'monthly',
             'description': 'Billed separately', 'unit': 'mo'},
        ]
        row, err = quote.save_quote(conn, {
            'title': title, 'company_id': co['id'], 'tax_rate': 8.25,
            'notes': notes, 'lines': __import__('copy').deepcopy(lines),
        }, created_by='Roland')
        self.assertIsNone(err)
        # Put the stale stored amounts back so display is tested without a
        # second save (the first save already recomputes subtotals and prunes).
        raw = quote.lines_of(row)
        # If Travel was pruned on save, rewrite the original stale payload.
        conn.execute(
            'UPDATE quotes SET notes=?, lines_json=? WHERE id=?',
            (notes, __import__('json').dumps(lines), row['id']))
        conn.execute(
            "UPDATE quotes SET qbo_tax_rate=? WHERE id=?",
            (0.0825, row['id']))
        row = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        return row, notes

    def test_client_page_hides_empty_section_and_uses_computed_totals(self):
        conn = fo.get_db()
        row, notes = self._stale_section_quote(conn, 'Empty section display')
        self.assertIn('Travel $2,850.00', notes)
        self.assertIn('$4,111.11', notes)
        # Display only: saved notes stay stale until someone edits them.
        self.assertIn('$4,111.11', row['notes'])
        self.assertIn('Travel $2,850.00', row['notes'])

        scope = quote.client_scope_of(row)
        self.assertIn('Total proposal: $1,232.50, including sales tax on materials.', scope)
        self.assertIn('• Network Cabling $1,232.50', scope)
        self.assertNotIn('Travel', scope)
        self.assertNotIn('4,111.11', scope)
        self.assertNotIn('2,850', scope)
        self.assertNotIn('1,111.11', scope)
        self.assertIn('Trades bid: Network Cabling (low voltage).', scope)
        self.assertEqual(row['notes'], notes)

        lines, totals, _ = quote.decorate_client_lines(row)
        self.assertEqual(totals['total'], 1232.50)
        self.assertEqual(totals['tax'], 82.50)
        names = [ln.get('name') for ln in lines]
        self.assertIn('Network Cabling total', names)
        self.assertNotIn('Travel', names)
        self.assertNotIn('Travel total', names)
        sub = [ln for ln in lines if ln.get('kind') == 'subtotal']
        self.assertEqual(len(sub), 1)
        self.assertEqual(sub[0].get('amount_label'), '$1,232.50')
        self.assertEqual(sub[0].get('amount'), 1232.50)

        req, opts, ol, monthly, _notes, pkgs = quote.proposal_model(row, lines)
        self.assertEqual([s['name'] for s in req], ['Network Cabling'])
        self.assertEqual(req[0]['subtotal_amount'], 1232.50)
        self.assertTrue(req[0]['show_subtotal'])
        self.assertTrue(monthly)

        sent = quote.ensure_token(conn, row['id'])
        token = sent['token']
        conn.commit(); conn.close()
        html = self.c.get('/q/' + token).get_data(as_text=True)
        printed = self.c.get('/q/' + token + '/print').get_data(as_text=True)
        self.login()
        office = self.c.get('/quotes/%d/print' % row['id']).get_data(as_text=True)
        for page in (html, printed, office):
            self.assertIn('Total proposal: $1,232.50', page)
            self.assertIn('Network Cabling $1,232.50', page)
            self.assertIn('$1,232.50', page)
            self.assertNotIn('<h2>Travel</h2>', page)
            self.assertNotIn('Travel total', page)
            self.assertNotIn('Travel $', page)
            self.assertNotIn('2,850', page)
            self.assertNotIn('4,111.11', page)
            self.assertNotIn('1,111.11', page)
            self.assertNotIn('\u2014', page)
        # Monthly after-total line still shows on the client page.
        self.assertIn('Brivo cloud service', html)

    def test_prune_empty_sections_on_save_and_recompute_subtotals(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Prune Travel Co')
        lines = [
            {'name': 'Network Cabling', 'kind': 'group'},
            {'name': 'Cable', 'qty': 1, 'cost': 80, 'sell': 1000, 'taxable': True, 'item_type': 'material'},
            {'name': 'Sales tax (8.25% on materials)', 'kind': 'tax', 'amount': 9.99},
            {'name': 'Network Cabling total', 'kind': 'subtotal', 'amount': 50},
            {'name': 'Travel', 'kind': 'group'},
            {'name': 'Sales tax (8.25% on materials)', 'kind': 'tax', 'amount': 0},
            {'name': 'Travel total', 'kind': 'subtotal', 'amount': 2850},
        ]
        row, err = quote.save_quote(conn, {
            'title': 'Prune Travel', 'company_id': co['id'], 'tax_rate': 8.25, 'lines': lines,
        }, created_by='Roland')
        self.assertIsNone(err)
        saved = quote.lines_of(row)
        kinds = [(ln.get('name'), ln.get('kind'), ln.get('amount')) for ln in saved]
        self.assertFalse(any(n == 'Travel' or n == 'Travel total' for n, k, a in kinds))
        subs = [x for x in kinds if x[1] == 'subtotal']
        self.assertEqual(len(subs), 1)
        self.assertEqual(subs[0][0], 'Network Cabling total')
        # 1000 + 8.25% tax 82.50 = 1082.50
        self.assertEqual(subs[0][2], 1082.50)
        tax = [x for x in kinds if x[1] == 'tax']
        self.assertEqual(len(tax), 1)
        self.assertEqual(tax[0][2], 82.50)
        self.assertEqual(quote.quote_display_totals(row)['total'], 1082.50)
        conn.commit(); conn.close()

    def test_refresh_scope_drops_removed_trades_after_save(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Removed Trades Co')
        notes = (
            'Trades bid: Network Cabling, Access Controls and Travel (low voltage).\n\n'
            'Total proposal: $9,999.00, including sales tax on materials.\n\n'
            'Package totals:\n'
            '• Network Cabling $1,111.11\n'
            '• Access Controls $2,222.22\n'
            '• Travel $2,850.00\n'
        )
        row, err = quote.save_quote(conn, {
            'title': 'Removed trades', 'company_id': co['id'], 'tax_rate': 8.25, 'notes': notes,
            'lines': [
                {'name': 'Network Cabling', 'kind': 'group'},
                {'name': 'Cable', 'qty': 1, 'sell': 100, 'taxable': True, 'item_type': 'material'},
                {'name': 'Sales tax (8.25% on materials)', 'kind': 'tax', 'amount': 8.25},
                {'name': 'Network Cabling total', 'kind': 'subtotal', 'amount': 108.25},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        # Notes still mention trades that are no longer on the quote.
        conn.execute('UPDATE quotes SET notes=? WHERE id=?', (notes, row['id']))
        row = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        scope = quote.client_scope_of(row)
        self.assertIn('Trades bid: Network Cabling (low voltage).', scope)
        self.assertNotIn('Access Controls', scope)
        self.assertNotIn('Travel', scope)
        self.assertIn('Total proposal: $108.25', scope)
        self.assertIn('Network Cabling $108.25', scope)
        conn.commit(); conn.close()

    def test_refresh_scope_keeps_unrecognized_notes(self):
        conn = fo.get_db()
        co = plat.upsert_company(conn, 'Plain Notes Co')
        notes = 'Install cameras at the front door and quote travel separately.'
        row, err = quote.save_quote(conn, {
            'title': 'Plain notes', 'company_id': co['id'], 'tax_rate': 8.25, 'notes': notes,
            'lines': [
                {'name': 'Network Cabling', 'kind': 'group'},
                {'name': 'Cable', 'qty': 1, 'sell': 100, 'taxable': True, 'item_type': 'material'},
            ],
        }, created_by='Roland')
        self.assertIsNone(err)
        self.assertEqual(quote.client_scope_of(row), notes)
        conn.commit(); conn.close()




if __name__ == '__main__':
    unittest.main(verbosity=2)
