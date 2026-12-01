#!/usr/bin/env python3
"""Top 'Send to client' button: endpoint rules, client-only open tracking, and
Playwright in both orgs at 1280, 800 and phone width. Isolated demo DB only."""
import os, sys, time, threading, tempfile, unittest, urllib.request

TMP = tempfile.mkdtemp(prefix='fo-send-test-')
os.environ['DATA_DIR'] = TMP
os.environ['DB_PATH'] = os.path.join(TMP, 'fieldops.db')
os.environ['UPLOAD_FOLDER'] = os.path.join(TMP, 'uploads')
os.environ['ROLAND_PASSWORD'] = 'DemoShot1234'
os.environ['OFFICE_NAMES'] = 'Roland'
os.environ['SECRET_KEY'] = 'send-secret-local-only'
os.environ['CSRF_STRICT'] = '0'
os.environ.pop('RENDER', None)
os.environ.pop('FIELDOPS_OPEN_WEBHOOK_URL', None)
os.environ.pop('FIELDOPS_OPEN_WEBHOOK_SECRET', None)
os.makedirs(os.path.join(TMP, 'uploads'), exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo
import fieldops_quote as quote
import fieldops_orgs as orgs
import fieldops_platform as plat

PORT = 8771
BASE = 'http://127.0.0.1:%d' % PORT
PW = 'DemoShot1234'
EST_PW = 'Estimator9!q'
NOTE = 'Link copied. Paste it into your email or text. The app does not send anything.'


def new_quote(conn, org_id, company_id, title):
    row, err = quote.save_quote(conn, {'title': title, 'company_id': company_id, 'lines': [
        {'name': 'Dome', 'qty': 1, 'cost': 80, 'sell': 100, 'item_type': 'material', 'taxable': True}]},
        created_by='Roland')
    assert not err, err
    conn.execute('UPDATE quotes SET org_id=? WHERE id=?', (org_id, row['id']))
    return row['id']


def seed():
    conn = fo.get_db()
    orgs.seed_orgs(conn)
    ts = plat.upsert_company(conn, 'Send TS Client')
    conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
    cur = conn.execute(
        "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
        ('Send DC Client', 'send dc client', '', '', quote.now_iso(), quote.now_iso(), 2))
    cos = {1: ts['id'], 2: cur.lastrowid}
    conn.execute("UPDATE companies SET email='ts.client@example.com', phone='(713) 555-0101' WHERE id=?", (cos[1],))
    conn.execute("UPDATE companies SET email='dc.client@example.com', phone='713-555-0202' WHERE id=?", (cos[2],))
    conn.commit(); conn.close()
    return cos


class SendToClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cos = seed()
        c = fo.app.test_client()
        c.post('/login', data={'name': 'Roland', 'password': PW})
        r = c.post('/users', data={'name': 'Quinn Estimator', 'role': 'estimator', 'password': EST_PW}, follow_redirects=True)
        assert 'User added' in r.get_data(as_text=True)
        def run():
            fo.app.run(host='127.0.0.1', port=PORT, threaded=True, use_reloader=False)
        threading.Thread(target=run, daemon=True).start()
        for _ in range(50):
            try:
                urllib.request.urlopen(BASE + '/login', timeout=1); break
            except Exception:
                time.sleep(0.15)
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

    def _q(self, org_id, title):
        conn = fo.get_db()
        qid = new_quote(conn, org_id, self.cos[org_id], title)
        conn.commit(); conn.close()
        return qid

    def _row(self, qid):
        conn = fo.get_db()
        r = conn.execute('SELECT * FROM quotes WHERE id=?', (qid,)).fetchone()
        conn.close()
        return r

    def _client(self, org_id=1, name='Roland', pw=PW):
        c = fo.app.test_client()
        c.post('/login', data={'name': name, 'password': pw})
        with c.session_transaction() as s:
            s['org_id'] = org_id
        return c

    # ---- unit / endpoint ----
    def test_endpoint_makes_link_once_and_sends_nothing(self):
        for org_id in (1, 2):
            qid = self._q(org_id, 'Unit send %d' % org_id)
            c = self._client(org_id)
            d = c.post('/quotes/%d/client-link' % qid).get_json()
            self.assertTrue(d['made'])
            tok = self._row(qid)['token']
            self.assertTrue(tok)
            self.assertTrue(d['url'].endswith('/q/' + tok))
            d2 = c.post('/quotes/%d/client-link' % qid).get_json()
            self.assertFalse(d2['made'])
            self.assertEqual(d2['url'], d['url'])
            self.assertEqual(self._row(qid)['open_count'] or 0, 0)

    def test_turned_off_link_needs_confirm_and_gets_a_new_token(self):
        qid = self._q(2, 'Unit revoke')
        c = self._client(2)
        old = c.post('/quotes/%d/client-link' % qid).get_json()['url']
        c.post('/quotes/%d' % qid, data={'action': 'revoke_link'})
        d = c.post('/quotes/%d/client-link' % qid).get_json()
        self.assertTrue(d.get('needs_confirm'))
        self.assertNotIn('url', d)
        self.assertTrue(self._row(qid)['token_revoked_at'])
        d = c.post('/quotes/%d/client-link' % qid, data={'confirm': '1'}).get_json()
        self.assertTrue(d['made'])
        self.assertNotEqual(d['url'], old)
        self.assertFalse(self._row(qid)['token_revoked_at'])
        anon = fo.app.test_client()
        self.assertNotEqual(anon.get(old[old.find('/q/'):]).status_code, 200)
        self.assertEqual(anon.get('/q/' + self._row(qid)['token']).status_code, 200)

    def test_estimator_and_archived_are_refused(self):
        qid = self._q(1, 'Unit estimator')
        est = self._client(1, 'Quinn Estimator', EST_PW)
        r = est.post('/quotes/%d/client-link' % qid)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(self._row(qid)['token'])
        html = est.get('/quotes/%d' % qid).get_data(as_text=True)
        self.assertNotIn('qe-send-client', html)
        self.assertIn('id="qe-top-save"', html)
        anon = fo.app.test_client()
        self.assertNotEqual(anon.post('/quotes/%d/client-link' % qid).status_code, 200)
        c = self._client(1)
        conn = fo.get_db()
        conn.execute('UPDATE quotes SET archived=1 WHERE id=?', (qid,)); conn.commit(); conn.close()
        self.assertEqual(c.post('/quotes/%d/client-link' % qid).status_code, 400)

    def test_office_preview_does_not_count_as_an_open(self):
        qid = self._q(2, 'Unit preview')
        c = self._client(2)
        url = c.post('/quotes/%d/client-link' % qid).get_json()['url']
        path = url[url.find('/q/'):]
        self.assertEqual(c.get(path).status_code, 200)
        r = self._row(qid)
        self.assertEqual(r['open_count'] or 0, 0)
        self.assertFalse(r['last_opened_at'])
        self.assertFalse(r['opened_at'])
        fo.app.test_client().get(path)
        r = self._row(qid)
        self.assertEqual(r['open_count'], 1)
        self.assertTrue(r['last_opened_at'])
        html = c.get('/quotes').get_data(as_text=True)
        i = html.find('Unit preview')
        self.assertIn('Opened 1 time', html[i:i + 400])
        self.assertIn('Last opened', html[i:i + 400])

    # ---- Playwright ----
    def _login(self, page, org_id, name='Roland', pw=PW):
        page.goto(BASE + '/login', wait_until='domcontentloaded')
        page.fill('input[name=name]', name)
        page.fill('input[name=password]', pw)
        page.locator('button[type=submit], input[type=submit], button').first.click()
        page.wait_for_load_state('domcontentloaded')
        page.goto(BASE + '/', wait_until='networkidle')
        btn = page.locator('form.fo-org-switch button[name="org_id"][value="%d"]' % org_id)
        if btn.count():
            btn.first.click(); page.wait_for_load_state('networkidle')

    def _in_view(self, page, loc, tag):
        box = loc.bounding_box()
        vp = page.viewport_size
        self.assertIsNotNone(box, tag + ' not rendered')
        self.assertTrue(loc.is_visible(), tag + ' hidden')
        self.assertGreaterEqual(box['y'], 0, tag)
        self.assertLessEqual(box['y'] + box['height'], vp['height'], tag + ' below the fold: %s' % box)
        self.assertLessEqual(box['x'] + box['width'], vp['width'] + 1, tag + ' off the right edge: %s' % box)

    def test_unit_send_text_and_template(self):
        brand_ts = quote.quote_brand(None)
        t = quote.default_send_template({'name': 'Datacom & Security Solutions'})
        self.assertIn('Datacom & Security Solutions', t)
        self.assertIn('{link}', t)
        self.assertNotIn('\u2014', t)
        self.assertNotIn('$', t)
        self.assertIn('True Sense Security', quote.default_send_template({'name': 'True Sense Security'}))
        cleaned = quote.clean_send_template('Hi Bob \u2014 see https://x/q/abc for Q-9', link='https://x/q/abc', client='Bob', quote='Q-9')
        self.assertEqual(cleaned, 'Hi {client} ,  see {link} for {quote}')
        self.assertTrue(quote.clean_send_template('no link here').endswith('{link}'))

    def _expected(self, to, subject, body, phone):
        from urllib.parse import quote as q
        enc = lambda v: q(v, safe="-_.!~*'()")
        return ('mailto:' + enc(to).replace('%40', '@') + '?subject=' + enc(subject) + '&body=' + enc(body),
                'sms:' + ''.join(ch for ch in phone if ch.isdigit() or ch == '+') + '?body=' + enc(body))

    def test_playwright_send_panel_both_orgs(self):
        orgname = {1: 'True Sense Security', 2: 'Datacom & Security Solutions'}
        email = {1: 'ts.client@example.com', 2: 'dc.client@example.com'}
        phone = {1: '(713) 555-0101', 2: '713-555-0202'}
        for org_id in (1, 2):
            for w, hgt in ((1280, 800), (800, 800), (390, 844)):
                tag = 'org%d-%d' % (org_id, w)
                qid = self._q(org_id, 'PW send %s' % tag)
                qnum = quote.quote_number(self._row(qid))
                fallback = (w == 800)
                ctx = self.browser.new_context(viewport={'width': w, 'height': hgt}, has_touch=(w == 390), is_mobile=(w == 390))
                if fallback:
                    ctx.add_init_script("navigator.clipboard.writeText = function(){ return Promise.reject(new Error('denied')); };")
                else:
                    ctx.grant_permissions(['clipboard-read', 'clipboard-write'], origin=BASE)
                page = ctx.new_page()
                try:
                    self._login(page, org_id)
                    page.goto(BASE + '/quotes/%d' % qid, wait_until='networkidle')
                    btn = page.locator('#qe-send-client')
                    self._in_view(page, btn, tag + ' send button')
                    self._in_view(page, page.locator('#qe-top-save'), tag + ' top save')
                    self.assertTrue(page.locator('.qe-save-row button[type=submit]').count(), tag + ' bottom save gone')
                    self.assertIn('Client link', page.content(), tag + ' bottom panel gone')
                    btn.click()
                    panel = page.locator('#qe-send-note')
                    panel.wait_for(state='visible', timeout=5000)
                    tok = self._row(qid)['token']
                    self.assertTrue(tok, tag + ' no token made')
                    link = panel.locator('.qe-send-url').input_value()
                    self.assertTrue(link.endswith('/q/' + tok), tag + ' ' + link)
                    self.assertEqual(page.locator('#qe-send-to').input_value(), email[org_id])
                    subject = page.locator('#qe-send-subject').input_value()
                    self.assertEqual(subject, '%s estimate %s' % (orgname[org_id], qnum))
                    body = page.locator('#qe-send-body').input_value()
                    self.assertIn(link, body)
                    self.assertIn(orgname[org_id], body)
                    self.assertIn(qnum, body)
                    self.assertNotIn('$', body)
                    self.assertNotIn('\u2014', body + subject)
                    mail, sms = self._expected(email[org_id], subject, body, phone[org_id])
                    self.assertEqual(page.locator('#qe-send-mail').get_attribute('href'), mail, tag)
                    self.assertEqual(page.locator('#qe-send-sms').get_attribute('href'), sms, tag)
                    self.assertEqual(page.locator('#qe-send-sms').is_visible(), w == 390, tag + ' Text button visibility')
                    # Edit To and message: hrefs follow.
                    page.fill('#qe-send-to', 'other@example.com')
                    edited = 'Hi %s,\n\nGreat talking today %s. Your estimate %s is here:\n%s\n\nThanks,\n%s' % ('Send TS Client' if org_id == 1 else 'Send DC Client', tag, qnum, link, orgname[org_id])
                    page.fill('#qe-send-body', edited)
                    mail2, sms2 = self._expected('other@example.com', subject, edited, phone[org_id])
                    self.assertEqual(page.locator('#qe-send-mail').get_attribute('href'), mail2, tag)
                    self.assertEqual(page.locator('#qe-send-sms').get_attribute('href'), sms2, tag)
                    # Open in email (navigation blocked in the test) remembers the message for this org.
                    page.evaluate("document.getElementById('qe-send-mail').addEventListener('click', function(e){e.preventDefault();})")
                    page.click('#qe-send-mail')
                    page.wait_for_timeout(400)
                    # Copy link
                    page.click('#qe-send-copy')
                    page.wait_for_timeout(300)
                    text = panel.inner_text()
                    if fallback:
                        self.assertIn('Copy this link and paste it', text, tag)
                    else:
                        self.assertIn(NOTE, text, tag)
                        self.assertEqual(page.evaluate('navigator.clipboard.readText()'), link, tag + ' clipboard')
                    self._in_view(page, btn, tag + ' send button after open')
                    # Next quote in the same org starts from the remembered message.
                    qid2 = self._q(org_id, 'PW send next %s' % tag)
                    page.goto(BASE + '/quotes/%d' % qid2, wait_until='networkidle')
                    page.click('#qe-send-client')
                    page.locator('#qe-send-note').wait_for(state='visible', timeout=5000)
                    b2 = page.locator('#qe-send-body').input_value()
                    self.assertIn('Great talking today %s.' % tag, b2, tag + ' message not remembered')
                    self.assertIn(quote.quote_number(self._row(qid2)), b2)
                    self.assertIn('/q/' + self._row(qid2)['token'], b2)
                    self.assertNotIn(qnum + ' ', b2.replace(quote.quote_number(self._row(qid2)), ''))
                    # Turned-off link: dismissing confirm makes nothing; accepting makes a new one.
                    tok2 = self._row(qid2)['token']
                    page.evaluate("fetch('/quotes/%d', {method:'POST', body:new URLSearchParams({action:'revoke_link'})})" % qid2)
                    page.wait_for_timeout(300)
                    page.once('dialog', lambda d: d.dismiss())
                    page.click('#qe-send-client'); page.wait_for_timeout(500)
                    self.assertTrue(self._row(qid2)['token_revoked_at'], tag + ' remade without confirm')
                    page.once('dialog', lambda d: d.accept())
                    page.click('#qe-send-client'); page.wait_for_timeout(800)
                    r = self._row(qid2)
                    self.assertFalse(r['token_revoked_at'], tag + ' confirm did not remake link')
                    self.assertNotEqual(r['token'], tok2)
                    self.assertTrue(page.locator('.qe-send-url').input_value().endswith('/q/' + r['token']))
                finally:
                    ctx.close()
        # The other org keeps its own message.
        conn = fo.get_db()
        import fieldops_orgs as _o
        self.assertIn('org1-390', _o.org_setting(conn, quote.SEND_TEMPLATE_KEY, org_id=1))
        self.assertIn('org2-390', _o.org_setting(conn, quote.SEND_TEMPLATE_KEY, org_id=2))
        self.assertIn('Datacom', _o.org_setting(conn, quote.SEND_TEMPLATE_KEY, org_id=2))
        conn.close()
        # Estimator never sees the button.
        for org_id in (1, 2):
            qid = self._q(org_id, 'PW est %d' % org_id)
            ctx = self.browser.new_context(viewport={'width': 1280, 'height': 800})
            page = ctx.new_page()
            try:
                self._login(page, org_id, 'Quinn Estimator', EST_PW)
                page.goto(BASE + '/quotes/%d' % qid, wait_until='networkidle')
                self.assertEqual(page.locator('#qe-send-client').count(), 0)
            finally:
                ctx.close()
        est = self._client(1, 'Quinn Estimator', EST_PW)
        self.assertEqual(est.post('/quotes/%d/send-template' % qid, data={'message': 'x {link}'}).status_code, 403)


if __name__ == '__main__':
    unittest.main(verbosity=2)
