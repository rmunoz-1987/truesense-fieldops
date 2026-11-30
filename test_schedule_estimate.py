"""Schedule a job from an approved estimate: picker, prefills, no send, org scope."""
import os, tempfile, unittest, shutil, sys, json

TMP = tempfile.mkdtemp(prefix='fo-schedest-test-')
os.environ['DATA_DIR'] = TMP
os.environ['DB_PATH'] = os.path.join(TMP, 'fieldops.db')
os.environ['UPLOAD_FOLDER'] = os.path.join(TMP, 'uploads')
os.environ['BACKUP_DIR'] = os.path.join(TMP, 'backups')
os.environ['ROLAND_PASSWORD'] = 'TestPass1234'
os.environ['OFFICE_NAMES'] = 'Roland'
os.environ['WOODY_RODRIGUEZ_PASSWORD'] = 'TestPass1234'
os.environ['SECRET_KEY'] = 'test-secret-local-only'
os.environ.pop('RENDER', None)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo
import fieldops_quote as quote
import fieldops_platform as plat
import fieldops_orgs as orgs


class ScheduleEstimateTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.c = fo.app.test_client()

    def login(self, name='Roland', pw='TestPass1234'):
        r = self.c.post('/login', data={'name': name, 'password': pw}, follow_redirects=False)
        self.assertIn(r.status_code, (302, 303), name)

    def switch(self, org_id, next_path='/'):
        return self.c.post('/org/switch', data={'org_id': org_id, 'next': next_path}, follow_redirects=False)

    def _make_quote(self, name, doc='2001', status='sent', qbo_status='', org_id=1, total=150,
                    description='Run new cable to the office', item='Cabling', qty=2, sell=75,
                    address='100 Main St, Houston, TX', phone='713-555-0100'):
        conn = fo.get_db()
        # current_org_id follows session; also stamp org_id on the rows.
        co = plat.upsert_company(conn, name, phone=phone, billing_address=address)
        if 'org_id' in {r[1] for r in conn.execute('PRAGMA table_info(companies)')}:
            conn.execute('UPDATE companies SET org_id=? WHERE id=?', (org_id, co['id']))
        site = plat.upsert_site(conn, co['id'], address=address)
        conn.execute(
            'INSERT INTO opportunities (company_id,site_id,title,stage,amount,created_by,created_at,updated_at,org_id) '
            'VALUES (?,?,?,?,?,?,?,?,?)',
            (co['id'], site['id'] if site else None, 'Job for %s' % name, 'proposal', total,
             'Roland', '2026-11-01T00:00:00', '2026-11-01T00:00:00', org_id))
        oid = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        row, err = quote.save_quote(conn, {
            'title': 'Estimate %s' % doc,
            'company_id': co['id'],
            'site_id': site['id'] if site else None,
            'opportunity_id': oid,
            'lines': [
                {'name': item, 'description': description, 'qty': qty, 'cost': 0, 'sell': sell},
                {'name': 'Trip Charge Fee', 'description': 'Service call dispatch', 'qty': 1, 'cost': 0, 'sell': 75},
            ],
        }, created_by='QBO import')
        self.assertIsNone(err, err)
        conn.execute(
            'UPDATE quotes SET status=?, qbo_doc_number=?, qbo_txn_status=?, qbo_estimate_id=?, '
            'sent_at=?, org_id=?, total=? WHERE id=?',
            (status, doc, qbo_status, 'e' + doc, '2026-11-02T00:00:00', org_id, float(qty) * sell + 75, row['id']))
        conn.commit()
        row = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        conn.close()
        return row

    def test_schedule_page_has_from_estimate_picker(self):
        self.login()
        html = self.c.get('/schedule').get_data(as_text=True)
        self.assertIn('From estimate', html)
        self.assertIn('id="sked-from-est"', html)
        self.assertIn('/api/schedule/estimates', html)
        self.assertIn('/api/schedule/from-estimate', html)
        self.c.get('/logout')
        self.login('Woody Rodriguez', 'TestPass1234')
        r = self.c.get('/schedule', follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))
        r = self.c.get('/api/schedule/estimates')
        self.assertEqual(r.status_code, 403)
        r = self.c.post('/api/schedule/from-estimate', json={'quote_id': 1})
        self.assertEqual(r.status_code, 403)

    def test_qbo_accepted_without_job_is_listed_and_fills_job(self):
        self.login()
        q = self._make_quote('Sinclair Cabling Co', doc='1241', qbo_status='Accepted', total=225)
        # a draft must not appear
        self._make_quote('Draft Only Co', doc='9999', status='draft', qbo_status='', total=10)
        r = self.c.get('/api/schedule/estimates')
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        nums = [e['number'] for e in data['estimates']]
        self.assertIn('1241', nums)
        self.assertNotIn('9999', nums)
        found = [e for e in data['estimates'] if e['number'] == '1241'][0]
        self.assertEqual(found['customer'], 'Sinclair Cabling Co')
        self.assertAlmostEqual(found['total'], 225)
        self.assertEqual(found['date'], '2026-11-02')
        self.assertIn('QuickBooks', found['label'])

        html = self.c.get('/quotes/%d' % q['id']).get_data(as_text=True)
        self.assertIn('Schedule this job', html)
        self.assertIn('/schedule?from_quote=%d' % q['id'], html)
        self.assertNotIn('Mark as Approved', html)  # already accepted in QBO

        # Create unscheduled job from the estimate
        r = self.c.post('/api/schedule/from-estimate', json={'quote_id': q['id'], 'tray_only': True})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        body = r.get_json()
        self.assertTrue(body['ok'])
        self.assertTrue(body['job_id'])
        self.assertFalse(body['scheduled'])
        jid = body['job_id']
        self.assertTrue(jid.startswith('TS-'))

        conn = fo.get_db()
        job = conn.execute('SELECT * FROM jobs WHERE id=?', (jid,)).fetchone()
        self.assertEqual(job['customer'], 'Sinclair Cabling Co')
        self.assertEqual(job['company_id'], q['company_id'])
        self.assertEqual(job['site_id'], q['site_id'])
        self.assertIn('100 Main St', job['address'] or '')
        self.assertEqual(job['phone'], '713-555-0100')
        self.assertIn('Cabling', job['scope'] or '')
        self.assertIn('Run new cable to the office', job['scope'] or '')
        self.assertIn('Trip Charge Fee', job['scope'] or '')
        self.assertNotIn('$', job['scope'] or '')
        self.assertNotIn('75', job['scope'] or '')
        mats = json.loads(job['materials_list'] or '[]')
        texts = ' '.join(m['text'] for m in mats)
        self.assertIn('Cabling', texts)
        self.assertIn('Run new cable to the office', texts)
        self.assertNotIn('$', texts)
        self.assertAlmostEqual(job['sale_amount'], 225)
        self.assertIn('1241', job['private_notes'] or '')
        self.assertIn('/quotes/%d' % q['id'], job['private_notes'] or '')
        self.assertIn('/opportunities/%d' % q['opportunity_id'], job['private_notes'] or '')
        qrow = conn.execute('SELECT * FROM quotes WHERE id=?', (q['id'],)).fetchone()
        self.assertEqual(qrow['job_id'], jid)
        opp = conn.execute('SELECT * FROM opportunities WHERE id=?', (q['opportunity_id'],)).fetchone()
        self.assertEqual(opp['stage'], 'won')
        self.assertEqual(opp['job_id'], jid)
        self.assertFalse(job['scheduled_date'])
        # No notice drafted or sent
        drafts = conn.execute('SELECT * FROM msg_drafts WHERE job_id=?', (jid,)).fetchall()
        self.assertEqual(list(drafts), [])
        conn.close()

        # Disappears from the waiting list; reuse does not create a second job
        r = self.c.get('/api/schedule/estimates')
        self.assertNotIn('1241', [e['number'] for e in r.get_json()['estimates']])
        r = self.c.post('/api/schedule/from-estimate', json={'quote_id': q['id'], 'tray_only': True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()['job_id'], jid)

        # Place on the board without a push/send
        day = fo.today_local().isoformat()
        r = self.c.post('/api/schedule/from-estimate', json={
            'quote_id': q['id'], 'day': day, 'start': '08:00', 'duration': '4',
            'sub': 'Woody Rodriguez', 'notify': False,
        })
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()['scheduled'])
        conn = fo.get_db()
        job = conn.execute('SELECT * FROM jobs WHERE id=?', (jid,)).fetchone()
        self.assertEqual(job['scheduled_date'], day)
        self.assertEqual(job['tech'], 'Woody Rodriguez')
        slot = conn.execute('SELECT * FROM job_slots WHERE job_id=?', (jid,)).fetchone()
        self.assertIsNotNone(slot)
        self.assertEqual(slot['start_time'], '08:00')
        self.assertEqual(slot['end_time'], '12:00')
        self.assertEqual(slot['sub'], 'Woody Rodriguez')
        self.assertEqual(conn.execute('SELECT COUNT(*) FROM msg_drafts WHERE job_id=?', (jid,)).fetchone()[0], 0)
        conn.close()

        # Sub cannot see sale prices on the job payload
        self.c.get('/logout')
        self.login('Woody Rodriguez', 'TestPass1234')
        r = self.c.get('/api/jobs')
        self.assertEqual(r.status_code, 200)
        jobs = r.get_json()
        found = [j for j in jobs if j.get('id') == jid]
        self.assertTrue(found, 'assigned sub should see the job')
        job = found[0]
        self.assertEqual(job['customer'], 'Sinclair Cabling Co')
        self.assertIn('Cabling', ' '.join(m.get('text') or '' for m in (job.get('materials_list') or [])))
        self.assertNotIn('sale_amount', job)
        self.assertNotIn('estimate_json', job)
        page = self.c.get('/').get_data(as_text=True)
        self.assertNotIn('$225', page)
        self.assertNotIn('$225.00', page)

    def test_office_can_mark_imported_estimate_approved(self):
        self.login()
        q = self._make_quote('Outside Yes Co', doc='1300', status='sent', qbo_status='Pending', total=225)
        html = self.c.get('/quotes/%d' % q['id']).get_data(as_text=True)
        self.assertIn('Mark as Approved', html)
        r = self.c.post('/quotes/%d' % q['id'], data={'action': 'mark_approved'}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('Marked as Approved', html)
        self.assertIn('Nothing was sent', html)
        self.assertIn('Schedule this job', html)
        conn = fo.get_db()
        row = conn.execute('SELECT * FROM quotes WHERE id=?', (q['id'],)).fetchone()
        self.assertEqual(row['status'], 'accepted')
        self.assertTrue(row['accepted_at'])
        self.assertFalse(row['job_id'])
        opp = conn.execute('SELECT * FROM opportunities WHERE id=?', (q['opportunity_id'],)).fetchone()
        self.assertEqual(opp['stage'], 'won')
        conn.close()
        r = self.c.get('/api/schedule/estimates')
        self.assertIn('1300', [e['number'] for e in r.get_json()['estimates']])
        # API approve is idempotent
        r = self.c.post('/api/quotes/%d/approve' % q['id'])
        self.assertEqual(r.status_code, 200)

    def test_unapproved_estimate_cannot_become_a_job(self):
        self.login()
        q = self._make_quote('Not Yet Co', doc='1400', status='sent', qbo_status='Pending', total=225)
        r = self.c.post('/api/schedule/from-estimate', json={'quote_id': q['id'], 'tray_only': True})
        self.assertEqual(r.status_code, 400)
        self.assertIn('not approved', (r.get_json() or {}).get('error', '').lower())
        conn = fo.get_db()
        self.assertIsNone(conn.execute('SELECT id FROM jobs WHERE title=?', ('Estimate 1400',)).fetchone())
        conn.close()


if __name__ == '__main__':
    unittest.main()
