#!/usr/bin/env python3
"""Office can correct the person name on a time entry; hours follow the new name."""
import os, sys, tempfile, io, contextlib, csv, sqlite3, re

T = tempfile.mkdtemp(prefix='timelog-edit-name-')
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


def seed_job(org, jid, typo, correct):
    c = db()
    cols = [x[1] for x in c.execute('pragma table_info(jobs)')]
    if not c.execute('SELECT id FROM jobs WHERE id=?', (jid,)).fetchone():
        c.execute(
            'INSERT INTO jobs (id,title,customer,address,status,tech,created_at,job_type,total_minutes) VALUES (?,?,?,?,?,?,?,?,?)',
            (jid, 'Name typo test', 'Timelog Name Co %d' % org, '1 Main', 'assigned', typo, '2026-11-01', 'Install', 0))
    if 'org_id' in cols:
        c.execute('UPDATE jobs SET org_id=? WHERE id=?', (org, jid))
    # Both names must show on /timesheets (techs_list uses job tech + assignees).
    if c.execute("SELECT name FROM sqlite_master WHERE name='job_assignees'").fetchone():
        for n in (typo, correct):
            c.execute(
                'INSERT OR IGNORE INTO job_assignees (job_id, name, name_key) VALUES (?,?,?)',
                (jid, n, fo.ckey(n)))
    c.commit(); c.close()


def login(cl, name='Roland', org=1):
    r = cl.post('/login', data={'name': name, 'password': 'TestPass1234'}, follow_redirects=False)
    assert r.status_code in (302, 303), r.status_code
    with cl.session_transaction() as s:
        s['name'] = name
        s['org_id'] = org


def timesheet_hours(html, name):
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


def job_hours(jid, sub):
    c = db()
    row = c.execute('SELECT minutes FROM job_hours WHERE job_id=? AND sub=?', (jid, sub)).fetchone()
    total = c.execute('SELECT total_minutes FROM jobs WHERE id=?', (jid,)).fetchone()['total_minutes']
    punch = c.execute('SELECT sub, minutes FROM time_punches WHERE job_id=? ORDER BY id DESC LIMIT 1', (jid,)).fetchone()
    c.close()
    return (row['minutes'] if row else 0), total, (dict(punch) if punch else None)


def run(org):
    jid = 'TL-NAME-%d' % org
    typo = 'Juan Vieta %d' % org
    correct = 'Juan Viera %d' % org
    seed_job(org, jid, typo, correct)
    cl = fo.app.test_client()
    login(cl, 'Roland', org)

    page = cl.get('/timelog')
    assert page.status_code == 200, page.status_code
    html = page.get_data(as_text=True)
    assert 'list="tl-people"' in html
    assert 'name="sub"' in html
    assert '\u2014' not in html

    r = cl.post('/timelog/add', data={
        'sub': typo, 'job_id': jid, 'in_at': IN_AT, 'out_at': OUT_AT,
        'note': 'Office entered typo name',
    }, follow_redirects=True)
    assert r.status_code == 200, r.status_code
    body = r.get_data(as_text=True)
    assert typo in body
    assert 'value="%s"' % typo in body, 'Edit form should be prefilled with the typo name'
    # Shares the Add datalist, not a second one
    assert body.count('id="tl-people"') == 1

    c = db()
    punch = c.execute('SELECT * FROM time_punches WHERE job_id=? AND sub=? ORDER BY id DESC LIMIT 1', (jid, typo)).fetchone()
    assert punch, 'punch not saved'
    pid = punch['id']
    assert punch['minutes'] == MINS, punch['minutes']
    typo_h, total, _ = job_hours(jid, typo)
    assert typo_h == MINS, typo_h
    assert total == MINS, total
    c.close()

    ts = cl.get('/timesheets?start=' + WEEK)
    assert ts.status_code == 200, ts.status_code
    th = ts.get_data(as_text=True)
    assert timesheet_hours(th, typo) == HOURS, 'typo should show hours before the edit'
    assert timesheet_hours(th, correct) in (None, 0.0)

    exp = cl.get('/timesheets/export?start=' + WEEK)
    assert exp.status_code == 200, exp.status_code
    csv_text = exp.get_data(as_text=True)
    typo_row = csv_row(csv_text, typo)
    assert typo_row and float(typo_row['hours']) == HOURS, typo_row
    assert csv_row(csv_text, correct) is None or float(csv_row(csv_text, correct)['hours']) == 0.0

    # Blank person keeps the typo name (and still requires a reason).
    keep = cl.post('/timelog/edit/%d' % pid, data={
        'sub': '', 'in_at': IN_AT, 'out_at': OUT_AT, 'note': 'Checking blank keeps the name', 'back': jid,
    }, follow_redirects=True)
    assert keep.status_code == 200, keep.status_code
    c = db()
    still = c.execute('SELECT sub FROM time_punches WHERE id=?', (pid,)).fetchone()
    c.close()
    assert still['sub'] == typo, still['sub']

    edited = cl.post('/timelog/edit/%d' % pid, data={
        'sub': correct, 'in_at': IN_AT, 'out_at': OUT_AT,
        'note': 'Fixed typo: Vieta to Viera', 'back': jid,
    }, follow_redirects=True)
    assert edited.status_code == 200, edited.status_code
    ehtml = edited.get_data(as_text=True)
    assert 'Saved. Hours updated.' in ehtml, ehtml[:400]
    assert correct in ehtml
    assert 'value="%s"' % correct in ehtml
    assert '\u2014' not in ehtml

    typo_h, total, punch = job_hours(jid, typo)
    correct_h, _, _ = job_hours(jid, correct)
    assert punch and punch['sub'] == correct, punch
    assert punch['minutes'] == MINS, punch
    assert typo_h == 0, typo_h
    assert correct_h == MINS, correct_h
    assert total == MINS, total

    ts2 = cl.get('/timesheets?start=' + WEEK)
    assert ts2.status_code == 200, ts2.status_code
    th2 = ts2.get_data(as_text=True)
    assert timesheet_hours(th2, correct) == HOURS, 'correct name missing hours: %s' % timesheet_hours(th2, correct)
    typo_after = timesheet_hours(th2, typo)
    assert typo_after in (None, 0.0), 'typo still has hours: %s' % typo_after

    exp2 = cl.get('/timesheets/export?start=' + WEEK)
    assert exp2.status_code == 200, exp2.status_code
    csv2 = exp2.get_data(as_text=True)
    right = csv_row(csv2, correct)
    assert right and float(right['hours']) == HOURS, right
    wrong = csv_row(csv2, typo)
    assert wrong is None or float(wrong['hours']) == 0.0, wrong
    print('org', org, 'ok punch', pid)


for org in (1, 2):
    run(org)
print('PASS')
