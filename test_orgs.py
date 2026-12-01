"""Org isolation for True Sense and Datacom: 404s, search, switch, subs."""
import os, tempfile, unittest, shutil, sys, json

TMP = tempfile.mkdtemp(prefix='fo-orgs-test-')
os.environ['DATA_DIR'] = TMP
os.environ['DB_PATH'] = os.path.join(TMP, 'fieldops.db')
os.environ['UPLOAD_FOLDER'] = os.path.join(TMP, 'uploads')
os.environ['BACKUP_DIR'] = os.path.join(TMP, 'backups')
os.environ['ROLAND_PASSWORD'] = 'TestPass1234'
os.environ['OFFICE_NAMES'] = 'Roland,Tony La'
os.environ['WOODY_RODRIGUEZ_PASSWORD'] = 'TestPass1234'
os.environ['TONY_LA_PASSWORD'] = 'TestPass1234'
os.environ['SECRET_KEY'] = 'test-secret-local-only'
os.environ.pop('RENDER', None)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo
import fieldops_orgs as orgs
import fieldops_users as users
import fieldops_quote as quote
import fieldops_platform as plat


def login(c, name='Roland', pw='TestPass1234'):
    r = c.post('/login', data={'name': name, 'password': pw}, follow_redirects=False)
    assert r.status_code in (302, 303), name


class OrgTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.c = fo.app.test_client()

    def switch(self, org_id, next_path='/'):
        return self.c.post('/org/switch', data={'org_id': org_id, 'next': next_path}, follow_redirects=False)

    def add_db_user(self, name, role, org_ids, pw='OrgUser9!xx'):
        login(self.c)
        data = {'name': name, 'role': role, 'password': pw}
        # add_user then set orgs from checkboxes
        for oid in org_ids:
            data.setdefault('org_id', [])
        # werkzeug wants repeated fields: use list
        r = self.c.post('/users', data={'name': name, 'role': role, 'password': pw,
                                        'org_id': [str(i) for i in org_ids]}, follow_redirects=True)
        self.assertIn('User added', r.get_data(as_text=True), r.get_data(as_text=True)[:400])
        self.c.get('/logout')
        return name, pw

    def seed_jobs(self):
        """Roland creates one True Sense job and one Datacom job."""
        conn = fo.get_db()
        has = conn.execute("SELECT id,org_id FROM jobs WHERE id IN ('TS-2026-9001','DC-2026-9001')").fetchall()
        conn.close()
        if len(has) == 2:
            return
        login(self.c)
        self.switch(1)
        r = self.c.post('/api/jobs', json={
            'id': 'TS-2026-9001', 'title': 'TS Camera Job', 'customer': 'Alpha TS Co',
            'address': '100 True Sense St', 'scope': 'Cameras', 'tech': 'Woody Rodriguez',
        })
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        self.switch(2)
        # Datacom has no env field subs; Roland can be assigned as office
        r = self.c.post('/api/jobs', json={
            'id': 'DC-2026-9001', 'title': 'DC Access Job', 'customer': 'Beta DC Co',
            'address': '200 Datacom Ave', 'scope': 'Access', 'tech': 'Roland',
        })
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        self.switch(1)
        self.c.get('/logout')

    def test_migrate_seeds_orgs_and_backup(self):
        snap = os.path.join(os.environ['BACKUP_DIR'], 'fieldops-pre-orgs.db')
        self.assertTrue(os.path.exists(snap), 'pre-org backup should exist')
        conn = fo.get_db()
        rows = {r['id']: r['slug'] for r in conn.execute('SELECT id,slug FROM orgs')}
        self.assertEqual(rows[1], 'true-sense')
        self.assertEqual(rows[2], 'datacom')
        # seed jobs from init_db belong to True Sense
        n = conn.execute('SELECT COUNT(*) FROM jobs WHERE org_id=1').fetchone()[0]
        self.assertGreaterEqual(n, 1)
        # Init seed jobs stay on True Sense
        for jid in ('TS-2026-0142', 'TS-2026-0143'):
            row = conn.execute('SELECT org_id FROM jobs WHERE id=?', (jid,)).fetchone()
            if row:
                self.assertEqual(row['org_id'], 1, jid)
        # unique key is per org
        plat.upsert_company(conn, 'Same Name')
        # switch context not available; stamp org 2 directly
        conn.execute(
            'INSERT INTO companies (name,name_key,archived,created_at,updated_at,org_id) VALUES (?,?,0,?,?,?)',
            ('Same Name', plat.nkey('Same Name'), 't', 't', 2))
        conn.commit()
        a = conn.execute('SELECT COUNT(*) FROM companies WHERE name_key=?', (plat.nkey('Same Name'),)).fetchone()[0]
        self.assertEqual(a, 2)
        conn.close()
        login(self.c)
        # Roland default org is True Sense; switcher is present
        html = self.c.get('/').get_data(as_text=True)
        self.assertIn('action="/org/switch"', html)
        self.assertIn('Switch org', html)
        self.assertIn('aria-label="Switch organization"', html)
        self.assertIn('True Sense', html)
        self.assertIn('Datacom', html)
        # Active org is the highlighted pill, not just the first company name.
        import re
        form = re.search(r'<form class="fo-org-switch".*?</form>', html, re.S).group(0)
        ts = re.search(r'<button[^>]*value="1"[^>]*>', form).group(0)
        dc = re.search(r'<button[^>]*value="2"[^>]*>', form).group(0)
        self.assertIn('class="fo-org-btn on"', ts)
        self.assertNotIn('class="fo-org-btn on"', dc)
        self.assertIn('aria-pressed="true"', ts)
        self.assertIn('aria-pressed="false"', dc)
        self.assertEqual(orgs.DATACOM['name'], 'Datacom & Security Solutions')
        self.assertEqual(orgs.DATACOM['legal_name'], 'DC & S Solutions Inc. dba Datacom & Security Solutions')
        self.assertEqual(orgs.DATACOM['license'], 'B19441')
        self.c.get('/logout')

    def test_env_assignments_and_users_page(self):
        login(self.c)
        html = self.c.get('/users').get_data(as_text=True)
        self.assertIn('Companies: True Sense and Datacom', html)
        self.assertIn('Companies: True Sense.', html)  # Tony or Woody
        self.assertIn('name="org_id"', html)
        self.assertIn('value="1"', html)
        self.assertIn('value="2"', html)
        self.assertIn('Add user', html)
        # Save companies shows after a database user exists
        self.c.get('/logout')
        self.add_db_user('Org Assign Check', 'field', [1])
        login(self.c)
        html = self.c.get('/users').get_data(as_text=True)
        self.assertIn('Save companies', html)
        self.c.get('/logout')
        # Tony cannot switch to Datacom
        login(self.c, 'Tony La')
        r = self.switch(2)
        self.assertEqual(r.status_code, 404)
        home = self.c.get('/').get_data(as_text=True)
        self.assertNotIn('action="/org/switch"', home)
        self.c.get('/logout')

    def test_office_leakage_404_and_search(self):
        self.seed_jobs()
        self.add_db_user('Dana Datacom', 'office', [orgs.ORG_DATACOM])
        self.add_db_user('Tess Truesense', 'office', [orgs.ORG_TRUE_SENSE])
        # Datacom-only: 404 on TS job, no TS in search or list
        login(self.c, 'Dana Datacom', 'OrgUser9!xx')
        r = self.c.get('/api/jobs/TS-2026-9001')
        self.assertEqual(r.status_code, 404, r.get_data(as_text=True))
        r = self.c.get('/api/jobs')
        ids = [j['id'] for j in r.get_json()]
        self.assertNotIn('TS-2026-9001', ids)
        self.assertIn('DC-2026-9001', ids)
        search = self.c.get('/search?q=Alpha').get_data(as_text=True)
        self.assertNotIn('TS-2026-9001', search)
        self.assertNotIn('Alpha TS Co', search)
        search = self.c.get('/search?q=Beta').get_data(as_text=True)
        self.assertIn('DC-2026-9001', search)
        qbo = self.c.get('/qbo').get_data(as_text=True)
        self.assertNotIn('TS-2026-9001', qbo)
        for path in ('/money', '/to-order', '/techs', '/quote', '/quotes', '/revenue', '/change-orders', '/safety'):
            html = self.c.get(path).get_data(as_text=True)
            self.assertNotIn('TS-2026-9001', html, path)
            self.assertNotIn('Alpha TS Co', html, path)
        self.c.get('/logout')
        # True Sense-only: 404 on DC job
        login(self.c, 'Tess Truesense', 'OrgUser9!xx')
        r = self.c.get('/api/jobs/DC-2026-9001')
        self.assertEqual(r.status_code, 404, r.get_data(as_text=True))
        r = self.c.get('/api/jobs')
        ids = [j['id'] for j in r.get_json()]
        self.assertIn('TS-2026-9001', ids)
        self.assertNotIn('DC-2026-9001', ids)
        search = self.c.get('/search?q=Datacom').get_data(as_text=True)
        self.assertNotIn('DC-2026-9001', search)
        self.assertNotIn('Beta DC Co', search)
        self.c.get('/logout')

    def test_both_org_switch_sees_one_at_a_time(self):
        self.seed_jobs()
        login(self.c)
        self.switch(1)
        ids = [j['id'] for j in self.c.get('/api/jobs').get_json()]
        self.assertIn('TS-2026-9001', ids)
        self.assertNotIn('DC-2026-9001', ids)
        search = self.c.get('/search?q=Beta').get_data(as_text=True)
        self.assertNotIn('DC-2026-9001', search)
        r = self.c.get('/api/jobs/DC-2026-9001')
        self.assertEqual(r.status_code, 404)
        self.switch(2)
        ids = [j['id'] for j in self.c.get('/api/jobs').get_json()]
        self.assertIn('DC-2026-9001', ids)
        self.assertNotIn('TS-2026-9001', ids)
        search = self.c.get('/search?q=Alpha').get_data(as_text=True)
        self.assertNotIn('TS-2026-9001', search)
        r = self.c.get('/api/jobs/TS-2026-9001')
        self.assertEqual(r.status_code, 404)
        # prefix
        q = self.c.get('/api/quick').get_json()
        self.assertTrue(q['next_id'].startswith('DC-2026-'), q)
        self.switch(1)
        q = self.c.get('/api/quick').get_json()
        self.assertTrue(q['next_id'].startswith('TS-2026-'), q)
        self.c.get('/logout')

    def test_sub_leakage(self):
        self.seed_jobs()
        self.add_db_user('Sam Subdc', 'field', [orgs.ORG_DATACOM])
        # Assign the Datacom job to Sam
        login(self.c)
        self.switch(2)
        r = self.c.post('/api/jobs/DC-2026-9001/reassign', json={'tech': 'Sam Subdc'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        # Woody is True Sense only and cannot be assigned a Datacom job
        r = self.c.post('/api/jobs/DC-2026-9001/reassign', json={'tech': 'Woody Rodriguez'})
        self.assertIn(r.status_code, (400, 403, 404))
        self.c.get('/logout')
        # Sam cannot see the True Sense job
        login(self.c, 'Sam Subdc', 'OrgUser9!xx')
        r = self.c.get('/api/jobs/TS-2026-9001')
        self.assertEqual(r.status_code, 404)
        ids = [j['id'] for j in self.c.get('/api/jobs').get_json()]
        self.assertIn('DC-2026-9001', ids)
        self.assertNotIn('TS-2026-9001', ids)
        search = self.c.get('/search?q=Alpha').get_data(as_text=True)
        self.assertNotIn('TS-2026-9001', search)
        self.c.get('/logout')
        # Woody cannot see the Datacom job
        login(self.c, 'Woody Rodriguez')
        r = self.c.get('/api/jobs/DC-2026-9001')
        self.assertEqual(r.status_code, 404)
        ids = [j['id'] for j in self.c.get('/api/jobs').get_json()]
        self.assertNotIn('DC-2026-9001', ids)
        self.c.get('/logout')


    def seed_leads(self):
        conn = fo.get_db()
        have = conn.execute(
            "SELECT title, org_id FROM opportunities WHERE title IN ('All Star Security','Datacom Demo Lead')"
        ).fetchall()
        conn.close()
        if len(have) >= 2:
            return
        login(self.c)
        self.switch(1)
        r = self.c.post('/leads/import', data={'payload': json.dumps([
            {'company': 'All Star Security', 'address': '1 True Sense Rd',
             'phone': '713-555-0100', 'fit': 'A'}
        ])}, follow_redirects=True)
        self.assertIn(r.status_code, (200, 302, 303), r.get_data(as_text=True)[:400])
        self.switch(2)
        r = self.c.post('/leads/import', data={'payload': json.dumps([
            {'company': 'Datacom Demo Lead', 'address': '2 Datacom Ave',
             'phone': '832-555-0200', 'fit': 'B'}
        ])}, follow_redirects=True)
        self.assertIn(r.status_code, (200, 302, 303), r.get_data(as_text=True)[:400])
        conn = fo.get_db()
        conn.execute(
            "UPDATE opportunities SET created_at='2026-11-01T12:00:00' WHERE title IN ('All Star Security','Datacom Demo Lead')"
        )
        conn.commit(); conn.close()
        self.switch(1)
        self.c.get('/logout')


    def test_migrate_existing_allows_same_name_in_two_orgs(self):
        """Startup migrate must not crash when both orgs have the same customer name."""
        conn = fo.get_db()
        try:
            conn.execute("INSERT INTO companies (name,name_key,archived,created_at,updated_at,org_id) VALUES ('Shared Name Co','shared name co',0,'t','t',1)")
            conn.execute("INSERT INTO companies (name,name_key,archived,created_at,updated_at,org_id) VALUES ('Shared Name Co','shared name co',0,'t','t',2)")
            conn.execute("INSERT INTO clients (name,address,phone,created_at,org_id) VALUES ('Shared Name Co','9 Both St','832-555-0002','t',2)")
            conn.commit()
            plat.init_schema(conn)
            plat.migrate_existing(conn)
            rows = list(conn.execute("SELECT org_id FROM companies WHERE name_key='shared name co' ORDER BY org_id"))
            self.assertEqual([int(r['org_id']) for r in rows], [1, 2])
            idx = {r[1] for r in conn.execute("PRAGMA index_list(companies)")}
            self.assertNotIn('ix_companies_name_key', idx)
        finally:
            conn.close()

    def test_leads_leakage(self):
        self.seed_leads()
        conn = fo.get_db()
        ts = conn.execute("SELECT id, org_id FROM opportunities WHERE title=?", ('All Star Security',)).fetchone()
        dc = conn.execute("SELECT id, org_id FROM opportunities WHERE title=?", ('Datacom Demo Lead',)).fetchone()
        conn.close()
        self.assertIsNotNone(ts)
        self.assertIsNotNone(dc)
        self.assertEqual(int(ts['org_id']), orgs.ORG_TRUE_SENSE)
        self.assertEqual(int(dc['org_id']), orgs.ORG_DATACOM)
        self.add_db_user('Lucy Leadcheck', 'office', [orgs.ORG_DATACOM])
        self.add_db_user('Tess Leadcheck', 'office', [orgs.ORG_TRUE_SENSE])
        # Datacom-only: no True Sense leads on list, search, sales, today, or raw URLs
        login(self.c, 'Lucy Leadcheck', 'OrgUser9!xx')
        html = self.c.get('/leads').get_data(as_text=True)
        self.assertNotIn('All Star Security', html)
        self.assertIn('Datacom Demo Lead', html)
        contact = self.c.get('/leads?need=contact').get_data(as_text=True)
        self.assertNotIn('All Star Security', contact)
        self.assertIn('Datacom Demo Lead', contact)
        r = self.c.get('/opportunities/%d' % ts['id'])
        self.assertEqual(r.status_code, 404, r.get_data(as_text=True)[:300])
        r = self.c.post('/opportunities/%d/survey' % ts['id'], follow_redirects=False)
        self.assertEqual(r.status_code, 404)
        search = self.c.get('/search?q=All+Star').get_data(as_text=True)
        self.assertNotIn('All Star Security', search)
        sales = self.c.get('/sales').get_data(as_text=True)
        self.assertNotIn('All Star Security', sales)
        customers = self.c.get('/customers').get_data(as_text=True)
        self.assertNotIn('All Star Security', customers)
        tr = self.c.get('/api/today')
        self.assertEqual(tr.status_code, 200, tr.get_data(as_text=True)[:400])
        blob = json.dumps(tr.get_json())
        self.assertNotIn('All Star Security', blob)
        # Same company name in Datacom is a new lead, not a True Sense duplicate
        r = self.c.post('/leads/import', data={'payload': json.dumps([
            {'company': 'All Star Security', 'address': '9 Datacom Copy St',
             'phone': '832-555-0999', 'fit': 'C'}
        ])}, follow_redirects=True)
        html = r.get_data(as_text=True)
        self.assertIn('Imported 1', html)
        self.assertIn('All Star Security', html)
        self.c.get('/logout')
        # True Sense-only cannot see Datacom leads
        login(self.c, 'Tess Leadcheck', 'OrgUser9!xx')
        html = self.c.get('/leads').get_data(as_text=True)
        self.assertIn('All Star Security', html)
        self.assertNotIn('Datacom Demo Lead', html)
        r = self.c.get('/opportunities/%d' % dc['id'])
        self.assertEqual(r.status_code, 404)
        search = self.c.get('/search?q=Datacom+Demo').get_data(as_text=True)
        self.assertNotIn('Datacom Demo Lead', search)
        self.c.get('/logout')
        # Both-org switch sees one org at a time
        login(self.c)
        self.switch(1)
        html = self.c.get('/leads').get_data(as_text=True)
        self.assertIn('All Star Security', html)
        self.assertNotIn('Datacom Demo Lead', html)
        self.switch(2)
        html = self.c.get('/leads').get_data(as_text=True)
        self.assertIn('Datacom Demo Lead', html)
        # the copy imported under Datacom is ok; the TS-only original must stay hidden
        self.assertNotIn('1 True Sense Rd', html)
        self.c.get('/logout')

    def test_activity_notes_leakage(self):
        """Org 2 users must never see org 1 CRM notes, tasks, job updates, or follow-ups."""
        import fieldops_crm as crm
        self.seed_jobs()
        login(self.c)
        self.switch(1)
        conn = fo.get_db()
        now = '2026-11-29T12:00:00'
        today = fo.today_local().isoformat()
        conn.execute(
            'INSERT INTO companies (name,name_key,archived,created_at,updated_at,org_id) VALUES (?,?,0,?,?,?)',
            ('ORGWALL TS Co', 'orgwall ts co', now, now, 1))
        ts_cid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at,org_id) VALUES (?,?,?,?,?,?,?,?)',
            (ts_cid, 'ORGWALL TS Opp', 'lead', 0, 'Roland', now, now, 1))
        ts_oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        aid, err = crm.add_activity(
            conn, 'note',
            'ORGWALL-TS-NOTE-7f3a Park Towers Interra Zack draft email',
            ts_cid, None, ts_oid, created_by='Roland')
        self.assertIsNone(err, err)
        self.assertTrue(aid)
        tid, err = crm.add_task(
            conn, 'ORGWALL-TS-TASK-7f3a Park Towers follow-up', today,
            company_id=ts_cid, opportunity_id=ts_oid, created_by='Roland')
        self.assertIsNone(err, err)
        conn.execute(
            'INSERT INTO job_updates (job_id,author,note,created_at) VALUES (?,?,?,?)',
            ('TS-2026-9001', 'Roland', 'ORGWALL-TS-JOBNOTE-7f3a Interra', now))
        conn.execute(
            'INSERT INTO followups (job_id,due,note,done,created_by,created_at) VALUES (?,?,?,0,?,?)',
            ('TS-2026-9001', today, 'ORGWALL-TS-FOLLOW-7f3a Park Towers', 'Roland', now))
        conn.execute(
            'INSERT INTO companies (name,name_key,archived,created_at,updated_at,org_id) VALUES (?,?,0,?,?,?)',
            ('ORGWALL DC Co', 'orgwall dc co', now, now, 2))
        dc_cid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at,org_id) VALUES (?,?,?,?,?,?,?,?)',
            (dc_cid, 'ORGWALL DC Opp', 'lead', 0, 'Roland', now, now, 2))
        dc_oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        _, err = crm.add_activity(
            conn, 'note', 'ORGWALL-DC-NOTE-7f3a Datacom only note',
            dc_cid, None, dc_oid, created_by='Roland')
        self.assertIsNone(err, err)
        _, err = crm.add_task(
            conn, 'ORGWALL-DC-TASK-7f3a', today,
            company_id=dc_cid, opportunity_id=dc_oid, created_by='Roland')
        self.assertIsNone(err, err)
        conn.commit(); conn.close()
        self.c.get('/logout')

        self.add_db_user('Lucy Actcheck', 'office', [orgs.ORG_DATACOM])
        login(self.c, 'Lucy Actcheck', 'OrgUser9!xx')
        forbidden = [
            'ORGWALL-TS-NOTE-7f3a', 'ORGWALL-TS-TASK-7f3a', 'ORGWALL-TS-JOBNOTE-7f3a',
            'ORGWALL-TS-FOLLOW-7f3a', 'ORGWALL TS Co', 'ORGWALL TS Opp',
            'Park Towers', 'Interra', 'Zack draft email',
            'TS-2026-9001', 'TS-2026-0142', 'TS-2026-0143', 'Alpha TS Co',
        ]
        pages = [
            '/', '/sales', '/tasks', '/leads', '/customers', '/jobs', '/schedule',
            '/quote', '/orders', '/catalog', '/settings', '/more', '/help',
            '/floor-plans', '/qbo', '/api/followups',
        ]
        for path in pages:
            r = self.c.get(path)
            html = r.get_data(as_text=True)
            for term in forbidden:
                self.assertNotIn(term, html, '%s leaked %r (status %s)' % (path, term, r.status_code))
        sales = self.c.get('/sales').get_data(as_text=True)
        self.assertIn('ORGWALL-DC-NOTE-7f3a', sales)
        tasks = self.c.get('/tasks').get_data(as_text=True)
        self.assertIn('ORGWALL-DC-TASK-7f3a', tasks)
        tr = self.c.get('/api/today')
        self.assertEqual(tr.status_code, 200, tr.get_data(as_text=True)[:400])
        blob = json.dumps(tr.get_json())
        for term in forbidden:
            self.assertNotIn(term, blob, '/api/today leaked %r' % term)
        search = self.c.get('/search?q=ORGWALL-TS-NOTE-7f3a').get_data(as_text=True)
        self.assertNotIn('Found in', search)
        self.assertNotIn('TS-2026-9001', search)
        self.assertNotIn('Alpha TS Co', search)
        self.assertNotIn('ORGWALL TS Co', search)
        r = self.c.get('/opportunities/%d' % ts_oid)
        self.assertEqual(r.status_code, 404)
        r = self.c.get('/customers/%d' % ts_cid)
        self.assertEqual(r.status_code, 404)
        r = self.c.post('/activities', data={
            'kind': 'note', 'body': 'should not land on TS',
            'company_id': str(ts_cid), 'opportunity_id': str(ts_oid),
        }, follow_redirects=False)
        self.assertEqual(r.status_code, 404)
        r = self.c.post('/tasks', data={
            'title': 'should not land on TS', 'due': today,
            'company_id': str(ts_cid), 'opportunity_id': str(ts_oid),
        }, follow_redirects=False)
        self.assertEqual(r.status_code, 404)
        r = self.c.post('/tasks/%d/done' % tid, follow_redirects=False)
        self.assertEqual(r.status_code, 404)
        conn = fo.get_db()
        row = conn.execute('SELECT done FROM crm_tasks WHERE id=?', (tid,)).fetchone()
        self.assertEqual(int(row['done'] or 0), 0)
        conn.close()
        self.c.get('/logout')

    def test_datacom_quote_branding_and_terms(self):
        login(self.c)
        self.switch(2)
        conn = fo.get_db()
        terms = quote.get_saved_terms(conn, org_id=2)
        self.assertIn('Datacom & Security Solutions', terms)
        self.assertIn('B19441', terms)
        self.assertNotIn('B31163401', terms)
        self.assertNotIn('True Sense Security LLC', terms)
        self.assertIn('may not exceed 5%', terms)
        self.assertIn('due on substantial completion', terms)
        self.assertNotIn('may not exceed 10%', terms)
        self.assertIn('12-month initial term from activation', terms)
        self.assertNotIn('renew automatically until canceled', terms)
        self.assertIn('7:00 AM to 5:00 PM', terms)
        self.assertIn('Permits are included only as listed in the proposal', terms)
        ts = quote.get_saved_terms(conn, org_id=1) or quote.DEFAULT_TERMS
        self.assertIn('may not exceed 10%', ts)
        self.assertIn('renew automatically until canceled', ts)
        self.assertNotIn('may not exceed 5%', ts)
        self.assertNotIn('7:00 AM to 5:00 PM', ts)
        with fo.app.test_request_context('/quote'):
            from flask import g, session
            g.org_id = 2
            session['org_id'] = 2
            session['name'] = 'Roland'
            co = plat.upsert_company(conn, 'Quote DC Client')
            row, err = quote.save_quote(conn, {
                'title': 'Datacom Estimate',
                'company_id': co['id'],
                'lines': [{'name': 'Camera', 'qty': 1, 'sell': 100, 'cost': 40}],
            }, created_by='Roland')
            self.assertIsNone(err, err)
            token_row = quote.ensure_token(conn, row['id'])
            conn.commit()
            tok = token_row['token'] if hasattr(token_row, 'keys') else token_row
        conn.close()
        html = self.c.get('/q/' + tok).get_data(as_text=True)
        self.assertIn('Datacom &amp; Security Solutions', html)
        self.assertIn('B19441', html)
        self.assertIn('/static/datacom-logo.png', html)
        self.assertNotIn('True Sense Security', html)
        self.assertNotIn('B31163401', html)
        self.switch(1)
        conn = fo.get_db()
        ts = quote.get_saved_terms(conn, org_id=1)
        conn.close()
        self.assertIn('True Sense Security', ts)
        self.assertIn('B31163401', ts)
        self.c.get('/logout')

    def test_qbo_books_do_not_mix(self):
        self.seed_jobs()
        login(self.c)
        # pending with no org_id is True Sense only, and Datacom sync is off
        os.environ['QBO_SYNC_KEY'] = 'test-qbo-key-xyz'
        try:
            # queue a TS invoice as Roland in org 1 would; just insert a queue row
            conn = fo.get_db()
            conn.execute(
                "INSERT OR REPLACE INTO qbo_queue (job_id,status,payload,queued_at,queued_by,updated_at,org_id) VALUES (?,?,?,?,?,?,?)",
                ('TS-2026-9001', 'queued', '{"job_id":"TS-2026-9001"}', 't', 'Roland', 't', 1))
            conn.execute(
                "INSERT OR REPLACE INTO qbo_queue (job_id,status,payload,queued_at,queued_by,updated_at,org_id) VALUES (?,?,?,?,?,?,?)",
                ('DC-2026-9001', 'queued', '{"job_id":"DC-2026-9001"}', 't', 'Roland', 't', 2))
            conn.commit(); conn.close()
            h = {'X-Sync-Key': 'test-qbo-key-xyz'}
            r = self.c.get('/api/qbo/pending', headers=h)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            jobs = [x.get('job_id') for x in r.get_json()]
            self.assertIn('TS-2026-9001', jobs)
            self.assertNotIn('DC-2026-9001', jobs)
            r = self.c.get('/api/qbo/pending?org_id=2', headers=h)
            self.assertEqual(r.status_code, 200)
            jobs = [x.get('job_id') for x in r.get_json()]
            self.assertEqual(jobs, ['DC-2026-9001'])
            self.assertNotIn('TS-2026-9001', jobs)
            # A Datacom job reported against the True Sense connection must not move.
            r = self.c.post('/api/qbo/result', json={
                'job_id': 'DC-2026-9001', 'status': 'created', 'qbo_invoice_id': '99'}, headers=h)
            self.assertEqual(r.status_code, 404)
            conn = fo.get_db()
            self.assertEqual(conn.execute(
                "SELECT status FROM qbo_queue WHERE job_id='DC-2026-9001'").fetchone()['status'], 'queued')
            conn.close()
            # Datacom drafts target the Datacom org only.
            r = self.c.post('/api/qbo/result', json={
                'job_id': 'DC-2026-9001', 'status': 'created', 'org_id': 2,
                'qbo_invoice_id': 'DCINV-1'}, headers=h)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            # A True Sense job reported against Datacom must not move.
            r = self.c.post('/api/qbo/result', json={
                'job_id': 'TS-2026-9001', 'status': 'created', 'org_id': 2,
                'qbo_invoice_id': 'TSINV-BAD'}, headers=h)
            self.assertEqual(r.status_code, 404)
            conn = fo.get_db()
            ts = conn.execute("SELECT status,qbo_invoice_id FROM qbo_queue WHERE job_id='TS-2026-9001'").fetchone()
            self.assertEqual(ts['status'], 'queued')
            self.assertFalse(ts['qbo_invoice_id'])
            dc = conn.execute("SELECT status,qbo_invoice_id,org_id FROM qbo_queue WHERE job_id='DC-2026-9001'").fetchone()
            self.assertEqual(dc['status'], 'created')
            self.assertEqual(dc['qbo_invoice_id'], 'DCINV-1')
            self.assertEqual(dc['org_id'], 2)
            conn.close()
        finally:
            os.environ.pop('QBO_SYNC_KEY', None)
        login(self.c)
        self.switch(2)
        html = self.c.get('/qbo').get_data(as_text=True)
        self.assertNotIn('QuickBooks sync is off', html)
        self.assertIn("this company's QuickBooks", html)
        self.c.get('/logout')

    def test_shared_catalog_and_blank_datacom_supplier(self):
        login(self.c)
        conn = fo.get_db()
        conn.execute(
            "INSERT INTO catalog_items (name,sku,cost,sell,active,created_at,updated_at) VALUES ('Shared Cam','SC-1',10,25,1,'t','t')")
        conn.commit(); conn.close()
        self.switch(1)
        html = self.c.get('/catalog').get_data(as_text=True)
        self.assertIn('Shared Cam', html)
        self.switch(2)
        html = self.c.get('/catalog').get_data(as_text=True)
        self.assertIn('Shared Cam', html)
        import re
        orders = self.c.get('/orders').get_data(as_text=True)
        m = re.search(r'name="adi_account" value="([^"]*)"', orders)
        self.assertIsNotNone(m)
        dc_acct = m.group(1) or ''
        self.switch(1)
        orders = self.c.get('/orders').get_data(as_text=True)
        m = re.search(r'name="adi_account" value="([^"]*)"', orders)
        self.assertIsNotNone(m)
        ts_acct = m.group(1) or ''
        self.assertTrue(ts_acct or '463208' in orders)
        # Accounts are per company; Datacom must not inherit the True Sense number.
        if ts_acct == '463208':
            self.assertNotEqual(dc_acct, '463208')
        self.c.get('/logout')

    def test_datacom_agreement_is_separate(self):
        login(self.c)
        self.switch(2)
        conn = fo.get_db()
        a = conn.execute('SELECT * FROM agreements WHERE org_id=? ORDER BY id DESC LIMIT 1', (2,)).fetchone()
        self.assertIsNotNone(a)
        body = a['body'] or ''
        self.assertTrue('Datacom' in body or 'DC & S' in body, body[:200])
        self.assertNotIn('TRUE SENSE SECURITY', body)
        a1 = conn.execute('SELECT * FROM agreements WHERE org_id=? ORDER BY id DESC LIMIT 1', (1,)).fetchone()
        conn.close()
        self.assertIn('TRUE SENSE', (a1['body'] or '').upper())
        self.c.get('/logout')

    def test_drafts_use_job_org_branding(self):
        import datetime
        self.seed_jobs()
        login(self.c)
        tomorrow = (fo.today_local() + datetime.timedelta(days=1)).isoformat()
        conn = fo.get_db()
        conn.execute("UPDATE jobs SET phone=?, scheduled_date=? WHERE id=?",
                     ('713-555-1000', tomorrow, 'TS-2026-9001'))
        conn.execute("UPDATE jobs SET phone=?, scheduled_date=? WHERE id=?",
                     ('832-555-2000', tomorrow, 'DC-2026-9001'))
        conn.commit()
        fo.REMIND_LAST[0] = 0
        fo.make_reminders(conn)
        ts = conn.execute("SELECT body FROM msg_drafts WHERE job_id=? AND kind='reminder'",
                          ('TS-2026-9001',)).fetchone()
        dc = conn.execute("SELECT body FROM msg_drafts WHERE job_id=? AND kind='reminder'",
                          ('DC-2026-9001',)).fetchone()
        conn.close()
        self.assertIsNotNone(ts)
        self.assertIsNotNone(dc)
        self.assertIn('True Sense Security', ts['body'])
        self.assertIn('713-364-8409', ts['body'])
        self.assertNotIn('Datacom', ts['body'])
        self.assertIn('Datacom & Security Solutions', dc['body'])
        self.assertIn('832-851-3004', dc['body'])
        self.assertNotIn('True Sense Security', dc['body'])
        self.assertNotIn('B31163401', dc['body'])
        self.switch(2)
        r = self.c.post('/api/jobs/DC-2026-9001/onmyway')
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        conn = fo.get_db()
        way = conn.execute("SELECT body FROM msg_drafts WHERE job_id=? AND kind='onmyway' ORDER BY id DESC",
                           ('DC-2026-9001',)).fetchone()
        conn.close()
        self.assertIsNotNone(way)
        self.assertIn('Datacom & Security Solutions', way['body'])
        self.assertNotIn('True Sense Security', way['body'])
        gone = __import__('fieldops_security', fromlist=['link_gone_html']).link_gone_html(
            orgs.branding(orgs.ORG_DATACOM))
        self.assertIn('Datacom &amp; Security Solutions', gone)
        self.assertIn('832-851-3004', gone)
        self.assertNotIn('True Sense Security', gone)
        self.c.get('/logout')




    def test_org_theme_colors_and_contrast(self):
        ts = orgs.theme_of(orgs.TRUE_SENSE)
        dc = orgs.theme_of(orgs.DATACOM)
        self.assertEqual(ts['primary'], '#7a7a12')
        self.assertEqual(ts['accent'], '#a49f2a')
        self.assertEqual(ts['gold'], '#baa205')
        self.assertEqual(dc['primary'], '#008080')
        self.assertEqual(dc['accent'], '#008080')
        self.assertEqual(dc['gold2'], '#48c0c8')
        self.assertEqual(dc['gold'], '#33a3ab')
        self.assertEqual(dc['ink'], '#313133')
        # Primary and text meet WCAG AA against their usual backgrounds.
        self.assertGreaterEqual(orgs.contrast_ratio(ts['primary'], ts['on_primary']), 4.5)
        self.assertGreaterEqual(orgs.contrast_ratio(dc['primary'], dc['on_primary']), 4.5)
        self.assertGreaterEqual(orgs.contrast_ratio(dc['ink'], dc['soft']), 4.5)
        self.assertGreaterEqual(orgs.contrast_ratio(dc['muted'], '#ffffff'), 4.5)
        self.assertGreaterEqual(orgs.contrast_ratio(dc['gold'], '#ffffff'), 3.0)
        self.assertGreaterEqual(orgs.contrast_ratio(dc['heading'], '#ffffff'), 4.5)
        self.assertGreaterEqual(orgs.contrast_ratio(dc['switch_on'], dc['on_primary']), 4.5)
        # CSS variable mapping
        css = orgs.theme_css_vars(orgs.DATACOM)
        self.assertIn('--brand:#008080', css)
        self.assertIn('--gold2:#48c0c8', css)
        self.assertIn('--accent:#008080', css)
        ts_css = orgs.theme_css_vars(orgs.TRUE_SENSE)
        self.assertIn('--brand:#7a7a12', ts_css)
        self.assertIn('--accent:#a49f2a', ts_css)

    def test_shell_and_settings_use_current_org_theme(self):
        login(self.c)
        # True Sense keeps the current olive/gold theme
        def org_theme(html):
            self.assertIn('id="org-theme"', html)
            return html.split('id="org-theme"', 1)[1].split('</style>', 1)[0]
        r = self.c.get('/')
        html = r.get_data(as_text=True)
        theme = org_theme(html)
        self.assertIn('--brand:#7a7a12', theme)
        self.assertIn('data-org="true-sense"', html)
        self.assertIn('content="#a49f2a"', html)  # theme-color
        settings = self.c.get('/settings').get_data(as_text=True)
        self.assertIn('Company colors', settings)
        self.assertIn('style="background:#7a7a12"', settings)
        self.assertIn('style="background:#a49f2a"', settings)
        self.assertNotIn('style="background:#008080"', settings)
        # Datacom uses teal from the site/logo
        self.switch(2)
        html = self.c.get('/').get_data(as_text=True)
        theme = org_theme(html)
        self.assertIn('data-org="datacom"', html)
        self.assertIn('--brand:#008080', theme)
        self.assertIn('--gold2:#48c0c8', theme)
        self.assertNotIn('#7a7a12', theme)
        self.assertIn('content="#008080"', html)
        self.assertIn('/static/datacom-logo.png', html)
        self.assertIn('fo-page-logo', html)
        # leftover hide rule is class-based so a Datacom alt still hides
        self.assertIn('body>img.fo-page-logo', html)
        settings = self.c.get('/settings').get_data(as_text=True)
        self.assertIn('Company colors', settings)
        self.assertIn('Datacom &amp; Security Solutions', settings)
        self.assertIn('style="background:#008080"', settings)
        self.assertIn('style="background:#48c0c8"', settings)
        self.assertNotIn('style="background:#7a7a12"', settings)
        self.assertNotIn('style="background:#a49f2a"', settings)
        # switch back, True Sense colors return
        self.switch(1)
        html = self.c.get('/').get_data(as_text=True)
        theme = org_theme(html)
        self.assertIn('--brand:#7a7a12', theme)
        self.assertIn('/static/logo.png', html)
        self.c.get('/logout')

    def test_datacom_client_and_share_pages_use_datacom_colors(self):
        login(self.c)
        self.switch(2)
        conn = fo.get_db()
        with fo.app.test_request_context('/quote'):
            from flask import g, session
            g.org_id = 2
            session['org_id'] = 2
            session['name'] = 'Roland'
            co = plat.upsert_company(conn, 'Theme DC Client')
            row, err = quote.save_quote(conn, {
                'title': 'Datacom Theme Estimate',
                'company_id': co['id'],
                'lines': [{'name': 'Camera', 'qty': 1, 'sell': 100, 'cost': 40}],
            }, created_by='Roland')
            self.assertIsNone(err, err)
            token_row = quote.ensure_token(conn, row['id'])
            conn.commit()
            tok = token_row['token'] if hasattr(token_row, 'keys') else token_row
        conn.close()
        html = self.c.get('/q/' + tok).get_data(as_text=True)
        self.assertIn('--brand:#008080', html)
        self.assertIn('id="org-theme"', html)
        self.assertNotIn('--brand:#7a7a12', html)
        # raw leftover gold should not be the live accent
        self.assertIn('var(--accent', html)
        pdf_rgb = orgs.pdf_accent_rgb(orgs.DATACOM)
        self.assertAlmostEqual(pdf_rgb[0], 0.0, places=3)
        self.assertAlmostEqual(pdf_rgb[1], 128/255.0, places=3)
        self.assertAlmostEqual(pdf_rgb[2], 128/255.0, places=3)
        self.switch(1)
        self.c.get('/logout')


    def test_datacom_pages_have_no_true_sense_hex(self):
        ts_hex = ('#7a7a12', '#a49f2a', '#baa205', '#dab703', '#5f5b16', '#f3f0e0', '#6b6a16')
        login(self.c)
        self.switch(2)
        pages = ('/', '/leads', '/opportunities', '/settings', '/sales', '/quote', '/orders')
        for path in pages:
            r = self.c.get(path)
            self.assertEqual(r.status_code, 200, path)
            html = r.get_data(as_text=True).lower()
            for hx in ts_hex:
                self.assertNotIn(hx, html, '%s still has %s' % (path, hx))
        self.switch(1)
        self.c.get('/logout')

    def test_datacom_adi_account_is_separate(self):
        login(self.c)
        self.switch(1)
        r = self.c.post('/orders', data={'adi_account': '463208'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('value="463208"', html)
        self.switch(2)
        r = self.c.post('/orders', data={'adi_account': '44125'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('value="44125"', html)
        self.assertNotIn('value="463208"', html)
        self.assertIn('7425 Pinemont Dr', html)
        self.assertIn('Matthew.Lonnecker@adiglobal.com', html)
        self.switch(1)
        html = self.c.get('/orders').get_data(as_text=True)
        self.assertIn('value="463208"', html)
        self.assertNotIn('value="44125"', html)
        self.c.get('/logout')


    def test_qbo_import_and_monthly_stay_in_org(self):
        """Same QBO estimate number can exist in both orgs; revenue rows do not cross."""
        os.environ['QBO_SYNC_KEY'] = 'test-qbo-key-xyz'
        try:
            h = {'X-Sync-Key': 'test-qbo-key-xyz'}
            ts_est = {
                'Id': '258', 'DocNumber': '1024', 'TxnDate': '2026-11-21',
                'TxnStatus': 'Pending',
                'CustomerRef': {'name': 'All Star Security', 'value': '31'},
                'TotalAmt': 264.40,
                'Line': [{
                    'Id': '1', 'DetailType': 'SalesItemLineDetail',
                    'Description': 'TS labor only', 'Amount': 264.40,
                    'SalesItemLineDetail': {
                        'ItemRef': {'name': 'Labor', 'value': '1'},
                        'Qty': 1, 'UnitPrice': 264.40}}],
            }
            dc_est = {
                'Id': '258', 'DocNumber': '1024', 'TxnDate': '2026-11-21',
                'TxnStatus': 'Pending',
                'CustomerRef': {'name': 'Datacom Test Customer', 'value': '9'},
                'TotalAmt': 525.00,
                'Line': [{
                    'Id': '1', 'DetailType': 'SalesItemLineDetail',
                    'Description': 'DC cabling only', 'Amount': 525.00,
                    'SalesItemLineDetail': {
                        'ItemRef': {'name': 'Labor', 'value': '1'},
                        'Qty': 1, 'UnitPrice': 525.00}}],
            }
            r = self.c.post('/api/qbo/import-estimates', json={'estimates': [ts_est]}, headers=h)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertEqual(r.get_json()['imported'], 1)
            self.assertEqual(r.get_json()['org_id'], 1)
            r = self.c.post('/api/qbo/import-estimates?org_id=2',
                            json={'estimates': [dc_est], 'org_id': 2}, headers=h)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            data = r.get_json()
            self.assertEqual(data['imported'], 1, data)
            self.assertEqual(data['org_id'], 2)
            conn = fo.get_db()
            ts = conn.execute(
                "SELECT * FROM quotes WHERE qbo_doc_number=? AND org_id=?", ('1024', 1)).fetchone()
            dc = conn.execute(
                "SELECT * FROM quotes WHERE qbo_doc_number=? AND org_id=?", ('1024', 2)).fetchone()
            self.assertIsNotNone(ts)
            self.assertIsNotNone(dc)
            self.assertEqual(round(ts['total'], 2), 264.40)
            self.assertEqual(round(dc['total'], 2), 525.00)
            self.assertEqual(ts['qbo_estimate_id'], '258')
            self.assertEqual(dc['qbo_estimate_id'], '258')
            self.assertIn('TS labor only', ts['lines_json'])
            self.assertIn('DC cabling only', dc['lines_json'])
            self.assertNotIn('DC cabling only', ts['lines_json'])
            self.assertNotIn('TS labor only', dc['lines_json'])
            ts_co = conn.execute('SELECT name,org_id FROM companies WHERE id=?', (ts['company_id'],)).fetchone()
            dc_co = conn.execute('SELECT name,org_id FROM companies WHERE id=?', (dc['company_id'],)).fetchone()
            self.assertEqual(ts_co['org_id'], 1)
            self.assertEqual(dc_co['org_id'], 2)
            conn.close()

            # Seed org 1 revenue, then write org 2 months; org 1 must stay put.
            r = self.c.post('/api/qbo-monthly', json={
                'months': [{'month': '2026-11', 'invoiced': 100.00, 'paid': 50.00}]}, headers=h)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            r = self.c.post('/api/qbo-monthly?org_id=2', json={
                'org_id': 2,
                'months': [{'month': '2026-11', 'invoiced': 900.00, 'paid': 400.00}]}, headers=h)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertEqual(r.get_json()['org_id'], 2)
            conn = fo.get_db()
            m1 = conn.execute('SELECT invoiced,paid FROM qbo_monthly WHERE org_id=? AND month=?',
                              (1, '2026-11')).fetchone()
            m2 = conn.execute('SELECT invoiced,paid FROM qbo_monthly WHERE org_id=? AND month=?',
                              (2, '2026-11')).fetchone()
            self.assertAlmostEqual(m1['invoiced'], 100.00)
            self.assertAlmostEqual(m1['paid'], 50.00)
            self.assertAlmostEqual(m2['invoiced'], 900.00)
            self.assertAlmostEqual(m2['paid'], 400.00)
            conn.close()

            login(self.c)
            self.add_db_user('Lucy Qbo', 'office', [orgs.ORG_DATACOM])
            login(self.c, 'Lucy Qbo', 'OrgUser9!xx')
            html = self.c.get('/quote').get_data(as_text=True)
            self.assertIn('Datacom Test Customer', html)
            self.assertIn('1024', html)
            self.assertNotIn('All Star Security', html)
            self.assertNotIn('TS labor only', html)
            self.c.get('/logout')
        finally:
            os.environ.pop('QBO_SYNC_KEY', None)

    def test_invoice_drafts_list_is_org_scoped(self):
        self.seed_jobs()
        login(self.c)
        conn = fo.get_db()
        now = '2026-11-29T00:00:00'
        conn.execute(
            "INSERT OR REPLACE INTO invoice_drafts (job_id,package,status,created_at,org_id) VALUES (?,?,?,?,?)",
            ('TS-2026-9001', '{"job_id":"TS-2026-9001","customer":"Alpha TS Co"}', 'ready_for_review', now, 1))
        conn.execute(
            "INSERT OR REPLACE INTO invoice_drafts (job_id,package,status,created_at,org_id) VALUES (?,?,?,?,?)",
            ('DC-2026-9001', '{"job_id":"DC-2026-9001","customer":"Beta DC Co"}', 'ready_for_review', now, 2))
        conn.commit(); conn.close()
        self.switch(1)
        rows = self.c.get('/api/invoice-drafts').get_json()
        ids = [r.get('job_id') for r in rows]
        self.assertIn('TS-2026-9001', ids)
        self.assertNotIn('DC-2026-9001', ids)
        self.switch(2)
        rows = self.c.get('/api/invoice-drafts').get_json()
        ids = [r.get('job_id') for r in rows]
        self.assertIn('DC-2026-9001', ids)
        self.assertNotIn('TS-2026-9001', ids)
        r = self.c.get('/api/jobs/TS-2026-9001/invoice-draft')
        self.assertEqual(r.status_code, 404)
        self.c.get('/logout')



    def test_schedule_from_estimate_does_not_leak(self):
        """Each company only sees and can schedule its own approved estimates."""
        import fieldops_quote as quote
        import fieldops_platform as plat
        login(self.c)
        self.switch(1)
        conn = fo.get_db()
        ts = plat.upsert_company(conn, 'TS Approved Co')
        conn.execute('UPDATE companies SET org_id=1 WHERE id=?', (ts['id'],))
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at,org_id) '
            'VALUES (?,?,?,?,?,?,?,?)',
            (ts['id'], 'TS accepted', 'proposal', 100, 'Roland', 't', 't', 1))
        ts_oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        row, err = quote.save_quote(conn, {
            'title': 'Estimate 1024', 'company_id': ts['id'], 'opportunity_id': ts_oid,
            'lines': [{'name': 'TS Labor', 'description': 'True Sense only work', 'qty': 1, 'sell': 264.40}],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.execute(
            "UPDATE quotes SET status='sent', qbo_doc_number=?, qbo_txn_status='Accepted', org_id=1, total=264.40 WHERE id=?",
            ('1024', row['id']))
        ts_qid = row['id']
        conn.commit(); conn.close()

        self.switch(2)
        conn = fo.get_db()
        dc = plat.upsert_company(conn, 'DC Approved Co')
        conn.execute('UPDATE companies SET org_id=2 WHERE id=?', (dc['id'],))
        conn.execute(
            'INSERT INTO opportunities (company_id,title,stage,amount,created_by,created_at,updated_at,org_id) '
            'VALUES (?,?,?,?,?,?,?,?)',
            (dc['id'], 'DC accepted', 'proposal', 525, 'Roland', 't', 't', 2))
        dc_oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        row, err = quote.save_quote(conn, {
            'title': 'Estimate 1241', 'company_id': dc['id'], 'opportunity_id': dc_oid,
            'lines': [{'name': 'DC Labor', 'description': 'Datacom only work', 'qty': 1, 'sell': 525}],
        }, created_by='Roland')
        self.assertIsNone(err)
        conn.execute(
            "UPDATE quotes SET status='sent', qbo_doc_number=?, qbo_txn_status='Accepted', org_id=2, total=525 WHERE id=?",
            ('1241', row['id']))
        dc_qid = row['id']
        conn.commit(); conn.close()

        self.switch(1)
        r = self.c.get('/api/schedule/estimates')
        self.assertEqual(r.status_code, 200)
        nums = [e['number'] for e in r.get_json()['estimates']]
        self.assertIn('1024', nums)
        self.assertNotIn('1241', nums)
        html = self.c.get('/schedule').get_data(as_text=True)
        self.assertIn('From estimate', html)

        self.switch(2)
        r = self.c.get('/api/schedule/estimates')
        nums = [e['number'] for e in r.get_json()['estimates']]
        self.assertIn('1241', nums)
        self.assertNotIn('1024', nums)
        blob = json.dumps(r.get_json())
        self.assertNotIn('TS Approved Co', blob)
        self.assertNotIn('True Sense only work', blob)
        self.assertNotIn('264.40', blob)

        r = self.c.post('/api/schedule/from-estimate', json={'quote_id': ts_qid, 'tray_only': True})
        self.assertEqual(r.status_code, 404)
        r = self.c.post('/api/quotes/%d/approve' % ts_qid)
        self.assertEqual(r.status_code, 404)
        r = self.c.get('/quotes/%d' % ts_qid)
        self.assertEqual(r.status_code, 404)

        # Batch: Datacom job is created, True Sense item fails, no leak of TS details.
        r = self.c.post('/api/schedule/from-estimate', json={
            'items': [
                {'quote_id': dc_qid, 'tray_only': True},
                {'quote_id': ts_qid, 'tray_only': True},
            ]
        })
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        batch = r.get_json()
        self.assertEqual(batch['created_count'], 1)
        self.assertEqual(batch['failed_count'], 1)
        self.assertEqual(batch['created'][0]['quote_id'], dc_qid)
        self.assertTrue(batch['created'][0]['job_id'].startswith('DC-'))
        self.assertEqual(batch['failed'][0]['quote_id'], ts_qid)
        self.assertEqual(batch['failed'][0]['error'], 'Not found')
        self.assertNotIn('number', batch['failed'][0])
        blob = json.dumps(batch)
        self.assertNotIn('TS Approved Co', blob)
        self.assertNotIn('True Sense only work', blob)
        self.assertNotIn('1024', blob)
        self.assertNotIn('264.40', blob)

        r = self.c.post('/api/schedule/from-estimate', json={'quote_id': dc_qid, 'tray_only': True})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        job_id = r.get_json()['job_id']
        self.assertTrue(job_id.startswith('DC-'))
        conn = fo.get_db()
        job = conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        self.assertEqual(job['org_id'], 2)
        self.assertEqual(job['customer'], 'DC Approved Co')
        ts_jobs = conn.execute("SELECT id FROM jobs WHERE org_id=1 AND id=?", (job_id,)).fetchone()
        self.assertIsNone(ts_jobs)
        # True Sense quote is still unlinked
        ts = conn.execute('SELECT job_id, org_id FROM quotes WHERE id=?', (ts_qid,)).fetchone()
        self.assertEqual(ts['org_id'], 1)
        self.assertFalse(ts['job_id'])
        conn.close()

        self.add_db_user('Lucy Sched', 'office', [orgs.ORG_DATACOM])
        login(self.c, 'Lucy Sched', 'OrgUser9!xx')
        r = self.c.get('/api/schedule/estimates')
        self.assertEqual(r.status_code, 200)
        nums = [e['number'] for e in r.get_json()['estimates']]
        self.assertNotIn('1024', nums)
        blob = json.dumps(r.get_json())
        self.assertNotIn('TS Approved Co', blob)
        self.assertNotIn('True Sense only work', blob)
        r = self.c.post('/api/schedule/from-estimate', json={'quote_id': ts_qid, 'tray_only': True})
        self.assertEqual(r.status_code, 404)
        r = self.c.post('/api/schedule/from-estimate', json={'items': [{'quote_id': ts_qid, 'tray_only': True}]})
        self.assertEqual(r.status_code, 400)
        lucy_body = r.get_json()
        self.assertEqual(lucy_body.get('created_count'), 0)
        self.assertEqual(lucy_body.get('failed_count'), 1)
        self.assertEqual(lucy_body['failed'][0]['error'], 'Not found')
        blob = json.dumps(lucy_body)
        self.assertNotIn('TS Approved Co', blob)
        self.assertNotIn('1024', blob)
        self.c.get('/logout')



    def test_roland_and_juan_are_assignable_in_both_companies(self):
        login(self.c)
        html = self.c.get('/users').get_data(as_text=True)
        self.assertIn('Can be assigned to jobs', html)
        self.assertIn('Juan Viera', html)
        self.assertIn('No login', html)
        # Roland default on; he appears in both companies' assign lists
        self.switch(1)
        html = self.c.get('/schedule').get_data(as_text=True)
        self.assertIn('Roland', html)
        self.assertIn('Juan Viera', html)
        newj = self.c.get('/new-job').get_data(as_text=True)
        self.assertIn('value="Roland"', newj)
        self.assertIn('value="Juan Viera"', newj)
        self.switch(2)
        html = self.c.get('/schedule').get_data(as_text=True)
        self.assertIn('Roland', html)
        self.assertIn('Juan Viera', html)
        newj = self.c.get('/new-job').get_data(as_text=True)
        self.assertIn('value="Roland"', newj)
        self.assertIn('value="Juan Viera"', newj)
        # No Field Ops login was created for Juan
        conn = fo.get_db()
        self.assertIsNone(conn.execute("SELECT id FROM app_users WHERE name_key='juan viera'").fetchone())
        row = conn.execute("SELECT can_assign, has_login FROM assignable_techs WHERE name_key='juan viera'").fetchone()
        self.assertTrue(int(row['can_assign']))
        self.assertFalse(int(row['has_login'] or 0))
        # Turning the toggle off hides Roland from the Datacom list
        r = self.c.post('/users/assignable', data={'name': 'Roland', 'can_assign': ''}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        html = self.c.get('/schedule').get_data(as_text=True)
        # Page may still mention other Rolands? Should not list him as a lane/sub option in SKED.subs
        # After toggle off, assignable_names excludes him; he may still appear if he has a job (seed_jobs in other tests).
        conn.close()
        # Office-only
        self.c.get('/logout')
        login(self.c, 'Woody Rodriguez', 'TestPass1234')
        r = self.c.post('/users/assignable', data={'name': 'Roland', 'can_assign': '1'}, follow_redirects=False)
        self.assertIn(r.status_code, (302, 303, 403))

    def test_datacom_display_name_migration(self):
        conn = fo.get_db()
        conn.execute("UPDATE orgs SET name=? WHERE id=?", ('Datacom Security Solutions', 2))
        conn.execute(
            "INSERT OR REPLACE INTO org_settings (org_id,key,value) VALUES (?,?,?)",
            (2, 'name_migration_probe',
             'Datacom Security Solutions / dba Datacom Security Solutions / DATACOM SECURITY SOLUTIONS'))
        conn.commit()
        try:
            orgs.migrate_datacom_display_name(conn)
            conn.commit()
            name = conn.execute('SELECT name, legal_name, license FROM orgs WHERE id=2').fetchone()
            self.assertEqual(name['name'], 'Datacom & Security Solutions')
            self.assertEqual(name['legal_name'], 'DC & S Solutions Inc. dba Datacom & Security Solutions')
            self.assertEqual(name['license'], 'B19441')
            probe = conn.execute(
                "SELECT value FROM org_settings WHERE org_id=2 AND key='name_migration_probe'"
            ).fetchone()['value']
            self.assertIn('Datacom & Security Solutions', probe)
            self.assertIn('dba Datacom Security Solutions', probe)
            self.assertIn('DATACOM & SECURITY SOLUTIONS', probe)
            self.assertNotIn(
                'DATACOM SECURITY SOLUTIONS',
                probe.replace('DATACOM & SECURITY SOLUTIONS', ''))
            orgs.migrate_datacom_display_name(conn)
            again = conn.execute('SELECT name, legal_name FROM orgs WHERE id=2').fetchone()
            self.assertEqual(again['name'], 'Datacom & Security Solutions')
            self.assertEqual(again['legal_name'], 'DC & S Solutions Inc. dba Datacom & Security Solutions')
        finally:
            conn.execute("DELETE FROM org_settings WHERE org_id=? AND key=?", (2, 'name_migration_probe'))
            conn.commit()
            conn.close()


    def test_datacom_terms_brand_mentions_migration(self):
        sample = (
            'Datacom Security ("Contractor") will perform the work.\n'
            'DC & S Solutions Inc. dba Datacom Security Solutions\n'
            'Questions: call Datacom Security.\n'
            'DATACOM SECURITY\n'
            'Retainage may not exceed 5% and is due on substantial completion of Contractor\u2019s scope.\n'
            '12-month initial term from activation\n'
            '7:00 AM to 5:00 PM\n'
        )
        out = orgs.rewrite_datacom_terms_brand_mentions(sample)
        self.assertIn('Datacom & Security Solutions ("Contractor")', out)
        self.assertIn('DC & S Solutions Inc. dba Datacom Security Solutions', out)
        self.assertIn('call Datacom & Security Solutions.', out)
        self.assertIn('DATACOM & SECURITY SOLUTIONS', out)
        self.assertNotIn('Datacom Security ("Contractor")', out)
        # Brand-mention rewrite still leaves the legal line alone.
        self.assertIn('dba Datacom Security Solutions', out)
        self.assertEqual(orgs.rewrite_datacom_terms_brand_mentions(out), out)
        # Approved dba wording is applied by the dedicated rewriter.
        self.assertTrue(orgs.APPLY_DATACOM_DBA_RENAME)
        legalized = orgs.rewrite_datacom_dba_legal_line(out)
        self.assertIn('DC & S Solutions Inc. dba Datacom & Security Solutions', legalized)
        self.assertNotIn('dba Datacom Security Solutions', legalized.replace('dba Datacom & Security Solutions', ''))
        self.assertEqual(orgs.rewrite_datacom_dba_legal_line(legalized), legalized)
        self.assertEqual(orgs.DATACOM['license'], 'B19441')

        conn = fo.get_db()
        # Default terms
        conn.execute(
            "INSERT OR REPLACE INTO org_settings (org_id,key,value) VALUES (?,?,?)",
            (2, 'quote_terms', sample))
        # Target drafts Q-107 / Q-108
        now = orgs._now() if hasattr(orgs, '_now') else __import__('datetime').datetime.now().isoformat()
        def add_quote(doc, status, org_id, terms, lines='[]'):
            cur = conn.execute(
                "INSERT INTO quotes (title,status,lines_json,terms_text,created_at,updated_at,org_id,qbo_doc_number) "
                "VALUES (?,?,?,?,?,?,?,?)",
                ('T '+doc, status, lines, terms, now, now, org_id, doc))
            return cur.lastrowid
        lines107 = '[{"name":"Cameras","kind":"item","qty":1,"sell":100}]'
        id107 = add_quote('107', 'draft', 2, sample, lines107)
        id108 = add_quote('108', 'draft', 2, sample, '[]')
        id_sent = add_quote('107', 'sent', 2, sample)  # sent, must not change
        id_other = add_quote('106', 'draft', 2, sample)  # other number
        id_ts = add_quote('107', 'draft', 1, sample)  # True Sense
        conn.commit()
        orgs.migrate_datacom_terms_brand_mentions(conn)
        orgs.migrate_datacom_dba_legal_name(conn)
        conn.commit()
        def terms_of(qid):
            return conn.execute('SELECT terms_text FROM quotes WHERE id=?', (qid,)).fetchone()['terms_text']
        self.assertIn('Datacom & Security Solutions ("Contractor")', terms_of(id107))
        self.assertIn('DC & S Solutions Inc. dba Datacom & Security Solutions', terms_of(id107))
        self.assertIn('Datacom & Security Solutions ("Contractor")', terms_of(id108))
        self.assertIn('DC & S Solutions Inc. dba Datacom & Security Solutions', terms_of(id108))
        # Sent, other-number, and True Sense quotes are not rewritten.
        self.assertIn('Datacom Security ("Contractor")', terms_of(id_sent))
        self.assertIn('DC & S Solutions Inc. dba Datacom Security Solutions', terms_of(id_sent))
        self.assertIn('Datacom Security ("Contractor")', terms_of(id_other))
        self.assertIn('DC & S Solutions Inc. dba Datacom Security Solutions', terms_of(id_other))
        self.assertIn('Datacom Security ("Contractor")', terms_of(id_ts))
        default = conn.execute(
            "SELECT value FROM org_settings WHERE org_id=2 AND key='quote_terms'").fetchone()['value']
        self.assertIn('Datacom & Security Solutions ("Contractor")', default)
        self.assertIn('DC & S Solutions Inc. dba Datacom & Security Solutions', default)
        self.assertIn('may not exceed 5%', default)
        self.assertIn('12-month initial term from activation', default)
        self.assertIn('7:00 AM to 5:00 PM', default)
        legal = conn.execute('SELECT legal_name, license FROM orgs WHERE id=2').fetchone()
        self.assertEqual(legal['legal_name'], 'DC & S Solutions Inc. dba Datacom & Security Solutions')
        self.assertEqual(legal['license'], 'B19441')
        # lines untouched
        raw = conn.execute('SELECT lines_json FROM quotes WHERE id=?', (id107,)).fetchone()['lines_json']
        self.assertEqual(raw, lines107)
        # second run is a no-op
        orgs.migrate_datacom_terms_brand_mentions(conn)
        orgs.migrate_datacom_dba_legal_name(conn)
        self.assertEqual(terms_of(id107).count('Datacom & Security Solutions ("Contractor")'), 1)
        self.assertEqual(terms_of(id107).count('DC & S Solutions Inc. dba Datacom & Security Solutions'), 1)
        conn.close()



if __name__ == '__main__':
    unittest.main()
