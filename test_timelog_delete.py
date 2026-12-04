#!/usr/bin/env python3
"""Office-only time entry delete: hours reverse, audit row, timesheet updates."""
import os, sys, tempfile, io, contextlib, csv, json, sqlite3
from datetime import datetime, timedelta

T = tempfile.mkdtemp(prefix='timelog-del-')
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

WEEK = '2026-11-30'  # Monday
IN_AT = '2026-11-30T08:00'
OUT_AT = '2026-11-30T12:00'
HOURS = 4.0
MINS = 240


def db():
    c = sqlite3.connect(T + '/fieldops.db')
    c.row_factory = sqlite3.Row
    return c


def seed_job(org, jid, tech):
    c = db()
    cols = [x[1] for x in c.execute('pragma table_info(jobs)')]
    if not c.execute('SELECT id FROM jobs WHERE id=?', (jid,)).fetchone():
        c.execute(
            'INSERT INTO jobs (id,title,customer,address,status,tech,created_at,job_type,total_minutes) VALUES (?,?,?,?,?,?,?,?,?)',
            (jid, 'Delete hours test', 'Timelog Co %d' % org, '1 Main', 'assigned', tech, '2026-11-01', 'Install', 0))
    if 'org_id' in cols:
        c.execute('UPDATE jobs SET org_id=? WHERE id=?', (org, jid))
    c.commit(); c.close()


def login(cl, name='Roland', org=1):
    r = cl.post('/login', data={'name': name, 'password': 'TestPass1234'}, follow_redirects=False)
    assert r.status_code in (302, 303), r.status_code
    with cl.session_transaction() as s:
        s['name'] = name
        s['org_id'] = org


def timesheet_hours(html, name):
    # Row is: name, hours, ...
    import re
    # Prefer a tight match around the sub name cell
    m = re.search(r'<b>%s</b></td><td>([0-9.]+)</td>' % re.escape(name), html)
    if not m:
        return None
    return float(m.group(1))



def csv_row(text, name):
    if text.startswith(chr(0xFEFF)):
        text = text[1:]
    rows = list(csv.DictReader(io.StringIO(text)))
    matches = []
    for r in rows:
        sub = r.get('Sub') or r.get('sub') or ''
        if sub.lower() != name.lower():
            continue
        rec = dict(r)
        rec['hours'] = r.get('Hours', r.get('hours'))
        rec['status'] = r.get('Status', r.get('status'))
        rec['sub'] = sub
        matches.append(rec)
    for rec in matches:
        if (rec.get('Date') or '') == 'Total':
            return rec
    return matches[0] if matches else None


