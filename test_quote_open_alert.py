"""Quote-opened webhook: payload, env gating, office skip, throttle, list label."""
import os, tempfile, unittest, shutil, sys, json, threading, time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

TMP = tempfile.mkdtemp(prefix='fo-open-test-')
os.environ['DATA_DIR'] = TMP
os.environ['DB_PATH'] = os.path.join(TMP, 'fieldops.db')
os.environ['UPLOAD_FOLDER'] = os.path.join(TMP, 'uploads')
os.environ['ROLAND_PASSWORD'] = 'TestPass1234'
os.environ['OFFICE_NAMES'] = 'Roland'
os.environ['SECRET_KEY'] = 'test-secret-local-only'
os.environ.pop('RENDER', None)
os.environ.pop('FIELDOPS_OPEN_WEBHOOK_URL', None)
os.environ.pop('FIELDOPS_OPEN_WEBHOOK_SECRET', None)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo
import fieldops_quote as quote
import fieldops_platform as plat
import fieldops_orgs as orgs

SENT = []


def capture(url, secret, payload):
    SENT.append({'url': url, 'secret': secret, 'payload': payload})


class OpenAlertTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        conn = fo.get_db()
        orgs.seed_orgs(conn)
        ts = plat.upsert_company(conn, 'Open TS Client')
        conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
        cur = conn.execute(
            "INSERT INTO companies (name,name_key,phone,billing_address,archived,created_at,updated_at,org_id) VALUES (?,?,?,?,0,?,?,?)",
            ('Open DC Client', 'open dc client', '', '', quote.now_iso(), quote.now_iso(), 2))
        dc_id = cur.lastrowid
        cls.q = {}
        for org_id, co_id, key in ((1, ts['id'], 'ts'), (2, dc_id, 'dc')):
            row, err = quote.save_quote(conn, {'title': 'Open %s' % key, 'company_id': co_id, 'lines': [
                {'name': 'Dome', 'qty': 1, 'cost': 80, 'sell': 1234.56, 'item_type': 'material', 'taxable': True}]},
                created_by='Roland')
            assert not err, err
            conn.execute('UPDATE quotes SET org_id=? WHERE id=?', (org_id, row['id']))
            tok = quote.ensure_token(conn, row['id'])['token']
            cls.q[key] = (row['id'], tok)
        conn.commit(); conn.close()
        fo.quote_open_sender = capture

    @classmethod
    def tearDownClass(cls):
        fo.quote_open_sender = None
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        SENT.clear()
        os.environ['FIELDOPS_OPEN_WEBHOOK_URL'] = 'http://127.0.0.1:9/hook'
        os.environ['FIELDOPS_OPEN_WEBHOOK_SECRET'] = 'unit-test-secret'
        conn = fo.get_db()
        conn.execute('UPDATE quotes SET open_alert_at=NULL, open_count=0, opened_at=NULL, last_opened_at=NULL')
        conn.commit(); conn.close()

    def tearDown(self):
        os.environ.pop('FIELDOPS_OPEN_WEBHOOK_URL', None)
        os.environ.pop('FIELDOPS_OPEN_WEBHOOK_SECRET', None)

    def _open(self, key, client=None):
        c = client or fo.app.test_client()
        r = c.get('/q/' + self.q[key][1])
        self.assertEqual(r.status_code, 200)
        return r

    def test_payload_shape_both_orgs_and_no_prices(self):
        for key, org, client in (('ts', 'True Sense', 'Open TS Client'), ('dc', 'Datacom', 'Open DC Client')):
            SENT.clear()
            self._open(key)
            self.assertEqual(len(SENT), 1, key)
            s = SENT[0]
            self.assertEqual(s['secret'], 'unit-test-secret')
            p = s['payload']
            self.assertEqual(set(p), {'event', 'quote', 'client', 'org', 'opened_at', 'open_count', 'url'})
            self.assertEqual(p['event'], 'quote_opened')
            self.assertEqual(p['quote'], 'Q-%d' % self.q[key][0])
            self.assertEqual(p['client'], client)
            self.assertEqual(p['org'], org)
            self.assertEqual(p['open_count'], 1)
            self.assertTrue(p['url'].endswith('/quotes/%d' % self.q[key][0]))
            dt = datetime.fromisoformat(p['opened_at'])
            self.assertIsNotNone(dt.utcoffset())
            body = json.dumps(p)
            self.assertNotIn('1234.56', body)
            self.assertNotIn('1,234.56', body)
            self.assertNotIn('$', body)

    def test_no_send_when_env_missing(self):
        for missing in ('FIELDOPS_OPEN_WEBHOOK_URL', 'FIELDOPS_OPEN_WEBHOOK_SECRET'):
            self.setUp()
            os.environ.pop(missing, None)
            self._open('ts')
            self.assertEqual(SENT, [], missing)
            conn = fo.get_db()
            r = conn.execute('SELECT open_alert_at, open_count FROM quotes WHERE id=?', (self.q['ts'][0],)).fetchone()
            conn.close()
            self.assertIsNone(r['open_alert_at'])
            self.assertEqual(r['open_count'], 1)

    def test_skip_when_logged_in(self):
        c = fo.app.test_client()
        r = c.post('/login', data={'name': 'Roland', 'password': 'TestPass1234'})
        self.assertIn(r.status_code, (302, 303))
        self._open('dc', client=c)
        self.assertEqual(SENT, [])
        self._open('dc')
        self.assertEqual(len(SENT), 1)

    def test_throttle_two_hours(self):
        self._open('ts')
        self._open('ts')
        self._open('ts')
        self.assertEqual(len(SENT), 1)
        conn = fo.get_db()
        old = (datetime.utcnow() - timedelta(hours=2, minutes=1)).isoformat()
        conn.execute('UPDATE quotes SET open_alert_at=? WHERE id=?', (old, self.q['ts'][0]))
        conn.commit(); conn.close()
        self._open('ts')
        self.assertEqual(len(SENT), 2)
        self.assertEqual(SENT[1]['payload']['open_count'], 4)
        # Throttle is per quote.
        self._open('dc')
        self.assertEqual(len(SENT), 3)

    def test_webhook_failure_never_breaks_client_page(self):
        fo.quote_open_sender = None
        try:
            os.environ['FIELDOPS_OPEN_WEBHOOK_URL'] = 'http://127.0.0.1:9/nothing-listens'
            t0 = time.time()
            r = self._open('ts')
            self.assertLess(time.time() - t0, 2.5)
            self.assertIn('Open ts', r.get_data(as_text=True))
        finally:
            fo.quote_open_sender = capture

    def test_real_post_has_bearer_and_json(self):
        got = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0)
                got.append((self.headers.get('Authorization'), self.headers.get('Content-Type'), json.loads(self.rfile.read(n))))
                self.send_response(204); self.end_headers()

            def log_message(self, *a):
                pass

        srv = HTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            quote._post_open_webhook('http://127.0.0.1:%d/h' % srv.server_port, 'abc', {'event': 'quote_opened'})
        finally:
            srv.shutdown()
        self.assertEqual(got, [('Bearer abc', 'application/json', {'event': 'quote_opened'})])

    def test_list_shows_last_opened_both_orgs(self):
        self._open('ts'); self._open('dc')
        c = fo.app.test_client()
        c.post('/login', data={'name': 'Roland', 'password': 'TestPass1234'})
        for org_id, key in ((1, 'ts'), (2, 'dc')):
            with c.session_transaction() as s:
                s['org_id'] = org_id
            html = c.get('/quotes').get_data(as_text=True)
            i = html.find('Open %s' % key)
            self.assertGreater(i, 0, key)
            self.assertIn('Last opened', html[i:i + 400], key)
        conn = fo.get_db()
        r = conn.execute('SELECT last_opened_at FROM quotes WHERE id=?', (self.q['dc'][0],)).fetchone()
        conn.close()
        self.assertTrue(r['last_opened_at'])
        self.assertRegex(quote.local_time_label('2026-12-01T06:44:00'), r'^Dec 1, 12:44 AM$')


if __name__ == '__main__':
    unittest.main(verbosity=2)
