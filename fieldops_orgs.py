"""Second operating company (Datacom) beside True Sense.

company_id already means a customer, so operating companies live in `orgs`
and `user_orgs`. A central guard sets the current org. Scoped fetch helpers
404 on the wrong org, and list helpers always filter by the current org.
Catalog, stock, and sub compliance stay shared. QBO books never mix.
"""
from __future__ import annotations

import os
import re
import sqlite3
from datetime import datetime

from flask import g, request, session, redirect, jsonify, has_request_context

ORG_TRUE_SENSE = 1
ORG_DATACOM = 2

TRUE_SENSE = {
    'id': ORG_TRUE_SENSE,
    'slug': 'true-sense',
    'short_name': 'True Sense',
    'name': 'True Sense Security',
    'legal_name': 'True Sense Security LLC',
    'license': 'B31163401',
    'phone': '713-364-8409',
    'email': 'info@truesensesecurity.com',
    'website': 'truesensesecurity.com',
    'address': '7341 Avenue E, Houston, TX 77011',
    'contact_line': '7341 Avenue E, Houston, TX 77011 · info@truesensesecurity.com · 713-364-8409',
    'logo_url': '/static/logo.png',
    'logo_pdf': 'logo-pdf.png',
    'job_prefix': 'TS',
    'qbo_sync': True,
    # Current Field Ops olive/gold palette (kept as-is).
    'theme': {
        'primary': '#7a7a12',
        'accent': '#a49f2a',
        'gold': '#baa205',
        'gold2': '#dab703',
        'ink': '#1d1f14',
        'muted': '#6b6d60',
        'line': '#ecece6',
        'soft': '#f7f6ef',
        'on_primary': '#ffffff',
        'heading': '#5f5b16',
        'chip': '#f3f0e0',
        'switch_on': '#6b6a16',
    },
}

# Pulled from https://www.datacomsecurity.com/ (footer legal line, license, contact).
DATACOM = {
    'id': ORG_DATACOM,
    'slug': 'datacom',
    'short_name': 'Datacom',
    'name': 'Datacom & Security Solutions',
    'legal_name': 'DC & S Solutions Inc. dba Datacom & Security Solutions',
    'license': 'B19441',
    'phone': '832-851-3004',
    'email': 'info@datacomsecurity.com',
    'website': 'datacomsecurity.com',
    'address': '10592 Fuqua St, #215 Houston, TX 77089',
    'contact_line': '10592 Fuqua St, #215 Houston, TX 77089 · info@datacomsecurity.com · 832-851-3004',
    'logo_url': '/static/datacom-logo.png',
    'logo_pdf': 'datacom-logo-pdf.png',
    'job_prefix': 'DC',
    'qbo_sync': True,
    # Colors from https://www.datacomsecurity.com/ Squarespace palette and
    # static/datacom-logo.png. Primary is the site accent (HSL 180,100%,25.1%
    # = #008080, 4.77:1 vs white). gold2 is the logo's dominant teal; gold is
    # that same hue darkened to 3.01:1 vs white for button gradients.
    'theme': {
        'primary': '#008080',
        'accent': '#008080',
        'gold': '#33a3ab',
        'gold2': '#48c0c8',
        'ink': '#313133',
        'muted': '#5a6e6e',
        'line': '#d5e4e4',
        'soft': '#eef5f5',
        'on_primary': '#ffffff',
        'heading': '#006666',
        'chip': '#e4f3f3',
        'switch_on': '#007a7a',
    },
}

ORG_SEED = (TRUE_SENSE, DATACOM)
ORG_BY_ID = {o['id']: o for o in ORG_SEED}

# Tables that belong to one operating company. Catalog, stock, and sub
# compliance docs are shared and are not listed here.
SCOPED_TABLES = (
    'jobs', 'companies', 'opportunities', 'quotes', 'equipment',
    'service_plans', 'service_tickets', 'invoice_drafts', 'qbo_queue',
    'qbo_monthly', 'qbo_drafts', 'agreements', 'change_orders',
    'clients', 'share_links', 'material_requests',
)

NOT_FOUND_HTML = (
    '<!DOCTYPE html><html><head><meta charset="UTF-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    '<title>Not found</title>'
    '<style>body{font-family:-apple-system,Arial,sans-serif;max-width:520px;'
    'margin:48px auto;padding:20px;color:#111;background:#f7f6ef}'
    'h1{font-size:1.6rem;margin:0 0 12px}p{line-height:1.45}'
    'a{color:#111;font-weight:700}</style></head>'
    '<body><h1>Not found</h1>'
    '<p>That record is not in this company.</p>'
    '<p><a href="/">Back</a></p></body></html>'
)

ENV_ORG_MAP = {
    'roland': (ORG_TRUE_SENSE, ORG_DATACOM),
    'tony la': (ORG_TRUE_SENSE,),
    'woody rodriguez': (ORG_TRUE_SENSE,),
}


def _now():
    return datetime.utcnow().isoformat()


def nkey(s):
    return ' '.join((s or '').split()).lower()


def _cols(conn, table):
    try:
        return {r[1] for r in conn.execute('PRAGMA table_info(%s)' % table)}
    except sqlite3.Error:
        return set()


def _add_col(conn, table, coldef):
    name = coldef.split()[0]
    if name in _cols(conn, table):
        return
    if table not in _tables(conn):
        return
    conn.execute('ALTER TABLE %s ADD COLUMN %s' % (table, coldef))


