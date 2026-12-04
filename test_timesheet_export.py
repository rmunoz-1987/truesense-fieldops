#!/usr/bin/env python3
"""Detailed sub-pay CSV: one row per shift, totals match /timesheets."""
import os, sys, tempfile, io, contextlib, csv, sqlite3, re

T = tempfile.mkdtemp(prefix='timesheet-export-')
os.environ.update(
    DATA_DIR=T, DB_PATH=T + '/fieldops.db', UPLOAD_FOLDER=T + '/u',
    SECRET_KEY='t', ROLAND_PASSWORD='TestPass1234', CSRF_STRICT='0',
    OFFICE_NAMES='Roland', WOODY_RODRIGUEZ_PASSWORD='TestPass1234',
)
os.environ.pop('RENDER', None)
os.makedirs(T + '/u', exist_ok=True)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
with contextlib.redirect_stdout(io.StringIO()):
    import fieldops_app as fo
    import fieldops_ops as ops

WEEK = '2026-11-30'


def db():
    c = sqlite3.connect(T + '/fieldops.db')
    c.row_factory = sqlite3.Row
    return c


def login(cl, name='Roland', org=1):
    r = cl.post('/login', data={'name': name, 'password': 'TestPass1234'}, follow_redirects=False)
    assert r.status_code in (302, 303), r.status_code
    with cl.session_transaction() as s:
        s['name'] = name
        s['org_id'] = org


def seed_job(org, jid, customer, title, techs):
    c = db()
    cols = [x[1] for x in c.execute('pragma table_info(jobs)')]
    if not c.execute('SELECT id FROM jobs WHERE id=?', (jid,)).fetchone():
        c.execute(
            'INSERT INTO jobs (id,title,customer,address,status,tech,created_at,job_type,total_minutes) VALUES (?,?,?,?,?,?,?,?,?)',
            (jid, title, customer, '1 Main', 'assigned', techs[0], '2026-11-01', 'Install', 0))
    if 'org_id' in cols:
        c.execute('UPDATE jobs SET org_id=? WHERE id=?', (org, jid))
    if c.execute("SELECT name FROM sqlite_master WHERE name='job_assignees'").fetchone():
        for n in techs:
            c.execute(
                'INSERT OR IGNORE INTO job_assignees (job_id, name, name_key) VALUES (?,?,?)',
                (jid, n, fo.ckey(n)))
    c.commit(); c.close()


def page_hours(html, name):
    m = re.search(r'<b>%s</b></td><td>([0-9.]+)</td>' % re.escape(name), html)
    return None if not m else float(m.group(1))


def parse_csv(resp):
    text = resp.get_data(as_text=True)
    if text.startswith('\ufeff'):
        text = text[1:]
    return text, list(csv.DictReader(io.StringIO(text)))


def rows_for(rows, name):
    return [r for r in rows if (r.get('Sub') or '') == name]


def add_punch(cl, sub, job_id, inn, out, note='Office entered'):
    data = {'sub': sub, 'job_id': job_id, 'in_at': inn, 'note': note}
    if out:
        data['out_at'] = out
        r = cl.post('/timelog/add', data=data, follow_redirects=True)
        assert r.status_code == 200, r.get_data(as_text=True)[:400]
        return
    # Open punch: insert directly (add form requires out).
    ia = fo.local_to_utc(inn)
    c = db()
    c.execute(
        'INSERT INTO time_punches (job_id,sub,in_at,out_at,minutes,edit_note,edited_by,edited_at) VALUES (?,?,?,?,?,?,?,?)',
        (job_id, sub, ia, None, 0, note, 'Roland', '2026-12-01T12:00:00'))
    c.commit(); c.close()


