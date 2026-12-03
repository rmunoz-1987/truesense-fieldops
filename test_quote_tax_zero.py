import os, sys, tempfile, io, contextlib, re, sqlite3
T = tempfile.mkdtemp(prefix='taxzero-')
os.environ.update(DATA_DIR=T, DB_PATH=T + '/fieldops.db', UPLOAD_FOLDER=T + '/u', SECRET_KEY='t', ROLAND_PASSWORD='TestPass123', CSRF_STRICT='0', OFFICE_NAMES='Roland')
os.environ.pop('RENDER', None); os.makedirs(T + '/u', exist_ok=True)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
with contextlib.redirect_stdout(io.StringIO()):
    import fieldops_app as fo
from werkzeug.datastructures import MultiDict
from html.parser import HTMLParser

class FP(HTMLParser):
    def __init__(self):
        super().__init__(); self.f = []; self.inform = False; self.sel = None; self.ta = None
    def handle_starttag(self, t, a):
        a = dict(a)
        if t == 'form' and a.get('id') == 'quote-form': self.inform = True
        if not self.inform: return
        if t == 'input' and a.get('name'):
            ty = (a.get('type') or 'text').lower()
            if ty in ('checkbox', 'radio') and 'checked' not in a: return
            if ty in ('submit', 'button', 'file'): return
            self.f.append([a['name'], a.get('value') or ''])
        elif t == 'select' and a.get('name'): self.sel = [a['name'], None]
        elif t == 'option' and self.sel is not None:
            if self.sel[1] is None or 'selected' in a: self.sel[1] = a.get('value') or ''
        elif t == 'textarea' and a.get('name'): self.ta = [a['name'], '']
    def handle_endtag(self, t):
        if t == 'select' and self.sel: self.f.append([self.sel[0], self.sel[1] or '']); self.sel = None
        if t == 'textarea' and self.ta: self.f.append(self.ta); self.ta = None
        if t == 'form': self.inform = False
    def handle_data(self, d):
        if self.ta is not None: self.ta[1] += d

def rate_box(h):
    return re.search(r'name="tax_rate"[^>]*value="([^"]*)"', h).group(1)

def run(org):
    cl = fo.app.test_client()
    with cl.session_transaction() as s:
        s['name'] = 'Roland'; s['org_id'] = org
    cl.get('/quotes')
    c = sqlite3.connect(T + '/fieldops.db')
    cols = [x[1] for x in c.execute('pragma table_info(companies)')]
    if 'org_id' in cols:
        c.execute('insert into companies (name, name_key, org_id) values (?,?,?)', ('Tax Zero Co %d' % org, 'tax zero co %d' % org, org))
    else:
        c.execute('insert into companies (name) values (?)', ('Tax Zero Co %d' % org,))
    cid = c.execute('select max(id) from companies').fetchone()[0]; c.commit(); c.close()
    r = cl.post('/quotes/new', data=MultiDict([('title', 'Tax zero test %d' % org), ('company_id', str(cid)), ('line_kind', 'item'), ('line_name', 'Camera'), ('line_qty', '2'), ('line_sell', '100'), ('line_amount', '200'), ('line_taxable', '0')]), follow_redirects=False)
    print('new', r.status_code, [l for l in re.sub(r'<[^>]+>', '\n', r.get_data(as_text=True)).split('\n') if any(k in l.lower() for k in ('required','pick','need','error','choose'))][:5], (r.headers.get('Location') or '')[:60], re.sub(r'<[^>]+>', ' ', r.get_data(as_text=True))[:0] + str(re.findall(r'class="(?:msg|err|flash)[^"]*">([^<]+)', r.get_data(as_text=True))))
    loc = r.headers.get('Location') or ''
    m = re.search(r'/quotes/(\d+)', loc)
    if not m:
        c = sqlite3.connect(T + '/fieldops.db'); qid = c.execute('select max(id) from quotes').fetchone()[0]; c.close()
    else:
        qid = int(m.group(1))
    h = cl.get('/quotes/%d' % qid).get_data(as_text=True)
    p = FP(); p.feed(h); f = p.f
    for x in f:
        if x[0] == 'tax_rate': x[1] = '0'
    r = cl.post('/quotes/%d' % qid, data=MultiDict(f))
    assert r.status_code in (200, 302), r.status_code
    h = cl.get('/quotes/%d' % qid).get_data(as_text=True)
    v = rate_box(h)
    assert float(v) == 0.0, 'org %d reload shows %s' % (org, v)
    p = FP(); p.feed(h); cl.post('/quotes/%d' % qid, data=MultiDict(p.f))
    v2 = rate_box(cl.get('/quotes/%d' % qid).get_data(as_text=True))
    assert float(v2) == 0.0, 'org %d second save shows %s' % (org, v2)
    c = sqlite3.connect(T + '/fieldops.db'); db = c.execute('select qbo_tax_rate from quotes where id=?', (qid,)).fetchone()[0]; c.close()
    assert db == 0.0, db
    print('org', org, 'ok', v, v2, db)

for org in (1, 2):
    run(org)
print('PASS')