def _tables(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _indexes(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'")}



THEME_KEYS = (
    'primary', 'accent', 'gold', 'gold2', 'ink', 'muted', 'line', 'soft',
    'on_primary', 'heading', 'chip', 'switch_on',
)

# CSS custom properties used by the office shell, phone tab bar, buttons,
# client pages, share pages, and PDFs.
_THEME_CSS_MAP = (
    ('primary', '--brand'),
    ('gold', '--gold'),
    ('gold2', '--gold2'),
    ('accent', '--accent'),
    ('ink', '--ink'),
    ('muted', '--muted'),
    ('line', '--line'),
    ('soft', '--soft'),
    ('on_primary', '--on-brand'),
    ('heading', '--heading'),
    ('chip', '--chip'),
    ('switch_on', '--switch-on'),
)


def _hex_rgb(hx):
    h = (hx or '').strip().lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    if len(h) != 6 or any(c not in '0123456789abcdefABCDEF' for c in h):
        return (0, 0, 0)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def hex_to_pdf_rgb(hx):
    r, g, b = _hex_rgb(hx)
    return (r / 255.0, g / 255.0, b / 255.0)


def _rel_lum(hx):
    rgb = [c / 255.0 for c in _hex_rgb(hx)]
    def f(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (f(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a, b):
    """WCAG contrast ratio between two #hex colors."""
    l1, l2 = _rel_lum(a), _rel_lum(b)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def theme_of(brand=None, org_id=None):
    if brand is None:
        brand = branding(org_id)
    theme = dict((TRUE_SENSE.get('theme') or {}))
    theme.update((brand or {}).get('theme') or {})
    return theme


def theme_css_vars(brand=None, org_id=None):
    theme = theme_of(brand, org_id)
    parts = ['--card:#fff']
    for key, var in _THEME_CSS_MAP:
        val = theme.get(key)
        if val:
            parts.append('%s:%s' % (var, val))
    return ';'.join(parts) + ';'


def theme_style_tag(brand=None, org_id=None, root=':root'):
    return '<style id="org-theme">%s{%s}</style>' % (root, theme_css_vars(brand, org_id))


def pdf_accent_rgb(brand=None, org_id=None):
    theme = theme_of(brand, org_id)
    return hex_to_pdf_rgb(theme.get('primary') or '#a49f2a')


def branding(org_id=None):
    if org_id is None:
        org_id = current_org_id()
    data = ORG_BY_ID.get(int(org_id or 0)) or TRUE_SENSE
    out = dict(data)
    root = os.path.dirname(os.path.abspath(__file__))
    out['logo_pdf_path'] = os.path.join(root, 'static', out['logo_pdf'])
    out['theme'] = theme_of(out)
    return out


def org_id_of(row, default=None):
    """Org on the record itself, not the viewer's current company."""
    try:
        if row is not None and 'org_id' in row.keys() and row['org_id']:
            return int(row['org_id'])
    except Exception:
        pass
    if default is not None:
        return int(default)
    return current_org_id()


def branding_for_row(row, default=None):
    return branding(org_id_of(row, default))


def job_prefix(org_id=None):
    return branding(org_id)['job_prefix']


def next_job_id(conn, year=None, org_id=None):
    org_id = int(org_id or current_org_id())
    if year is None:
        year = datetime.utcnow().year
        try:
            import fieldops_app as fo
            year = fo.today_local().year
        except Exception:
            pass
    pre = '%s-%d-' % (job_prefix(org_id), int(year))
    top = 0
    sql = 'SELECT id FROM jobs WHERE id LIKE ?'
    args = [pre + '%']
    if 'org_id' in _cols(conn, 'jobs'):
        sql += ' AND org_id=?'
        args.append(org_id)
    for r in conn.execute(sql, args):
        try:
            top = max(top, int(str(r['id'])[len(pre):]))
        except (TypeError, ValueError):
            pass
    return pre + '%04d' % (top + 1)


def request_org_id(default=ORG_TRUE_SENSE):
    """For key-auth QBO APIs. Defaults to True Sense so the existing connector never sees Datacom books."""
    raw = None
    if _request_ready():
        raw = request.args.get('org_id')
        if raw is None and request.form:
            raw = request.form.get('org_id')
        if raw is None:
            try:
                js = request.get_json(silent=True) or {}
            except Exception:
                js = {}
            raw = js.get('org_id')
    try:
        oid = int(raw) if raw is not None and raw != '' else int(default)
    except (TypeError, ValueError):
        oid = int(default)
    if oid not in ORG_BY_ID:
        oid = int(default)
    return oid


def org_row(org_id):
    return ORG_BY_ID.get(int(org_id or 0))


def init_schema(conn):
    conn.execute(
        '''CREATE TABLE IF NOT EXISTS orgs (
            id INTEGER PRIMARY KEY,
            slug TEXT UNIQUE NOT NULL,
            short_name TEXT,
            name TEXT NOT NULL,
            legal_name TEXT,
            license TEXT,
            phone TEXT,
            email TEXT,
            website TEXT,
            address TEXT,
            contact_line TEXT,
            logo_url TEXT,
            logo_pdf TEXT,
            job_prefix TEXT,
            qbo_sync INTEGER DEFAULT 0,
            created_at TEXT
        )''')
    conn.execute(
        '''CREATE TABLE IF NOT EXISTS user_orgs (
            name_key TEXT NOT NULL,
            org_id INTEGER NOT NULL,
            PRIMARY KEY (name_key, org_id)
        )''')
    conn.execute(
        '''CREATE TABLE IF NOT EXISTS org_settings (
            org_id INTEGER NOT NULL,
            key TEXT NOT NULL,
            value TEXT,
            PRIMARY KEY (org_id, key)
        )''')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_user_orgs_org ON user_orgs(org_id)')


def seed_orgs(conn):
    when = _now()
    for o in ORG_SEED:
        conn.execute(
            '''INSERT OR IGNORE INTO orgs (
                id,slug,short_name,name,legal_name,license,phone,email,website,
                address,contact_line,logo_url,logo_pdf,job_prefix,qbo_sync,created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (o['id'], o['slug'], o['short_name'], o['name'], o['legal_name'], o['license'],
             o['phone'], o['email'], o['website'], o['address'], o['contact_line'],
             o['logo_url'], o['logo_pdf'], o['job_prefix'], 1 if o['qbo_sync'] else 0, when))
        # Keep public branding in sync with the seeded constants (site-sourced).
        conn.execute(
            '''UPDATE orgs SET slug=?,short_name=?,name=?,legal_name=?,license=?,phone=?,
               email=?,website=?,address=?,contact_line=?,logo_url=?,logo_pdf=?,
               job_prefix=?,qbo_sync=? WHERE id=?''',
            (o['slug'], o['short_name'], o['name'], o['legal_name'], o['license'], o['phone'],
             o['email'], o['website'], o['address'], o['contact_line'], o['logo_url'],
             o['logo_pdf'], o['job_prefix'], 1 if o['qbo_sync'] else 0, o['id']))
    migrate_datacom_display_name(conn)


_OLD_DATACOM_DISPLAY = 'Datacom Security Solutions'
_NEW_DATACOM_DISPLAY = 'Datacom & Security Solutions'


def _rewrite_datacom_display_name(text):
    """Replace the old Datacom display name, leaving the legal dba line alone."""
    src = text or ''
    if not src:
        return src
    token = '\x00DC_DBA_NAME\x00'
    out = src.replace('dba ' + _OLD_DATACOM_DISPLAY, token)
    out = out.replace(_OLD_DATACOM_DISPLAY, _NEW_DATACOM_DISPLAY)
    out = out.replace(_OLD_DATACOM_DISPLAY.upper(), _NEW_DATACOM_DISPLAY.upper())
    out = out.replace(token, 'dba ' + _OLD_DATACOM_DISPLAY)
    return out


def migrate_datacom_display_name(conn):
    """Idempotent: update stored copies of the exact old Datacom display name."""
    tables = set(_tables(conn)) if '_tables' in globals() else None
    def has(table):
        if tables is not None:
            return table in tables
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        return bool(row)
    if has('orgs') and 'name' in _cols(conn, 'orgs'):
        conn.execute(
            'UPDATE orgs SET name=? WHERE name=?',
            (_NEW_DATACOM_DISPLAY, _OLD_DATACOM_DISPLAY))
    if has('org_settings') and 'value' in _cols(conn, 'org_settings'):
        for row in conn.execute('SELECT org_id, key, value FROM org_settings'):
            raw = row['value'] or ''
            updated = _rewrite_datacom_display_name(raw)
            if updated != raw:
                conn.execute(
                    'UPDATE org_settings SET value=? WHERE org_id=? AND key=?',
                    (updated, row['org_id'], row['key']))
    if has('agreements') and 'body' in _cols(conn, 'agreements'):
        q = 'SELECT id, body FROM agreements'
        args = []
        if 'org_id' in _cols(conn, 'agreements'):
            q += ' WHERE org_id=?'
            args.append(ORG_DATACOM)
        for row in conn.execute(q, args):
            raw = row['body'] or ''
            updated = _rewrite_datacom_display_name(raw)
            if updated != raw:
                conn.execute('UPDATE agreements SET body=? WHERE id=?', (updated, row['id']))



# Exact short brand mentions still used in some Datacom terms copy
# ("Datacom Security ("Contractor")" and footer "Datacom Security").
# Roland approved the dba wording. migrate_datacom_dba_legal_name is idempotent
# and updates orgs.legal_name, Datacom default terms, and Q-107/Q-108 drafts only.
APPLY_DATACOM_DBA_RENAME = True
_DATACOM_LEGAL_LINE = 'DC & S Solutions Inc. dba Datacom Security Solutions'
_DATACOM_LEGAL_LINE_NEW = 'DC & S Solutions Inc. dba Datacom & Security Solutions'


def rewrite_datacom_terms_brand_mentions(text):
    """Replace short 'Datacom Security' brand mentions. Leave the legal dba line alone."""
    src = text or ''
    if not src:
        return src
    legal = '\x00DC_LEGAL_LINE\x00'
    dba = '\x00DC_DBA_PHRASE\x00'
    already = '\x00DC_NEW_NAME\x00'
    already_caps = '\x00DC_NEW_NAME_CAPS\x00'
    out = src.replace(_DATACOM_LEGAL_LINE_NEW, legal + '_NEW')
    out = out.replace(_DATACOM_LEGAL_LINE, legal)
    out = out.replace('dba Datacom & Security Solutions', dba + '_NEW')
    out = out.replace('dba Datacom Security Solutions', dba)
    out = out.replace('Datacom & Security Solutions', already)
    out = out.replace('DATACOM & SECURITY SOLUTIONS', already_caps)
    out = out.replace('Datacom Security ("Contractor")', 'Datacom & Security Solutions ("Contractor")')
    out = out.replace('Datacom Security (\u201cContractor\u201d)', 'Datacom & Security Solutions (\u201cContractor\u201d)')
    out = out.replace('Datacom Security Solutions', 'Datacom & Security Solutions')
    out = out.replace('DATACOM SECURITY SOLUTIONS', 'DATACOM & SECURITY SOLUTIONS')
    out = out.replace('Datacom Security', 'Datacom & Security Solutions')
    out = out.replace('DATACOM SECURITY', 'DATACOM & SECURITY SOLUTIONS')
    out = out.replace(already_caps, 'DATACOM & SECURITY SOLUTIONS')
    out = out.replace(already, 'Datacom & Security Solutions')
    out = out.replace(dba + '_NEW', 'dba Datacom & Security Solutions')
    out = out.replace(dba, 'dba Datacom Security Solutions')
    out = out.replace(legal + '_NEW', _DATACOM_LEGAL_LINE_NEW)
    out = out.replace(legal, _DATACOM_LEGAL_LINE)
    return out


def rewrite_datacom_dba_legal_line(text):
    """Replace the old Datacom legal dba line with the approved wording. Idempotent."""
    if not APPLY_DATACOM_DBA_RENAME:
        return text or ''
    src = text or ''
    if not src:
        return src
    return src.replace(_DATACOM_LEGAL_LINE, _DATACOM_LEGAL_LINE_NEW)


def _quote_public_numbers(row):
    """The number clients see: qbo_doc_number if set, else the row id / Q-{id}."""
    nums = set()
    doc = ''
    try:
        doc = (row['qbo_doc_number'] or '').strip() if 'qbo_doc_number' in row.keys() else ''
    except Exception:
        doc = ''
    if doc:
        nums.add(doc)
        upper = doc.upper()
        nums.add(upper)
        if upper.startswith('Q-'):
            nums.add(upper[2:])
        else:
            nums.add('Q-' + upper)
        return nums
    try:
        oid = str(row['id'])
    except Exception:
        return nums
    nums.add(oid)
    nums.add('Q-' + oid)
    return nums


def _is_datacom_unsent_q107_or_q108(row):
    try:
        if int(row['org_id'] or 0) != ORG_DATACOM:
            return False
    except Exception:
        return False
    status = ''
    try:
        status = (row['status'] or 'draft').lower()
    except Exception:
        status = 'draft'
    if status in ('sent', 'accepted'):
        return False
    return bool(_quote_public_numbers(row) & {'107', '108', 'Q-107', 'Q-108'})


def migrate_datacom_terms_brand_mentions(conn):
    """Idempotent exact-string brand updates in Datacom default terms and Q-107/Q-108 drafts only.

    Does not touch prices, lines, or any other quote's terms_text.
    """
    tables = set(_tables(conn))
    if 'org_settings' in tables and 'value' in _cols(conn, 'org_settings'):
        row = conn.execute(
            "SELECT value FROM org_settings WHERE org_id=? AND key=?",
            (ORG_DATACOM, 'quote_terms')).fetchone()
        if row:
            raw = row['value'] or ''
            updated = rewrite_datacom_terms_brand_mentions(raw)
            if updated != raw:
                conn.execute(
                    "UPDATE org_settings SET value=? WHERE org_id=? AND key=?",
                    (updated, ORG_DATACOM, 'quote_terms'))
    if 'quotes' not in tables:
        return
    cols = _cols(conn, 'quotes')
    if 'terms_text' not in cols or 'org_id' not in cols:
        return
    select = "SELECT id, org_id, status, terms_text"
    if 'qbo_doc_number' in cols:
        select += ", qbo_doc_number"
    select += " FROM quotes WHERE org_id=? AND IFNULL(terms_text,'')!=''"
    for row in conn.execute(select, (ORG_DATACOM,)):
        if not _is_datacom_unsent_q107_or_q108(row):
            continue
        raw = row['terms_text'] or ''
        updated = rewrite_datacom_terms_brand_mentions(raw)
        if updated != raw:
            conn.execute('UPDATE quotes SET terms_text=? WHERE id=?', (updated, row['id']))


def migrate_datacom_dba_legal_name(conn):
    """Idempotent legal dba rename for orgs.legal_name, Datacom default terms, and Q-107/Q-108 drafts.

    No-op unless APPLY_DATACOM_DBA_RENAME is True. Does not touch license, prices, or lines.
    """
    if not APPLY_DATACOM_DBA_RENAME:
        return
    tables = set(_tables(conn))
    if 'orgs' in tables and 'legal_name' in _cols(conn, 'orgs'):
        conn.execute(
            'UPDATE orgs SET legal_name=? WHERE legal_name=?',
            (_DATACOM_LEGAL_LINE_NEW, _DATACOM_LEGAL_LINE))
    if 'org_settings' in tables and 'value' in _cols(conn, 'org_settings'):
        row = conn.execute(
            "SELECT value FROM org_settings WHERE org_id=? AND key=?",
            (ORG_DATACOM, 'quote_terms')).fetchone()
        if row:
            raw = row['value'] or ''
            updated = rewrite_datacom_dba_legal_line(raw)
            if updated != raw:
                conn.execute(
                    "UPDATE org_settings SET value=? WHERE org_id=? AND key=?",
                    (updated, ORG_DATACOM, 'quote_terms'))
    if 'quotes' not in tables:
        return
    cols = _cols(conn, 'quotes')
    if 'terms_text' not in cols or 'org_id' not in cols:
        return
    select = "SELECT id, org_id, status, terms_text"
    if 'qbo_doc_number' in cols:
        select += ", qbo_doc_number"
    select += " FROM quotes WHERE org_id=? AND IFNULL(terms_text,'')!=''"
    for row in conn.execute(select, (ORG_DATACOM,)):
        if not _is_datacom_unsent_q107_or_q108(row):
            continue
        raw = row['terms_text'] or ''
        updated = rewrite_datacom_dba_legal_line(raw)
        if updated != raw:
            conn.execute('UPDATE quotes SET terms_text=? WHERE id=?', (updated, row['id']))



def _qbo_monthly_pk_is_org_month(conn):
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='qbo_monthly'").fetchone()
    if not row or not row[0]:
        return False
    sql = ''.join((row[0] or '').lower().split())
    return 'primarykey(org_id,month)' in sql


def _rebuild_qbo_monthly(conn):
    cols = _cols(conn, 'qbo_monthly')
    if not cols:
        conn.execute(
            """CREATE TABLE qbo_monthly (
                org_id INTEGER NOT NULL DEFAULT 1, month TEXT, invoiced REAL, paid REAL,
                synced_at TEXT, source TEXT, PRIMARY KEY (org_id, month))""")
        return
    if _qbo_monthly_pk_is_org_month(conn):
        return
    # fieldops_app first creates qbo_monthly with PRIMARY KEY (month), then org_id
    # may be added later. INSERT OR REPLACE would overwrite True Sense when
    # Datacom saves the same month. Rebuild so the key is (org_id, month).
    conn.execute(
        """CREATE TABLE qbo_monthly_org (
            org_id INTEGER NOT NULL DEFAULT 1, month TEXT, invoiced REAL, paid REAL,
            synced_at TEXT, source TEXT, PRIMARY KEY (org_id, month))""")
    if 'org_id' in cols:
        conn.execute(
            'INSERT OR IGNORE INTO qbo_monthly_org (org_id,month,invoiced,paid,synced_at,source) '
            'SELECT COALESCE(NULLIF(org_id,0),1),month,invoiced,paid,synced_at,source FROM qbo_monthly')
    else:
        conn.execute(
            'INSERT INTO qbo_monthly_org (org_id,month,invoiced,paid,synced_at,source) '
            'SELECT 1,month,invoiced,paid,synced_at,source FROM qbo_monthly')
    conn.execute('DROP TABLE qbo_monthly')
    conn.execute('ALTER TABLE qbo_monthly_org RENAME TO qbo_monthly')



def _fix_unique_keys(conn):
    idx = _indexes(conn)
    if 'ix_companies_name_key' in idx:
        conn.execute('DROP INDEX IF EXISTS ix_companies_name_key')
    if 'companies' in _tables(conn):
        conn.execute(
            'CREATE UNIQUE INDEX IF NOT EXISTS ix_companies_org_key ON companies(org_id, name_key)')
    if 'ix_quotes_qbo_estimate' in idx:
        conn.execute('DROP INDEX IF EXISTS ix_quotes_qbo_estimate')
    if 'quotes' in _tables(conn):
        conn.execute(
            'CREATE UNIQUE INDEX IF NOT EXISTS ix_quotes_qbo_estimate '
            'ON quotes(org_id, qbo_estimate_id) WHERE IFNULL(qbo_estimate_id,"") != ""')
    if 'ix_sites_addr' in idx and 'sites' in _tables(conn):
        # sites stay unique per customer (company_id is the customer).
        pass


def _assign_existing_rows(conn):
    for table in SCOPED_TABLES:
        if table not in _tables(conn):
            continue
        if 'org_id' not in _cols(conn, table):
            continue
        conn.execute('UPDATE %s SET org_id=1 WHERE org_id IS NULL OR org_id=0' % table)


def _seed_env_user_orgs(conn):
    for key, orgs in ENV_ORG_MAP.items():
        # Do not wipe later DB-user rows that share a name; env names are reserved.
        conn.execute('DELETE FROM user_orgs WHERE name_key=?', (key,))
        for oid in orgs:
            conn.execute('INSERT OR IGNORE INTO user_orgs (name_key, org_id) VALUES (?,?)', (key, oid))
    # Existing database users with no assignment get True Sense only.
    try:
        for r in conn.execute('SELECT name_key FROM app_users'):
            has = conn.execute('SELECT 1 FROM user_orgs WHERE name_key=?', (r['name_key'],)).fetchone()
            if not has:
                conn.execute('INSERT OR IGNORE INTO user_orgs (name_key, org_id) VALUES (?,?)',
                             (r['name_key'], ORG_TRUE_SENSE))
    except sqlite3.Error:
        pass



# Exact Datacom term replacements approved by Roland. Idempotent.
DATACOM_RETAINAGE_NEW = (
    "If a contract requires retainage, it may not exceed 5% and is due on substantial completion of Contractor\u2019s scope"
)
DATACOM_HOURS_NEW = (
    "Pricing assumes normal working hours, Monday through Friday, 7:00 AM to 5:00 PM, with clear access. "
    "After-hours or weekend work, and extra trips caused by others, are billed as extra."
)
DATACOM_PERMITS_NEW = (
    "Permits are included only as listed in the proposal. Allowance permit fees are adjusted to actual. "
    "Other permits, inspections or engineering required by the AHJ are extra."
)
DATACOM_BRIVO_NEW = (
    "Brivo service has a 12-month initial term from activation and then continues month to month. "
    "The rate is subject to manufacturer changes."
)


def apply_datacom_terms_updates(text):
    """Update the four approved Datacom points in place. Leave any other wording alone."""
    import re
    src = text or ''
    if not src:
        return src
    # 1. Retainage 10% -> 5%, released -> due
    src = re.sub(
        r'If a contract requires retainage, it may not exceed 10%\s+and is released at substantial completion of Contractor(?:\'|\u2019)s scope',
        DATACOM_RETAINAGE_NEW,
        src,
        flags=re.I,
    )
    src = re.sub(
        r'it may not exceed 5%\s+and is released at substantial completion of Contractor(?:\'|\u2019)s scope',
        'it may not exceed 5% and is due on substantial completion of Contractor\u2019s scope',
        src,
        flags=re.I,
    )
    # 2. Replace auto-renew / 30-day notice wording with 12-month then month-to-month Brivo term
    if '12-month initial term from activation' not in src:
        src = re.sub(
            r', and renew automatically until canceled in writing with 30 days(?:\'|\u2019) notice\.',
            '. ' + DATACOM_BRIVO_NEW,
            src,
            count=1,
            flags=re.I,
        )
    # 3. Working hours, if not already present
    if '7:00 AM to 5:00 PM' not in src:
        marker = '5. Delays & Remobilization'
        if marker in src:
            src = src.replace(marker, DATACOM_HOURS_NEW + '\n\n' + marker, 1)
        else:
            src = src.rstrip() + '\n\n' + DATACOM_HOURS_NEW + '\n'
    # 4. Permits
    src = re.sub(
        r'Customer is responsible for permit fees unless stated otherwise\.',
        DATACOM_PERMITS_NEW,
        src,
        count=1,
        flags=re.I,
    )
    return src


def terms_for_org(org_id, source_terms):
    """Same official terms, with the company name and license swapped for Datacom."""
    text = source_terms or ''
    if int(org_id or 0) != ORG_DATACOM:
        return text
    repls = [
        ('TRUE SENSE SECURITY', DATACOM['name'].upper()),
        ('True Sense Security LLC', DATACOM['legal_name']),
        ('True Sense Security\u2019s', DATACOM['name'] + '\u2019s'),
        ("True Sense Security's", DATACOM['name'] + "'s"),
        ('True Sense Security', DATACOM['name']),
        ('B31163401', DATACOM['license']),
        ('7341 Avenue E, Houston, TX 77011', DATACOM['address']),
        ('truesensesecurity.com', DATACOM['website']),
        ('713-364-8409', DATACOM['phone']),
        ('info@truesensesecurity.com', DATACOM['email']),
    ]
    for a, b in repls:
        text = text.replace(a, b)
    return apply_datacom_terms_updates(text)


def agreement_for_org(org_id, source_body):
    return terms_for_org(org_id, source_body)


def _seed_datacom_terms_and_agreement(conn):
    try:
        import fieldops_quote as quote
        src = quote.DEFAULT_TERMS or quote.get_saved_terms(conn) or ''
    except Exception:
        src = ''
    if src:
        existing = conn.execute(
            'SELECT value FROM org_settings WHERE org_id=? AND key=?',
            (ORG_DATACOM, 'quote_terms')).fetchone()
        if not existing or not (existing['value'] or '').strip():
            conn.execute(
                'INSERT OR REPLACE INTO org_settings (org_id,key,value) VALUES (?,?,?)',
                (ORG_DATACOM, 'quote_terms', terms_for_org(ORG_DATACOM, src)))
        else:
            updated = apply_datacom_terms_updates(existing['value'])
            if updated != existing['value']:
                conn.execute(
                    'UPDATE org_settings SET value=? WHERE org_id=? AND key=?',
                    (updated, ORG_DATACOM, 'quote_terms'))
        # Patch frozen terms on Datacom quotes that still have the old four clauses.
        # Never touches title, notes or clarifications.
        if 'quotes' in _tables(conn) and 'terms_text' in _cols(conn, 'quotes'):
            for row in conn.execute(
                    "SELECT id, terms_text FROM quotes WHERE org_id=? AND IFNULL(terms_text,'')!=''",
                    (ORG_DATACOM,)):
                raw = row['terms_text'] or ''
                updated = apply_datacom_terms_updates(raw)
                if updated != raw:
                    conn.execute('UPDATE quotes SET terms_text=? WHERE id=?', (updated, row['id']))
    # Datacom sub agreement copy: same text, Datacom name and license.
    if 'agreements' in _tables(conn) and 'org_id' in _cols(conn, 'agreements'):
        has = conn.execute(
            'SELECT id FROM agreements WHERE org_id=?', (ORG_DATACOM,)).fetchone()
        if not has:
            src_ag = conn.execute(
                'SELECT body,version FROM agreements WHERE org_id=1 OR org_id IS NULL ORDER BY id DESC LIMIT 1'
            ).fetchone()
            if src_ag and src_ag['body']:
                body = agreement_for_org(ORG_DATACOM, src_ag['body'])
                conn.execute(
                    'INSERT INTO agreements (version,body,created_at,created_by,org_id) VALUES (?,?,?,?,?)',
                    (src_ag['version'] or '1.2', body, _now(), 'Seed Datacom', ORG_DATACOM))


def backup_before_orgs(backup_dir, db_path):
    """Write one pre-org migration copy. Safe to call again; will not overwrite."""
    if not backup_dir or not db_path or not os.path.exists(db_path):
        return None
    os.makedirs(backup_dir, exist_ok=True)
    dst = os.path.join(backup_dir, 'fieldops-pre-orgs.db')
    if os.path.exists(dst):
        return dst
    tmp = dst + '.tmp'
    src = sqlite3.connect(db_path)
    out = sqlite3.connect(tmp)
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    os.replace(tmp, dst)
    return dst


def migrate(conn, backup_dir=None, db_path=None):
    if backup_dir and db_path:
        try:
            path = backup_before_orgs(backup_dir, db_path)
            print('ORG_MIGRATE backup=%s' % ('yes' if path and os.path.exists(path) else 'no'), flush=True)
        except Exception:
            print('ORG_MIGRATE backup=fail', flush=True)
    init_schema(conn)
    seed_orgs(conn)
    for table in SCOPED_TABLES:
        _add_col(conn, table, 'org_id INTEGER NOT NULL DEFAULT 1')
    _rebuild_qbo_monthly(conn)
    _assign_existing_rows(conn)
    _fix_unique_keys(conn)
    _seed_env_user_orgs(conn)
    _seed_datacom_terms_and_agreement(conn)
    migrate_datacom_terms_brand_mentions(conn)
    migrate_datacom_dba_legal_name(conn)
    try:
        import fieldops_users as _users
        _users.seed_assignable(conn)
    except Exception:
        pass
    # Datacom supplier account settings stay blank until Roland fills them in.
    return True


def org_setting(conn, key, org_id=None, default=''):
    org_id = int(org_id or current_org_id() or 1)
    # True Sense keeps using the existing settings table as the source of truth.
    if org_id == ORG_TRUE_SENSE:
        try:
            r = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
            if r and r['value'] is not None:
                return r['value']
        except sqlite3.Error:
            pass
    row = conn.execute(
        'SELECT value FROM org_settings WHERE org_id=? AND key=?', (org_id, key)).fetchone()
    if row and row['value'] is not None:
        return row['value']
    return default


def set_org_setting(conn, key, value, org_id=None):
    org_id = int(org_id or current_org_id() or 1)
    conn.execute(
        'INSERT OR REPLACE INTO org_settings (org_id,key,value) VALUES (?,?,?)',
        (org_id, key, value))
    if org_id == ORG_TRUE_SENSE:
        try:
            conn.execute('INSERT OR REPLACE INTO settings (key,value) VALUES (?,?)', (key, value))
        except sqlite3.Error:
            pass


def orgs_for_key(conn, name_key):
    key = nkey(name_key)
    if key in ENV_ORG_MAP:
        return list(ENV_ORG_MAP[key])
    rows = list(conn.execute(
        'SELECT org_id FROM user_orgs WHERE name_key=? ORDER BY org_id', (key,)))
    if rows:
        return [int(r['org_id']) for r in rows]
    return [ORG_TRUE_SENSE]


def orgs_for_user(conn, name):
    return orgs_for_key(conn, nkey(name))


def set_user_orgs(conn, name_key, org_ids):
    key = nkey(name_key)
    if key in ENV_ORG_MAP:
        return 'Render logins keep the assignment set in the app.'
    ids = []
    for x in org_ids or []:
        try:
            i = int(x)
        except (TypeError, ValueError):
            continue
        if i in ORG_BY_ID and i not in ids:
            ids.append(i)
    if not ids:
        return 'Pick at least one company.'
    conn.execute('DELETE FROM user_orgs WHERE name_key=?', (key,))
    for i in ids:
        conn.execute('INSERT OR IGNORE INTO user_orgs (name_key, org_id) VALUES (?,?)', (key, i))
    return None


def user_can_org(conn, name, org_id):
    try:
        org_id = int(org_id)
    except (TypeError, ValueError):
        return False
    return org_id in orgs_for_user(conn, name)


def _request_ready():
    try:
        return has_request_context()
    except Exception:
        return False


def current_org_id(default=ORG_TRUE_SENSE):
    if _request_ready():
        try:
            oid = getattr(g, 'org_id', None)
            if oid:
                return int(oid)
        except Exception:
            pass
        try:
            raw = session.get('org_id')
            if raw:
                return int(raw)
        except Exception:
            pass
    return int(default or ORG_TRUE_SENSE)


def set_current_org(org_id):
    org_id = int(org_id)
    if _request_ready():
        session['org_id'] = org_id
        try:
            g.org_id = org_id
        except Exception:
            pass
    return org_id


def current_branding():
    return branding(current_org_id())


def qbo_sync_enabled(org_id=None):
    return bool(branding(org_id)['qbo_sync'])


def org_clause(alias=None):
    col = ('%s.org_id' % alias) if alias else 'org_id'
    return '(%s=?)' % col, [current_org_id()]


def _has_org(conn, table):
    return 'org_id' in _cols(conn, table)


def get_by_id(conn, table, key, value, org_id=None):
    """Fetch one row. Returns None when missing or in the wrong org."""
    org_id = int(org_id or current_org_id())
    if table not in _tables(conn):
        return None
    if _has_org(conn, table):
        return conn.execute(
            'SELECT * FROM %s WHERE %s=? AND org_id=?' % (table, key), (value, org_id)).fetchone()
    return conn.execute('SELECT * FROM %s WHERE %s=?' % (table, key), (value,)).fetchone()


def list_rows(conn, table, where='', args=(), order='', alias=None, org_id=None):
    """List rows in the current org. `where` should not include org_id."""
    org_id = int(org_id or current_org_id())
    if table not in _tables(conn):
        return []
    col = ('%s.org_id' % alias) if alias else 'org_id'
    sql = 'SELECT * FROM %s' % table
    parts = []
    params = []
    if _has_org(conn, table):
        parts.append('%s=?' % col)
        params.append(org_id)
    if where:
        parts.append('(%s)' % where)
        params.extend(list(args or ()))
    if parts:
        sql += ' WHERE ' + ' AND '.join(parts)
    if order:
        sql += ' ' + order
    return list(conn.execute(sql, params))


def get_job(conn, job_id, org_id=None):
    return get_by_id(conn, 'jobs', 'id', job_id, org_id=org_id)


def list_jobs(conn, where='', args=(), order='ORDER BY created_at DESC', org_id=None):
    return list_rows(conn, 'jobs', where=where, args=args, order=order, org_id=org_id)


def get_company(conn, company_id, org_id=None):
    return get_by_id(conn, 'companies', 'id', company_id, org_id=org_id)


def list_companies(conn, where='', args=(), order='ORDER BY name', org_id=None):
    return list_rows(conn, 'companies', where=where, args=args, order=order, org_id=org_id)


def get_quote(conn, quote_id, org_id=None):
    return get_by_id(conn, 'quotes', 'id', quote_id, org_id=org_id)


def list_quotes(conn, where='', args=(), order='ORDER BY id DESC', org_id=None):
    return list_rows(conn, 'quotes', where=where, args=args, order=order, org_id=org_id)


def get_opportunity(conn, oid, org_id=None):
    return get_by_id(conn, 'opportunities', 'id', oid, org_id=org_id)


def list_opportunities(conn, where='', args=(), order='ORDER BY id DESC', org_id=None):
    return list_rows(conn, 'opportunities', where=where, args=args, order=order, org_id=org_id)


def get_equipment(conn, eid, org_id=None):
    return get_by_id(conn, 'equipment', 'id', eid, org_id=org_id)


def belongs(row, org_id=None):
    if row is None:
        return False
    org_id = int(org_id or current_org_id())
    try:
        if 'org_id' in row.keys():
            val = row['org_id']
            if val is None:
                return org_id == ORG_TRUE_SENSE
            return int(val) == org_id
    except Exception:
        return False
    return True


def stamp(data, org_id=None):
    """Attach the current org_id to a write dict."""
    out = dict(data or {})
    out['org_id'] = int(org_id or current_org_id())
    return out


def not_found(as_json=None):
    want_json = as_json
    if want_json is None and _request_ready():
        path = request.path or ''
        want_json = path.startswith('/api')
        try:
            best = request.accept_mimetypes.best
            if best == 'application/json' and 'text/html' not in request.accept_mimetypes:
                want_json = True
        except Exception:
            pass
    if want_json:
        return jsonify({'error': 'Not found'}), 404
    try:
        b = current_branding()
        th = theme_of(b)
        html = (
            '<!DOCTYPE html><html><head><meta charset="UTF-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Not found</title>'
            '%s'
            '<style>body{font-family:-apple-system,Arial,sans-serif;max-width:520px;'
            'margin:48px auto;padding:20px;color:var(--ink,#111);background:var(--soft,#f7f6ef)}'
            'h1{font-size:1.6rem;margin:0 0 12px}p{line-height:1.45}'
            'a{color:var(--heading);font-weight:700}</style></head>'
            '<body><h1>Not found</h1>'
            '<p>That record is not in this company.</p>'
            '<p><a href="/">Back</a></p></body></html>'
        ) % theme_style_tag(b)
        return html, 404, {'Content-Type': 'text/html; charset=utf-8'}
    except Exception:
        return NOT_FOUND_HTML, 404, {'Content-Type': 'text/html; charset=utf-8'}


def resolve_user_org(conn, name, requested=None):
    allowed = orgs_for_user(conn, name)
    if not allowed:
        allowed = [ORG_TRUE_SENSE]
    if requested:
        try:
            req = int(requested)
        except (TypeError, ValueError):
            req = None
        if req in allowed:
            return req
    return allowed[0]


def register(fo):
    app = fo.app
    h = fo.h

    def _conn():
        return fo.get_db()

    def _me():
        return fo.me() or ''

    @app.before_request
    def org_guard():
        if not _me():
            return
        conn = None
        try:
            conn = _conn()
            allowed = orgs_for_user(conn, _me())
            raw = session.get('org_id')
            current = None
            try:
                current = int(raw) if raw is not None else None
            except (TypeError, ValueError):
                current = None
            if current not in allowed:
                current = allowed[0] if allowed else ORG_TRUE_SENSE
                session['org_id'] = current
            g.org_id = current
            g.org_ids = allowed
        except Exception:
            g.org_id = ORG_TRUE_SENSE
            g.org_ids = [ORG_TRUE_SENSE]
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    @app.route('/org/switch', methods=['POST'])
    def org_switch():
        if not _me():
            return redirect('/login')
        raw = request.form.get('org_id') or (request.get_json(silent=True) or {}).get('org_id')
        conn = _conn()
        allowed = orgs_for_user(conn, _me())
        conn.close()
        try:
            oid = int(raw)
        except (TypeError, ValueError):
            oid = None
        if oid not in allowed:
            return not_found()
        set_current_org(oid)
        nxt = request.form.get('next') or request.referrer or '/'
        if not nxt.startswith('/'):
            nxt = '/'
        return redirect(nxt)

    def switcher_html():
        if not _me():
            return ''
        ids = []
        try:
            ids = list(getattr(g, 'org_ids', None) or [])
        except Exception:
            ids = []
        if len(ids) < 2:
            return ''
        cur = current_org_id()
        bits = ['<form class="fo-org-switch" method="post" action="/org/switch" aria-label="Switch organization">']
        try:
            import fieldops_security as _sec
            token = _sec.ensure_csrf(session)
            if token:
                bits.append('<input type="hidden" name="_csrf" value="%s">' % h(token))
        except Exception:
            pass
        bits.append('<span class="fo-org-label">Switch org</span>')
        for oid in ids:
            b = branding(oid)
            active = oid == cur
            on = ' on' if active else ''
            bits.append(
                '<button type="submit" name="org_id" value="%d" class="fo-org-btn%s"%s>%s</button>'
                % (oid, on, ' aria-current="page" aria-pressed="true"' if active else ' aria-pressed="false"',
                   h(b['short_name'])))
        bits.append('</form>')
        return ''.join(bits)

    fo.orgs = ORG_BY_ID
    fo.ORG_TRUE_SENSE = ORG_TRUE_SENSE
    fo.ORG_DATACOM = ORG_DATACOM
    fo.theme_style_tag = theme_style_tag
    fo.theme_css_vars = theme_css_vars
    fo.theme_of_org = theme_of
    fo.pdf_accent_rgb = pdf_accent_rgb
    fo.contrast_ratio = contrast_ratio
    fo.current_org_id = current_org_id
    fo.current_branding = current_branding
    fo.org_branding = branding
    fo.org_switcher_html = switcher_html
    fo.orgs_for_user = lambda name, conn=None: _orgs_for(fo, name, conn)
    fo.user_can_org = lambda name, oid, conn=None: _can(fo, name, oid, conn)
    fo.org_not_found = not_found
    fo.get_org_job = get_job
    fo.list_org_jobs = list_jobs
    fo.get_org_company = get_company
    fo.get_org_quote = get_quote
    fo.get_org_opportunity = get_opportunity
    fo.job_prefix = job_prefix
    fo._next_job_id = lambda conn: next_job_id(conn)
    fo.qbo_sync_enabled = qbo_sync_enabled
    fo.org_setting = org_setting
    fo.set_org_setting = set_org_setting
    fo.set_user_orgs = set_user_orgs
    fo.org_belongs = belongs
    fo.terms_for_org = terms_for_org
    fo.branding_for_row = branding_for_row
    fo.org_id_of = org_id_of


def _orgs_for(fo, name, conn):
    close = False
    if conn is None:
        conn = fo.get_db(); close = True
    try:
        return orgs_for_user(conn, name)
    finally:
        if close:
            conn.close()


def _can(fo, name, oid, conn):
    close = False
    if conn is None:
        conn = fo.get_db(); close = True
    try:
        return user_can_org(conn, name, oid)
    finally:
        if close:
            conn.close()