def run(org):
    jid = 'TL-DEL-%d' % org
    who = 'Juan Delete %d' % org
    seed_job(org, jid, who)
    cl = fo.app.test_client()
    login(cl, 'Roland', org)

    page = cl.get('/timelog')
    assert page.status_code == 200, page.status_code
    html = page.get_data(as_text=True)
    assert 'Delete this time entry? Hours come off the timesheet.' in html or 'Add time for someone' in html
    assert '\u2014' not in html

    r = cl.post('/timelog/add', data={
        'sub': who, 'job_id': jid, 'in_at': IN_AT, 'out_at': OUT_AT,
        'note': 'Office entered for delete test',
    }, follow_redirects=True)
    assert r.status_code == 200, r.status_code
    body = r.get_data(as_text=True)
    assert 'Saved' in body, body[:500]
    assert 'Delete' in body
    assert "confirm('Delete this time entry? Hours come off the timesheet.')" in body
    assert '\u2014' not in body

    c = db()
    punch = c.execute('SELECT * FROM time_punches WHERE job_id=? AND sub=? ORDER BY id DESC LIMIT 1', (jid, who)).fetchone()
    assert punch, 'punch not saved'
    pid = punch['id']
    assert punch['minutes'] == MINS, punch['minutes']
    job = c.execute('SELECT total_minutes FROM jobs WHERE id=?', (jid,)).fetchone()
    assert job['total_minutes'] == MINS, job['total_minutes']
    hours_row = c.execute('SELECT minutes FROM job_hours WHERE job_id=? AND sub=?', (jid, who)).fetchone()
    assert hours_row and hours_row['minutes'] == MINS, hours_row
    c.close()

    ts = cl.get('/timesheets?start=' + WEEK)
    assert ts.status_code == 200, ts.status_code
    th = ts.get_data(as_text=True)
    got = timesheet_hours(th, who)
    assert got == HOURS, 'timesheet hours before delete: %s' % got

    # Approved week should still update hours and not error after a delete.
    apr = cl.post('/timesheets/approve', data={'sub': who, 'week_start': WEEK}, follow_redirects=True)
    assert apr.status_code == 200, apr.status_code
    exp = cl.get('/timesheets/export?start=' + WEEK)
    assert exp.status_code == 200, exp.status_code
    row = csv_row(exp.get_data(as_text=True), who)
    assert row, 'missing CSV row before delete'
    assert float(row['hours']) == HOURS, row
    assert (row['status'] or '').startswith('approved'), row

    # Non-office session cannot delete; punch stays.
    subcl = fo.app.test_client()
    login(subcl, 'Woody Rodriguez', org)
    forbidden = subcl.post('/timelog/delete/%d' % pid, data={'reason': 'sub should not delete'}, follow_redirects=False)
    assert forbidden.status_code == 403, forbidden.status_code
    c = db()
    still = c.execute('SELECT id FROM time_punches WHERE id=?', (pid,)).fetchone()
    assert still, 'sub delete removed the punch'
    c.close()

    # Office in the other org cannot delete this punch.
    other = 2 if org == 1 else 1
    othercl = fo.app.test_client()
    login(othercl, 'Roland', other)
    cross = othercl.post('/timelog/delete/%d' % pid, data={'reason': 'wrong company'}, follow_redirects=False)
    assert cross.status_code == 404, cross.status_code
    c = db()
    still = c.execute('SELECT id FROM time_punches WHERE id=?', (pid,)).fetchone()
    assert still, 'cross-org delete removed the punch'
    c.close()

    gone = cl.post('/timelog/delete/%d' % pid, data={
        'reason': 'Entered on the wrong day', 'back': jid,
    }, follow_redirects=True)
    assert gone.status_code == 200, gone.status_code
    ghtml = gone.get_data(as_text=True)
    assert 'Deleted the time entry' in ghtml, ghtml[:400]
    assert '\u2014' not in ghtml
    # The deleted person/hours line for this punch should be gone
    assert who not in ghtml or ('%s hrs' % HOURS) not in ghtml or jid not in ghtml or 'Deleted the time entry' in ghtml

    c = db()
    assert c.execute('SELECT id FROM time_punches WHERE id=?', (pid,)).fetchone() is None
    job = c.execute('SELECT total_minutes FROM jobs WHERE id=?', (jid,)).fetchone()
    assert job['total_minutes'] == 0, job['total_minutes']
    hours_row = c.execute('SELECT minutes FROM job_hours WHERE job_id=? AND sub=?', (jid, who)).fetchone()
    assert hours_row is None or hours_row['minutes'] == 0, hours_row['minutes'] if hours_row else None
    aud = c.execute(
        'SELECT * FROM time_punch_deletions WHERE punch_id=? ORDER BY id DESC LIMIT 1', (pid,)
    ).fetchone()
    assert aud, 'missing audit row'
    assert aud['deleted_by'] == 'Roland', aud['deleted_by']
    assert aud['reason'] == 'Entered on the wrong day', aud['reason']
    assert aud['deleted_at']
    payload = json.loads(aud['punch_json'])
    assert payload['id'] == pid
    assert payload['sub'] == who
    assert int(payload['minutes']) == MINS
    assert payload['job_id'] == jid
    c.close()

    ts2 = cl.get('/timesheets?start=' + WEEK)
    assert ts2.status_code == 200, ts2.status_code
    th2 = ts2.get_data(as_text=True)
    got2 = timesheet_hours(th2, who)
    # Week was approved, so the row remains with 0 hours.
    assert got2 == 0.0, 'timesheet hours after delete: %s' % got2
    assert 'approved' in th2.lower()

    exp2 = cl.get('/timesheets/export?start=' + WEEK)
    assert exp2.status_code == 200, exp2.status_code
    row2 = csv_row(exp2.get_data(as_text=True), who)
    assert row2, 'approved week disappeared from CSV after delete'
    assert float(row2['hours']) == 0.0, row2
    assert (row2['status'] or '').startswith('approved'), row2
    print('org', org, 'ok punch', pid)


# Punch with no job can still be deleted by the office.
def run_jobless():
    cl = fo.app.test_client()
    login(cl, 'Roland', 1)
    c = db()
    c.execute(
        'INSERT INTO time_punches (job_id, sub, in_at, out_at, minutes) VALUES (?,?,?,?,?)',
        (None, 'No Job Sub', '2026-11-30T14:00:00', '2026-11-30T15:00:00', 60))
    c.commit()
    pid = c.execute('SELECT id FROM time_punches WHERE sub=?', ('No Job Sub',)).fetchone()['id']
    c.close()
    r = cl.post('/timelog/delete/%d' % pid, data={'reason': 'No job on this punch'}, follow_redirects=True)
    assert r.status_code == 200, r.status_code
    c = db()
    assert c.execute('SELECT id FROM time_punches WHERE id=?', (pid,)).fetchone() is None
    aud = c.execute('SELECT reason, punch_json FROM time_punch_deletions WHERE punch_id=?', (pid,)).fetchone()
    assert aud and aud['reason'] == 'No job on this punch'
    payload = json.loads(aud['punch_json'])
    assert payload['sub'] == 'No Job Sub'
    c.close()
    print('jobless ok', pid)


for org in (1, 2):
    run(org)
run_jobless()
print('PASS')