def run(org):
    slug = 'true-sense' if org == 1 else 'datacom'
    prefix = 'TS-EXP' if org == 1 else 'DC-EXP'
    job_a = '%s-%dA' % (prefix, org)
    job_b = '%s-%dB' % (prefix, org)
    other_job = 'OTHER-ORG-%d' % org
    typo = 'Ana Vieta %d' % org
    ana = 'Ana Viera %d' % org
    maya = 'Maya Export %d' % org
    ben = 'Ben Export %d' % org
    techs = [typo, ana, maya, ben]
    seed_job(org, job_a, 'Acme Plant %d' % org, 'Lobby cameras', techs)
    seed_job(org, job_b, 'River Club %d' % org, 'Gate readers', techs)
    # A job in the other org with the same Maya name, to prove org filtering.
    seed_job(2 if org == 1 else 1, other_job, 'Other Co %d' % org, 'Should not appear %d' % org, [maya])

    c = db()
    c.execute(
        "INSERT OR REPLACE INTO subs (key, company, rate_hourly, rate_flat, updated_at) VALUES (?,?,?,?,?)",
        (fo.ckey(maya), 'Maya LLC', 40, 0, '2026-11-01'))
    c.commit(); c.close()

    cl = fo.app.test_client()
    login(cl, 'Roland', org)

    # Typo name, then correct it (real edit path).
    add_punch(cl, typo, job_a, '2026-12-02T08:00', '2026-12-02T12:00', note='Wrong spelling')
    c = db()
    pid = c.execute('SELECT id FROM time_punches WHERE job_id=? AND sub=? ORDER BY id DESC LIMIT 1',
                    (job_a, typo)).fetchone()['id']
    c.close()
    ed = cl.post('/timelog/edit/%d' % pid, data={
        'sub': ana, 'in_at': '2026-12-02T08:00', 'out_at': '2026-12-02T12:00',
        'note': 'Fixed typo: Vieta to Viera', 'back': job_a,
    }, follow_redirects=True)
    assert ed.status_code == 200

    # Maya: overnight on job A, daytime on job B.
    add_punch(cl, maya, job_a, '2026-11-30T22:00', '2026-12-01T06:00', note='Night shift')
    add_punch(cl, maya, job_b, '2026-12-02T08:00', '2026-12-02T12:00')
    # Maya also punched on the other org's job; must not count here.
    other_cl = fo.app.test_client()
    login(other_cl, 'Roland', 2 if org == 1 else 1)
    add_punch(other_cl, maya, other_job, '2026-12-03T08:00', '2026-12-03T16:00', note='Other company')

    # Ben: closed shift plus an open punch.
    add_punch(cl, ben, job_b, '2026-12-03T09:00', '2026-12-03T13:00')
    add_punch(cl, ben, job_a, '2026-12-04T08:00', None, note='Still on site')

    apr = cl.post('/timesheets/approve', data={'sub': maya, 'week_start': WEEK}, follow_redirects=True)
    assert apr.status_code == 200

    page = cl.get('/timesheets?start=' + WEEK)
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert '\u2014' not in html
    ph_ana = page_hours(html, ana)
    ph_maya = page_hours(html, maya)
    ph_ben = page_hours(html, ben)
    assert ph_ana == 4.0, ph_ana
    assert ph_maya == 12.0, ph_maya  # 8 overnight + 4, not the 8 from the other org
    assert ph_ben == 4.0, ph_ben
    assert page_hours(html, typo) in (None, 0.0)

    r = cl.get('/timesheets/export?start=' + WEEK)
    assert r.status_code == 200
    assert 'text/csv' in r.content_type
    dispo = r.headers.get('Content-Disposition') or ''
    assert 'filename=sub-pay-%s-%s.csv' % (slug, WEEK) in dispo, dispo
    raw = r.get_data()
    assert raw.startswith(b'\xef\xbb\xbf') or r.get_data(as_text=True).startswith('\ufeff')
    text, rows = parse_csv(r)
    assert '\u2014' not in text
    header = list(csv.reader(io.StringIO(text)))[0]
    assert header == list(ops.SUB_PAY_CSV_COLUMNS), header

    # Typo name should not have a total (0 hours, no sheet).
    assert not rows_for(rows, typo)

    ana_rows = rows_for(rows, ana)
    assert len(ana_rows) == 2, ana_rows  # one shift + total
    shift, total = ana_rows[0], ana_rows[1]
    assert total['Date'] == 'Total'
    assert float(total['Hours']) == ph_ana == 4.0
    assert shift['Job ID'] == job_a
    assert shift['Customer'] == 'Acme Plant %d' % org
    assert shift['Job title'] == 'Lobby cameras'
    assert shift['In'] == '12/02/2026 08:00 AM'
    assert shift['Out'] == '12/02/2026 12:00 PM'
    assert float(shift['Hours']) == 4.0
    assert 'Vieta to Viera' in (shift['Note'] or '')

    maya_rows = rows_for(rows, maya)
    shifts = [x for x in maya_rows if x['Date'] != 'Total']
    total = [x for x in maya_rows if x['Date'] == 'Total'][0]
    assert len(shifts) == 2, shifts
    assert other_job not in text
    assert 'Should not appear %d' % org not in text
    night = [x for x in shifts if x['Job ID'] == job_a][0]
    day = [x for x in shifts if x['Job ID'] == job_b][0]
    assert night['In'] == '11/30/2026 10:00 PM', night['In']
    assert night['Out'] == '12/01/2026 06:00 AM', night['Out']
    assert night['Date'] == '11/30/2026'
    assert float(night['Hours']) == 8.0
    assert night['Customer'] == 'Acme Plant %d' % org
    assert day['In'] == '12/02/2026 08:00 AM'
    assert day['Out'] == '12/02/2026 12:00 PM'
    assert float(day['Hours']) == 4.0
    assert day['Customer'] == 'River Club %d' % org
    assert day['Job title'] == 'Gate readers'
    assert float(total['Hours']) == ph_maya == 12.0
    assert float(total['Hourly rate']) == 40
    assert float(total['Pay']) == 480.0  # 12 * 40
    assert total['Status'] == 'approved by Roland'

    ben_rows = rows_for(rows, ben)
    shifts = [x for x in ben_rows if x['Date'] != 'Total']
    total = [x for x in ben_rows if x['Date'] == 'Total'][0]
    assert len(shifts) == 2, shifts
    closed = [x for x in shifts if x['Out'] != 'Still clocked in'][0]
    opened = [x for x in shifts if x['Out'] == 'Still clocked in'][0]
    assert closed['Job ID'] == job_b
    assert closed['In'] == '12/03/2026 09:00 AM'
    assert closed['Out'] == '12/03/2026 01:00 PM'
    assert float(closed['Hours']) == 4.0
    assert opened['Job ID'] == job_a
    assert opened['In'] == '12/04/2026 08:00 AM'
    assert float(opened['Hours']) == 0.0
    assert float(total['Hours']) == ph_ben == 4.0
    assert total['Status'] == 'open'

    # Grouped by sub: all of one sub, including that sub's total, before the next.
    names_in_order = []
    for row in rows:
        n = row['Sub']
        if not names_in_order or names_in_order[-1] != n:
            names_in_order.append(n)
    for name in (ana, maya, ben):
        block = rows_for(rows, name)
        assert block, name
        assert block[-1]['Date'] == 'Total'
        assert all(x['Date'] != 'Total' for x in block[:-1])

    # Subs never see rates.
    subcl = fo.app.test_client()
    login(subcl, 'Woody Rodriguez', org)
    denied = subcl.get('/timesheets/export?start=' + WEEK, follow_redirects=False)
    assert denied.status_code in (302, 303, 403), denied.status_code
    print('org', org, 'ok')


for org in (1, 2):
    run(org)
print('PASS')
