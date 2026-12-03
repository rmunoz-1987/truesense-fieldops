"""Phase 2 Quote: price catalog, frozen quotes, versions, add-ons, client link.

Prices are office-only in the catalog. The client link shows sell prices on the
one estimate, including optional add-ons the client can tick, then sign.
Nothing is sent by the app (no email or texts). Open tracking is recorded when
the client opens the link.
"""
from __future__ import annotations

import csv
import io
import json
import re
import secrets
from datetime import datetime, timedelta, date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from fieldops_sigpad import inject_sig_js


DEFAULT_MARKUP = 1.25
DEFAULT_TAX_RATE = 0.0825
QUOTE_TERMS_KEY = 'quote_terms'
QUOTE_TEMPLATES_KEY = 'quote_text_templates'
QUOTE_DEPOSIT_MIN_KEY = 'quote_deposit_min'
DEFAULT_DEPOSIT_MIN = 1000.0
LICENSE_NO = 'B31163401'

def _quote_org(row=None):
    try:
        import fieldops_orgs as _orgs
        if row is not None:
            try:
                if 'org_id' in row.keys() and row['org_id']:
                    return int(row['org_id'])
            except Exception:
                pass
        return _orgs.current_org_id()
    except Exception:
        return 1

def _office_quote(conn, qid):
    try:
        import fieldops_orgs as _orgs
        return _orgs.get_quote(conn, qid)
    except Exception:
        return conn.execute('SELECT * FROM quotes WHERE id=?', (qid,)).fetchone()

def quote_brand(row=None):
    try:
        import fieldops_orgs as _orgs
        return _orgs.branding(_quote_org(row))
    except Exception:
        return {'name': 'True Sense Security', 'license': LICENSE_NO,
                'logo_url': '/static/logo.png', 'short_name': 'True Sense',
                'contact_line': '7341 Avenue E, Houston, TX 77011'}

VALID_DAYS = 15


def _load_default_terms():
    try:
        return Path(__file__).resolve().parent.joinpath('truesense_terms.txt').read_text(encoding='utf-8')
    except Exception:
        return ''


DEFAULT_TERMS = _load_default_terms()


def _cols(conn, table):
    return {r[1] for r in conn.execute('PRAGMA table_info(%s)' % table)}


def _add_col(conn, table, coldef):
    name = coldef.split()[0]
    if name in _cols(conn, table):
        return
    conn.execute('ALTER TABLE %s ADD COLUMN %s' % (table, coldef))


def seed_default_terms(conn):
    """Write the approved True Sense terms once, if no live default is set yet."""
    stored = (DEFAULT_TERMS or '').strip()
    if not stored:
        return False
    row = conn.execute('SELECT value FROM settings WHERE key=?', (QUOTE_TERMS_KEY,)).fetchone()
    if row and (row['value'] or '').strip():
        return False
    if not stored.endswith('\n'):
        stored = stored + '\n'
    conn.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', (QUOTE_TERMS_KEY, stored))
    return True


def get_saved_terms(conn, org_id=None):
    """Live default terms saved in Settings (True Sense) or org_settings (per company)."""
    try:
        import fieldops_orgs as _orgs
        val = _orgs.org_setting(conn, QUOTE_TERMS_KEY, org_id=org_id, default='')
        return (val or '').strip()
    except Exception:
        try:
            row = conn.execute('SELECT value FROM settings WHERE key=?', (QUOTE_TERMS_KEY,)).fetchone()
        except Exception:
            return ''
        return ((row['value'] if row else '') or '').strip()


def get_default_terms(conn):
    """Live default terms. Same as get_saved_terms after seed or a Settings save."""
    return get_saved_terms(conn)


def set_default_terms(conn, text, org_id=None):
    text = (text or '').strip()
    if not text:
        return 'Terms cannot be empty.'
    try:
        import fieldops_orgs as _orgs
        _orgs.set_org_setting(conn, QUOTE_TERMS_KEY, text, org_id=org_id)
        return None
    except Exception:
        conn.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)', (QUOTE_TERMS_KEY, text))
        return None


def quote_number(row):
    try:
        doc = (row['qbo_doc_number'] or '') if 'qbo_doc_number' in row.keys() else ''
    except Exception:
        doc = ''
    if doc:
        return doc
    return 'Q-%d' % row['id']


def estimate_date(row):
    try:
        qd = (row['quote_date'] or '') if 'quote_date' in row.keys() else ''
    except Exception:
        qd = ''
    if qd:
        return str(qd)[:10]
    sent = ''
    try:
        sent = (row['sent_at'] or '') if 'sent_at' in row.keys() else ''
    except Exception:
        sent = ''
    raw = sent or (row['created_at'] or '')
    return (raw or '')[:10]


def valid_until(row, days=VALID_DAYS):
    try:
        exp = (row['qbo_expiration'] or '') if 'qbo_expiration' in row.keys() else ''
    except Exception:
        exp = ''
    if exp:
        return str(exp)[:10]
    d = estimate_date(row)
    if not d:
        return ''
    try:
        return (datetime.strptime(d, '%Y-%m-%d').date() + timedelta(days=days)).isoformat()
    except ValueError:
        return ''


def get_deposit_min(conn=None):
    """Minimum estimate total that still asks for a 50% deposit. Default $1,000."""
    owned = False
    if conn is None:
        try:
            import fieldops_app as fo
            conn = fo.get_db()
            owned = True
        except Exception:
            return DEFAULT_DEPOSIT_MIN
    try:
        row = conn.execute('SELECT value FROM settings WHERE key=?', (QUOTE_DEPOSIT_MIN_KEY,)).fetchone()
        if row and str(row['value'] or '').strip() != '':
            val = float(row['value'])
            if val >= 0:
                return val
    except (TypeError, ValueError, Exception):
        pass
    finally:
        if owned and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
    return DEFAULT_DEPOSIT_MIN


def set_deposit_min(conn, raw):
    text = (raw or '').strip().replace(',', '')
    if text == '':
        val = DEFAULT_DEPOSIT_MIN
    else:
        try:
            val = float(text)
        except (TypeError, ValueError):
            return 'Deposit minimum must be a number.'
        if val < 0:
            return 'Deposit minimum cannot be negative.'
    conn.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)',
                 (QUOTE_DEPOSIT_MIN_KEY, str(val)))
    return None


def deposit_applies(total, min_amount=None, conn=None):
    try:
        total = float(total or 0)
    except (TypeError, ValueError):
        total = 0.0
    if min_amount is None:
        min_amount = get_deposit_min(conn)
    try:
        min_amount = float(min_amount)
    except (TypeError, ValueError):
        min_amount = DEFAULT_DEPOSIT_MIN
    return total >= min_amount and total > 0


def deposit_of(total, min_amount=None, conn=None, milestones=None):
    try:
        total = float(total or 0)
    except (TypeError, ValueError):
        return 0.0
    if not deposit_applies(total, min_amount=min_amount, conn=conn):
        return 0.0
    if milestones not in (None, ''):
        sched = milestone_schedule(milestones, total)
        if sched:
            return sched[0]['amount']
    return money_tax(Decimal(str(total)) * Decimal('0.5'))



def default_milestones():
    return [
        {'name': 'Deposit', 'mode': 'percent', 'value': 50},
        {'name': 'Completion', 'mode': 'percent', 'value': 50},
    ]


def parse_milestones(raw):
    """Normalize stored or posted milestone rows. Empty input means no schedule yet."""
    if isinstance(raw, list):
        data = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
        except Exception:
            data = []
    else:
        data = []
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        name = (item.get('name') or '').strip()[:80]
        mode = (item.get('mode') or item.get('kind') or 'percent')
        mode = str(mode or 'percent').strip().lower()
        if mode in ('$', 'amount', 'dollar', 'dollars', 'fixed', 'usd'):
            mode = 'amount'
        else:
            mode = 'percent'
        raw_val = item.get('value')
        if raw_val is None:
            raw_val = item.get('amount') if mode == 'amount' else item.get('percent')
        try:
            value = float(raw_val)
        except (TypeError, ValueError):
            continue
        if not name:
            name = 'Payment'
        out.append({'name': name, 'mode': mode, 'value': value})
    return out


def milestones_of(row):
    raw = ''
    if row is not None:
        try:
            if 'milestones_json' in row.keys():
                raw = row['milestones_json'] or ''
        except Exception:
            raw = ''
    parsed = parse_milestones(raw)
    return parsed if parsed else default_milestones()


def parse_milestones_from_form(form):
    """Return a list when the editor posted a schedule, or None if the form omitted it."""
    if form is None or not hasattr(form, 'getlist'):
        return None
    keys = set(form.keys()) if hasattr(form, 'keys') else set()
    if 'ms_name' not in keys and 'milestones_json' not in keys:
        return None
    if 'ms_name' not in keys:
        parsed = parse_milestones(form.get('milestones_json') or '')
        return parsed if parsed else default_milestones()
    names = form.getlist('ms_name')
    modes = form.getlist('ms_mode')
    values = form.getlist('ms_value')
    raw = []
    for i, name in enumerate(names):
        mode = modes[i] if i < len(modes) else 'percent'
        val = values[i] if i < len(values) else ''
        raw.append({'name': name, 'mode': mode, 'value': val})
    parsed = parse_milestones(raw)
    return parsed if parsed else default_milestones()


def milestone_schedule(milestones, total):
    """Compute dollar amounts from the accepted/current total.

    Non-final milestones use half-up to the cent. The last milestone
    absorbs leftover cents so the schedule always sums to the total.
    """
    miles = parse_milestones(milestones)
    if not miles:
        miles = default_milestones()
    try:
        total_amt = money_tax(total or 0)
    except (TypeError, ValueError, Exception):
        total_amt = 0.0
    out = []
    assigned = Decimal('0')
    n = len(miles)
    for i, m in enumerate(miles):
        if i == n - 1:
            amt = money_tax(Decimal(str(total_amt)) - assigned)
        elif m.get('mode') == 'amount':
            amt = money_tax(m.get('value') or 0)
        else:
            amt = money_tax(Decimal(str(total_amt)) * Decimal(str(m.get('value') or 0)) / Decimal('100'))
        assigned += Decimal(str(amt))
        try:
            value_label = ('%g' % float(m.get('value'))) if m.get('value') is not None else ''
        except (TypeError, ValueError):
            value_label = ''
        out.append({
            'name': m.get('name') or 'Payment',
            'mode': m.get('mode') or 'percent',
            'value': m.get('value'),
            'value_label': value_label,
            'amount': amt,
        })
    return out


def deposit_heading(milestones=None):
    miles = parse_milestones(milestones) if milestones not in (None, '') else []
    if not miles:
        miles = default_milestones()
    first = miles[0]
    name = first.get('name') or 'Deposit'
    if (first.get('mode') or 'percent') == 'percent':
        val = first.get('value')
        try:
            label = ('%g' % float(val)) if val is not None else ''
        except (TypeError, ValueError):
            label = ''
        if label:
            return '%s (%s%%)' % (name, label)
    return name


def deposit_due_phrase(milestones=None):
    """Client/print sentence for the first milestone (the deposit)."""
    miles = parse_milestones(milestones) if milestones not in (None, '') else []
    if not miles:
        miles = default_milestones()
    first = miles[0]
    name = first.get('name') or 'Deposit'
    mode = first.get('mode') or 'percent'
    label = ''
    if mode == 'percent':
        try:
            if first.get('value') is not None:
                label = '%g' % float(first.get('value'))
        except (TypeError, ValueError):
            label = ''
        if name.strip().lower() == 'deposit' and label:
            return 'Deposit due to schedule (%s%%)' % label
        if label:
            return '%s due to schedule (%s%%)' % (name, label)
    return '%s due to schedule' % name


def quote_is_archived(row):
    if not row:
        return False
    try:
        if 'archived' not in row.keys():
            return False
        return bool(int(row['archived'] or 0))
    except Exception:
        try:
            return bool(row['archived'])
        except Exception:
            return False


def quote_is_signed(row):
    if not row:
        return False
    if (row['status'] or '') == 'accepted':
        return True
    for key in ('accepted_at', 'signature', 'accepted_name'):
        try:
            if key in row.keys() and (row[key] or ''):
                return True
        except Exception:
            pass
    try:
        if is_approved_estimate(row):
            return True
    except Exception:
        pass
    return False


def archive_quote(conn, row, by='', confirm=''):
    """Office soft-delete. The row and quote number are kept and never reused."""
    if not row:
        return None, 'Estimate not found.'
    if quote_is_archived(row):
        return row, None
    if quote_is_signed(row) and (confirm or '') != 'DELETE':
        return row, 'Type DELETE to archive a signed quote.'
    when = now_iso()
    conn.execute(
        'UPDATE quotes SET archived=1, archived_at=?, archived_by=?, updated_at=? WHERE id=?',
        (when, (by or '')[:80], when, row['id']))
    return conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone(), None


def restore_quote(conn, row, by=''):
    if not row:
        return None, 'Estimate not found.'
    if not quote_is_archived(row):
        return row, None
    when = now_iso()
    conn.execute(
        'UPDATE quotes SET archived=0, archived_at=NULL, archived_by=NULL, updated_at=? WHERE id=?',
        (when, row['id']))
    return conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone(), None


def estimate_unavailable_html(brand=None):
    """Polite client page when an archived estimate's link is opened."""
    brand = brand or {}
    def _esc(v):
        return (str(v or '')).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')
    name = _esc(brand.get('name') or 'True Sense Security')
    logo = _esc(brand.get('logo_url') or '/static/logo.png')
    phone = _esc((brand.get('phone') or '').strip())
    contact = (name + ' at ' + phone) if phone else name
    return (
        '<!DOCTYPE html><html><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>Estimate not available</title></head>'
        '<body style="font-family:Arial,sans-serif;max-width:560px;margin:40px auto;padding:14px;text-align:center">'
        '<img src="%s" alt="%s" style="height:48px">'
        '<h2>This estimate is no longer available</h2>'
        '<p style="color:#666">This proposal is no longer available. '
        'Please contact %s if you have questions.</p></body></html>'
    ) % (logo, name, contact)


def terms_of(row):
    try:
        text = (row['terms_text'] or '') if 'terms_text' in row.keys() else ''
    except Exception:
        text = ''
    return (text or '').strip()


def clarifications_of(row):
    try:
        text = (row['clarifications'] or '') if 'clarifications' in row.keys() else ''
    except Exception:
        text = ''
    return (text or '').strip()


def _rowcol(row, key, default=''):
    try:
        if key in row.keys() and row[key] is not None:
            return row[key]
    except Exception:
        pass
    return default



IMPORT_SCOPE_NOTE_RE = re.compile(
    r'(?im)^Imported from QuickBooks estimate [A-Za-z0-9._-]+\.\s*'
)


def strip_import_scope_note(text):
    """Remove the internal QBO import sentence from client-facing scope notes."""
    return IMPORT_SCOPE_NOTE_RE.sub('', text or '').strip()


TOTAL_PROPOSAL_RE = re.compile(
    r'(?im)^Total proposal:\s*\$[0-9,]+(?:\.\d{2})?(.*)$'
)
PACKAGE_TOTALS_BLOCK_RE = re.compile(
    r'(?im)^Package totals:\s*(?:\n[ \t]*[•\-\*].+)+'
)
TRADES_BID_RE = re.compile(
    r'(?im)^(Trades bid:\s*)(.+?)(?:\s*\(([^)]*)\))?(\s*\.)?\s*$'
)


def _english_list(names):
    names = [n for n in (names or []) if n]
    if not names:
        return ''
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return '%s and %s' % (names[0], names[1])
    return '%s and %s' % (', '.join(names[:-1]), names[-1])


def _parse_trades_names(body):
    text = (body or '').strip()
    if not text:
        return []
    parts = re.split(r'\s*,\s*|\s+and\s+', text)
    return [p.strip() for p in parts if p.strip()]


def refresh_client_scope_totals(text, row):
    """Replace stored bid totals in client-facing notes with live figures.

    Display only; the saved notes text is left alone until someone edits it.
    Recognizes "Total proposal:", a "Package totals:" bullet list, and a
    "Trades bid:" list of section names. Empty sections are omitted.
    """
    text = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    if not text or row is None:
        return text
    if not (TOTAL_PROPOSAL_RE.search(text) or PACKAGE_TOTALS_BLOCK_RE.search(text)
            or TRADES_BID_RE.search(text)):
        return text
    recs = client_package_totals(row)
    totals = quote_display_totals(row)
    names = [r['name'] for r in recs]
    name_set = {n.lower() for n in names}

    def repl_total(m):
        return 'Total proposal: %s%s' % (money(totals['total']), m.group(1) or '')

    text = TOTAL_PROPOSAL_RE.sub(repl_total, text, count=1)

    def repl_packages(m):
        orig = m.group(0)
        bullet = '•'
        if re.search(r'^\s*-', orig, re.M):
            bullet = '-'
        elif re.search(r'^\s*\*', orig, re.M):
            bullet = '*'
        lines = ['Package totals:']
        for rec in recs:
            lines.append('%s %s %s' % (bullet, rec['name'], money(rec['total'])))
        return '\n'.join(lines)

    text = PACKAGE_TOTALS_BLOCK_RE.sub(repl_packages, text, count=1)

    def repl_trades(m):
        parsed = _parse_trades_names(m.group(2) or '')
        if not parsed:
            return m.group(0)
        # Keep names that are still on the quote. Drop removed or empty
        # sections even after they have been pruned from the lines.
        kept = [n for n in parsed if n.lower() in name_set]
        if not kept:
            return m.group(0)
        suffix = ''
        if m.group(3):
            suffix += ' (%s)' % m.group(3)
        if m.group(4):
            suffix += '.'
        return '%s%s%s' % (m.group(1), _english_list(kept), suffix)

    text = TRADES_BID_RE.sub(repl_trades, text, count=1)
    return text


def section_names_of(row):
    sections, _after = section_groups(lines_of(row))
    return [(sec.get('name') or '').strip() for sec in sections if (sec.get('name') or '').strip()]


def section_has_client_items(section):
    """True if the section has priced or text lines the client should see."""
    for ln in section.get('items') or []:
        kind = ln.get('kind') or 'item'
        if kind in ('item', '', 'monthly', 'text', 'description'):
            if kind in ('text', 'description'):
                if (ln.get('name') or ln.get('description') or '').strip():
                    return True
            elif (ln.get('name') or ln.get('description') or '').strip() or line_amount(ln):
                return True
    return False


def client_package_totals(row, selected=None):
    """Computed section totals for non-empty sections, same rules as the proposal."""
    raw = lines_of(row)
    rate = quote_tax_rate(row) or 0
    sections, _after = section_groups(raw, selected)
    out = []
    for sec in sections:
        if not section_has_client_items(sec):
            continue
        header = sec.get('header') or {}
        optional = bool(sec.get('optional') or header.get('optional'))
        header_idx = sec.get('header_idx')
        display_sel = selected
        if optional or (header.get('package_group') or '').strip():
            display_sel = set(selected or [])
            if header_idx is not None:
                display_sel.add(header_idx)
            display_sel.update(sec.get('indexes') or [])
        br = section_breakdown(sec, selected=display_sel, tax_rate=rate,
                               manual_quote_tax=False, lines=raw)
        name = (sec.get('name') or '').strip() or 'Section'
        out.append({'name': name, 'total': br['total'], 'optional': optional})
    return [r for r in out if not r.get('optional')]


def client_scope_of(row):
    try:
        notes = (row['notes'] or '') if 'notes' in row.keys() else ''
    except Exception:
        notes = ''
    return refresh_client_scope_totals(strip_import_scope_note(notes), row)


def customer_memo_of(row):
    return (_rowcol(row, 'qbo_customer_memo') or '').strip()


def bill_to_of(row):
    return (_rowcol(row, 'qbo_bill_to') or '').strip()


def ship_to_of(row):
    return (_rowcol(row, 'qbo_ship_to') or '').strip()


def tax_rate_label(rate):
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        return ''
    if not rate:
        return ''
    if 0 < rate <= 1:
        rate = rate * 100.0
    text = ('%g' % rate)
    return text + '%'


def sales_tax_label(rate):
    """Visible tax line name, e.g. Sales tax (8.25%). No section suffix."""
    lab = tax_rate_label(rate)
    if lab:
        return 'Sales tax (%s)' % lab
    return 'Sales tax'



def now_iso():
    return datetime.utcnow().isoformat()


def money(n):
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        n = 0
    return '$%s' % ('{:,.2f}'.format(n))


def sell_from_cost(cost, markup=DEFAULT_MARKUP):
    try:
        cost = float(cost or 0)
    except (TypeError, ValueError):
        cost = 0
    return round(cost * markup, 2)


def money_tax(n):
    """Round currency with half-up so section tax matches bid letters."""
    try:
        d = n if isinstance(n, Decimal) else Decimal(str(n))
    except (TypeError, ValueError, Exception):
        return 0.0
    return float(d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


DEFAULT_TEXT_TEMPLATES = [
    {'title': 'Drywall and paint', 'body': 'Drywall patching and painting by others.'},
    {'title': 'Doors and frames', 'body': 'Existing doors and frames to be in proper working order.'},
    {'title': 'Door hardware by others', 'body': 'Electric locks, electric strikes, electrified exit devices, power transfers and other door hardware are by the door hardware package. We can furnish these if requested.'},
    {'title': 'Fire alarm by others', 'body': 'Fire alarm system, devices and fire alarm interface wiring by others.'},
    {'title': 'Power and pathway', 'body': '120V power, conduit, back boxes, sleeves and underground pathway by the electrical contractor.'},
    {'title': 'Network by others', 'body': 'Wireless access points and network switches by the owner or GC unless specified.'},
    {'title': 'Internet and ISP', 'body': 'Internet service, owner network configuration and ISP coordination.'},
    {'title': 'Bonds', 'body': 'Payment and performance bonds are not included. If required, bond cost will be added at cost.'},
    {'title': 'Deviations', 'body': 'Any deviation from the prints will be noted and priced as an alternate.'},
]


def quote_tax_rate(row=None, default=None):
    if default is None:
        default = DEFAULT_TAX_RATE
    raw = _rowcol(row, 'qbo_tax_rate', None) if row is not None else None
    if raw in (None, ''):
        return default
    try:
        rate = float(raw)
    except (TypeError, ValueError):
        return default
    if rate > 1:
        rate = rate / 100.0
    if rate < 0:
        return default
    return rate


def tax_rate_percent(rate):
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        return 0.0
    if 0 < rate <= 1:
        rate = rate * 100.0
    return rate


def normalize_item_type(raw):
    text = (raw or '').strip().lower()
    aliases = {
        'material': 'material', 'materials': 'material', 'equipment': 'material',
        'part': 'material', 'parts': 'material',
        'labor': 'labor', 'labour': 'labor',
        'service': 'service', 'services': 'service', 'trip': 'service', 'trips': 'service',
        'monthly': 'monthly',
    }
    return aliases.get(text, '')


def cost_input_value(val):
    """Editor display for cost: blank when missing or zero (legacy 0 is not distinguishable from null)."""
    if val in (None, ''):
        return ''
    try:
        if float(val) == 0:
            return ''
    except (TypeError, ValueError):
        return ''
    return '%g' % float(val)


def is_monthly_line(ln):
    kind = ln.get('kind') or 'item'
    if kind in ('group', 'tax', 'subtotal', 'discount'):
        return False
    if kind == 'monthly':
        return True
    if normalize_item_type(ln.get('item_type')) == 'monthly':
        return True
    unit = (ln.get('unit') or '').strip().lower()
    if unit in ('mo', 'month', 'months', '/mo', 'monthly'):
        return True
    text = ((ln.get('name') or '') + ' ' + (ln.get('description') or '')).lower()
    if 'billed separately' in text or 'per month' in text or '/mo' in text or 'monthly' in text:
        return True
    return False



QE_GRIP_SVG = (
    '<svg class="qe-grip-icon" viewBox="0 0 10 16" width="10" height="16" aria-hidden="true" focusable="false">'
    '<circle cx="3" cy="3" r="1.25"/><circle cx="7" cy="3" r="1.25"/>'
    '<circle cx="3" cy="8" r="1.25"/><circle cx="7" cy="8" r="1.25"/>'
    '<circle cx="3" cy="13" r="1.25"/><circle cx="7" cy="13" r="1.25"/>'
    '</svg>'
)


def qe_drag_btn(section=False):
    label = 'Drag section' if section else 'Drag to reorder'
    cls = 'qe-drag qe-sec-drag' if section else 'qe-drag'
    # A span, not a button: Chrome/Edge will not start an HTML5 drag from a <button>.
    return (
        '<span class="%s" draggable="true" title="%s" role="button" tabindex="0" aria-label="%s">%s</span>'
        % (cls, label, label, QE_GRIP_SVG)
    )


def qe_move_btns(section=False):
    if section:
        return (
            '<button type="button" class="qe-up" title="Move section up" aria-label="Move section up">\u25b2</button>'
            '<button type="button" class="qe-down" title="Move section down" aria-label="Move section down">\u25bc</button>'
        )
    return (
        '<button type="button" class="qe-up" title="Move up" aria-label="Move up">\u25b2</button>'
        '<button type="button" class="qe-down" title="Move down" aria-label="Move down">\u25bc</button>'
    )


def is_monthly_text_line(ln):
    """kind=text rows inferred as monthly (Brivo-style). Display only; do not convert."""
    return (ln.get('kind') or '') == 'text' and is_monthly_line(ln)


_MONTHLY_RATE_RE = re.compile(
    r'\$\s*([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)'
    r'\s*(?:/\s*mo(?:nth)?|per\s*month)',
    re.I,
)


def monthly_rate_of(ln):
    """Display-only monthly rate. Prefers sell/amount; else parses '$X/mo' or '$X per month'."""
    for key in ('sell', 'amount', 'line_total'):
        try:
            val = float(ln.get(key) or 0)
        except (TypeError, ValueError):
            val = 0.0
        if val:
            return money_tax(val)
    text = '%s %s' % (ln.get('name') or '', ln.get('description') or '')
    m = _MONTHLY_RATE_RE.search(text)
    if not m:
        return None
    try:
        return money_tax(m.group(1).replace(',', ''))
    except (TypeError, ValueError):
        return None


def infer_item_type(ln):
    explicit = normalize_item_type(ln.get('item_type') or ln.get('type') or ln.get('category'))
    if explicit:
        return explicit
    kind = ln.get('kind') or 'item'
    if kind != 'item':
        return ''
    if is_monthly_line(ln):
        return 'monthly'
    unit = (ln.get('unit') or '').strip().lower()
    name = ((ln.get('name') or '') + ' ' + (ln.get('description') or '')).lower()
    if 'h/' in unit or unit in ('hr', 'hrs', 'hour', 'hours', 'h') or re.search(r'\d+(?:\.\d+)?\s*h(?:\b|/)', unit):
        return 'labor'
    if unit in ('trip', 'trips') or name.strip().startswith('trip charges') or 'plan design' in name or 'permit fee' in name or 'as-built' in name:
        return 'service'
    if ln.get('taxable'):
        return 'material'
    return 'material'


def default_taxable_for_type(item_type):
    return item_type == 'material'


LINE_GROUP_ORDER = ('material', 'labor', 'service')
LINE_GROUP_LABELS = {'material': 'Parts', 'labor': 'Labor', 'service': 'Services'}


def line_group_type(ln):
    """Parts / Labor / Services bucket for a stored line. Monthly is its own section."""
    typ = infer_item_type(ln) or 'material'
    if typ == 'monthly' or is_monthly_line(ln):
        return 'monthly'
    if typ in ('labor', 'service'):
        return typ
    return 'material'


def group_lines_by_type(items):
    groups = {k: [] for k in LINE_GROUP_ORDER}
    for ln in items or []:
        kind = ln.get('kind') or 'item'
        if kind not in ('item', '', 'monthly', 'text'):
            continue
        typ = line_group_type(ln)
        if typ == 'monthly':
            continue
        groups[typ].append(ln)
    return groups


def grouped_lines_flat(items):
    """Display order: Parts, then Labor, then Services, with sub-header markers."""
    groups = group_lines_by_type(items)
    out = []
    for typ in LINE_GROUP_ORDER:
        rows = groups.get(typ) or []
        if not rows:
            continue
        out.append({
            '_group_head': True,
            'group_type': typ,
            'group_label': LINE_GROUP_LABELS[typ],
            'kind': 'grouphead',
        })
        for ln in rows:
            ln['group_type'] = typ
        out.extend(rows)
    return out


def is_after_total_line(ln):
    kind = ln.get('kind') or 'item'
    if kind in ('group', 'tax', 'subtotal', 'discount'):
        return False
    if ln.get('optional'):
        return True
    return is_monthly_line(ln)


def section_membership(lines):
    """Map each line index to its group header index, if any."""
    header_of = {}
    members = {}
    cur = None
    for i, ln in enumerate(lines or []):
        if (ln.get('kind') or '') == 'group':
            cur = i
            members[cur] = []
            continue
        if cur is not None:
            header_of[i] = cur
            members.setdefault(cur, []).append(i)
    return header_of, members



def _truthy_flag(val):
    return (val not in (None, '', 0, '0', 'false', 'False')) and bool(val)


def catalog_bundle_of(row):
    """Child parts that should be added when this catalog item is picked."""
    try:
        raw = row['bundle_json'] if row is not None and 'bundle_json' in row.keys() else ''
    except Exception:
        raw = (row or {}).get('bundle_json') if isinstance(row, dict) else ''
    try:
        data = json.loads(raw or '[]')
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    out = []
    for part in data:
        if not isinstance(part, dict):
            continue
        name = (part.get('name') or '').strip()
        if not name:
            continue
        try:
            ratio = float(part.get('qty_ratio') if part.get('qty_ratio') not in (None, '') else (part.get('qty') or 1))
        except (TypeError, ValueError):
            ratio = 1.0
        out.append({
            'name': name[:300],
            'qty_ratio': ratio if ratio > 0 else 1.0,
            'unit': (part.get('unit') or '')[:20],
            'cost': part.get('cost') or 0,
            'sell': part.get('sell') or 0,
            'item_type': (part.get('item_type') or 'material')[:20],
            'catalog_id': part.get('catalog_id') or None,
            'taxable': bool(part.get('taxable')) if 'taxable' in part else ((part.get('item_type') or 'material') == 'material'),
        })
    return out



def catalog_bundle_editor_html(parts):
    """Office-only bundle child rows on a catalog item form."""
    import fieldops_app as _fo
    h = _fo.h
    rows = list(parts or [])
    rows.append({'name': '', 'qty_ratio': 1, 'cost': '', 'sell': '', 'item_type': 'labor', 'unit': ''})
    bits = ['<details class="cat-bundle"><summary>Bundle parts</summary>',
            '<p class="muted">When this item is added to a quote, these parts are added too. You can edit them on the quote after.</p>']
    for part in rows:
        typ = (part.get('item_type') or 'labor')
        def sel(val, cur):
            return ' selected' if val == cur else ''
        cost = part.get('cost')
        sell = part.get('sell')
        bits.append(
            '<div class="cat-bundle-row">'
            '<input name="bundle_name" value="%s" placeholder="Part name">'
            '<input name="bundle_qty" type="number" step="any" min="0" value="%s" title="Qty per parent" placeholder="Qty">'
            '<select name="bundle_item_type">'
            '<option value="material"%s>Product</option>'
            '<option value="labor"%s>Labor</option>'
            '<option value="service"%s>Service</option>'
            '<option value="monthly"%s>Monthly</option>'
            '</select>'
            '<input name="bundle_cost" type="number" step="0.01" min="0" value="%s" placeholder="Cost">'
            '<input name="bundle_sell" type="number" step="0.01" min="0" value="%s" placeholder="Price">'
            '<input type="hidden" name="bundle_unit" value="%s">'
            '<input type="hidden" name="bundle_catalog_id" value="%s">'
            '</div>' % (
                h(part.get('name') or ''),
                h(('%g' % part['qty_ratio']) if part.get('qty_ratio') not in (None, '') else '1'),
                sel('material', typ), sel('labor', typ), sel('service', typ), sel('monthly', typ),
                h(('' if cost in (None, '') else '%g' % float(cost or 0))),
                h(('' if sell in (None, '') else '%g' % float(sell or 0))),
                h(part.get('unit') or ''),
                h(str(part.get('catalog_id') or '')),
            )
        )
    bits.append('</details>')
    return ''.join(bits)


def parse_bundle_from_form(form, prefix='bundle'):
    """Read repeating bundle child fields from a catalog form."""
    if not hasattr(form, 'getlist'):
        return []
    names = form.getlist(prefix + '_name')
    qtys = form.getlist(prefix + '_qty')
    costs = form.getlist(prefix + '_cost')
    sells = form.getlist(prefix + '_sell')
    types = form.getlist(prefix + '_item_type')
    units = form.getlist(prefix + '_unit')
    cids = form.getlist(prefix + '_catalog_id')
    out = []
    for i, name in enumerate(names):
        name = (name or '').strip()
        if not name:
            continue
        try:
            qty = float(qtys[i] if i < len(qtys) and qtys[i] not in (None, '') else 1)
        except (TypeError, ValueError):
            qty = 1.0
        try:
            cost = float(costs[i] if i < len(costs) and costs[i] not in (None, '') else 0)
        except (TypeError, ValueError):
            cost = 0
        try:
            sell = float(sells[i] if i < len(sells) and sells[i] not in (None, '') else 0)
        except (TypeError, ValueError):
            sell = 0
        typ = (types[i] if i < len(types) else 'material') or 'material'
        out.append({
            'name': name[:300],
            'qty_ratio': qty if qty > 0 else 1.0,
            'cost': cost,
            'sell': sell,
            'item_type': typ[:20],
            'unit': (units[i] if i < len(units) else '') or '',
            'catalog_id': int(cids[i]) if i < len(cids) and str(cids[i]).isdigit() else None,
        })
    return out


def expand_catalog_pick(item, qty=1):
    """Parent catalog line plus any bundle children, with quantities scaled by the pick qty."""
    try:
        qty = float(qty if qty not in (None, '') else 1)
    except (TypeError, ValueError):
        qty = 1.0
    if qty <= 0:
        qty = 1.0
    parent = {
        'name': (item.get('name') if isinstance(item, dict) else item['name']) or '',
        'qty': qty,
        'cost': item['cost'] if not isinstance(item, dict) else item.get('cost') or 0,
        'sell': item['sell'] if not isinstance(item, dict) else item.get('sell') or 0,
        'unit': (item['unit'] if not isinstance(item, dict) else item.get('unit')) or '',
        'catalog_id': item['id'] if not isinstance(item, dict) else item.get('id') or item.get('catalog_id'),
        'item_type': 'material',
        'taxable': True,
        'kind': 'item',
    }
    lines = [parent]
    cid = parent['catalog_id']
    for part in catalog_bundle_of(item):
        child_qty = round(qty * float(part['qty_ratio'] or 1), 4)
        typ = part.get('item_type') or 'material'
        lines.append({
            'name': part['name'],
            'qty': child_qty,
            'cost': part.get('cost') or 0,
            'sell': part.get('sell') or 0,
            'unit': part.get('unit') or '',
            'catalog_id': part.get('catalog_id'),
            'item_type': typ,
            'taxable': typ == 'material',
            'kind': 'item',
            'bundle_parent': cid,
        })
    return lines


def package_groups_info(lines):
    """Pick-one groups keyed by package_group on section headers."""
    groups = {}
    for i, ln in enumerate(lines or []):
        if (ln.get('kind') or '') != 'group':
            continue
        gid = (ln.get('package_group') or '').strip()
        if not gid:
            continue
        rec = groups.setdefault(gid, {'id': gid, 'headers': [], 'recommended': None, 'tiers': {}})
        rec['headers'].append(i)
        tier = (ln.get('package_tier') or '').strip().lower() or ('tier%d' % len(rec['headers']))
        rec['tiers'][tier] = i
        if ln.get('package_recommended') and rec['recommended'] is None:
            rec['recommended'] = i
    for rec in groups.values():
        if rec['recommended'] is None and rec['headers']:
            rec['recommended'] = rec['headers'][0]
    return groups


def package_index_set(lines):
    """Every line that belongs to a good/better/best (or other pick-one) package."""
    header_of, members = section_membership(lines)
    out = set()
    for i, ln in enumerate(lines or []):
        if (ln.get('kind') or '') == 'group' and (ln.get('package_group') or '').strip():
            out.add(i)
            out.update(members.get(i) or [])
    return out


def missing_package_picks(lines, selected):
    sel = set(selected or [])
    missing = []
    for gid, info in package_groups_info(lines).items():
        if not any(h in sel for h in info['headers']):
            missing.append(gid)
    return missing


def default_package_selected(lines):
    sel = set()
    for info in package_groups_info(lines).values():
        if info['recommended'] is not None:
            sel.add(info['recommended'])
    return sel


def optional_line_indexes(lines):
    """Indexes of optional group headers, every line in those groups, and optional items."""
    _header_of, members = section_membership(lines)
    out = set()
    for i, ln in enumerate(lines or []):
        if (ln.get('kind') or '') == 'group' and ln.get('optional'):
            out.add(i)
            out.update(members.get(i) or [])
        elif ln.get('optional'):
            out.add(i)
    return out


def expand_selected(lines, selected):
    """If an optional section header is ticked, include every line in that section."""
    if selected is None:
        return None
    sel = set(selected)
    _header_of, members = section_membership(lines)
    for hdr, mems in members.items():
        if hdr in sel:
            sel.update(mems)
            sel.add(hdr)
    return sel


def has_manual_tax_lines(lines, selected=None):
    opt_set = optional_line_indexes(lines)
    sel = expand_selected(lines, selected)
    for i, ln in enumerate(lines or []):
        if (ln.get('kind') or '') != 'tax':
            continue
        if i in opt_set and (sel is None or i not in sel):
            continue
        if ln.get('optional') and (sel is None or i not in sel):
            continue
        return True
    return False


def _as_tax_rate(rate, default=None):
    if default is None:
        default = DEFAULT_TAX_RATE
    if rate is None or rate == '':
        return default
    try:
        rate = float(rate)
    except (TypeError, ValueError):
        return default
    if rate > 1:
        rate = rate / 100.0
    if rate < 0:
        return default
    return rate


def apply_section_tax_lines(lines, tax_rate=None):
    """Write each section's tax line amount as rate x taxable items, half-up.

    Keeps one tax line per section (the first keeps the amount; any extras
    are zeroed). Quotes with no tax lines are left alone. Does not add lines.
    Monthly and after-total items stay out of the base. The stored name is
    'Sales tax (8.25%)' using the quote rate.
    """
    if not lines:
        return lines
    rate = _as_tax_rate(tax_rate)
    label = sales_tax_label(rate)
    # Treat every section as included so optional sections still store the
    # tax they would charge if the client ticks them.
    selected = set(range(len(lines)))
    sections, _after = section_groups(lines)
    for sec in sections:
        tax_entries = sec.get('tax_lines') or []
        if not tax_entries:
            continue
        tax = section_breakdown(sec, selected=selected, tax_rate=rate,
                                manual_quote_tax=False, lines=lines)['tax']
        for i, entry in enumerate(tax_entries):
            ln = entry['line']
            if i == 0:
                ln['amount'] = tax
                ln['name'] = label
            else:
                ln['amount'] = 0.0
    return lines


def apply_section_subtotal_lines(lines, tax_rate=None):
    """Write each section's subtotal line to the computed section total (items + tax).

    A trailing QBO-style subtotal that matches the quote subtotal is left
    alone so it can still be hidden as a duplicate of the summary.
    """
    if not lines:
        return lines
    rate = _as_tax_rate(tax_rate)
    selected = set(range(len(lines)))
    hide = trailing_duplicate_subtotal_index(
        lines, quote_totals(lines, selected, tax_rate=rate)['subtotal']
    )
    sections, _after = section_groups(lines)
    for sec in sections:
        ln = sec.get('subtotal_line')
        if not ln or sec.get('subtotal_idx') == hide:
            continue
        ln['amount'] = section_breakdown(
            sec, selected=selected, tax_rate=rate, manual_quote_tax=False, lines=lines
        )['total']
    return lines


def prune_empty_sections(lines):
    """Drop header, tax, and subtotal lines for sections with no item or text lines.

    Monthly / after-total lines stay. Used on save so a cleared section does
    not come back on the client page.
    """
    if not lines:
        return lines
    sections, _after = section_groups(lines)
    drop = set()
    for sec in sections:
        if section_has_client_items(sec):
            continue
        if sec.get('header_idx') is not None:
            drop.add(sec['header_idx'])
        for e in sec.get('tax_lines') or []:
            drop.add(e['idx'])
        if sec.get('subtotal_idx') is not None:
            drop.add(sec['subtotal_idx'])
        for i, ln in zip(sec.get('indexes') or [], sec.get('items') or []):
            kind = ln.get('kind') or 'item'
            if kind in ('item', '', 'monthly', 'text', 'description'):
                drop.add(i)
    if not drop:
        return lines
    return [ln for i, ln in enumerate(lines) if i not in drop]


def included_item(ln, i, selected, lines=None, opt_set=None, sel=None):
    kind = ln.get('kind') or 'item'
    if kind not in ('item', ''):
        return False
    if is_monthly_line(ln):
        return False
    pkg_set = package_index_set(lines) if lines is not None else set()
    if sel is None and lines is not None:
        # Office / list: recommended package only. Optionals stay out unless selected.
        if selected is None:
            sel = expand_selected(lines, default_package_selected(lines))
        else:
            sel = expand_selected(lines, selected)
    elif sel is None:
        sel = selected
    if opt_set is None and lines is not None:
        opt_set = optional_line_indexes(lines)
    if i in pkg_set:
        return sel is not None and i in sel
    optional = bool(ln.get('optional')) or (opt_set is not None and i in opt_set)
    if optional:
        return selected is not None and sel is not None and i in sel
    return True


def section_groups(lines, selected=None):
    """Split lines into named sections plus after-total (options and monthly) lines."""
    sections = []
    after = []
    def blank_section():
        return {'name': '', 'items': [], 'indexes': [], 'tax_lines': [],
                'subtotal_line': None, 'subtotal_idx': None, 'header': None,
                'header_idx': None, 'optional': False}

    current = blank_section()

    def flush():
        nonlocal current
        if current['name'] or current['items'] or current['tax_lines'] or current['header']:
            sections.append(current)
        current = blank_section()

    for i, ln in enumerate(lines or []):
        kind = ln.get('kind') or 'item'
        in_opt_sec = bool(current.get('optional'))
        if is_monthly_line(ln) or (is_after_total_line(ln) and not in_opt_sec):
            after.append({'idx': i, 'line': ln})
            continue
        if kind == 'group':
            if current['name'] or current['items'] or current['tax_lines'] or current['header']:
                flush()
            current['name'] = (ln.get('name') or '').strip()
            current['header'] = ln
            current['header_idx'] = i
            current['optional'] = bool(ln.get('optional'))
            continue
        if kind == 'tax':
            current['tax_lines'].append({'idx': i, 'line': ln})
            continue
        if kind == 'subtotal':
            current['subtotal_line'] = ln
            current['subtotal_idx'] = i
            flush()
            continue
        current['items'].append(ln)
        current['indexes'].append(i)
    if current['name'] or current['items'] or current['tax_lines'] or current['header']:
        flush()
    return sections, after


def section_breakdown(section, selected=None, tax_rate=DEFAULT_TAX_RATE, manual_quote_tax=False, lines=None):
    mat = lab = svc = 0.0
    taxable_base = 0.0
    sec_optional = bool(section.get('optional') or (section.get('header') or {}).get('optional'))
    header_idx = section.get('header_idx')
    sec_selected = True
    if sec_optional:
        sec_selected = selected is not None and (
            (header_idx is not None and header_idx in selected)
            or any((j in selected) for j in (section.get('indexes') or []))
        )
    for ln, i in zip(section.get('items') or [], section.get('indexes') or []):
        if sec_optional and not sec_selected:
            continue
        if not included_item(ln, i, selected, lines=lines):
            continue
        amt = line_amount(ln)
        typ = infer_item_type(ln)
        if typ == 'labor':
            lab += amt
        elif typ == 'service':
            svc += amt
        else:
            mat += amt
        if ln.get('taxable'):
            taxable_base += amt
    # Tax lines (imported or otherwise) follow the Tax checkboxes: rate x
    # this section's taxable item amounts, half-up. Stored tax line amounts
    # are not used. A section that is optional and not selected stays at 0.
    if sec_optional and not sec_selected:
        tax = 0.0
    else:
        tax = money_tax(Decimal(str(taxable_base)) * Decimal(str(tax_rate or 0)))
    total = money_tax(mat + lab + svc + tax)
    return {
        'name': section.get('name') or '',
        'count': len(section.get('indexes') or []),
        'materials': money_tax(mat),
        'labor': money_tax(lab),
        'services': money_tax(svc),
        'tax': tax,
        'total': total,
        'taxable_base': money_tax(taxable_base),
    }


def get_text_templates(conn, org_id=None):
    try:
        import fieldops_orgs as _orgs
        raw = _orgs.org_setting(conn, QUOTE_TEMPLATES_KEY, org_id=org_id, default='')
    except Exception:
        try:
            row = conn.execute('SELECT value FROM settings WHERE key=?', (QUOTE_TEMPLATES_KEY,)).fetchone()
            raw = (row['value'] if row else '') or ''
        except Exception:
            raw = ''
    templates = []
    text = (raw or '').strip()
    if text:
        try:
            data = json.loads(text)
            if isinstance(data, list):
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    title = (item.get('title') or '').strip()[:80]
                    body = (item.get('body') or '').strip()[:1000]
                    if title or body:
                        templates.append({'title': title or 'Template', 'body': body})
        except Exception:
            templates = []
    if not templates:
        templates = [dict(x) for x in DEFAULT_TEXT_TEMPLATES]
    return templates


def set_text_templates(conn, templates, org_id=None):
    clean = []
    for item in templates or []:
        if not isinstance(item, dict):
            continue
        title = (item.get('title') or '').strip()[:80]
        body = (item.get('body') or '').strip()[:1000]
        if title or body:
            clean.append({'title': title or 'Template', 'body': body})
    payload = json.dumps(clean)
    try:
        import fieldops_orgs as _orgs
        _orgs.set_org_setting(conn, QUOTE_TEMPLATES_KEY, payload, org_id=org_id)
        return None
    except Exception:
        conn.execute('INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)',
                     (QUOTE_TEMPLATES_KEY, payload))
        return None


def parse_quote_lines_csv(text):
    """Parse pasted or uploaded line-item CSV. Returns (lines, errors)."""
    lines = []
    errors = []
    raw = (text or '').lstrip('\ufeff').strip()
    if not raw:
        return lines, ['Nothing to import.']
    f = io.StringIO(raw)
    sample = raw[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',\t;')
    except Exception:
        dialect = csv.excel
    first = sample.splitlines()[0] if sample.splitlines() else ''
    header_bits = re.split(r'[,\t;]', first.lower())
    known = {'qty', 'quantity', 'desc', 'description', 'name', 'item', 'unit', 'uom',
             'sell', 'price', 'rate', 'unit_price', 'sell_price', 'taxable', 'tax',
             'section', 'package', 'group', 'cost', 'type', 'item_type', 'category',
             'optional', 'option'}
    has_header = any((h or '').strip().strip('"') in known for h in header_bits)
    if has_header:
        reader = csv.DictReader(f, dialect=dialect)
        fields = {(n or '').strip().lower().replace(' ', '_'): n for n in (reader.fieldnames or [])}

        def cell(row, *keys):
            for k in keys:
                src = fields.get(k)
                if src and row.get(src) not in (None, ''):
                    return str(row.get(src)).strip()
            return ''

        rows = list(reader)
        start = 2
    else:
        reader = csv.reader(f, dialect=dialect)
        rows = list(reader)
        start = 1
        fields = {}

        def cell(row, *keys):
            return ''

    current_section = ''
    for offset, row in enumerate(rows):
        i = start + offset
        if has_header:
            if not any((v or '').strip() for v in row.values()):
                continue
            name = cell(row, 'name', 'item')
            desc = cell(row, 'desc', 'description')
            qty_s = cell(row, 'qty', 'quantity')
            unit = cell(row, 'unit', 'uom')
            sell_s = cell(row, 'sell', 'price', 'rate', 'unit_price', 'sell_price')
            cost_s = cell(row, 'cost')
            tax_s = cell(row, 'taxable', 'tax')
            section = cell(row, 'section', 'package', 'group')
            typ = normalize_item_type(cell(row, 'item_type', 'type', 'category'))
            opt_s = cell(row, 'optional', 'option')
        else:
            if not any((v or '').strip() for v in row):
                continue
            # qty, desc, unit, sell, taxable, section, [cost]
            vals = list(row) + [''] * 8
            qty_s, desc, unit, sell_s, tax_s, section = [str(vals[j] or '').strip() for j in range(6)]
            cost_s = str(vals[6] or '').strip()
            typ = ''
            opt_s = ''
            name = ''
        if section:
            current_section = section
        if not name and not desc:
            if section:
                continue
            errors.append('Row %d: description is required.' % i)
            continue
        try:
            qty = float(qty_s) if qty_s != '' else 1
        except ValueError:
            errors.append('Row %d: qty must be a number.' % i)
            continue
        try:
            sell = float(sell_s) if sell_s != '' else 0
        except ValueError:
            errors.append('Row %d: sell must be a number.' % i)
            continue
        cost = 0
        if cost_s:
            try:
                cost = float(cost_s)
            except ValueError:
                errors.append('Row %d: cost must be a number.' % i)
                continue
            if sell_s == '' and cost > 0:
                sell = sell_from_cost(cost)
        typ = typ or infer_item_type({'name': name or desc, 'description': desc, 'unit': unit,
                                      'taxable': False, 'item_type': typ})
        if typ == 'monthly':
            typ = 'monthly'
        tax_s_l = tax_s.lower()
        if tax_s_l in ('1', 'y', 'yes', 'true', 'on', 't'):
            taxable = True
        elif tax_s_l in ('0', 'n', 'no', 'false', 'off', 'f'):
            taxable = False
        else:
            taxable = default_taxable_for_type(typ if typ != 'monthly' else 'service')
        optional = opt_s.lower() in ('1', 'y', 'yes', 'true', 'on', 't', 'optional', 'option')
        if typ == 'monthly':
            optional = False
        lines.append({
            'name': (name or desc.split('\n', 1)[0])[:300],
            'description': desc,
            'qty': qty,
            'unit': unit[:20],
            'cost': cost,
            'sell': sell,
            'taxable': taxable,
            'optional': optional,
            'kind': 'monthly' if typ == 'monthly' else 'item',
            'item_type': 'monthly' if typ == 'monthly' else typ,
            'section': current_section,
        })
    # Insert group headers when section changes
    out = []
    last = None
    for ln in lines:
        sec = (ln.get('section') or '').strip()
        if sec and sec != last:
            out.append({'name': sec, 'description': '', 'qty': 0, 'unit': '', 'cost': 0, 'sell': 0,
                        'taxable': False, 'optional': False, 'kind': 'group', 'item_type': '', 'section': sec})
            last = sec
        out.append(ln)
    return out, errors



def add_days(iso_date, days=VALID_DAYS):
    try:
        return (datetime.strptime(str(iso_date)[:10], '%Y-%m-%d').date() + timedelta(days=days)).isoformat()
    except (TypeError, ValueError):
        return ''



def init_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS catalog_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        sku TEXT,
        unit TEXT,
        category TEXT,
        cost REAL DEFAULT 0,
        sell REAL DEFAULT 0,
        active INTEGER DEFAULT 1,
        created_at TEXT,
        updated_at TEXT
    )''')
    conn.execute('''CREATE TABLE IF NOT EXISTS quotes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        opportunity_id INTEGER,
        job_id TEXT,
        company_id INTEGER,
        site_id INTEGER,
        contact_id INTEGER,
        title TEXT,
        version INTEGER DEFAULT 1,
        parent_id INTEGER,
        status TEXT DEFAULT 'draft',
        notes TEXT,
        lines_json TEXT,
        token TEXT,
        opened_at TEXT,
        open_count INTEGER DEFAULT 0,
        accepted_at TEXT,
        accepted_name TEXT,
        signature TEXT,
        accepted_ip TEXT,
        total REAL DEFAULT 0,
        created_by TEXT,
        created_at TEXT,
        updated_at TEXT
    )''')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_quotes_opp ON quotes(opportunity_id)')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_quotes_token ON quotes(token)')
    for col in ('terms_text TEXT', 'clarifications TEXT', 'sent_at TEXT', 'terms_agreed_at TEXT',
                'qbo_customer_memo TEXT', 'qbo_bill_to TEXT', 'qbo_ship_to TEXT', 'qbo_expiration TEXT',
                'qbo_tax_rate REAL', 'qbo_tax_amount REAL', 'qbo_discount_amount REAL', 'qbo_subtotal REAL',
                'qbo_import_hash TEXT', 'qbo_imported_at TEXT',
                'quote_date TEXT', 'valid_until_manual INTEGER DEFAULT 0',
                'accepted_selected_json TEXT',
                'archived INTEGER DEFAULT 0', 'archived_at TEXT', 'archived_by TEXT',
                'milestones_json TEXT',
                'proposal_group_by TEXT',
                'last_opened_at TEXT', 'open_alert_at TEXT'):
        _add_col(conn, 'quotes', col)
    _add_col(conn, 'catalog_items', 'bundle_json TEXT')
    try:
        seed_default_terms(conn)
    except Exception:
        pass
    conn.execute('CREATE INDEX IF NOT EXISTS ix_catalog_name ON catalog_items(name)')


def lines_of(row):
    try:
        data = json.loads(row['lines_json'] or '[]')
    except Exception:
        data = []
    return data if isinstance(data, list) else []


def freeze_line(name, qty, cost, sell, optional=False, catalog_id=None, unit='', source='', plan_key='',
                description='', kind='item', amount=None, taxable=False, qbo_line_id='', item_type='', hours=None, scope='',
                area='', package_group='', package_tier='', package_recommended=False,
                hide_qty=False, hide_price=False, hide_lines=False, section_total_only=False,
                bundle_parent=''):
    kind = (kind or 'item') or 'item'
    try:
        qty = float(qty if qty is not None else 0)
    except (TypeError, ValueError):
        qty = 0
    if cost in (None, ''):
        cost = None
    else:
        try:
            cost = float(cost)
        except (TypeError, ValueError):
            cost = None
    try:
        sell = float(sell or 0) if sell is not None else 0
    except (TypeError, ValueError):
        sell = 0
    if kind == 'item' and sell <= 0 and cost is not None and cost > 0 and not description and amount in (None, '', 0, 0.0):
        sell = sell_from_cost(cost)
    qty = qty if kind in ('text', 'subtotal', 'group', 'tax', 'discount') else max(0, qty)
    desc = description if isinstance(description, str) else ('' if description is None else str(description))
    name = (name or '').strip()
    if not name and desc:
        name = desc.split('\n', 1)[0][:300]
    line_total = None
    if amount is not None and amount != '':
        try:
            line_total = round(float(amount), 2)
        except (TypeError, ValueError):
            line_total = None
    if line_total is None:
        if kind == 'discount':
            line_total = -abs(round(qty * sell if sell and qty else sell, 2))
        elif kind in ('tax', 'subtotal', 'group'):
            line_total = round(float(sell or 0), 2)
        elif kind == 'text':
            line_total = 0.0
        else:
            line_total = money_tax(Decimal(str(qty or 0)) * Decimal(str(sell or 0)))
    # Keep rate precision (some QBO unit prices are more than 2 decimals).
    if kind == 'item':
        sell_out = round(sell, 6) if sell else 0
    else:
        sell_out = round(sell, 2)
    out = {
        'name': name[:300],
        'description': desc,
        'qty': qty,
        'unit': (unit or '')[:20],
        'cost': (None if cost is None else round(cost, 2)),
        'sell': sell_out,
        'optional': bool(optional),
        'catalog_id': catalog_id,
        'line_total': line_total,
        'kind': kind,
        'taxable': bool(taxable),
    }
    if amount is not None and amount != '':
        try:
            out['amount'] = round(float(amount), 2)
        except (TypeError, ValueError):
            out['amount'] = line_total
    else:
        out['amount'] = line_total
    if qbo_line_id:
        out['qbo_line_id'] = str(qbo_line_id)
    if source:
        out['source'] = source
        out['plan_key'] = plan_key or ''
    if kind == 'item':
        out['item_type'] = normalize_item_type(item_type) or infer_item_type(out)
    else:
        out['item_type'] = normalize_item_type(item_type) or ('' if kind != 'monthly' else 'monthly')
    if hours not in (None, ''):
        try:
            hv = float(hours)
            if hv:
                out['hours'] = hv
        except (TypeError, ValueError):
            pass
    scope = (scope or '').strip()
    if scope:
        out['scope'] = scope[:2000]
    area = (area or '').strip()
    if area:
        out['area'] = area[:80]
    package_group = (package_group or '').strip()
    if package_group:
        out['package_group'] = package_group[:80]
        tier = (package_tier or '').strip().lower()[:20]
        if tier:
            out['package_tier'] = tier
        if package_recommended:
            out['package_recommended'] = True
    if hide_qty:
        out['hide_qty'] = True
    if hide_price:
        out['hide_price'] = True
    if hide_lines:
        out['hide_lines'] = True
    if section_total_only:
        out['section_total_only'] = True
    if bundle_parent not in (None, ''):
        out['bundle_parent'] = str(bundle_parent)[:40]
    return out


def line_amount(ln):
    kind = ln.get('kind') or 'item'
    if kind in ('text', 'description', 'group', 'subtotal'):
        return 0.0
    if kind == 'tax':
        return 0.0
    if kind == 'discount':
        return 0.0
    if ln.get('amount') not in (None, ''):
        try:
            return money_tax(ln['amount'])
        except (TypeError, ValueError):
            pass
    try:
        return money_tax(Decimal(str(ln.get('qty') or 0)) * Decimal(str(ln.get('sell') or 0)))
    except (TypeError, ValueError):
        return 0.0


def quote_totals(lines, selected=None, tax_amount=None, discount_amount=None, tax_rate=None):
    """selected is a set of optional line indexes the client ticked. None means all required plus no add-ons.

    If the quote has kind=tax lines, each section's tax is tax_rate times that
    section's taxable item amounts, half-up, then summed. Stored tax line
    amounts are not used. Quotes without tax lines keep auto-tax on taxable
    items (or tax_amount when it is provided). Monthly and after-total lines
    stay out of section tax; on auto-tax quotes only, a selected taxable
    after-total add-on is still taxed. Optional items stay out unless ticked.
    """
    base = 0
    addons = 0
    discount = 0.0 if discount_amount is None else abs(float(discount_amount or 0))
    tax = 0.0 if tax_amount is None else float(tax_amount or 0)
    saw_tax = tax_amount is not None
    saw_disc = discount_amount is not None
    opt_set = optional_line_indexes(lines)
    sel = expand_selected(lines, selected)
    for i, ln in enumerate(lines or []):
        kind = ln.get('kind') or 'item'
        if kind == 'tax':
            if not saw_tax:
                if i in opt_set and (sel is None or i not in sel):
                    continue
                tax += float(ln.get('amount') or ln.get('sell') or ln.get('line_total') or 0)
            continue
        if kind == 'discount':
            if not saw_disc:
                discount += abs(float(ln.get('amount') or ln.get('sell') or 0))
            continue
        if kind not in ('item', ''):
            continue
        if is_monthly_line(ln):
            continue
        if not included_item(ln, i, selected, lines=lines, opt_set=opt_set):
            continue
        amt = line_amount(ln)
        if ln.get('optional') or i in opt_set:
            addons += amt
        else:
            base += amt
    subtotal = money_tax(base + addons)
    discount = round(discount, 2)
    has_tax_lines = has_manual_tax_lines(lines, selected)
    # Tax lines follow the Tax checkboxes. tax_amount is only a lock when the
    # quote has no tax lines (legacy QBO import amounts).
    if has_tax_lines or not saw_tax:
        rate = DEFAULT_TAX_RATE if tax_rate is None else tax_rate
        if rate > 1:
            rate = rate / 100.0
        sections, _after = section_groups(lines, selected)
        tax = 0.0
        if not sections:
            sections = [{'name': '', 'items': [ln for i, ln in enumerate(lines or []) if included_item(ln, i, selected, lines=lines)],
                         'indexes': [i for i, ln in enumerate(lines or []) if included_item(ln, i, selected, lines=lines)],
                         'tax_lines': [], 'subtotal_line': None, 'header': None, 'optional': False}]
        for sec in sections:
            tax += section_breakdown(sec, selected, tax_rate=rate, manual_quote_tax=False, lines=lines)['tax']
        # Auto-tax quotes (no tax lines) still tax selected after-total add-ons.
        # Quotes with section tax lines leave monthly / after-total items out.
        if not has_tax_lines:
            for i, ln in enumerate(lines or []):
                if included_item(ln, i, selected, lines=lines) and ln.get('taxable') and is_after_total_line(ln):
                    tax += money_tax(Decimal(str(line_amount(ln))) * Decimal(str(rate or 0)))
        tax = money_tax(tax)
    else:
        tax = round(tax, 2)
    total = round(subtotal - discount + tax, 2)
    return {
        'base': round(base, 2),
        'addons': round(addons, 2),
        'subtotal': subtotal,
        'discount': discount,
        'tax': tax,
        'total': total,
    }

def quote_display_totals(row, selected=None):
    """Job totals for lists and the editor: same rules as the sticky footer.

    Monthly items stay out of the job total. Tax lines follow the Tax
    checkboxes the same way the editor does.
    """
    lines = lines_of(row)
    tax_amt = _rowcol(row, 'qbo_tax_amount', None)
    if tax_amt in ('',):
        tax_amt = None
    disc = _rowcol(row, 'qbo_discount_amount', None)
    if disc in ('',):
        disc = None
    return quote_totals(
        lines,
        selected=selected,
        tax_amount=tax_amt,
        discount_amount=disc,
        tax_rate=quote_tax_rate(row),
    )


def quote_list_total(row):
    """Dollar amount shown on quote lists and search, matching the editor total."""
    try:
        return quote_display_totals(row)['total']
    except Exception:
        try:
            return round(float(row['total'] or 0), 2)
        except (TypeError, ValueError, Exception):
            return 0.0


def quote_cost_totals(lines):
    """Cost, sell, margin and markup for the quote builder (office and estimator)."""
    cost = 0.0
    sell = 0.0
    for i, ln in enumerate(lines or []):
        if (ln.get('kind') or 'item') not in ('item', ''):
            continue
        if is_monthly_line(ln):
            continue
        if not included_item(ln, i, None, lines=lines):
            continue
        try:
            qty = float(ln.get('qty') or 0)
        except (TypeError, ValueError):
            qty = 0
        try:
            cost += qty * float(ln.get('cost') or 0)
        except (TypeError, ValueError):
            pass
        sell += line_amount(ln)
    cost = round(cost, 2)
    sell = round(sell, 2)
    margin = round(sell - cost, 2)
    margin_pct = round((margin / sell) * 100, 1) if sell else 0.0
    markup_pct = round((margin / cost) * 100, 1) if cost else 0.0
    return {'cost': cost, 'sell': sell, 'margin': margin, 'margin_pct': margin_pct, 'markup_pct': markup_pct}


def import_catalog_csv(conn, text, created_by=''):
    """Return (added, updated, errors). Sell defaults to cost plus 25 percent."""
    added = updated = 0
    errors = []
    f = io.StringIO(text or '')
    # strip BOM
    sample = f.read(4); f.seek(0)
    try:
        reader = csv.DictReader(f)
    except Exception as e:
        return 0, 0, ['Could not read that file.']
    if not reader.fieldnames:
        return 0, 0, ['The file needs a header row (name, cost, sell).']
    fields = { (n or '').strip().lower().replace(' ', '_'): n for n in reader.fieldnames }
    def cell(row, *keys):
        for k in keys:
            src = fields.get(k)
            if src and row.get(src) not in (None, ''):
                return str(row.get(src)).strip()
        return ''
    when = now_iso()
    for i, row in enumerate(reader, start=2):
        name = cell(row, 'name', 'item', 'description', 'product')
        if not name:
            errors.append('Row %d: name is required.' % i)
            continue
        cost_s = cell(row, 'cost', 'unit_cost', 'our_cost')
        sell_s = cell(row, 'sell', 'price', 'unit_price', 'sell_price')
        try:
            cost = float(cost_s or 0)
        except ValueError:
            errors.append('Row %d: cost must be a number.' % i); continue
        try:
            sell = float(sell_s) if sell_s else sell_from_cost(cost)
        except ValueError:
            errors.append('Row %d: sell must be a number.' % i); continue
        sku = cell(row, 'sku', 'item_no', 'part')
        unit = cell(row, 'unit', 'uom')
        category = cell(row, 'category', 'group')
        existing = None
        if sku:
            existing = conn.execute('SELECT id FROM catalog_items WHERE LOWER(TRIM(IFNULL(sku,"")))=?', (sku.lower(),)).fetchone()
        if not existing:
            existing = conn.execute(
                'SELECT id FROM catalog_items WHERE LOWER(TRIM(name))=? AND LOWER(TRIM(IFNULL(sku,"")))=?',
                (name.lower(), (sku or '').lower())).fetchone()
        if existing:
            conn.execute(
                'UPDATE catalog_items SET name=?,sku=?,unit=?,category=?,cost=?,sell=?,active=1,updated_at=? WHERE id=?',
                (name[:200], sku[:40], unit[:20], category[:80], cost, sell, when, existing['id']))
            updated += 1
        else:
            conn.execute(
                'INSERT INTO catalog_items (name,sku,unit,category,cost,sell,active,created_at,updated_at) VALUES (?,?,?,?,?,?,1,?,?)',
                (name[:200], sku[:40], unit[:20], category[:80], cost, sell, when, when))
            added += 1
    return added, updated, errors


def next_version(conn, opportunity_id, parent_id=None):
    if parent_id:
        row = conn.execute('SELECT version FROM quotes WHERE id=?', (parent_id,)).fetchone()
        return int(row['version'] or 1) + 1 if row else 1
    if opportunity_id:
        top = conn.execute(
            'SELECT MAX(version) AS v FROM quotes WHERE opportunity_id=?', (opportunity_id,)).fetchone()
        return int(top['v'] or 0) + 1
    return 1



def _apply_quote_meta(conn, quote_id, data):
    """Persist date, valid-until and tax rate when the editor sent them. Leaves other columns alone."""
    if not data or not quote_id:
        return
    cols = _cols(conn, 'quotes')
    sets, args = [], []
    if 'quote_date' in data and 'quote_date' in cols:
        val = (data.get('quote_date') or '')[:10] or None
        sets.append('quote_date=?'); args.append(val)
    if 'valid_until' in data and 'qbo_expiration' in cols:
        val = (data.get('valid_until') or '')[:10] or None
        sets.append('qbo_expiration=?'); args.append(val)
    if 'valid_until_manual' in data and 'valid_until_manual' in cols:
        sets.append('valid_until_manual=?'); args.append(1 if data.get('valid_until_manual') else 0)
    if 'tax_rate' in data and 'qbo_tax_rate' in cols:
        rate = data.get('tax_rate')
        try:
            rate = float(rate) if rate not in (None, '') else None
        except (TypeError, ValueError):
            rate = None
        if rate is not None and rate > 1:
            rate = rate / 100.0
        sets.append('qbo_tax_rate=?'); args.append(rate)
    if 'milestones' in data and 'milestones_json' in cols:
        miles = parse_milestones(data.get('milestones')) or default_milestones()
        sets.append('milestones_json=?'); args.append(json.dumps(miles))
    if 'proposal_group_by' in data and 'proposal_group_by' in cols:
        val = (data.get('proposal_group_by') or 'system').strip().lower()
        if val not in ('system', 'area'):
            val = 'system'
        sets.append('proposal_group_by=?'); args.append(val)
    if not sets:
        return
    args.append(quote_id)
    conn.execute('UPDATE quotes SET ' + ', '.join(sets) + ' WHERE id=?', args)


def save_quote(conn, data, quote_id=None, created_by=''):
    title = (data.get('title') or '').strip()[:200]
    if not title:
        return None, 'Title is required.'
    lines = data.get('lines') or []
    if not lines:
        return None, 'Add at least one line.'
    frozen = []
    for ln in lines:
        kind = ln.get('kind') or 'item'
        name = (ln.get('name') or '').strip()
        desc = ln.get('description') or ''
        if not name and not desc and kind == 'item':
            continue
        qty = ln.get('qty')
        if qty is None:
            qty = 0 if kind != 'item' else 1
        frozen.append(freeze_line(
            name, qty, ln.get('cost') or 0, ln.get('sell') or 0,
            optional=bool(ln.get('optional')), catalog_id=ln.get('catalog_id'), unit=ln.get('unit') or '',
            source=ln.get('source') or '', plan_key=ln.get('plan_key') or '',
            description=desc, kind=kind, amount=ln.get('amount'),
            taxable=bool(ln.get('taxable')), qbo_line_id=ln.get('qbo_line_id') or '',
            item_type=ln.get('item_type') or '', hours=ln.get('hours'),
            scope=ln.get('scope') or '',
            area=ln.get('area') or '',
            package_group=ln.get('package_group') or '',
            package_tier=ln.get('package_tier') or '',
            package_recommended=bool(ln.get('package_recommended')),
            hide_qty=bool(ln.get('hide_qty')),
            hide_price=bool(ln.get('hide_price')),
            hide_lines=bool(ln.get('hide_lines')),
            section_total_only=bool(ln.get('section_total_only')),
            bundle_parent=ln.get('bundle_parent') or ''))
    if not frozen:
        return None, 'Add at least one line.'
    frozen = prune_empty_sections(frozen)
    if has_manual_tax_lines(frozen):
        apply_section_tax_lines(frozen, data.get('tax_rate'))
    apply_section_subtotal_lines(frozen, data.get('tax_rate'))
    tot = quote_totals(
        frozen,
        tax_amount=data.get('tax_amount'),
        discount_amount=data.get('discount_amount'),
        tax_rate=data.get('tax_rate'),
    )['total']
    when = now_iso()
    if quote_id:
        try:
            import fieldops_orgs as _orgs
            row = _orgs.get_quote(conn, quote_id)
        except Exception:
            row = conn.execute('SELECT * FROM quotes WHERE id=?', (quote_id,)).fetchone()
        if not row:
            return None, 'Quote not found.'
        if quote_is_archived(row):
            return None, 'Restore this quote before editing.'
        if row['status'] == 'accepted':
            return None, 'This quote is accepted. Start a new version to change it.'
        conn.execute(
            'UPDATE quotes SET title=?,notes=?,clarifications=?,lines_json=?,total=?,updated_at=?,company_id=?,site_id=?,contact_id=?,opportunity_id=?,job_id=? WHERE id=?',
            (title, (data.get('notes') or '')[:2000], (data.get('clarifications') or '')[:4000], json.dumps(frozen), tot, when,
             data.get('company_id'), data.get('site_id'), data.get('contact_id'),
             data.get('opportunity_id'), data.get('job_id') or row['job_id'], quote_id))
        _apply_quote_meta(conn, quote_id, data)
        return conn.execute('SELECT * FROM quotes WHERE id=?', (quote_id,)).fetchone(), None
    ver = next_version(conn, data.get('opportunity_id'), data.get('parent_id'))
    cur = conn.execute(
        '''INSERT INTO quotes (opportunity_id,job_id,company_id,site_id,contact_id,title,version,parent_id,
           status,notes,clarifications,lines_json,total,created_by,created_at,updated_at,org_id)
           VALUES (?,?,?,?,?,?,?,?,'draft',?,?,?,?,?,?,?,?)''',
        (data.get('opportunity_id'), data.get('job_id'), data.get('company_id'), data.get('site_id'),
         data.get('contact_id'), title, ver, data.get('parent_id'),
         (data.get('notes') or '')[:2000], (data.get('clarifications') or '')[:4000], json.dumps(frozen), tot, created_by, when, when, _quote_org()))
    _apply_quote_meta(conn, cur.lastrowid, data)
    return conn.execute('SELECT * FROM quotes WHERE id=?', (cur.lastrowid,)).fetchone(), None


def ensure_token(conn, quote_id):
    row = conn.execute('SELECT * FROM quotes WHERE id=?', (quote_id,)).fetchone()
    if not row:
        return None
    when = now_iso()
    sets, args = [], []
    if not row['token']:
        sets.append('token=?'); args.append(secrets.token_urlsafe(24))
        sets.append("status=CASE WHEN status='draft' THEN 'sent' ELSE status END")
    exp = ''
    try:
        exp = (row['token_expires_at'] or '') if 'token_expires_at' in row.keys() else ''
    except Exception:
        exp = ''
    if not exp:
        try:
            import fieldops_security as _sec
            sets.append('token_expires_at=?'); args.append(_sec.expiry_iso())
        except Exception:
            pass
    sent = ''
    try:
        sent = (row['sent_at'] or '') if 'sent_at' in row.keys() else ''
    except Exception:
        sent = ''
    if not sent:
        sets.append('sent_at=?'); args.append(when)
    if not terms_of(row):
        saved = get_saved_terms(conn)
        if saved:
            sets.append('terms_text=?'); args.append(saved)
    if sets:
        sets.append('updated_at=?'); args.append(when)
        args.append(quote_id)
        conn.execute('UPDATE quotes SET ' + ', '.join(sets) + ' WHERE id=?', args)
    # Move opportunity to proposal when a link is made
    if row['opportunity_id'] and (row['status'] in (None, 'draft', 'sent')):
        conn.execute(
            "UPDATE opportunities SET stage=CASE WHEN stage IN ('won','lost') THEN stage ELSE 'proposal' END, updated_at=? WHERE id=?",
            (when, row['opportunity_id']))
    return conn.execute('SELECT * FROM quotes WHERE id=?', (quote_id,)).fetchone()


OPEN_ALERT_EVERY = timedelta(hours=2)


def record_open(conn, quote_id):
    row = conn.execute('SELECT * FROM quotes WHERE id=?', (quote_id,)).fetchone()
    if not row:
        return
    when = now_iso()
    opened = row['opened_at'] or when
    conn.execute(
        'UPDATE quotes SET opened_at=?, open_count=IFNULL(open_count,0)+1, last_opened_at=?, updated_at=? WHERE id=?',
        (opened, when, when, quote_id))
    conn.commit()


def _parse_iso_utc(text):
    try:
        return datetime.fromisoformat(str(text or '')[:26])
    except (TypeError, ValueError):
        return None


def open_alert_due(row, now=None):
    """First open alerts; after that at most once per quote per OPEN_ALERT_EVERY."""
    last = _parse_iso_utc(_rowcol(row, 'open_alert_at', None))
    if last is None:
        return True
    now = now or datetime.utcnow()
    return now - last >= OPEN_ALERT_EVERY


def local_time_label(text):
    """UTC ISO from the DB shown in Chicago time, e.g. Dec 1, 12:44 AM."""
    dt = _parse_iso_utc(text)
    if dt is None:
        return ''
    try:
        from zoneinfo import ZoneInfo
        from datetime import timezone
        dt = dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo('America/Chicago'))
    except Exception:
        pass
    return '%s %d, %s' % (dt.strftime('%b'), dt.day, dt.strftime('%I:%M %p').lstrip('0'))


def open_alert_payload(row, client, office_url):
    """Body for the quote-opened webhook. Never includes prices."""
    from datetime import timezone
    when = _parse_iso_utc(_rowcol(row, 'last_opened_at', None)) or datetime.utcnow()
    try:
        from zoneinfo import ZoneInfo
        opened_at = when.replace(tzinfo=timezone.utc).astimezone(ZoneInfo('America/Chicago')).isoformat(timespec='seconds')
    except Exception:
        opened_at = when.replace(tzinfo=timezone.utc).isoformat(timespec='seconds')
    return {
        'event': 'quote_opened',
        'quote': quote_number(row),
        'client': client or '',
        'org': quote_brand(row).get('short_name') or '',
        'opened_at': opened_at,
        'open_count': int(_rowcol(row, 'open_count', 0) or 0),
        'url': office_url,
    }


def _post_open_webhook(url, secret, payload, timeout=3):
    import urllib.request
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode('utf-8'), method='POST',
            headers={'Authorization': 'Bearer ' + secret, 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            resp.read(256)
    except Exception as e:
        # No URL or secret in logs.
        try:
            import logging
            logging.getLogger(__name__).warning('quote open webhook failed: %s', type(e).__name__)
        except Exception:
            pass


def send_open_alert(conn, row, client, office_url, sender=None):
    """Fire the quote-opened webhook in the background. Returns the payload sent, or None."""
    import os
    url = (os.environ.get('FIELDOPS_OPEN_WEBHOOK_URL') or '').strip()
    secret = (os.environ.get('FIELDOPS_OPEN_WEBHOOK_SECRET') or '').strip()
    if not url or not secret:
        return None
    if not open_alert_due(row):
        return None
    conn.execute('UPDATE quotes SET open_alert_at=? WHERE id=?', (now_iso(), row['id']))
    conn.commit()
    payload = open_alert_payload(row, client, office_url)
    if sender is None:
        import threading
        threading.Thread(target=_post_open_webhook, args=(url, secret, payload), daemon=True).start()
    else:
        sender(url, secret, payload)
    return payload


SEND_TEMPLATE_KEY = 'quote_send_message'


def default_send_template(brand):
    org = (brand or {}).get('name') or 'True Sense Security'
    return ('Hi {client},\n\n'
            'Thank you for the opportunity. Your estimate {quote} from ' + org + ' is ready. '
            'You can review it, pick any options, and sign online here:\n{link}\n\n'
            'If you have any questions, just reply to this message.\n\n'
            'Thank you,\nRoland Munoz\n' + org)


def send_template(conn, org_id, brand=None):
    try:
        import fieldops_orgs as _orgs
        saved = _orgs.org_setting(conn, SEND_TEMPLATE_KEY, org_id=org_id, default='')
    except Exception:
        saved = ''
    if saved and '{link}' in saved:
        return saved
    return default_send_template(brand or quote_brand())


def send_subject(row):
    return '%s estimate %s' % (quote_brand(row).get('name') or '', quote_number(row))


def send_contact_of(conn, row):
    """(email, phone, person name) for the quote's contact, else the company."""
    email = phone = person = ''
    try:
        cid = _rowcol(row, 'contact_id', None)
        if cid:
            c = conn.execute('SELECT name,email,phone FROM contacts WHERE id=?', (cid,)).fetchone()
            if c:
                email, phone, person = (c['email'] or ''), (c['phone'] or ''), (c['name'] or '')
        if (not email or not phone) and row['company_id']:
            co = conn.execute('SELECT email,phone FROM companies WHERE id=?', (row['company_id'],)).fetchone()
            if co:
                email = email or (co['email'] or '')
                phone = phone or (co['phone'] or '')
    except Exception:
        pass
    return email.strip(), phone.strip(), person.strip()


def clean_send_template(text, link='', client='', quote=''):
    """Turn an edited message back into a reusable template. No em-dashes."""
    t = (text or '').replace('\r\n', '\n').replace('\u2014', ', ').replace('\u2013', '-')
    if link:
        t = t.replace(link, '{link}')
    if quote:
        t = t.replace(quote, '{quote}')
    if client:
        t = t.replace(client, '{client}')
    t = t[:4000]
    if '{link}' not in t:
        t = t.rstrip() + '\n{link}'
    return t


def client_link_state(row):
    """'none', 'live', 'revoked' or 'expired' for the quote's client link."""
    if not _rowcol(row, 'token', None):
        return 'none'
    try:
        import fieldops_security as _sec
        return _sec.token_block_reason(row) or 'live'
    except Exception:
        return 'revoked' if _rowcol(row, 'token_revoked_at', None) else 'live'


def reissue_token(conn, quote_id):
    """New client link after one was turned off or expired. The old link stays dead."""
    conn.execute('UPDATE quotes SET token=NULL, token_revoked_at=NULL, token_expires_at=NULL, updated_at=? WHERE id=?',
                 (now_iso(), quote_id))
    return ensure_token(conn, quote_id)


def _next_job_id(conn, org_id=None):
    try:
        import fieldops_orgs as _orgs
        return _orgs.next_job_id(conn, org_id=org_id)
    except Exception:
        pass
    from datetime import date
    y = date.today().year
    pre = 'TS-%d-' % y
    top = 0
    for r in conn.execute('SELECT id FROM jobs WHERE id LIKE ?', (pre + '%',)):
        try:
            top = max(top, int(r['id'][len(pre):]))
        except ValueError:
            pass
    return pre + '%04d' % (top + 1)


def accept_quote(conn, quote, selected, name, signature, ip, fo=None):
    """Freeze selected add-ons, mark accepted, update/create the job, set opportunity Won."""
    if quote['status'] == 'accepted':
        return quote, None
    lines = lines_of(quote)
    selected = expand_selected(lines, set(selected or []))
    totals = quote_totals(
        lines, selected,
        tax_amount=_rowcol(quote, 'qbo_tax_amount', None),
        discount_amount=_rowcol(quote, 'qbo_discount_amount', None),
        tax_rate=quote_tax_rate(quote))
    when = now_iso()
    # Drop unticked add-ons, optional sections, and unpicked package tiers.
    opt_set = optional_line_indexes(lines)
    pkg_set = package_index_set(lines)
    kept = []
    for i, ln in enumerate(lines):
        if (ln.get('optional') or i in opt_set or i in pkg_set) and i not in selected:
            continue
        kept.append(ln)
    conn.execute(
        '''UPDATE quotes SET status='accepted', accepted_at=?, accepted_name=?, signature=?, accepted_ip=?,
           lines_json=?, total=?, terms_agreed_at=?, accepted_selected_json=?, updated_at=? WHERE id=?''',
        (when, (name or '')[:100], signature or '', (ip or '')[:80], json.dumps(kept), totals['total'], when, json.dumps(sorted(selected)), when, quote['id']))
    job_id = quote['job_id']
    # Create or update job
    title = quote['title']
    company = conn.execute('SELECT * FROM companies WHERE id=?', (quote['company_id'],)).fetchone() if quote['company_id'] else None
    site = conn.execute('SELECT * FROM sites WHERE id=?', (quote['site_id'],)).fetchone() if quote['site_id'] else None
    customer = company['name'] if company else title
    address = (site['address'] if site else '') or (company['billing_address'] if company else '') or ''
    phone = (company['phone'] if company else '') or ''
    if not job_id:
        job_id = _next_job_id(conn, org_id=_quote_org(quote))
        tech = ''
        if fo:
            tech = fo.default_sub() or fo.me() or ''
        conn.execute(
            '''INSERT INTO jobs (id,title,customer,address,phone,scope,status,tech,created_at,scheduled_date,created_by,job_type,company_id,site_id,contact_id,sale_amount,org_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (job_id, title, customer, address, phone, title, 'assigned', tech, when, None,
             (quote['created_by'] or ''), 'Install', quote['company_id'], quote['site_id'], quote['contact_id'], totals['total'], _quote_org(quote)))
        try:
            import fieldops_platform as plat
            plat.link_job(conn, conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone(), company_id=quote['company_id'])
        except Exception:
            pass
        conn.execute('UPDATE quotes SET job_id=? WHERE id=?', (job_id, quote['id']))
        if quote['opportunity_id']:
            conn.execute('UPDATE opportunities SET job_id=? WHERE id=? AND IFNULL(job_id,"")=""', (job_id, quote['opportunity_id']))
    else:
        conn.execute('UPDATE jobs SET sale_amount=? WHERE id=?', (totals['total'], job_id))
    # Sync the one estimate onto the job (sell prices only)
    desc = title
    items = ['%g x %s' % (ln.get('qty') or 1, ln.get('name')) for ln in kept]
    est = {'desc': desc, 'item_list': items, 'price': totals['total'], 'note': quote['notes'] or '',
           'signed_name': name, 'signature': signature or '', 'signed_at': when, 'ip': ip or ''}
    conn.execute('UPDATE jobs SET estimate_json=?, sale_amount=? WHERE id=?', (json.dumps(est), totals['total'], job_id))
    if quote['opportunity_id']:
        conn.execute(
            "UPDATE opportunities SET stage='won', amount=?, job_id=COALESCE(job_id, ?), won_at=?, lost_at=NULL, updated_at=? WHERE id=?",
            (totals['total'], job_id, when, when, quote['opportunity_id']))
    return conn.execute('SELECT * FROM quotes WHERE id=?', (quote['id'],)).fetchone(), None




def qbo_status_of(row):
    try:
        if row is not None and 'qbo_txn_status' in row.keys():
            return (row['qbo_txn_status'] or '').strip()
    except Exception:
        pass
    return ''


def is_approved_estimate(row):
    """Portal-accepted, office-approved, or Accepted in QuickBooks."""
    if not row:
        return False
    if (row['status'] or '') == 'accepted':
        return True
    return qbo_status_of(row).lower() == 'accepted'


def approved_label(row):
    if (row['status'] or '') == 'accepted':
        try:
            who = (row['accepted_name'] or 'client') if 'accepted_name' in row.keys() else 'client'
            when = ((row['accepted_at'] or '')[:10] if 'accepted_at' in row.keys() else '')
        except Exception:
            who, when = 'client', ''
        if when:
            return 'Approved by %s on %s' % (who, when)
        return 'Approved'
    if qbo_status_of(row).lower() == 'accepted':
        return 'Approved in QuickBooks'
    return ''


def scope_from_lines(lines):
    """Client-facing scope from line items. No prices."""
    parts = []
    for ln in lines or []:
        kind = ln.get('kind') or 'item'
        if kind in ('subtotal', 'tax', 'discount'):
            continue
        name = ' '.join((ln.get('name') or '').split())
        desc = ' '.join((ln.get('description') or '').split())
        if kind == 'text':
            text = desc or name
            if text:
                parts.append(text)
            continue
        if kind != 'item':
            continue
        qty = ln.get('qty')
        qty_s = ''
        if qty not in (None, ''):
            try:
                qty_s = '%g' % float(qty)
            except (TypeError, ValueError):
                qty_s = str(qty).strip()
        head = name
        if qty_s and name:
            head = '%s x %s' % (qty_s, name)
        elif qty_s:
            head = qty_s
        if desc and desc != name:
            head = ('%s - %s' % (head, desc)) if head else desc
        if head:
            parts.append(head)
    return '\n'.join(parts)[:4000]


def materials_from_lines(lines):
    """BOM for the job materials list and material requests. No prices."""
    items = []
    for ln in lines or []:
        if (ln.get('kind') or 'item') != 'item':
            continue
        name = ' '.join((ln.get('name') or '').split())
        desc = ' '.join((ln.get('description') or '').split())
        if not name and not desc:
            continue
        qty = ln.get('qty')
        qty_s = ''
        if qty not in (None, ''):
            try:
                qf = float(qty)
                if qf:
                    qty_s = '%g' % qf
            except (TypeError, ValueError):
                qty_s = str(qty).strip()
        text = name or desc
        if qty_s:
            text = '%s x %s' % (qty_s, text)
        if name and desc and desc != name:
            text = '%s (%s)' % (text, desc)
        items.append({'text': text[:200], 'used': False})
    return items


def _quote_job_exists(conn, quote):
    jid = (quote['job_id'] or '') if quote else ''
    if not jid:
        return None
    oid = _quote_org(quote)
    try:
        import fieldops_orgs as _orgs
        row = _orgs.get_job(conn, jid, org_id=oid)
        if row:
            return row
    except Exception:
        pass
    return conn.execute('SELECT * FROM jobs WHERE id=? AND org_id=?', (jid, oid)).fetchone()


def list_schedulable_estimates(conn, org_id=None, q=''):
    """Approved estimates in this company that do not yet have a live job."""
    import fieldops_orgs as _orgs
    oid = int(org_id or _orgs.current_org_id())
    rows = conn.execute(
        "SELECT q.*, c.name AS company_name, s.address AS site_address "
        "FROM quotes q LEFT JOIN companies c ON c.id=q.company_id "
        "LEFT JOIN sites s ON s.id=q.site_id "
        "WHERE q.org_id=? "
        "AND IFNULL(q.archived,0)=0 "
        "AND (q.status='accepted' OR LOWER(IFNULL(q.qbo_txn_status,''))='accepted') "
        "ORDER BY COALESCE(q.accepted_at, q.sent_at, q.created_at) DESC, q.id DESC",
        (oid,)).fetchall()
    needle = ' '.join((q or '').lower().split())
    out = []
    for r in rows:
        if _quote_job_exists(conn, r):
            continue
        customer = r['company_name'] if 'company_name' in r.keys() and r['company_name'] else (r['title'] or '')
        number = quote_number(r)
        day = estimate_date(r)
        doc = (r['qbo_doc_number'] or '') if 'qbo_doc_number' in r.keys() else ''
        hay = ' '.join([number, r['title'] or '', customer, doc]).lower()
        if needle and needle not in hay:
            continue
        out.append({
            'id': r['id'],
            'number': number,
            'title': r['title'] or 'Estimate',
            'customer': customer,
            'total': quote_list_total(r),
            'date': day,
            'label': approved_label(r),
            'opportunity_id': r['opportunity_id'] or None,
        })
    return out


def mark_quote_approved(conn, quote, name=''):
    """Office mark: the client said yes outside the portal. No job, nothing sent."""
    if not quote:
        return None, 'Estimate not found.'
    if (quote['status'] or '') == 'accepted':
        return quote, None
    when = now_iso()
    who = (name or 'Office').strip()[:100] or 'Office'
    conn.execute(
        "UPDATE quotes SET status='accepted', accepted_at=COALESCE(accepted_at, ?), "
        "accepted_name=COALESCE(NULLIF(accepted_name,''), ?), updated_at=? WHERE id=?",
        (when, who, when, quote['id']))
    if quote['opportunity_id']:
        conn.execute(
            "UPDATE opportunities SET stage='won', amount=COALESCE(amount, ?), "
            "won_at=COALESCE(won_at, ?), lost_at=NULL, updated_at=? WHERE id=?",
            (quote['total'] or 0, when, when, quote['opportunity_id']))
    return conn.execute('SELECT * FROM quotes WHERE id=?', (quote['id'],)).fetchone(), None


def _job_phone(conn, quote, company, site):
    cid = quote['contact_id'] if quote else None
    if cid:
        try:
            ct = conn.execute('SELECT phone FROM contacts WHERE id=?', (cid,)).fetchone()
            if ct and (ct['phone'] or '').strip():
                return (ct['phone'] or '').strip()[:40]
        except Exception:
            pass
    if site:
        try:
            if 'phone' in site.keys() and (site['phone'] or '').strip():
                return (site['phone'] or '').strip()[:40]
        except Exception:
            pass
    if company and (company['phone'] or '').strip():
        return (company['phone'] or '').strip()[:40]
    return ''


def _is_num(v):
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def job_from_approved_estimate(conn, quote, fo=None, tech='', scheduled_date=None,
                               start=None, end=None, created_by=''):
    """Create or reuse the job for an approved estimate. Does not notify anyone."""
    if not quote:
        return None, 'Estimate not found.'
    if not is_approved_estimate(quote):
        return None, 'This estimate is not approved yet.'
    org_id = _quote_org(quote)
    lines = lines_of(quote)
    totals = quote_totals(lines)
    when = now_iso()
    company = conn.execute('SELECT * FROM companies WHERE id=?', (quote['company_id'],)).fetchone() if quote['company_id'] else None
    site = conn.execute('SELECT * FROM sites WHERE id=?', (quote['site_id'],)).fetchone() if quote['site_id'] else None
    customer = (company['name'] if company else '') or (quote['title'] or 'Job')
    address = ''
    if site and (site['address'] or '').strip():
        address = (site['address'] or '').strip()
    elif company and (company['billing_address'] or '').strip():
        address = (company['billing_address'] or '').strip()
    if not address:
        for key in ('qbo_ship_to', 'qbo_bill_to'):
            try:
                val = (quote[key] or '').strip() if key in quote.keys() else ''
            except Exception:
                val = ''
            if val:
                address = val
                break
    phone = _job_phone(conn, quote, company, site)
    scope = scope_from_lines(lines)
    mats = materials_from_lines(lines)
    number = quote_number(quote)
    title = (quote['title'] or ('Estimate %s' % number)).strip()[:200]
    note_bits = ['From estimate %s.' % number, 'Quote /quotes/%d.' % quote['id']]
    if quote['opportunity_id']:
        note_bits.append('Opportunity /opportunities/%d.' % quote['opportunity_id'])
    private = ' '.join(note_bits)
    existing = _quote_job_exists(conn, quote)
    tech = (tech or '').strip()
    if existing:
        job_id = existing['id']
        sets, args = [], []
        if not (existing['address'] or '').strip() and address:
            sets.append('address=?'); args.append(address)
        if not (existing['phone'] or '').strip() and phone:
            sets.append('phone=?'); args.append(phone)
        if not (existing['scope'] or '').strip() and scope:
            sets.append('scope=?'); args.append(scope)
        if not (existing['materials_list'] or '').strip() and mats:
            sets.append('materials_list=?'); args.append(json.dumps(mats))
        if existing['sale_amount'] is None:
            sets.append('sale_amount=?'); args.append(totals['total'])
        if quote['company_id'] and not existing['company_id']:
            sets.append('company_id=?'); args.append(quote['company_id'])
        if quote['site_id'] and not existing['site_id']:
            sets.append('site_id=?'); args.append(quote['site_id'])
        if quote['contact_id'] and not existing['contact_id']:
            sets.append('contact_id=?'); args.append(quote['contact_id'])
        if sets:
            args.append(job_id)
            conn.execute('UPDATE jobs SET %s WHERE id=?' % ','.join(sets), args)
    else:
        job_id = _next_job_id(conn, org_id=org_id)
        checklist = '[]'
        try:
            if fo:
                jt = 'Install'
                tmpl_name = ((getattr(fo, 'DEFAULT_TEMPLATE', {}) or {}).get(jt, '') or '').lower()
                if tmpl_name:
                    tmpl = conn.execute(
                        'SELECT items FROM checklist_templates WHERE LOWER(name)=? ORDER BY id LIMIT 1',
                        (tmpl_name,)).fetchone()
                    if tmpl:
                        lines_c = [x for x in json.loads(tmpl['items']) if str(x).strip()]
                        checklist = json.dumps([{'text': x, 'done': False} for x in lines_c])
        except Exception:
            checklist = '[]'
        conn.execute(
            "INSERT INTO jobs (id,title,customer,address,phone,scope,status,tech,created_at,scheduled_date, "
            "created_by,job_type,company_id,site_id,contact_id,sale_amount,org_id,materials_list,private_notes,checklist) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (job_id, title, customer, address, phone, scope, 'assigned', tech or '',
             when, scheduled_date or None, created_by or '', 'Install',
             quote['company_id'], quote['site_id'], quote['contact_id'],
             totals['total'], org_id, json.dumps(mats), private, checklist))
        try:
            import fieldops_platform as plat
            plat.link_job(conn, conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone(),
                          company_id=quote['company_id'])
        except Exception:
            pass
        conn.execute('UPDATE quotes SET job_id=? WHERE id=?', (job_id, quote['id']))
        if quote['opportunity_id']:
            conn.execute(
                'UPDATE opportunities SET job_id=COALESCE(NULLIF(job_id,""), ?) WHERE id=?',
                (job_id, quote['opportunity_id']))
    items = []
    for ln in lines:
        if (ln.get('kind') or 'item') != 'item':
            continue
        name = (ln.get('name') or ln.get('description') or '').strip()
        if not name:
            continue
        qty = ln.get('qty') or 1
        items.append('%g x %s' % (float(qty) if _is_num(qty) else 1, name))
    acc_name = ''
    acc_at = ''
    try:
        if 'accepted_name' in quote.keys():
            acc_name = quote['accepted_name'] or ''
        if 'accepted_at' in quote.keys():
            acc_at = quote['accepted_at'] or ''
    except Exception:
        pass
    est = {
        'desc': title,
        'items': items,
        'price': totals['total'],
        'note': quote['notes'] or '',
        'estimate_number': number,
        'quote_id': quote['id'],
        'signed_name': acc_name,
        'signed_at': acc_at,
    }
    conn.execute(
        'UPDATE jobs SET estimate_json=?, sale_amount=COALESCE(sale_amount, ?) WHERE id=?',
        (json.dumps(est), totals['total'], job_id))
    if quote['opportunity_id']:
        conn.execute(
            "UPDATE opportunities SET stage='won', amount=?, job_id=COALESCE(NULLIF(job_id,''), ?), "
            "won_at=COALESCE(won_at, ?), lost_at=NULL, updated_at=? WHERE id=?",
            (totals['total'], job_id, when, when, quote['opportunity_id']))
    if scheduled_date:
        conn.execute(
            'UPDATE jobs SET scheduled_date=?, tech=COALESCE(NULLIF(tech,""), ?) WHERE id=?',
            (scheduled_date, tech or '', job_id))
    return conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone(), None



def split_print_lines(lines):
    """Main estimate rows vs options/monthly (shown after the total). Tax rows are omitted."""
    main, after = [], []
    for ln in lines or []:
        item = dict(ln)
        item['monthly'] = is_monthly_line(ln)
        kind = item.get('kind') or 'item'
        if kind == 'tax':
            continue
        if is_after_total_line(ln):
            after.append(item)
        else:
            main.append(item)
    return main, after


def proposal_model(row, decorated, selected=None):
    """Client-facing sections: required, optional groups, optional lines, monthly."""
    raw = lines_of(row)
    by_idx = {ln['idx']: ln for ln in (decorated or [])}
    visible = set(by_idx)
    sections, after = section_groups(raw, selected)
    required, option_secs = [], []
    rate = quote_tax_rate(row) or 0
    manual = has_manual_tax_lines(raw, selected)
    for sec in sections:
        items = []
        for i in sec.get('indexes') or []:
            ln = by_idx.get(i)
            if not ln:
                continue
            if (ln.get('kind') or 'item') in ('item', '', 'monthly', 'text'):
                items.append(ln)
        header = sec.get('header') or {}
        optional = bool(sec.get('optional') or header.get('optional'))
        header_idx = sec.get('header_idx')
        # Show an option or package card's own Product/Labor even when it is not the active pick.
        display_sel = selected
        if optional or (header.get('package_group') or '').strip():
            display_sel = set(selected or [])
            if header_idx is not None:
                display_sel.add(header_idx)
            display_sel.update(sec.get('indexes') or [])
        if not items and not section_has_client_items(sec):
            continue
        br = section_breakdown(sec, selected=display_sel, tax_rate=rate,
                               manual_quote_tax=False, lines=raw)
        name = (sec.get('name') or '').strip() or 'Section'
        if name == 'Section' and sec.get('subtotal_line'):
            name = (sec['subtotal_line'].get('name') or name)
        sub_idx = sec.get('subtotal_idx')
        sub_ln = sec.get('subtotal_line') or {}
        rec = {
            'name': name,
            'scope': (header.get('scope') or '').strip(),
            'optional': optional,
            'header_idx': header_idx,
            'product': br['materials'],
            'labor': br['labor'],
            'services': br['services'],
            'tax': br['tax'],
            'total': br['total'],
            'item_list': items,
            'subtotal_name': sub_ln.get('name') or '',
            'subtotal_amount': br['total'],
            'show_subtotal': sub_idx is not None and sub_idx in visible,
        }
        rec['hide_qty'] = bool(header.get('hide_qty'))
        rec['hide_price'] = bool(header.get('hide_price'))
        rec['section_total_only'] = bool(header.get('section_total_only') or header.get('hide_lines'))
        rec['hide_lines'] = rec['section_total_only']
        rec['package_group'] = (header.get('package_group') or '').strip()
        rec['package_tier'] = (header.get('package_tier') or '').strip().lower()
        rec['package_recommended'] = bool(header.get('package_recommended'))
        (option_secs if optional else required).append(rec)
    option_lines, monthly_lines, after_notes = [], [], []
    for e in after:
        ln = by_idx.get(e['idx'])
        if not ln:
            continue
        if ln.get('monthly') or is_monthly_line(e['line']):
            ln['monthly'] = True
            monthly_lines.append(ln)
        elif ln.get('optional') or e['line'].get('optional'):
            option_lines.append(ln)
        else:
            after_notes.append(ln)
    packages, kept = [], []
    grouped = {}
    for rec in required:
        gid = rec.get('package_group') or ''
        if not gid:
            kept.append(rec)
            continue
        g = grouped.setdefault(gid, {'id': gid, 'tiers': []})
        g['tiers'].append(rec)
    required = kept
    tier_order = {'good': 0, 'better': 1, 'best': 2}
    for g in grouped.values():
        g['tiers'].sort(key=lambda r: (tier_order.get(r.get('package_tier') or '', 9), r.get('name') or ''))
        if not any(t.get('package_recommended') for t in g['tiers']) and g['tiers']:
            g['tiers'][0]['package_recommended'] = True
        packages.append(g)
    if proposal_group_by_of(row) == 'area':
        required = regroup_sections_by_area(required)
    for sec in (required or []) + (option_secs or []):
        sec['item_list'] = grouped_lines_flat(sec.get('item_list') or [])
    if option_lines:
        option_lines[:] = grouped_lines_flat(option_lines)
    assign_display_line_nos(required, option_secs, option_lines, monthly_lines)
    return required, option_secs, option_lines, monthly_lines, after_notes, packages


def assign_display_line_nos(required, option_secs, option_lines, monthly_lines):
    """Attach section.line labels for the proposal and print. Display only."""
    si = 0

    def number(items, keep_slot=False):
        nonlocal si
        vis = [ln for ln in (items or [])
               if not ln.get('_group_head')
               and (ln.get('kind') or 'item') in ('item', '', 'monthly', 'text')]
        if not vis and not keep_slot:
            return
        si += 1
        for i, ln in enumerate(vis, 1):
            ln['line_no'] = '%d.%d' % (si, i)

    for sec in required or []:
        number(sec.get('item_list') or [], keep_slot=True)
    for sec in option_secs or []:
        number(sec.get('item_list') or [])
    if option_lines:
        number(option_lines)
    if monthly_lines:
        number(monthly_lines)


def proposal_group_by_of(row):
    try:
        val = (row['proposal_group_by'] or '') if row is not None and 'proposal_group_by' in row.keys() else ''
    except Exception:
        val = ''
    return 'area' if (val or '').strip().lower() == 'area' else 'system'


def regroup_sections_by_area(sections):
    """Client view: same items, grouped by the Area field instead of the system section."""
    order, by = [], {}
    for sec in sections or []:
        for ln in sec.get('item_list') or []:
            area = (ln.get('area') or '').strip() or 'Other'
            if area not in by:
                by[area] = {
                    'name': area, 'scope': '', 'optional': False, 'header_idx': None,
                    'product': 0.0, 'labor': 0.0, 'services': 0.0, 'tax': 0.0, 'total': 0.0,
                    'item_list': [], 'subtotal_name': '', 'subtotal_amount': 0, 'show_subtotal': False,
                    'hide_qty': False, 'hide_price': False, 'hide_lines': False,
                    'section_total_only': False, 'package_group': '', 'package_tier': '',
                    'package_recommended': False,
                }
                order.append(area)
            rec = by[area]
            rec['item_list'].append(ln)
            if ln.get('_group_head') or (ln.get('kind') or '') == 'grouphead':
                continue
            typ = infer_item_type(ln)
            try:
                amt = float(ln.get('amt_value') if ln.get('amt_value') not in (None, '') else line_amount(ln))
            except (TypeError, ValueError):
                amt = 0.0
            if typ == 'labor':
                rec['labor'] += amt
            elif typ == 'service':
                rec['services'] = rec.get('services') or 0.0
                rec['services'] += amt
            elif typ != 'monthly':
                rec['product'] += amt
    out = []
    for area in order:
        rec = by[area]
        rec['product'] = round(rec['product'], 2)
        rec['labor'] = round(rec['labor'], 2)
        rec['services'] = round(rec.get('services') or 0.0, 2)
        rec['total'] = round(rec['product'] + rec['labor'] + rec['services'], 2)
        out.append(rec)
    return out


def trailing_duplicate_subtotal_index(lines, subtotal):
    """Index of a last-line subtotal that just repeats the summary subtotal, or None."""
    try:
        want = round(float(subtotal or 0), 2)
    except (TypeError, ValueError):
        return None
    for i in range(len(lines or []) - 1, -1, -1):
        ln = lines[i] or {}
        kind = ln.get('kind') or 'item'
        name = ' '.join(str(ln.get('name') or ln.get('description') or '').split())
        if kind in ('text', 'description') and not name:
            continue
        if kind != 'subtotal':
            return None
        try:
            amt = ln.get('amount') if ln.get('amount') not in (None, '') else ln.get('line_total')
            if round(float(amt or 0), 2) == want:
                return i
        except (TypeError, ValueError):
            return None
        return None
    return None


def decorate_client_lines(row, selected=None):
    """Shape stored lines for the client page and print/PDF view."""
    lines = []
    raw = lines_of(row)
    for i, ln in enumerate(raw):
        item = dict(ln)
        item['idx'] = i
        kind = item.get('kind') or 'item'
        item['kind'] = kind
        item['monthly'] = is_monthly_line(ln)
        item['qty_rate_label'] = ''
        qv = item.get('qty')
        if kind in ('text', 'subtotal', 'group', 'tax', 'discount') or qv in (None, ''):
            item['qty_label'] = '' if kind != 'item' else ''
        else:
            try:
                qf = float(qv)
                item['qty_label'] = ('%g' % qf)
            except (TypeError, ValueError):
                item['qty_label'] = str(qv)
        if kind == 'item':
            item['show_rate'] = True
            item['rate'] = item.get('sell') or 0
            amt = line_amount(item)
            item['amt_value'] = amt
            item['amount_label'] = money(amt)
            qty_l = item.get('qty_label') or ''
            if qty_l:
                unit_l = 'Hrs' if infer_item_type(item) == 'labor' else 'Qty'
                item['qty_rate_label'] = '%s %s x %s' % (unit_l, qty_l, money(item['rate']))
            else:
                item['qty_rate_label'] = money(item['rate'])
        elif kind == 'text':
            item['show_rate'] = False
            item['rate'] = 0
            item['amt_value'] = 0
            item['amount_label'] = ''
        elif kind == 'subtotal':
            item['show_rate'] = False
            item['rate'] = 0
            amt = item.get('amount') or item.get('line_total') or 0
            item['amt_value'] = 0
            item['amount_label'] = money(amt)
            item['_is_subtotal'] = True
        elif kind == 'discount':
            item['show_rate'] = False
            amt = abs(float(item.get('amount') or item.get('sell') or 0))
            item['amt_value'] = 0
            item['amount_label'] = money(amt)
        elif kind == 'tax':
            item['show_rate'] = False
            amt = float(item.get('amount') or item.get('sell') or 0)
            item['amt_value'] = 0
            item['amount_label'] = money(amt)
        elif kind == 'group':
            item['show_rate'] = False
            amt = item.get('amount') or 0
            item['amt_value'] = 0
            item['amount_label'] = money(amt) if amt else ''
        else:
            item['show_rate'] = True
            item['rate'] = item.get('sell') or 0
            item['amt_value'] = line_amount(item)
            item['amount_label'] = money(item['amt_value'])
        if item.get('monthly'):
            rate = monthly_rate_of(item)
            if rate:
                item['show_rate'] = True
                item['rate'] = rate
                item['amount_label'] = money(rate) + '/mo'
                item['qty_rate_label'] = money(rate) + '/mo'
        lines.append(item)
    tax = _rowcol(row, 'qbo_tax_amount', None)
    disc = _rowcol(row, 'qbo_discount_amount', None)
    rate = quote_tax_rate(row)
    totals = quote_totals(raw, selected, tax_amount=tax, discount_amount=disc, tax_rate=rate)
    hide = trailing_duplicate_subtotal_index(raw, totals.get('subtotal'))
    computed = {}
    sections, _after = section_groups(raw, selected)
    for sec in sections:
        idx = sec.get('subtotal_idx')
        if idx is None or idx == hide:
            continue
        header = sec.get('header') or {}
        optional = bool(sec.get('optional') or header.get('optional'))
        display_sel = selected
        if optional or (header.get('package_group') or '').strip():
            display_sel = set(selected or [])
            if sec.get('header_idx') is not None:
                display_sel.add(sec['header_idx'])
            display_sel.update(sec.get('indexes') or [])
        computed[idx] = section_breakdown(
            sec, selected=display_sel, tax_rate=rate, manual_quote_tax=False, lines=raw
        )['total']
    for item in lines:
        if (item.get('kind') or '') == 'subtotal' and item.get('idx') in computed:
            item['amount'] = computed[item['idx']]
            item['amount_label'] = money(computed[item['idx']])
    if hide is not None:
        lines = [ln for ln in lines if ln.get('idx') != hide]
    drop = set()
    for sec in sections:
        if section_has_client_items(sec):
            continue
        if sec.get('header_idx') is not None:
            drop.add(sec['header_idx'])
        for e in sec.get('tax_lines') or []:
            drop.add(e['idx'])
        if sec.get('subtotal_idx') is not None:
            drop.add(sec['subtotal_idx'])
        drop.update(sec.get('indexes') or [])
    if drop:
        lines = [ln for ln in lines if ln.get('idx') not in drop]
    return lines, totals, tax_rate_label(rate)


def parse_lines_from_form(form, catalog=None):
    """Read repeated line fields name, qty, cost, sell, optional, taxable, item type."""
    lines = []
    if not hasattr(form, 'getlist'):
        return lines
    names = form.getlist('line_name')
    qtys = form.getlist('line_qty')
    costs = form.getlist('line_cost')
    sells = form.getlist('line_sell')
    opts = form.getlist('line_optional')
    cids = form.getlist('line_catalog_id')
    units = form.getlist('line_unit')
    descs = form.getlist('line_description')
    kinds = form.getlist('line_kind')
    amts = form.getlist('line_amount')
    taxes = form.getlist('line_taxable')
    types = form.getlist('line_item_type') if hasattr(form, 'getlist') else []
    hours_list = form.getlist('line_hours') if hasattr(form, 'getlist') else []
    scopes = form.getlist('line_scope') if hasattr(form, 'getlist') else []
    areas = form.getlist('line_area') if hasattr(form, 'getlist') else []
    pkg_groups = form.getlist('line_package_group') if hasattr(form, 'getlist') else []
    pkg_tiers = form.getlist('line_package_tier') if hasattr(form, 'getlist') else []
    pkg_recs = form.getlist('line_package_recommended') if hasattr(form, 'getlist') else []
    hide_qtys = form.getlist('line_hide_qty') if hasattr(form, 'getlist') else []
    hide_prices = form.getlist('line_hide_price') if hasattr(form, 'getlist') else []
    hide_lines = form.getlist('line_hide_lines') if hasattr(form, 'getlist') else []
    total_onlys = form.getlist('line_section_total_only') if hasattr(form, 'getlist') else []
    bundle_parents = form.getlist('line_bundle_parent') if hasattr(form, 'getlist') else []
    # New editor sends a 0/1 flag per line. Older forms sent checked indexes or line_optional_%d.
    use_flag_lists = (
        len(opts) == len(names) and all((v or '0') in ('0', '1', 'on', 'true', 'True', '') for v in opts)
    ) or (
        len(taxes) == len(names) and all((v or '0') in ('0', '1', 'on', 'true', 'True', '') for v in taxes)
    )
    opt_set = set(opts)
    for i, name in enumerate(names):
        name = (name or '').strip()
        desc = descs[i] if i < len(descs) else ''
        kind = (kinds[i] if i < len(kinds) else 'item') or 'item'
        if not name and not (desc or '').strip() and kind == 'item':
            continue
        qty = qtys[i] if i < len(qtys) else 1
        cost = costs[i] if i < len(costs) else ''
        sell = sells[i] if i < len(sells) else 0
        cid = cids[i] if i < len(cids) else ''
        unit = units[i] if i < len(units) else ''
        amount = amts[i] if i < len(amts) else ''
        typ = types[i] if i < len(types) else ''
        hours_val = hours_list[i] if i < len(hours_list) else ''
        scope_val = scopes[i] if i < len(scopes) else ''
        if use_flag_lists and i < len(taxes):
            taxable = (taxes[i] or '') in ('1', 'on', 'true', 'True')
        else:
            taxable = (taxes[i] if i < len(taxes) else '') in ('1', 'on', 'true', 'True')
        if use_flag_lists and i < len(opts):
            optional = (opts[i] or '') in ('1', 'on', 'true', 'True')
        else:
            optional = (str(i) in opt_set) or (form.get('line_optional_%d' % i) == '1')
        def _flag_at(lst):
            return i < len(lst) and (lst[i] or '') in ('1', 'on', 'true', 'True')
        lines.append({
            'name': name, 'qty': qty, 'cost': cost, 'sell': sell,
            'optional': optional, 'catalog_id': int(cid) if str(cid).isdigit() else None,
            'unit': unit, 'description': desc, 'kind': kind,
            'amount': amount or None, 'taxable': taxable,
            'item_type': typ, 'hours': hours_val, 'scope': scope_val,
            'area': (areas[i] if i < len(areas) else '') or '',
            'package_group': (pkg_groups[i] if i < len(pkg_groups) else '') or '',
            'package_tier': (pkg_tiers[i] if i < len(pkg_tiers) else '') or '',
            'package_recommended': _flag_at(pkg_recs),
            'hide_qty': _flag_at(hide_qtys),
            'hide_price': _flag_at(hide_prices),
            'hide_lines': _flag_at(hide_lines),
            'section_total_only': _flag_at(total_onlys),
            'bundle_parent': (bundle_parents[i] if i < len(bundle_parents) else '') or '',
        })
    return lines



def quote_fields_from_form(form):
    """Common editor fields, including dates and tax rate, for new and edit saves."""
    data = {
        'title': form.get('title'),
        'notes': form.get('notes'),
        'clarifications': form.get('clarifications'),
        'company_id': int(form.get('company_id') or 0) or None,
        'opportunity_id': int(form.get('opportunity_id') or 0) or None,
        'job_id': (form.get('job_id') or '').strip() or None,
        'lines': parse_lines_from_form(form),
        'quote_date': (form.get('quote_date') or '').strip()[:10],
        'valid_until': (form.get('valid_until') or '').strip()[:10],
        'valid_until_manual': (form.get('valid_until_manual') or '') in ('1', 'on', 'true'),
    }
    rate = (form.get('tax_rate') or '').strip()
    if rate:
        try:
            data['tax_rate'] = float(rate)
        except (TypeError, ValueError):
            pass
    miles = parse_milestones_from_form(form)
    if miles is not None:
        data['milestones'] = miles
    group_by = (form.get('proposal_group_by') or '').strip().lower()
    if group_by in ('system', 'area'):
        data['proposal_group_by'] = group_by
    return data



def register(fo):
    from flask import request, redirect, Response
    import urllib.parse

    app = fo.app
    h = fo.h

    def office_only():
        if not fo.me():
            return redirect('/login')
        if not fo.may_estimate():
            return redirect('/')
        return None

    def page(title, body, back=None, kicker='Quote', actions='', msg=''):
        from flask import session
        session['fo_area'] = 'quote'
        act = actions or ''
        if back:
            act = ('<a class="plat-btn plat-btn-ghost" href="%s">Back</a>' % h(back)) + act
            actions = act
        return fo.ops_page(title,
            '<div class="plat-head"><div class="plat-head-text">'
            + ('<div class="plat-kicker">%s</div>' % h(kicker) if kicker else '')
            + '<h1 class="plat-title">%s<span class="plat-dot">.</span></h1></div>' % h(title)
            + ('<div class="plat-actions">%s</div>' % actions if actions else '')
            + '</div>'
            + (('<div class="plat-msg">%s</div>' % h(msg)) if msg else '')
            + body, back=False)

    def quote_matches_query(row, company, needle):
        if not needle:
            return True
        number = quote_number(row)
        doc = ''
        try:
            doc = (row['qbo_doc_number'] or '') if 'qbo_doc_number' in row.keys() else ''
        except Exception:
            doc = ''
        hay = ' '.join([number, str(row['id']), doc, row['title'] or '', company or '']).lower()
        if needle in hay:
            return True
        compact = needle[2:] if needle.startswith('q-') else needle
        num_compact = number.lower()[2:] if number.lower().startswith('q-') else number.lower()
        if compact and compact == num_compact:
            return True
        if compact.isdigit() and (compact == str(row['id']) or compact in number.lower() or compact in (doc or '').lower()):
            return True
        return False

    def quote_home_extra(conn):
        q = ''
        view = 'active'
        try:
            q = (request.args.get('q') or '').strip()
            view = (request.args.get('view') or 'active').strip().lower()
        except Exception:
            q = ''
            view = 'active'
        if view != 'archived':
            view = 'active'
        needle = ' '.join(q.lower().split())
        arch_sql = 'AND IFNULL(q.archived,0)=1' if view == 'archived' else 'AND IFNULL(q.archived,0)=0'
        rows = conn.execute(
            "SELECT q.*, c.name AS company FROM quotes q "
            "LEFT JOIN companies c ON c.id=q.company_id "
            "WHERE q.org_id=? " + arch_sql + " "
            "ORDER BY q.updated_at DESC LIMIT 300",
            (_quote_org(),)
        ).fetchall()
        path = h(request.path or '/quote')
        body = '<div class="plat-panel-h" style="margin:0 0 10px"><h2 style="margin:0">Quotes</h2></div>'
        active_cls = 'plat-btn' + ('' if view == 'archived' else ' plat-btn-gold')
        arch_cls = 'plat-btn' + (' plat-btn-gold' if view == 'archived' else ' plat-btn-ghost')
        if view != 'archived':
            active_cls = 'plat-btn plat-btn-gold'
            arch_cls = 'plat-btn plat-btn-ghost'
        else:
            active_cls = 'plat-btn plat-btn-ghost'
            arch_cls = 'plat-btn plat-btn-gold'
        qs_q = ('&q=' + h(q)) if q else ''
        body += (
            '<form method="get" action="%s" class="plat-form" style="margin:0 0 14px;display:flex;gap:8px;flex-wrap:wrap;align-items:center">'
            '<input type="hidden" name="view" value="%s">'
            '<input type="search" name="q" value="%s" placeholder="Search by number, title or customer" style="flex:1;min-width:180px">'
            '<button class="plat-btn plat-btn-ghost" type="submit">Search</button>'
            '<a class="%s" href="%s">Active</a>'
            '<a class="%s" href="%s?view=archived%s">Archived</a></form>' % (
                path, h(view), h(q), active_cls, path, arch_cls, path, qs_q)
        )
        shown = []
        for r in rows:
            if quote_is_archived(r) != (view == 'archived'):
                continue
            company = r['company'] if 'company' in r.keys() else ''
            if quote_matches_query(r, company or '', needle):
                shown.append((r, company or ''))
        if not shown:
            if needle:
                body += '<div class="muted" style="margin-bottom:16px">No quotes match "%s".</div>' % h(q)
            elif view == 'archived':
                body += '<div class="muted" style="margin-bottom:16px">No archived quotes.</div>'
            else:
                body += '<div class="muted" style="margin-bottom:16px">No quotes yet. Start one from an opportunity, or add a catalog and write a quote here.</div>'
        else:
            body += '<div class="plat-cards">'
            for r, company in shown[:80]:
                lab = {'draft': 'Draft', 'ready': 'Ready for Roland', 'sent': 'Link ready', 'accepted': 'Accepted'}.get(r['status'] or 'draft', r['status'])
                if is_approved_estimate(r) and (r['status'] or '') != 'accepted':
                    lab = 'Approved'
                if view == 'archived':
                    lab = 'Archived'
                opened = ''
                if r['open_count']:
                    opened = ' · Opened %d time%s' % (r['open_count'], '' if r['open_count'] == 1 else 's')
                    last_l = local_time_label(_rowcol(r, 'last_opened_at', None) or r['opened_at'])
                    if last_l:
                        opened += ' · Last opened %s' % h(last_l)
                number = quote_number(r)
                restore = ''
                if view == 'archived' and fo.is_office() and not fo.is_estimator():
                    restore = (
                        '<form method="post" action="/quotes/%d" style="margin:8px 0 0">'
                        '<input type="hidden" name="action" value="restore">'
                        '<button class="plat-btn plat-btn-ghost" type="submit">Restore</button></form>' % r['id']
                    )
                    body += (
                        '<div class="plat-card"><a href="/quotes/%d"><b>%s</b> <span class="plat-pill">%s</span>'
                        '<div>%s</div><div class="muted">Version %d · %s · %s%s</div></a>%s</div>' % (
                            r['id'], h(number), h(lab), h(r['title'] or 'Quote'), r['version'] or 1,
                            h(company or ''), money(quote_list_total(r)), opened, restore))
                else:
                    body += (
                        '<a class="plat-card" href="/quotes/%d"><b>%s</b> <span class="plat-pill">%s</span>'
                        '<div>%s</div><div class="muted">Version %d · %s · %s%s</div></a>' % (
                            r['id'], h(number), h(lab), h(r['title'] or 'Quote'), r['version'] or 1,
                            h(company or ''), money(quote_list_total(r)), opened))
            body += '</div>'
        return body

    fo.quote_home_extra = quote_home_extra

    @app.route('/catalog', methods=['GET', 'POST'])
    def catalog_page():
        gate = office_only()
        if gate:
            return gate
        conn = fo.get_db()
        msg = ''
        if request.method == 'POST':
            if not fo.is_office():
                conn.close()
                import fieldops_estimator as _est
                return _est.forbidden_response()
            action = request.form.get('action') or 'add'
            if action == 'add':
                name = (request.form.get('name') or '').strip()
                if not name:
                    msg = 'Name is required.'
                else:
                    try:
                        cost = float(request.form.get('cost') or 0)
                    except ValueError:
                        cost = 0
                    try:
                        sell = float(request.form.get('sell') or 0)
                    except ValueError:
                        sell = 0
                    if sell <= 0:
                        sell = sell_from_cost(cost)
                    when = now_iso()
                    cur = conn.execute(
                        'INSERT INTO catalog_items (name,sku,unit,category,cost,sell,active,created_at,updated_at,bundle_json) VALUES (?,?,?,?,?,?,1,?,?,?)',
                        (name[:200], (request.form.get('sku') or '').strip()[:40],
                         (request.form.get('unit') or '').strip()[:20],
                         (request.form.get('category') or '').strip()[:80], cost, sell, when, when,
                         json.dumps(parse_bundle_from_form(request.form))))
                    conn.commit(); msg = 'Item added. Sell price is frozen on a quote when you add it there.'
            elif action == 'save' and request.form.get('id'):
                try:
                    cid = int(request.form.get('id'))
                    cost = float(request.form.get('cost') or 0)
                    sell = float(request.form.get('sell') or 0)
                except (TypeError, ValueError):
                    cid = 0; cost = sell = 0
                if sell <= 0:
                    sell = sell_from_cost(cost)
                if cid:
                    conn.execute(
                        'UPDATE catalog_items SET name=?,sku=?,unit=?,category=?,cost=?,sell=?,updated_at=?,bundle_json=? WHERE id=?',
                        ((request.form.get('name') or '').strip()[:200],
                         (request.form.get('sku') or '').strip()[:40],
                         (request.form.get('unit') or '').strip()[:20],
                         (request.form.get('category') or '').strip()[:80],
                         cost, sell, now_iso(), json.dumps(parse_bundle_from_form(request.form)), cid))
                    conn.commit(); msg = 'Saved.'
            elif action in ('off', 'on') and request.form.get('id'):
                try:
                    cid = int(request.form.get('id'))
                except ValueError:
                    cid = 0
                if cid:
                    conn.execute('UPDATE catalog_items SET active=?, updated_at=? WHERE id=?',
                                 (1 if action == 'on' else 0, now_iso(), cid))
                    conn.commit()
        q = (request.args.get('q') or '').strip()[:80]
        sql = 'SELECT * FROM catalog_items'
        args = []
        if q:
            sql += ' WHERE LOWER(name||" "||IFNULL(sku,"")||" "||IFNULL(category,"")) LIKE ?'
            args.append('%' + q.lower() + '%')
        sql += ' ORDER BY active DESC, name COLLATE NOCASE'
        rows = conn.execute(sql, args).fetchall()
        conn.close()
        if fo.is_office():
            body = '<p class="muted">Cost and sell stay in the office. Default markup is 25 percent when sell is left blank. Prices are copied onto a quote and then frozen, so a later catalog change does not change a quote already written.</p>'
        else:
            body = '<p class="muted">Cost, markup and sell are shown so you can write quotes. Adding or editing catalog items is office-only. Star a favorite from the quote builder.</p>'
        body += (
            '<form class="plat-filter" method="get" action="/catalog">'
            '<input type="search" name="q" value="%s" placeholder="Search the catalog">'
            '<button class="plat-btn plat-btn-ghost" type="submit">Search</button></form>' % h(q))
        if fo.is_office():
            body += (
            '<div class="plat-panel"><h2>Add item</h2>'
            '<form class="plat-form cat-row" method="post">'
            '<input type="hidden" name="action" value="add">'
            '<label>Name<input name="name" required maxlength="200" placeholder="Item name"></label>'
            '<label>SKU<input name="sku" placeholder="SKU"></label>'
            '<label>Unit<input name="unit" placeholder="each"></label>'
            '<label>Category<input name="category" placeholder="Category"></label>'
            '<label>Cost $<input name="cost" type="number" step="0.01" min="0"></label>'
            '<label>Sell $<input name="sell" type="number" step="0.01" min="0" placeholder="cost + 25%"></label>'
            '<button class="plat-btn plat-btn-gold" type="submit">Add</button></form></div>')
            body += (
            '<div class="plat-panel"><h2>Import CSV</h2>'
            '<p class="muted">Header row required. Columns: name, cost, sell (optional), sku, unit, category. If sell is blank, it is set to cost plus 25 percent.</p>'
            '<form class="plat-form" method="post" action="/catalog/import" enctype="multipart/form-data">'
            '<input type="file" name="file" accept=".csv,text/csv" required>'
            '<button class="plat-btn plat-btn-ghost" type="submit">Import</button></form></div>')
        if rows:
            body += '<div class="plat-panel"><h2>Items</h2><div class="cat-list">'
            for r in rows:
                if not fo.is_office():
                    body += (
                        '<div class="cat-row" style="padding:8px 0;border-bottom:1px solid var(--line,#eee)">'
                        '<div><b>%s</b> <span class="muted">%s</span></div>'
                        '<div>Cost %s · Sell %s%s</div></div>' % (
                            h(r['name']), h(((r['sku'] or '')+' '+ (r['unit'] or '')).strip()),
                            money(r['cost'] or 0), money(r['sell'] or 0),
                            '' if r['active'] else ' · off'))
                    continue
                body += (
                    '<form class="plat-form cat-row" method="post">'
                    '<input type="hidden" name="action" value="save"><input type="hidden" name="id" value="%d">'
                    '<label>Name<input name="name" value="%s" required></label>'
                    '<label>SKU<input name="sku" value="%s"></label>'
                    '<label>Unit<input name="unit" value="%s"></label>'
                    '<label>Category<input name="category" value="%s"></label>'
                    '<label>Cost $<input name="cost" type="number" step="0.01" min="0" value="%s"></label>'
                    '<label>Sell $<input name="sell" type="number" step="0.01" min="0" value="%s"></label>'
                    '<span class="cat-btns"><button class="plat-btn plat-btn-ghost" type="submit">Save</button>' % (
                        r['id'], h(r['name']), h(r['sku'] or ''), h(r['unit'] or ''), h(r['category'] or ''),
                        (('%g' % r['cost']) if r['cost'] else '0'), (('%g' % r['sell']) if r['sell'] else '0')))
                if r['active']:
                    body += '<button class="plat-btn plat-btn-ghost" type="submit" name="action" value="off">Off</button>'
                else:
                    body += '<button class="plat-btn plat-btn-ghost" type="submit" name="action" value="on">On</button>'
                body += '</span>' + catalog_bundle_editor_html(catalog_bundle_of(r)) + '</form>'
            body += '</div></div>'
        else:
            body += '<div class="muted">The catalog is empty.</div>'
        actions = '<a class="plat-btn plat-btn-gold" href="/quotes/new">+ Quote</a>'
        return page('Catalog', body, kicker='Quote', actions=actions, msg=msg)

    @app.route('/catalog/import', methods=['POST'])
    def catalog_import():
        gate = office_only()
        if gate:
            return gate
        if not fo.is_office():
            import fieldops_estimator as _est
            return _est.forbidden_response()
        f = request.files.get('file')
        if not f or not f.filename:
            return redirect('/catalog')
        raw = f.read()
        try:
            text = raw.decode('utf-8-sig')
        except Exception:
            text = raw.decode('latin-1', errors='replace')
        conn = fo.get_db()
        added, updated, errors = import_catalog_csv(conn, text, fo.me())
        conn.commit(); conn.close()
        # stash message via query is ugly; just land on catalog. Flash via session?
        from flask import session
        session['fo_msg'] = 'Imported %d new, %d updated.%s' % (
            added, updated, ((' ' + errors[0]) if errors else ''))
        return redirect('/catalog')

    def _editor(conn, vals, action, submit, companies, catalog, contacts=None, sites=None):
        fav_ids = []
        try:
            import fieldops_favorites as _fav
            if fo.me():
                fav_ids = [str(x) for x in _fav.list_for(conn, _fav.user_key(fo), 'catalog')]
        except Exception:
            fav_ids = []
        order = {k: i for i, k in enumerate(fav_ids)}
        fav_items = [c for c in catalog if str(c['id']) in order]
        fav_items.sort(key=lambda c: order.get(str(c['id']), 999))
        lines = vals.get('lines') or []
        if not lines:
            lines = [{'name': '', 'qty': 1, 'cost': '', 'sell': '', 'optional': False,
                      'taxable': True, 'item_type': 'material', 'kind': 'item'}]
        co_opts = ''.join('<option value="%d"%s>%s</option>' % (
            c['id'], ' selected' if str(c['id']) == str(vals.get('company_id') or '') else '', h(c['name']))
            for c in companies)
        cat_opts = ''.join(
            '<option value="%d" data-sell="%s" data-cost="%s" data-unit="%s" data-bundle="%s">%s%s</option>' % (
                c['id'], c['sell'] or 0, c['cost'] or 0, h(c['unit'] or ''),
                h(json.dumps(catalog_bundle_of(c), separators=(',', ':'))),
                h(c['name']), (' · ' + money(c['sell'])) if c['sell'] else '')
            for c in catalog)
        qbo_doc = (vals.get('qbo_doc_number') or '').strip()
        qbo_banner = ''
        if qbo_doc:
            qbo_banner = ('<p class="muted">QuickBooks estimate %s. This note is office only '
                          'and is not shown on the client link.</p>' % h(qbo_doc))
        today = date.today().isoformat()
        qdate = (vals.get('quote_date') or today)[:10]
        vu_manual = 1 if vals.get('valid_until_manual') in (1, '1', True, 'true') else 0
        group_by = (vals.get('proposal_group_by') or 'system')
        if group_by not in ('system', 'area'):
            group_by = 'system'
        group_by_opts = (
            '<option value="system"%s>By system</option><option value="area"%s>By area</option>' % (
                ' selected' if group_by == 'system' else '',
                ' selected' if group_by == 'area' else '')
        )
        vuntil = (vals.get('valid_until') or add_days(qdate, VALID_DAYS) or add_days(today, VALID_DAYS))[:10]
        try:
            _tr = vals.get('tax_rate')
            trate = float(_tr) if _tr not in (None, '') else tax_rate_percent(DEFAULT_TAX_RATE)
        except (TypeError, ValueError):
            trate = tax_rate_percent(DEFAULT_TAX_RATE)
        templates = get_text_templates(conn)
        show_cost = True
        tmpl_btns = ''.join(
            '<button type="button" data-template="%s">%s</button>' % (h(t.get('body') or ''), h(t.get('title') or 'Template'))
            for t in templates
        )

        def extra_inputs(ln, skip=()):
            def hv(name, val):
                if name in skip:
                    return ''
                return '<input type="hidden" name="%s" value="%s">' % (name, h('' if val in (None, False) else ('1' if val is True else str(val))))
            return (
                hv('line_area', ln.get('area'))
                + hv('line_package_group', ln.get('package_group'))
                + hv('line_package_tier', ln.get('package_tier'))
                + hv('line_package_recommended', '1' if ln.get('package_recommended') else '0')
                + hv('line_hide_qty', '1' if ln.get('hide_qty') else '0')
                + hv('line_hide_price', '1' if ln.get('hide_price') else '0')
                + hv('line_hide_lines', '1' if ln.get('hide_lines') else '0')
                + hv('line_section_total_only', '1' if ln.get('section_total_only') else '0')
                + hv('line_bundle_parent', ln.get('bundle_parent') or '')
            )

        def hidden_row(ln):
            kind = ln.get('kind') or 'item'
            sell_val = ln.get('sell')
            sell_s = ('%.6g' % float(sell_val)) if sell_val not in (None, '') else ''
            amt_s = '' if ln.get('amount') in (None, '') else ('%g' % ln.get('amount'))
            return (
                '<div class="qe-hidden" data-line data-kind="%s">'
                '<input type="hidden" name="line_name" value="%s">'
                '<input type="hidden" name="line_description" value="%s">'
                '<input type="hidden" name="line_qty" value="%s">'
                '<input type="hidden" name="line_cost" value="%s">'
                '<input type="hidden" name="line_sell" value="%s">'
                '<input type="hidden" name="line_catalog_id" value="%s">'
                '<input type="hidden" name="line_unit" value="%s">'
                '<input type="hidden" name="line_kind" value="%s">'
                '<input type="hidden" name="line_amount" value="%s">'
                '<input type="hidden" name="line_taxable" value="0">'
                '<input type="hidden" name="line_optional" value="0">'
                '<input type="hidden" name="line_item_type" value="">'
                '<input type="hidden" name="line_hours" value="">'
                '<input type="hidden" name="line_scope" value="">'
                '%s'
                '</div>' % (
                    h(kind), h(ln.get('name') or ''), h(ln.get('description') or ''),
                    ln.get('qty') if ln.get('qty') not in (None, '') else 0,
                    (('%g' % ln['cost']) if ln.get('cost') not in (None, '') else ''),
                    sell_s, h(str(ln.get('catalog_id') or '')), h(ln.get('unit') or ''),
                    h(kind), h(amt_s), extra_inputs(ln))
            )


        def monthly_display_row(ln, line_no=''):
            """Show an inferred kind=text monthly row in the Monthly table. Display only."""
            qty = ln.get('qty')
            # Display-only text rows never show a qty (including a stored 0).
            qty_s = ''
            if qty not in (None, '', 0, 0.0):
                try:
                    if float(qty) != 0:
                        qty_s = '%g' % float(qty)
                except (TypeError, ValueError):
                    qty_s = ''
            sell_val = ln.get('sell')
            sell_s = ('' if sell_val in (None, '') else ('%.6g' % float(sell_val)))
            cost_val = ln.get('cost')
            cost_s = cost_input_value(cost_val)
            amt_s = '' if ln.get('amount') in (None, '') else ('%g' % ln.get('amount'))
            rate = monthly_rate_of(ln)
            rate_lab = money(rate) if rate not in (None, '') else ''
            ext_lab = (rate_lab + '/mo') if rate_lab else ''
            rate_attr = '' if rate in (None, '') else ('%g' % float(rate))
            html = (
                '<tr class="qe-line qe-monthly-display" data-line data-kind="text" data-monthly-rate="%s">'
                '<td class="qe-grip">__GRIP__</td>'
                '<td class="qe-num"><span class="qe-line-no">%s</span></td>'
                '<td class="qe-qty">'
                '<input type="hidden" name="line_qty" value="%s"></td>'
                '<td class="qe-desc"><span class="qe-readonly-name">%s</span>'
                '%s'
                '<input type="hidden" name="line_name" value="%s">'
                '<input type="hidden" name="line_description" value="%s"></td>'
                '%s'
                '<td class="qe-price"><span class="qe-rate-display">%s</span>'
                '<input type="hidden" name="line_sell" value="%s"></td>'
                '<td class="qe-ext">%s</td>'
                '<td class="qe-row-actions">'
                '<button type="button" class="qe-convert-monthly">Convert to monthly line</button>'
                '<button type="button" class="qe-del-row" aria-label="Remove this row" title="Remove">Remove</button>'
                '<input type="hidden" name="line_catalog_id" value="%s">'
                '<input type="hidden" name="line_kind" value="text">'
                '<input type="hidden" name="line_amount" value="%s">'
                '<input type="hidden" name="line_unit" value="%s">'
                '<input type="hidden" name="line_cost" value="%s">'
                '<input type="hidden" name="line_taxable" value="%s">'
                '<input type="hidden" name="line_optional" value="%s">'
                '<input type="hidden" name="line_item_type" value="%s">'
                '<input type="hidden" name="line_hours" value="">'
                '<input type="hidden" name="line_scope" value="">'
                '%s'
                '</td></tr>'
            ) % (
                    h(rate_attr),
                    h(line_no),
                    h(qty_s),
                    h(ln.get('name') or ''),
                    ('<div class="desc">%s</div>' % h(ln.get('description') or '')) if (ln.get('description') or '') else '',
                    h(ln.get('name') or ''), h(ln.get('description') or ''),
                    '<td class="qe-cost"></td>' if show_cost else '',
                    h(rate_lab), h(sell_s),
                    h(ext_lab),
                    h(str(ln.get('catalog_id') or '')), h(amt_s),
                    h(ln.get('unit') or ''), h(cost_s),
                    '1' if ln.get('taxable') else '0',
                    '1' if ln.get('optional') else '0',
                    h(ln.get('item_type') or ''),
                    extra_inputs(ln))
            return html.replace('__GRIP__', qe_drag_btn() + qe_move_btns())

        def item_row(ln, line_no=''):
            typ = infer_item_type(ln) or 'material'
            if typ == 'monthly' or is_monthly_line(ln):
                typ = 'monthly'
            optional = '1' if ln.get('optional') else '0'
            taxable = '1' if ln.get('taxable') else '0'
            qty = ln.get('qty')
            qty_s = ('' if qty in (None, '') else ('%g' % qty))
            sell_val = ln.get('sell')
            sell_s = ('' if sell_val in (None, '') else ('%.6g' % float(sell_val)))
            cost_val = ln.get('cost')
            cost_s = cost_input_value(cost_val)
            hours_s = '' if ln.get('hours') in (None, '', 0, 0.0) else ('%g' % ln.get('hours'))
            amt_s = '' if ln.get('amount') in (None, '') else ('%g' % ln.get('amount'))
            try:
                ext_n = money_tax(Decimal(str(qty or 0)) * Decimal(str(sell_val or 0)))
            except (TypeError, ValueError):
                ext_n = 0.0
            ext = money(ext_n)
            if typ == 'monthly':
                ext_cell = '<td class="qe-ext"><input class="qe-ext-input" type="number" step="0.01" min="0" value="%s" aria-label="Line total"></td>' % (
                    ('%.2f' % ext_n) if ext_n else '')
            else:
                ext_cell = '<td class="qe-ext">%s</td>' % ext
            def typ_opt(val, label):
                return '<option value="%s"%s>%s</option>' % (val, ' selected' if typ == val else '', label)
            if typ == 'labor' and show_cost and not cost_s:
                cost_cell = '<td class="qe-cost qe-cost-hidden"><input type="hidden" name="line_cost" value=""></td>'
            elif show_cost:
                cost_cell = '<td class="qe-cost"><input name="line_cost" type="number" step="0.01" min="0" value="%s"%s></td>' % (
                    cost_s, ' aria-label="Labor cost rate"' if typ == 'labor' else '')
            else:
                cost_cell = '<input type="hidden" name="line_cost" value="%s">' % cost_s
            if typ == 'monthly':
                type_sel = '<input type="hidden" name="line_item_type" value="monthly">'
            else:
                type_sel = (
                    '<select name="line_item_type" class="qe-type-sel" aria-label="Line type">'
                    + typ_opt('material', 'Part') + typ_opt('labor', 'Labor') + typ_opt('service', 'Service')
                    + '</select>'
                )
            # Saved or already-filled prices must not be overwritten when cost changes.
            sell_manual = '1' if sell_s not in ('', None) else '0'
            group_typ = typ if typ in ('labor', 'service', 'monthly') else 'material'
            html = (
                '<tr class="qe-line" data-line data-kind="item" data-type="%s">'
                '<td class="qe-grip">__GRIP__</td>'
                '<td class="qe-num"><span class="qe-line-no">%s</span></td>'
                '<td class="qe-qty"><input name="line_qty" type="number" step="any" min="0" value="%s"></td>'
                '<td class="qe-desc">%s<textarea name="line_name" rows="1" class="qe-desc-input" placeholder="Description">%s</textarea></td>'
                '%s'
                '<td class="qe-price"><input name="line_sell" type="number" step="any" min="0" value="%s" data-manual="%s"%s></td>'
                '%s'
                '<td class="qe-row-actions">'
                '<button type="button" class="qe-toggle" aria-label="Details" title="Details" aria-expanded="false">Details</button>'
                '<button type="button" class="qe-dup-row" aria-label="Duplicate this row" title="Duplicate">Duplicate</button>'
                '<button type="button" class="qe-del-row" aria-label="Remove this row" title="Remove">Remove</button>'
                '<input type="hidden" name="line_catalog_id" value="%s">'
                '<input type="hidden" name="line_kind" value="item">'
                '<input type="hidden" name="line_amount" value="%s">'
                '<input type="hidden" name="line_scope" value="">'
                '%s'
                '</td>'
                '<td class="qe-expand" hidden>'
                '<label>Notes <textarea name="line_description" rows="2" placeholder="Notes">%s</textarea></label>'
                '<label>Unit <input name="line_unit" value="%s" placeholder="ea"></label>'
                '<label>Hours <input name="line_hours" type="number" step="any" min="0" value="%s"></label>'
                '<label class="qe-check"><input type="checkbox" data-taxable-box value="1"%s> Tax'
                '<input type="hidden" name="line_taxable" value="%s"></label>'
                '<label class="qe-check"><input type="checkbox" data-optional-box value="1"%s> Optional'
                '<input type="hidden" name="line_optional" value="%s"></label>'
                '<label>Area <input name="line_area" value="%s" placeholder="Area or room" data-area-box></label>'
                '<label class="qe-check"><input type="checkbox" data-monthly-box value="1"%s> Monthly</label>'
                '</td></tr>'
            ) % (
                    h(group_typ),
                    h(line_no),
                    qty_s, type_sel, h(ln.get('name') or ''),
                    cost_cell,
                    sell_s, sell_manual, ' placeholder="Rate"' if typ == 'monthly' else '',
                    ext_cell, h(str(ln.get('catalog_id') or '')), h(amt_s),
                    extra_inputs({k: ln.get(k) for k in (
                        'package_group', 'package_tier', 'package_recommended',
                        'hide_qty', 'hide_price', 'hide_lines', 'section_total_only',
                        'bundle_parent')}, skip=('line_area',)),
                    h(ln.get('description') or ''),
                    h(ln.get('unit') or ''), hours_s,
                    ' checked' if taxable == '1' else '', taxable,
                    ' checked' if optional == '1' else '', optional,
                    h(ln.get('area') or ''),
                    ' checked' if typ == 'monthly' else '')
            return html.replace('__GRIP__', qe_drag_btn() + qe_move_btns())

        def table_head(price_label='Unit price'):
            return (
                '<thead><tr>'
                '<th class="qe-grip"></th>'
                '<th class="qe-num">#</th>'
                '<th class="qe-qty" data-col="qty">Qty<span class="qe-col-resizer" data-col="qty"></span></th>'
                '<th class="qe-desc" data-col="desc">Description<span class="qe-col-resizer" data-col="desc"></span></th>'
                + ('<th class="qe-cost" data-col="cost">Cost<span class="qe-col-resizer" data-col="cost"></span></th>' if show_cost else '') +
                '<th class="qe-price" data-col="price">%s<span class="qe-col-resizer" data-col="price"></span></th>'
                '<th class="qe-ext" data-col="ext">Total<span class="qe-col-resizer" data-col="ext"></span></th>'
                '<th class="qe-row-actions">Actions</th>'
                '</tr></thead>'
            ) % (price_label,)

        def section_block(sec, open_first=False, sec_no=1):
            br = section_breakdown(sec, selected=None, tax_rate=trate / 100.0 if trate > 1 else trate,
                                   manual_quote_tax=has_manual_tax_lines(lines), lines=lines)
            name = sec.get('name') or 'Section'
            hidden = ''.join(hidden_row(e['line']) for e in (sec.get('tax_lines') or []))
            if sec.get('subtotal_line'):
                hidden += hidden_row(sec['subtotal_line'])
            items = [ln for ln in (sec.get('items') or []) if (ln.get('kind') or 'item') in ('item', '', 'monthly')]
            grouped = group_lines_by_type(items)
            body_parts = []
            line_i = 0
            for gtyp in LINE_GROUP_ORDER:
                grows = grouped.get(gtyp) or []
                if not grows:
                    continue
                body_parts.append(
                    '<tr class="qe-group-head" data-group="%s"><td class="qe-group-label">%s</td></tr>'
                    % (gtyp, LINE_GROUP_LABELS[gtyp]))
                for ln in grows:
                    line_i += 1
                    body_parts.append(item_row(ln, '%d.%d' % (sec_no, line_i)))
            body_rows = ''.join(body_parts)
            notes = ''.join(hidden_row(ln) if (ln.get('kind') or '') not in ('item', '', 'monthly') else ''
                            for ln in (sec.get('items') or []))
            header = sec.get('header') or {}
            sec_opt = '1' if (sec.get('optional') or header.get('optional')) else '0'
            scope = h(header.get('scope') or '')
            pkg = h(header.get('package_group') or '')
            tier = (header.get('package_tier') or '').strip().lower()
            def tier_opt(val, label):
                return '<option value="%s"%s>%s</option>' % (val, ' selected' if tier == val else '', label)
            hours_sum = 0.0
            for ln in items:
                if line_group_type(ln) != 'labor':
                    continue
                try:
                    hours_sum += float(ln.get('qty') or 0)
                except (TypeError, ValueError):
                    pass
            hrs_lab = ('%g' % hours_sum) if hours_sum else ''
            return (
                '<details class="qe-sec%s"%s>'
                '<summary class="qe-sec-head">'
                '<button type="button" class="qe-sec-fold" aria-expanded="true" title="Expand or collapse section" aria-label="Expand or collapse section"></button>'
                + qe_drag_btn(True) +
                '<div class="qe-sec-title">'
                '<span data-line data-kind="group">'
                '<input type="hidden" name="line_description" value="">'
                '<input type="hidden" name="line_qty" value="0">'
                '<input type="hidden" name="line_cost" value="">'
                '<input type="hidden" name="line_sell" value="">'
                '<input type="hidden" name="line_catalog_id" value="">'
                '<input type="hidden" name="line_unit" value="">'
                '<input type="hidden" name="line_kind" value="group">'
                '<input type="hidden" name="line_amount" value="">'
                '<input type="hidden" name="line_taxable" value="0">'
                '<input type="hidden" name="line_optional" value="%s">'
                '<input type="hidden" name="line_item_type" value="">'
                '<input type="hidden" name="line_hours" value="">'
                '<input type="hidden" name="line_area" value="">'
                '<input type="hidden" name="line_bundle_parent" value="">'
                '<input name="line_name" value="%s" placeholder="Section name">'
                '<input type="hidden" name="line_package_group" value="%s" data-pkg-group>'
                '<input type="hidden" name="line_package_tier" value="%s" data-pkg-tier>'
                '<input type="hidden" name="line_package_recommended" value="%s" data-pkg-rec>'
                '<input type="hidden" name="line_hide_qty" value="%s" data-hide-qty>'
                '<input type="hidden" name="line_hide_price" value="%s" data-hide-price>'
                '<input type="hidden" name="line_hide_lines" value="%s" data-hide-lines>'
                '<input type="hidden" name="line_section_total_only" value="%s" data-total-only>'
                '</span></div>'
                '<div class="qe-sec-meta">'
                '<span class="qe-count">%s</span>'
                '%s'
                '<span class="qe-sec-tax">Tax %s</span>'
                '<b class="qe-sec-total">%s</b>'
                + ('<span class="qe-margin-chip" hidden></span>' if show_cost else '') +
                '<span class="qe-sec-actions">'
                + qe_move_btns(True) +
                '%s'
                '<button type="button" class="plat-btn plat-btn-ghost qe-dup-sec">Duplicate</button>'
                '<button type="button" class="plat-btn plat-btn-ghost qe-del-sec">Remove section</button>'
                '</span></div></summary>'
                '<div class="qe-sec-body">'
                '<textarea name="line_scope" class="qe-scope" rows="1" placeholder="Short scope for the client">%s</textarea>'
                '<details class="qe-sec-opts" onclick="event.stopPropagation()">'
                '<summary class="qe-sec-opts-toggle">Section options</summary>'
                '<div class="qe-sec-tools">'
                '<label>Package <input data-pkg-group-box value="%s" placeholder="Name to group Good / Better / Best"></label>'
                '<label>Tier <select data-pkg-tier-box>%s%s%s%s</select></label>'
                '<label class="qe-check"><input type="checkbox" data-pkg-rec-box value="1"%s> Recommended</label>'
                '<label class="qe-check"><input type="checkbox" data-hide-qty-box value="1"%s> Hide qty</label>'
                '<label class="qe-check"><input type="checkbox" data-hide-price-box value="1"%s> Hide unit price</label>'
                '<label class="qe-check"><input type="checkbox" data-total-only-box value="1"%s> Show section total only</label>'
                '</div></details>'
                '<table class="qe-table">%s<tbody>%s</tbody></table>'
                '<button type="button" class="qe-add-line">+ Add line</button>'
                '<div class="qe-hidden-lines">%s%s</div></div></details>'
            ) % (
                    ' qe-sec-optional' if sec_opt == '1' else '',
                    ' open' if open_first else '',
                    sec_opt, h(name),
                    pkg, h(tier),
                    '1' if header.get('package_recommended') else '0',
                    '1' if header.get('hide_qty') else '0',
                    '1' if header.get('hide_price') else '0',
                    '1' if header.get('hide_lines') else '0',
                    '1' if header.get('section_total_only') else '0',
                    '%d item%s' % (br['count'], '' if br['count'] == 1 else 's'),
                    ''.join(filter(None, [
                        '<span class="qe-mat">Parts %s</span>' % money(br['materials']) if br['materials'] else '<span class="qe-mat" hidden>Parts $0.00</span>',
                        '<span class="qe-lab">Labor %s</span>' % money(br['labor']) if br['labor'] else '<span class="qe-lab" hidden>Labor $0.00</span>',
                        ('<span class="qe-hrs">Hours %s</span>' % hrs_lab) if hours_sum else '<span class="qe-hrs" hidden></span>',
                        '<span class="qe-svc">Services %s</span>' % money(br['services']) if br['services'] else '<span class="qe-svc" hidden>Services $0.00</span>',
                    ])),
                    money(br['tax']), money(br['total']),
                    ('<label class="qe-sec-opt" onclick="event.stopPropagation()">'
                     '<input type="checkbox" data-section-optional value="1" checked> Optional</label>')
                    if sec_opt == '1' else '',
                    scope,
                    pkg,
                    tier_opt('', 'None'), tier_opt('good', 'Good'),
                    tier_opt('better', 'Better'), tier_opt('best', 'Best'),
                    ' checked' if header.get('package_recommended') else '',
                    ' checked' if header.get('hide_qty') else '',
                    ' checked' if header.get('hide_price') else '',
                    ' checked' if (header.get('section_total_only') or header.get('hide_lines')) else '',
                    table_head(), body_rows, hidden, notes)

        def after_block(eid, title, rows, note, sec_no=None):
            n = [0]
            def after_row(e):
                ln = e['line']
                kind = ln.get('kind') or 'item'
                no = ''
                if sec_no and (is_monthly_text_line(ln) or kind in ('item', '', 'monthly')):
                    n[0] += 1
                    no = '%d.%d' % (sec_no, n[0])
                if is_monthly_text_line(ln):
                    return monthly_display_row(ln, no)
                if kind in ('item', '', 'monthly'):
                    return item_row(ln, no)
                return hidden_row(ln)
            if eid == 'qe-monthly':
                body = ''.join(after_row(e) for e in rows)
            else:
                vis, other = [], []
                for e in rows:
                    ln = e['line']
                    kind = ln.get('kind') or 'item'
                    if (not is_monthly_text_line(ln)) and kind in ('item', '', 'monthly') and line_group_type(ln) != 'monthly':
                        vis.append(e)
                    else:
                        other.append(e)
                groups = {k: [] for k in LINE_GROUP_ORDER}
                for e in vis:
                    groups[line_group_type(e['line'])].append(e)
                parts = []
                for gtyp in LINE_GROUP_ORDER:
                    grows = groups[gtyp]
                    if not grows:
                        continue
                    parts.append(
                        '<tr class="qe-group-head" data-group="%s"><td class="qe-group-label">%s</td></tr>'
                        % (gtyp, LINE_GROUP_LABELS[gtyp]))
                    parts.extend(after_row(e) for e in grows)
                parts.extend(after_row(e) for e in other)
                body = ''.join(parts)
            return (
                '<details class="qe-sec" id="%s">'
                '<summary class="qe-sec-head"><button type="button" class="qe-sec-fold" title="Expand or collapse section" aria-label="Expand or collapse section"></button><span class="qe-sec-slot" aria-hidden="true"></span><div class="qe-sec-title"><b>%s</b></div>'
                '<div class="qe-sec-meta"><span class="muted">%s</span></div></summary>'
                '<div class="qe-sec-body"><table class="qe-table">%s<tbody>%s</tbody></table>'
                '<button type="button" class="qe-add-line">+ Add line</button></div></details>' % (
                    eid, title, note,
                    table_head('Rate / mo' if eid == 'qe-monthly' else 'Unit price'),
                    body)
            )

        sections, after = section_groups(lines)
        if not sections:
            sections = [{'name': 'Section', 'items': [ln for ln in lines if (ln.get('kind') or 'item') in ('item', '') and not is_after_total_line(ln)],
                         'indexes': [], 'tax_lines': [], 'subtotal_line': None, 'header': {'name': 'Section'}}]
        sec_html = ''.join(section_block(sec, open_first=True, sec_no=i + 1) for i, sec in enumerate(sections))
        mon_after = [e for e in after if is_monthly_line(e['line'])]
        opt_after = [e for e in after if not is_monthly_line(e['line'])]
        def _count_visible(rows):
            n = 0
            for e in rows:
                ln = e['line']
                kind = ln.get('kind') or 'item'
                if is_monthly_text_line(ln) or kind in ('item', '', 'monthly'):
                    n += 1
            return n
        next_no = len(sections) + 1
        opt_no = next_no if _count_visible(opt_after) else None
        if opt_no:
            next_no += 1
        mon_no = next_no if _count_visible(mon_after) else None
        after_html = (
            after_block('qe-after', 'Options', opt_after, 'Not included in the total unless the client ticks them', opt_no)
            + after_block('qe-monthly', 'Monthly', mon_after, 'Billed separately. Not included in the job total or deposit', mon_no)
        )

        fav_chips = ''
        for c in fav_items:
            lab = h(c['name'] or '')
            if c['sell']:
                lab = lab + ' · ' + money(c['sell'])
            fav_chips += (
                '<span class="fav-chip-wrap">'
                '<button type="button" class="plat-btn plat-btn-ghost fav-chip" data-id="%s" data-sell="%s" data-cost="%s" data-unit="%s" data-name="%s" data-bundle="%s" onclick="foAddFav(this)">%s</button>'
                '<button type="button" class="fav-btn on" data-kind="catalog" data-key="%s" title="Remove favorite" onclick="foUnstarCat(this)">&#9733;</button></span>'
                % (c['id'], c['sell'] or 0, c['cost'] or 0, h(c['unit'] or ''), h(c['name'] or ''),
                   h(json.dumps(catalog_bundle_of(c), separators=(',', ':'))), lab, c['id'])
            )
        fav_block = (
            '<div id="fav-catalog" class="fav-catalog">'
            '<div class="muted">Favorite parts and labor</div>'
            '<div id="fav-chips" class="fav-chips">' + fav_chips + '</div>'
            '<button type="button" class="plat-btn plat-btn-ghost" onclick="foStarPicked()">Star selected item</button>'
            '</div>'
        )
        ct = quote_cost_totals(lines)
        terms = get_default_terms(conn) or ''
        dep_min = get_deposit_min(conn)
        tax_amt = vals.get('qbo_tax_amount')
        if tax_amt in (None, ''):
            tax_amt = None
        disc_amt = vals.get('qbo_discount_amount')
        if disc_amt in (None, ''):
            disc_amt = None
        sticky = quote_totals(
            lines, tax_rate=(trate / 100.0 if trate > 1 else trate),
            tax_amount=tax_amt, discount_amount=disc_amt)
        miles = parse_milestones(vals.get('milestones')) or default_milestones()
        sticky_dep = deposit_of(sticky['total'], min_amount=dep_min, milestones=miles)
        sticky_dep_l = (deposit_heading(miles) + ': ' + money(sticky_dep)) if sticky_dep else 'No deposit on this total'
        mile_rows = []
        for m in milestone_schedule(miles, sticky['total']):
            pct_sel = '' if m['mode'] == 'amount' else ' selected'
            amt_sel = ' selected' if m['mode'] == 'amount' else ''
            try:
                val_s = ('%g' % float(m['value'])) if m.get('value') is not None else ''
            except (TypeError, ValueError):
                val_s = ''
            mile_rows.append(
                '<div class="qe-mile" data-mile>'
                '<input name="ms_name" value="%s" placeholder="Name" maxlength="80">'
                '<select name="ms_mode"><option value="percent"%s>Percent</option>'
                '<option value="amount"%s>Dollars</option></select>'
                '<input name="ms_value" type="number" step="0.01" min="0" value="%s">'
                '<span class="qe-mile-amt muted" data-ms-amt>%s</span>'
                '<button type="button" class="plat-btn plat-btn-ghost" onclick="foRemoveMilestone(this)">Remove</button></div>' % (
                    h(m['name']), pct_sel, amt_sel, h(val_s), money(m['amount'])))
        miles_html = (
            '<summary>Payment schedule</summary>'
            '<div class="qe-miles" id="qe-milestones">'
            '<p class="muted">The first milestone is the deposit. Amounts use the job total, rounded half-up to the cent. The last milestone absorbs leftover cents.</p>'
            '<div class="qe-mile-rows" id="qe-mile-rows">' + ''.join(mile_rows) + '</div>'
            '<button type="button" class="plat-btn plat-btn-ghost" onclick="foAddMilestone()">Add milestone</button></div>'
        )
        cat_payload = []
        for c in catalog:
            sell = c['sell'] if c['sell'] not in (None, '') else None
            cost = c['cost'] if c['cost'] not in (None, '') else None
            cat_payload.append({
                'id': c['id'],
                'name': c['name'] or '',
                'sku': c['sku'] or '',
                'sell': sell,
                'cost': cost,
                'unit': c['unit'] or '',
                'category': c['category'] or '',
                'bundle': catalog_bundle_of(c),
            })
        cfg = json.dumps({
            'markup': DEFAULT_MARKUP,
            'taxRate': (trate / 100.0) if trate > 1 else trate,
            'depositMin': dep_min,
            'validDays': VALID_DAYS,
            'showCost': show_cost,
            'milestones': miles,
            'userId': fo.me() or '',
            'catalog': cat_payload,
        })
        form = (
            '<link rel="stylesheet" href="/static/quote-editor.css">'
            '<form class="plat-form qe-form' + (' has-cost' if show_cost else '') + '" method="post" action="%s" id="quote-form">'
            '<div class="qe-header">'
            '<div class="qe-header-row">'
            '<label class="qe-h-title">Title<input name="title" required maxlength="200" value="%s"></label>'
            '<label class="qe-h-company">Company<select name="company_id" required><option value="">Pick a company</option>%s</select></label>'
            '</div>'
            '<input type="hidden" name="opportunity_id" value="%s">'
            '<input type="hidden" name="job_id" value="%s">'
            '<input type="hidden" name="parent_id" value="%s">'
            '<div class="qe-header-row qe-header-meta">'
            '<label>Quote date<input type="date" name="quote_date" id="quote_date" value="%s"></label>'
            '<label>Valid until<input type="date" name="valid_until" id="valid_until" value="%s"></label>'
            '<div class="qe-tax-rate"><label>Tax rate (%%)<input type="number" name="tax_rate" id="tax_rate" step="0.01" min="0" value="%s"></label>'
            '<label class="qe-check qe-tax-all"><input type="checkbox" id="qe-tax-all"> Tax all lines</label></div>'
            '<label>Client view<select name="proposal_group_by">%s</select></label>'
            '</div>'
            '<input type="hidden" name="valid_until_manual" id="valid_until_manual" value="%s">'
            '</div>'
            '%s'
            '<div class="qe-toolbar">'
            '<input type="search" id="qe-search" placeholder="Find an item" aria-label="Find an item">'
            '<div class="qe-density" role="group" aria-label="Row density">'
            '<button type="button" class="qe-density-btn" data-density="compact" aria-pressed="true">Compact</button>'
            '<button type="button" class="qe-density-btn" data-density="comfortable" aria-pressed="false">Comfortable</button>'
            '</div>'
            '<select id="cat-pick" aria-label="Catalog"><option value="">Catalog and bundles</option>%s</select>'
            '<button class="plat-btn plat-btn-ghost" type="button" onclick="foAddCat()">Add item</button>'
            '<button class="plat-btn plat-btn-ghost" type="button" id="qe-undo" disabled>Undo</button>'
            '<div class="qe-add-wrap">'
            '<button class="plat-btn plat-btn-ghost" type="button" id="qe-add-toggle" aria-expanded="false" aria-haspopup="true">+ Add</button>'
            '<div class="qe-add-menu" id="qe-add-menu" hidden>'
            '<button type="button" onclick="foAddSection()">Add section</button>'
            '<button type="button" onclick="foAddOptionalSection()">Add optional section</button>'
            '<button type="button" onclick="foAddMonthly()">Add monthly item</button>'
            '<button type="button" onclick="foShowImport()">Paste or import lines</button>'
            '<button type="button" data-sec-template="access-door">Access control door</button>'
            '<button type="button" data-sec-template="camera-drop">Camera drop</button>'
            '<button type="button" data-sec-template="data-drop">Data drop</button>'
            '%s'
            '<div class="qe-import" id="qe-import" hidden>'
            '<p class="muted">Columns: qty, desc, unit, sell, taxable, section. Cost is optional and stays in the office.</p>'
            '<textarea id="qe-import-text" placeholder="qty,desc,unit,sell,taxable,section"></textarea>'
            '<p><input type="file" id="qe-import-file" accept=".csv,text/csv,text/plain">'
            '<button class="plat-btn plat-btn-ghost" type="button" onclick="foImportLines()">Add lines</button></p>'
            '</div>'
            '</div></div>'
            '</div>'
            '<div id="quote-lines">%s%s</div>'
            '<div class="qe-save-row"><button class="plat-btn plat-btn-gold" type="submit">%s</button></div>'
            '<div class="qe-sticky" id="qe-totals">'
            '<div class="qe-tot-grid">'
            '<span>Subtotal</span><b id="qe-subtotal">%s</b>'
            '<span>Tax</span><b id="qe-tax">%s</b>'
            '</div>'
            '<div><div class="qe-grand" id="qe-total">%s</div>'
            '<div class="muted" id="qe-deposit">%s</div></div>'
            '</div>'
            '<details class="qe-panel" id="qe-notes-panel">'
            '<summary>Notes and clarifications</summary>'
            '<label>Notes (shown on the client link)</label><textarea name="notes" rows="3">%s</textarea>'
            '<label>Clarifications and exclusions</label>'
            '<div id="qe-template-box" class="qe-templates">%s</div>'
            '<textarea name="clarifications" id="clarifications" rows="5" placeholder="Job-specific clarifications and exclusions.">%s</textarea>'
            '</details>'
            '<details class="qe-panel" id="qe-miles-panel">%s</details>'
            '</form>'
            '<details class="qe-panel" id="quote-margin">'
            '<summary>Cost, markup and margin</summary>'
            '<p>Cost <b id="qm-cost">%s</b> · Sell <b id="qm-sell">%s</b> · Margin <b id="qm-margin">%s</b> '
            '(<span id="qm-mpct">%s</span>%% of sell) · Markup <span id="qm-upct">%s</span>%% on cost</p></details>'
            '<details class="qe-panel" id="qe-terms-panel">'
            '<summary>Terms</summary>'
            '<p class="muted">Default terms are copied onto a client link when the office sends it. '
            '<a href="/quote/terms">View or edit default terms</a>. They are read-only here.</p>'
            '<div style="white-space:pre-wrap;max-height:240px;overflow:auto">%s</div></details>'
            '<script type="application/json" id="qe-config">%s</script>'
            '<script src="/static/quote-editor.js"></script>' % (
                h(action), h(vals.get('title') or ''), co_opts,
                h(str(vals.get('opportunity_id') or '')), h(str(vals.get('job_id') or '')),
                h(str(vals.get('parent_id') or '')),
                h(qdate), h(vuntil), h(('%g' % trate)),
                group_by_opts,
                '1' if vu_manual else '0',
                qbo_banner,
                cat_opts, fav_block,
                sec_html, after_html, h(submit),
                money(sticky['subtotal']), money(sticky['tax']), money(sticky['total']), sticky_dep_l,
                h(strip_import_scope_note(vals.get('notes') or '')),
                tmpl_btns, h(vals.get('clarifications') or ''),
                miles_html,
                money(ct['cost']), money(ct['sell']), money(ct['margin']), ct['margin_pct'], ct['markup_pct'],
                h(terms), cfg.replace('<', r'\u003c'))
        )
        return form

    @app.route('/quotes/new', methods=['GET', 'POST'])
    def quote_new():
        gate = office_only()
        if gate:
            return gate
        conn = fo.get_db()
        opp_id = request.values.get('opportunity_id') or ''
        try:
            opp_id_i = int(opp_id) if opp_id else 0
        except ValueError:
            opp_id_i = 0
        opp = conn.execute('SELECT * FROM opportunities WHERE id=?', (opp_id_i,)).fetchone() if opp_id_i else None
        msg = ''
        if request.method == 'POST':
            data = quote_fields_from_form(request.form)
            data['parent_id'] = int(request.form.get('parent_id') or 0) or None
            row, err = save_quote(conn, data, created_by=fo.me())
            if err:
                msg = err
            else:
                if data['opportunity_id']:
                    conn.execute(
                        "UPDATE opportunities SET stage=CASE WHEN stage IN ('won','lost','proposal') THEN stage ELSE 'estimating' END, updated_at=? WHERE id=?",
                        (now_iso(), data['opportunity_id']))
                conn.commit(); qid = row['id']; conn.close()
                return redirect('/quotes/%d' % qid)
        companies = conn.execute('SELECT id,name FROM companies WHERE IFNULL(archived,0)=0 ORDER BY name').fetchall()
        catalog = conn.execute('SELECT * FROM catalog_items WHERE active=1 ORDER BY name COLLATE NOCASE').fetchall()
        vals = {
            'title': (request.form.get('title') or (opp['title'] if opp else '')),
            'notes': request.form.get('notes') or '',
            'clarifications': request.form.get('clarifications') or '',
            'company_id': request.form.get('company_id') or (opp['company_id'] if opp else ''),
            'opportunity_id': request.form.get('opportunity_id') or (opp['id'] if opp else ''),
            'job_id': request.form.get('job_id') or (opp['job_id'] if opp else ''),
            'parent_id': request.form.get('parent_id') or '',
            'lines': parse_lines_from_form(request.form) if request.method == 'POST' else [],
            'quote_date': request.form.get('quote_date') or '',
            'valid_until': request.form.get('valid_until') or '',
            'valid_until_manual': request.form.get('valid_until_manual') or '0',
            'tax_rate': request.form.get('tax_rate') or '',
            'milestones': parse_milestones_from_form(request.form) or default_milestones(),
            'proposal_group_by': request.form.get('proposal_group_by') or 'system',
        }
        form = _editor(conn, vals, '/quotes/new', 'Save quote', companies, catalog)
        conn.close()
        back = '/opportunities/%d' % opp_id_i if opp_id_i else '/quote'
        return page('New quote', form, back=back, kicker='Quote', msg=msg)

    @app.route('/quotes/<int:qid>', methods=['GET', 'POST'])
    def quote_edit(qid):
        gate = office_only()
        if gate:
            return gate
        conn = fo.get_db()
        row = _office_quote(conn, qid)
        if not row:
            conn.close()
            try:
                import fieldops_orgs as _orgs
                return _orgs.not_found()
            except Exception:
                return ('', 404)
        msg = ''
        if request.method == 'POST' and request.form.get('action') == 'save':
            data = quote_fields_from_form(request.form)
            row, err = save_quote(conn, data, quote_id=qid, created_by=fo.me())
            if err:
                msg = err
            else:
                if fo.is_estimator() and (row['status'] or '')=='ready':
                    conn.execute("UPDATE quotes SET status='draft', updated_at=? WHERE id=?", (now_iso(), qid))
                conn.commit(); msg = 'Saved. Prices on this quote stay as you saved them.'
                row = _office_quote(conn, qid)
        elif request.method == 'POST' and request.form.get('action') in ('link', 'revoke_link', 'archive', 'restore') and fo.is_estimator():
            conn.close()
            import fieldops_estimator as _est
            return _est.forbidden_response()
        elif request.method == 'POST' and request.form.get('action') in ('archive', 'restore'):
            if not fo.is_office() or fo.is_estimator():
                conn.close()
                try:
                    import fieldops_estimator as _est
                    return _est.forbidden_response()
                except Exception:
                    return ('Office only', 403)
            if request.form.get('action') == 'restore':
                row, err = restore_quote(conn, row, by=fo.me())
                if err:
                    msg = err
                else:
                    conn.commit()
                    msg = 'Quote restored. It is back in the active list and the client link works again if it was still on.'
                    row = _office_quote(conn, qid)
            else:
                row, err = archive_quote(conn, row, by=fo.me(), confirm=(request.form.get('confirm') or ''))
                if err:
                    msg = err
                else:
                    conn.commit()
                    msg = 'Quote archived. It is hidden from lists and search, and the client link is no longer available. The quote number is kept and will not be reused.'
                    row = _office_quote(conn, qid)
                    if not row:
                        row = conn.execute('SELECT * FROM quotes WHERE id=?', (qid,)).fetchone()
        elif request.method == 'POST' and request.form.get('action') == 'ready_for_roland':
            if quote_is_archived(row):
                msg = 'Restore this quote before marking it ready.'
            elif (row['status'] or '') == 'accepted':
                msg = 'This quote was already accepted.'
            else:
                conn.execute("UPDATE quotes SET status='ready', updated_at=? WHERE id=?", (now_iso(), qid))
                conn.commit()
                msg = 'Marked Ready for Roland. Nothing was sent to the client.'
                row = _office_quote(conn, qid)
        elif request.method == 'POST' and request.form.get('action') == 'link':
            if quote_is_archived(row):
                msg = 'Restore this quote before making a client link.'
            else:
                row = ensure_token(conn, qid)
                conn.commit(); msg = 'Client link is ready. Copy it and send it yourself. The app does not send anything.'
        elif request.method == 'POST' and request.form.get('action') == 'revoke_link':
            conn.execute(
                'UPDATE quotes SET token_revoked_at=?, token_revoked_by=?, updated_at=? WHERE id=? AND IFNULL(token,"")!=""',
                (now_iso(), fo.me(), now_iso(), qid))
            conn.commit()
            msg = 'Client link was turned off. The old link will no longer open.'
            row = _office_quote(conn, qid)
        elif request.method == 'POST' and request.form.get('action') == 'mark_approved':
            if fo.is_estimator() or not fo.is_office():
                conn.close()
                try:
                    import fieldops_estimator as _est
                    return _est.forbidden_response()
                except Exception:
                    return ('Office only', 403)
            row, err = mark_quote_approved(conn, row, name=fo.me() + ' (client said yes outside the portal)')
            if err:
                msg = err
            else:
                conn.commit()
                msg = 'Marked as Approved. The client said yes outside the portal. Nothing was sent. You can schedule this job now.'
                row = _office_quote(conn, qid)
        companies = conn.execute('SELECT id,name FROM companies WHERE IFNULL(archived,0)=0 ORDER BY name').fetchall()
        catalog = conn.execute('SELECT * FROM catalog_items WHERE active=1 ORDER BY name COLLATE NOCASE').fetchall()
        versions = []
        if not row:
            conn.close()
            try:
                import fieldops_orgs as _orgs
                return _orgs.not_found()
            except Exception:
                return ('', 404)
        if row['opportunity_id']:
            versions = conn.execute(
                'SELECT * FROM quotes WHERE opportunity_id=? ORDER BY version',
                (row['opportunity_id'],)).fetchall()
        vals = {
            'title': row['title'], 'notes': row['notes'] or '', 'clarifications': clarifications_of(row),
            'company_id': row['company_id'] or '', 'opportunity_id': row['opportunity_id'] or '',
            'job_id': row['job_id'] or '', 'lines': lines_of(row),
            'qbo_doc_number': (row['qbo_doc_number'] or '') if 'qbo_doc_number' in row.keys() else '',
            'quote_date': estimate_date(row),
            'valid_until': valid_until(row),
            'valid_until_manual': _rowcol(row, 'valid_until_manual', 0) or 0,
            'tax_rate': tax_rate_percent(quote_tax_rate(row)),
            'milestones': milestones_of(row),
            'qbo_tax_amount': _rowcol(row, 'qbo_tax_amount', None),
            'qbo_discount_amount': _rowcol(row, 'qbo_discount_amount', None),
            'proposal_group_by': proposal_group_by_of(row),
        }
        body = ''
        below = []
        archived = quote_is_archived(row)
        fold_below = (not archived) and ((row['status'] or '') != 'accepted')

        def fold_panel(title, inner, panel_id='', opened=False):
            if not (inner or '').strip():
                return ''
            id_attr = (' id="%s"' % panel_id) if panel_id else ''
            if fold_below:
                return '<details class="qe-panel plat-panel"%s%s><summary>%s</summary>%s</details>' % (
                    id_attr, ' open' if opened else '', title, inner)
            return '<div class="plat-panel"%s><h2>%s</h2>%s</div>' % (id_attr, title, inner)

        if archived:
            inner = ('<p>This quote is hidden from lists and search. The client link is no longer available. '
                     'The quote number %s is kept and will not be reused.</p>' % h(quote_number(row)))
            if fo.is_office() and not fo.is_estimator():
                inner += ('<form method="post"><input type="hidden" name="action" value="restore">'
                          '<button class="plat-btn plat-btn-gold" type="submit">Restore</button></form>')
            body += '<div class="plat-panel"><h2>Archived</h2>' + inner + '</div>'
        approved = is_approved_estimate(row)
        live_job = _quote_job_exists(conn, row)
        if (not archived) and fo.is_office() and (approved or (row['status'] or '') != 'accepted'):
            inner = ''
            if approved:
                inner += '<p>%s. Total %s.</p>' % (h(approved_label(row) or 'Approved'), money(row['total']))
                if live_job:
                    inner += '<p>Job: <a href="/?job=%s">%s</a></p>' % (urllib.parse.quote(live_job['id']), h(live_job['id']))
                inner += ('<p class="muted">This fills in the customer, address, scope, and materials from the estimate. '
                          'Nothing is sent to the client or the sub.</p>'
                          '<p><a class="plat-btn plat-btn-gold" href="/schedule?from_quote=%d">Schedule this job</a></p>' % row['id'])
                if (row['status'] or '') == 'accepted':
                    inner += '<p class="muted">Start a new version if you need to change the price or scope.</p>'
            else:
                inner += ('<p class="muted">If the client said yes outside the portal, mark this approved and then schedule the job. '
                          'Nothing is sent.</p>'
                          '<form method="post"><input type="hidden" name="action" value="mark_approved">'
                          '<button class="plat-btn plat-btn-gold" type="submit">Mark as Approved</button></form>')
            below.append(fold_panel('Schedule this job', inner))
        if (row['status'] or '') == 'accepted':
            if not fo.is_office():
                inner = '<p><b>Accepted</b> by %s on %s. Total %s.</p>' % (
                    h(row['accepted_name'] or 'client'), h((row['accepted_at'] or '')[:19].replace('T', ' ')), money(row['total']))
                if row['job_id']:
                    inner += '<p>Job: <a href="/?job=%s">%s</a></p>' % (urllib.parse.quote(row['job_id']), h(row['job_id']))
                body += '<div class="plat-panel">' + inner + '</div>'
        elif not archived:
            body += _editor(conn, vals, '/quotes/%d' % qid, 'Save quote', companies, catalog)
            # The edit form posts action=save.
            body = re.sub(r'(<form class="plat-form[^"]*" method="post" action="/quotes/%d" id="quote-form">)' % qid,
                          lambda m: m.group(1) + '<input type="hidden" name="action" value="save">', body, count=1)
        # Link + tracking. Estimators cannot send a client link.
        if fo.is_estimator():
            inner = ''
            if (row['status'] or '')=='ready':
                inner += '<p>This quote is marked Ready for Roland and will show in office Needs you. Nothing was sent to the client. Saving again will put it back to Draft.</p>'
            else:
                inner += '<p>Sending a client link is office-only. Mark this Ready for Roland when the quote is done so it shows in office Needs you.</p>'
            if (row['status'] or '')!='accepted':
                inner += ('<form method="post"><input type="hidden" name="action" value="ready_for_roland">'
                          '<button class="plat-btn plat-btn-gold" type="submit">Ready for Roland</button></form>')
            below.append(fold_panel('Ready for Roland', inner))
        if not fo.is_estimator():
            inner = ''
            if row['token']:
                url = request.host_url.rstrip('/') + '/q/' + row['token']
                inner += '<p>Copy this link and send it yourself. The app never emails or texts the client.</p>'
                inner += '<input readonly value="%s" onclick="this.select()">' % h(url)
                if row['open_count']:
                    inner += '<p>Opened %d time%s. First opened %s.</p>' % (
                        row['open_count'], '' if row['open_count'] == 1 else 's',
                        h((row['opened_at'] or '')[:19].replace('T', ' ')))
                else:
                    inner += '<p class="muted">Not opened yet.</p>'
                revoked = ''
                exp = ''
                try:
                    revoked = (row['token_revoked_at'] or '') if 'token_revoked_at' in row.keys() else ''
                    exp = (row['token_expires_at'] or '') if 'token_expires_at' in row.keys() else ''
                except Exception:
                    pass
                if revoked:
                    inner += '<p class="muted">This link was turned off on %s.</p>' % h(revoked[:19].replace('T', ' '))
                elif exp:
                    inner += '<p class="muted">Link expires %s.</p>' % h(exp[:10])
                if row['token'] and not revoked:
                    inner += ('<form method="post" style="display:inline"><input type="hidden" name="action" value="revoke_link">'
                              '<button class="plat-btn plat-btn-ghost" type="submit">Turn off link</button></form>')
            if archived:
                inner += '<p class="muted">The client link is no longer available while this quote is archived.</p>'
            elif row['status'] != 'accepted':
                inner += ('<form method="post"><input type="hidden" name="action" value="link">'
                          '<button class="plat-btn plat-btn-gold" type="submit">%s</button></form>' % (
                              'Make client link' if not row['token'] else 'Refresh link status'))
            inner += (' <a class="plat-btn plat-btn-ghost" href="/quotes/%d/print" target="_blank">Print / Save as PDF</a>' % qid)
            below.append(fold_panel('Client link', inner))
        if fo.is_office() and not fo.is_estimator() and not archived:
            inner = ('<p class="muted">Archive hides this quote from lists and search and turns off the client link. '
                     'The quote number is kept and is never reused.</p>')
            confirm_archive = False
            try:
                confirm_archive = (request.args.get('confirm_archive') or '') == '1' or (msg or '').startswith('Type DELETE')
            except Exception:
                confirm_archive = False
            if not confirm_archive:
                inner += '<p><a class="plat-btn plat-btn-ghost" href="/quotes/%d?confirm_archive=1#quote-archive">Archive quote</a></p>' % qid
            else:
                inner += '<form method="post"><input type="hidden" name="action" value="archive">'
                if quote_is_signed(row):
                    inner += '<label>Type DELETE to archive this signed quote</label>'
                    inner += '<input name="confirm" autocomplete="off" required placeholder="DELETE">'
                else:
                    inner += '<p>You can restore it later from the Archived list.</p>'
                inner += '<button class="plat-btn" type="submit">Yes, archive this quote</button> '
                inner += '<a class="plat-btn plat-btn-ghost" href="/quotes/%d">Cancel</a></form>' % qid
            below.append(fold_panel('Archive', inner, 'quote-archive', opened=confirm_archive))
        inner = ''
        if versions:
            items = []
            for v in versions:
                lab = 'Archived' if quote_is_archived(v) else (v['status'] or 'draft')
                items.append(
                    '<li><a href="/quotes/%d"><b>Version %d</b></a> <span class="plat-pill">%s</span> %s</li>' % (
                        v['id'], v['version'] or 1, h(lab), money(quote_list_total(v))))
            inner += '<ul class="plat-list">' + ''.join(items) + '</ul>'
        else:
            inner += '<p class="muted">This is version %d.</p>' % (row['version'] or 1)
        if (not archived) and (row['status'] == 'accepted' or True):
            inner += '<a class="plat-btn plat-btn-ghost" href="/quotes/%d/version">New version</a>' % qid
        below.append(fold_panel('Versions', inner))
        body += ''.join(below)
        back = '/opportunities/%d' % row['opportunity_id'] if row['opportunity_id'] else '/quote'
        qnum = quote_number(row)
        kicker = ('%s · Archived' % qnum) if archived else ('%s · Version %d' % (qnum, row['version'] or 1))
        actions = ''
        editable = (not archived) and (row['status'] or '') != 'accepted'
        if editable:
            actions += '<button class="plat-btn plat-btn-gold" type="submit" form="quote-form" id="qe-top-save">Save</button>'
        if fo.is_office() and not fo.is_estimator():
            if editable:
                _co = conn.execute('SELECT name FROM companies WHERE id=?', (row['company_id'],)).fetchone() if row['company_id'] else None
                actions += send_to_client_button(conn, row, _co['name'] if _co else '')
            actions += '<a class="plat-btn plat-btn-ghost" href="/quotes/%d/print" target="_blank">Print / Save as PDF</a>' % qid
        conn.close()
        return page(row['title'] or 'Quote', body, back=back, kicker=kicker, actions=actions, msg=msg)

    def send_to_client_button(conn, row, company):
        brand = quote_brand(row)
        org_id = _quote_org(row)
        email, phone, person = send_contact_of(conn, row)
        cfgd = {
            'qid': row['id'], 'state': client_link_state(row),
            'to': email, 'phone': phone,
            'subject': send_subject(row),
            'template': send_template(conn, org_id, brand),
            'client': person or company or '', 'quote': quote_number(row), 'org': brand.get('name') or '',
        }
        cfg_json = json.dumps(cfgd).replace('<', '\\u003c')
        return (
            '<button class="plat-btn plat-btn-ghost" type="button" id="qe-send-client">Send to client</button>'
            '<div class="qe-send-note" id="qe-send-note" hidden role="dialog" aria-label="Send to client">'
            '<div class="qe-send-msg" role="status"></div>'
            '<label>To <input type="email" id="qe-send-to" autocomplete="off"></label>'
            '<label>Subject <input id="qe-send-subject"></label>'
            '<label>Message <textarea id="qe-send-body" rows="7"></textarea></label>'
            '<label>Client link <input class="qe-send-url" readonly onclick="this.select()"></label>'
            '<div class="qe-send-btns">'
            '<a class="plat-btn plat-btn-gold" id="qe-send-mail" href="#">Open in email</a>'
            '<a class="plat-btn plat-btn-ghost" id="qe-send-sms" href="#">Text</a>'
            '<button class="plat-btn plat-btn-ghost" type="button" id="qe-send-copy">Copy link</button>'
            '<button class="plat-btn plat-btn-ghost" type="button" id="qe-send-close">Close</button></div>'
            '<div class="muted">Opens your own email or text app. You press Send there. The app does not send anything.</div>'
            '</div>'
            '<script type="application/json" id="qe-send-cfg">' + cfg_json + '</script>'
            '<style>.plat-actions{flex-wrap:wrap}.qe-send-note{flex-basis:100%;font-size:.9rem;margin-top:6px;'
            'border:1px solid rgba(127,127,127,.35);border-radius:8px;padding:10px;max-width:560px;text-align:left}'
            '.qe-send-note label{display:block;margin:6px 0}.qe-send-note input,.qe-send-note textarea{display:block;width:100%;box-sizing:border-box}'
            '.qe-send-btns{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0}'
            '.qe-send-sms-off #qe-send-sms{display:none}</style>'
            '<script src="/static/quote-send.js"></script>'
        )

    @app.route('/quotes/<int:qid>/send-template', methods=['POST'])
    def quote_send_template_save(qid):
        """Remember Roland's last edited send message for this quote's org."""
        from flask import jsonify
        if not fo.me():
            return jsonify({'error': 'login required'}), 401
        if fo.is_estimator() or not fo.is_office():
            return jsonify({'error': 'Office only'}), 403
        conn = fo.get_db()
        row = _office_quote(conn, qid)
        if not row:
            conn.close(); return jsonify({'error': 'not found'}), 404
        tpl = clean_send_template(request.form.get('message') or '', link=request.form.get('link') or '',
                                  client=request.form.get('client') or '', quote=quote_number(row))
        import fieldops_orgs as _orgs
        _orgs.set_org_setting(conn, SEND_TEMPLATE_KEY, tpl, org_id=_quote_org(row))
        conn.commit(); conn.close()
        return jsonify({'ok': True})

    @app.route('/quotes/<int:qid>/client-link', methods=['POST'])
    def quote_client_link(qid):
        """Top 'Send to client' button. Makes the link if needed and returns it. Sends nothing."""
        from flask import jsonify
        if not fo.me():
            return jsonify({'error': 'login required'}), 401
        if fo.is_estimator() or not fo.is_office():
            return jsonify({'error': 'Office only'}), 403
        conn = fo.get_db()
        row = _office_quote(conn, qid)
        if not row:
            conn.close()
            return jsonify({'error': 'not found'}), 404
        if quote_is_archived(row):
            conn.close()
            return jsonify({'error': 'Restore this quote before making a client link.'}), 400
        if (row['status'] or '') == 'accepted':
            conn.close()
            return jsonify({'error': 'This quote is already accepted.'}), 400
        state = client_link_state(row)
        made = False
        if state in ('revoked', 'expired'):
            if (request.form.get('confirm') or (request.get_json(silent=True) or {}).get('confirm')) not in ('1', 1, True, 'true'):
                conn.close()
                return jsonify({'needs_confirm': True, 'state': state})
            row = reissue_token(conn, qid)
            made = True
        elif state == 'none':
            row = ensure_token(conn, qid)
            made = True
        conn.commit()
        url = request.host_url.rstrip('/') + '/q/' + row['token']
        conn.close()
        return jsonify({'url': url, 'made': made, 'state': state})

    @app.route('/quotes/<int:qid>/version')
    def quote_new_version(qid):
        gate = office_only()
        if gate:
            return gate
        conn = fo.get_db()
        row = _office_quote(conn, qid)
        if not row:
            conn.close()
            try:
                import fieldops_orgs as _orgs
                return _orgs.not_found()
            except Exception:
                return ('', 404)
        data = {
            'title': row['title'], 'notes': row['notes'], 'clarifications': clarifications_of(row),
            'company_id': row['company_id'], 'opportunity_id': row['opportunity_id'],
            'job_id': row['job_id'], 'site_id': row['site_id'], 'contact_id': row['contact_id'],
            'parent_id': row['id'], 'lines': lines_of(row),
        }
        neu, err = save_quote(conn, data, created_by=fo.me())
        if err:
            conn.close(); return redirect('/quotes/%d' % qid)
        conn.commit(); nid = neu['id']; conn.close()
        return redirect('/quotes/%d' % nid)

    def quote_home_patch():
        pass

    # Client-facing one estimate
    CLIENT_HTML = '''<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>{{ brand_name }}: {{ number }} {{ q.title }}</title>
{{ theme_css|safe }}
<style>
*{box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;overflow-wrap:anywhere;background:var(--soft);color:var(--ink);margin:0;padding:0}
.wrap{max-width:880px;margin:0 auto;padding:24px 20px 48px}
@media(min-width:800px){.wrap{padding:36px 28px 64px}}
.hdr{display:grid;grid-template-columns:auto 1fr auto;gap:16px 20px;align-items:center;border-bottom:2px solid var(--accent);padding-bottom:16px;margin-bottom:20px}
.hdr img{height:56px}
@media(max-width:700px){
  .hdr{grid-template-columns:1fr;justify-items:center;text-align:center}
  .meta{text-align:center}
  .hdr img{margin:0 auto}
}
.brand{font-weight:800;font-size:1.15rem;letter-spacing:-.02em}
.muted{color:#6b6d60}
.meta{text-align:right;font-size:.95rem;line-height:1.45}
.ln-no{display:inline-block;min-width:2.2em;margin-right:.55em;color:#555;font-variant-numeric:tabular-nums;font-weight:650;font-size:.9rem;letter-spacing:.01em}
.qty-hrs{margin-right:.3em;font-size:.78rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#555}
td.qty,th.qty,td.item,.desc{word-break:normal;overflow-wrap:break-word}
tr.kind-grouphead td{font-size:.78rem;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#555;background:transparent;border-bottom:1px solid #e6e6df;padding-top:16px}
tr.kind-grouphead td.qty,tr.kind-grouphead td.rate,tr.kind-grouphead td.amt{width:auto}
h1{font-size:1.7rem;margin:8px 0 4px;letter-spacing:-.03em}
h2{font-size:1.05rem;color:var(--heading);margin:22px 0 8px;border-bottom:2px solid var(--accent);padding-bottom:4px}
.card{background:#fff;border:1px solid #ecece6;border-radius:14px;padding:16px 18px;margin:10px 0}
.pre{white-space:pre-wrap}
.btn{width:100%;background:linear-gradient(145deg,var(--gold),var(--brand));color:var(--on-brand);border:0;padding:18px;border-radius:12px;font-size:1.15rem;font-weight:700;cursor:pointer}
.btn:disabled{opacity:.45;cursor:not-allowed}
#est-pad{touch-action:none;user-select:none;-webkit-user-select:none;-webkit-user-drag:none}
#est-form{scroll-margin-top:96px}
.ok{background:#e8f5e9;border:2px solid #2e7d32;border-radius:12px;padding:14px;font-weight:700;font-size:1.1rem;color:#1b5e20}
table{width:100%;border-collapse:collapse;table-layout:fixed}
td,th{border-bottom:1px solid #eee;padding:10px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
th.qty,td.qty{width:10%;text-align:center}
th.rate,td.rate,th.amt,td.amt{width:16%;text-align:right;white-space:nowrap}
.desc{white-space:pre-wrap;font-size:.95rem;margin:4px 0 0;color:#333;line-height:1.45}
tr.kind-text td{border-bottom:1px solid #eee}
tr.kind-subtotal td,tr.kind-tax td,tr.kind-discount td{font-weight:700;background:#fafaf6}
tr.kind-tax td{background:var(--chip)}
.breakdown{margin:10px 0 0;display:grid;grid-template-columns:1fr auto;gap:4px 16px;justify-items:end}
.breakdown span{justify-self:start}
input[type=text]{width:100%;padding:14px;border:1px solid #ddd;border-radius:10px;font-size:1rem;margin:8px 0}
.addon-lab{display:flex;align-items:flex-start;gap:8px;margin:0}
.addon-lab input{width:22px;height:22px;margin:0;flex:0 0 22px}
.addon-tag{flex:0 0 auto;white-space:nowrap;font-style:normal;font-size:.75rem;background:var(--chip);color:var(--heading);border-radius:6px;padding:1px 6px}
.totals{margin-top:12px}
.total{font-size:1.7rem;font-weight:800}
.deposit{font-size:1.05rem;margin-top:6px}
.deposit b{font-size:1.2rem}
details.terms{background:#fff;border:1px solid #ecece6;border-radius:14px;padding:0;margin:10px 0}
details.terms summary{cursor:pointer;font-weight:700;padding:14px 18px;list-style:none}
details.terms summary::-webkit-details-marker{display:none}
.terms-body{padding:0 18px 16px;white-space:pre-wrap;line-height:1.5;font-size:.98rem}
.check{display:flex;gap:10px;align-items:flex-start;margin:12px 0;font-size:1.05rem}
.check input{width:28px;height:28px;margin:0;flex:0 0 28px}
.foot{margin-top:28px;text-align:center;color:#6b6d60;font-size:.9rem}
.ln-foot{display:none}
.est-block{min-width:0;max-width:100%}
.est-card{min-width:0;max-width:100%;overflow-x:hidden}
@media screen and (max-width:600px){
  .wrap{padding:16px 14px 40px;overflow-x:hidden}
  .addr-grid{grid-template-columns:1fr !important}
  .est-table{table-layout:auto;border-collapse:collapse}
  .est-table thead{display:none}
  .est-table tbody,.est-table{display:block;width:100%}
  .est-table tr.kind-grouphead{display:block;width:100%;padding:12px 0 4px;border:0;background:transparent}
  .est-table tr.kind-grouphead td{display:block;width:100%;border:0;padding:0}
  .est-table tr.kind-grouphead td.qty,.est-table tr.kind-grouphead td.rate,.est-table tr.kind-grouphead td.amt{display:none}
  .est-table tr.kind-item,.est-table tr.kind-text,.est-table tr.kind-group{
    display:block;width:100%;padding:14px 0;border-bottom:1px solid #eee;background:transparent
  }
  .est-table tr.kind-item td,.est-table tr.kind-text td,.est-table tr.kind-group td{
    display:block;width:100%;border:0;padding:0;text-align:left;white-space:normal
  }
  .est-table tr.kind-item td.qty,.est-table tr.kind-item td.rate,.est-table tr.kind-item td.amt,
  .est-table tr.kind-text td.qty,.est-table tr.kind-text td.rate,.est-table tr.kind-text td.amt,
  .est-table tr.kind-group td.qty,.est-table tr.kind-group td.rate,.est-table tr.kind-group td.amt{display:none}
  .ln-name{font-weight:700;font-size:1.05rem}
  .desc{margin-top:6px}
  .ln-foot{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-top:8px;width:100%}
  .ln-meta{color:#333;font-size:1rem;min-width:0;overflow-wrap:anywhere}
  .ln-amt{font-weight:700;font-size:1.05rem;white-space:nowrap;text-align:right;margin-left:auto}
  .est-table tr.kind-subtotal,.est-table tr.kind-tax,.est-table tr.kind-discount{
    display:flex;justify-content:space-between;align-items:baseline;gap:12px;width:100%;
    padding:12px 0;border-bottom:1px solid #eee;background:#fafaf6;font-weight:700
  }
  .est-table tr.kind-subtotal td,.est-table tr.kind-tax td,.est-table tr.kind-discount td{
    border:0;padding:0;white-space:normal;background:transparent
  }
  .est-table tr.kind-subtotal td.qty,.est-table tr.kind-subtotal td.rate,
  .est-table tr.kind-tax td.qty,.est-table tr.kind-tax td.rate,
  .est-table tr.kind-discount td.qty,.est-table tr.kind-discount td.rate{display:none}
  .est-table tr.kind-subtotal td.amt,.est-table tr.kind-tax td.amt,.est-table tr.kind-discount td.amt{
    display:block;text-align:right;font-weight:800;white-space:nowrap;margin-left:auto
  }
  .totals{width:100%;padding-top:4px}
  .breakdown{width:100%;font-size:1.05rem;gap:8px 12px}
  .breakdown b{justify-self:end}
  .total{display:flex;justify-content:space-between;align-items:baseline;width:100%;margin-top:8px;padding-top:10px;border-top:2px solid var(--accent)}
  .total:before{content:"Total";font-size:1.15rem;font-weight:700}
  .deposit{display:flex;justify-content:space-between;align-items:baseline;width:100%;gap:12px;margin-top:10px}
  .deposit b{white-space:nowrap;margin-left:auto}
}
@media print{
  @page{margin:0.6in}
  body{background:#fff;color:#000;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .noprint,.print-hint,.prop-sticky,#est-form,.btn-print{display:none !important}
  .wrap{max-width:none;padding:0;margin:0}
  a[href]:after{content:none !important}
  header.hdr,.prop-sec,.est-block,.card{break-inside:avoid}
  details.terms{border:0;display:block !important}
  details.terms summary{display:none !important}
  details.terms .terms-body{display:block !important}
  .ln-foot{display:none !important}
  .pay-table{width:100%;border-collapse:collapse}
}

.prop-sticky{position:sticky;top:0;z-index:30;background:var(--accent,#14332a);color:#fff;display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 16px;border-radius:0 0 12px 12px;margin:0 0 16px;flex-wrap:wrap}
.prop-sticky a{background:#fff;color:#111;padding:8px 14px;border-radius:8px;font-weight:700;text-decoration:none;white-space:nowrap}
.prop-sticky-tot{display:flex;gap:18px;align-items:baseline;flex-wrap:wrap}
.prop-sticky-tot b{font-size:1.15rem}
.prop-split{display:flex;gap:12px;flex-wrap:wrap;margin:8px 0 12px}
.prop-split div{background:#f6f6f1;border-radius:10px;padding:10px 14px;flex:1;min-width:120px}
.prop-split b{display:block;font-size:1.1rem;margin-top:2px}
.prop-blurb{color:#333;margin:0 0 10px;white-space:pre-wrap}
.prop-sec{margin:0 0 18px}
.prop-opt{border:1px dashed #ccc;border-radius:12px;padding:12px 14px;background:#fafaf6}
.prop-opt-head{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:8px}
.prop-sec h2{margin:0 0 6px}
.btn-print{background:var(--accent,#14332a);color:#fff;border:0;border-radius:8px;padding:8px 14px;font-weight:700;cursor:pointer}
.pay-table{width:100%;border-collapse:collapse;margin:0}
.pay-table th,.pay-table td{text-align:left;padding:8px 0;border-bottom:1px solid #eee}
.pay-table .amt{text-align:right;white-space:nowrap}
@media print{.prop-sticky{display:none !important}}
.prop-gbb-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:12px 0 20px}
.prop-gbb-card{display:block;position:relative;border:1px solid #ddd;border-radius:14px;padding:16px 16px 14px;background:#fff;cursor:pointer}
.prop-gbb-card.is-recommended{border-color:var(--accent,#14332a);box-shadow:0 0 0 2px var(--accent,#14332a)}
.prop-gbb-badge{position:absolute;top:-10px;right:12px;background:var(--accent,#14332a);color:#fff;font-size:.75rem;font-weight:700;letter-spacing:.02em;text-transform:uppercase;padding:3px 8px;border-radius:999px}
.prop-gbb-tier{font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:#555;margin:0 0 4px}
.prop-gbb-card h3{margin:0 0 6px;font-size:1.15rem}
.prop-gbb-price{font-size:1.4rem;font-weight:800;margin:0 0 8px}
.prop-gbb-card ul{margin:0 0 10px;padding:0 0 0 18px}
.prop-gbb-card input[type=radio]{margin:10px 0 0}
.prop-addrm [data-on]{display:none}
.prop-addrm input:checked + .prop-addrm-lab [data-off]{display:none}
.prop-addrm input:checked + .prop-addrm-lab [data-on]{display:inline}
.prop-hide-qty .est-table .qty,.prop-hide-price .est-table .rate{display:none}
.prop-total-only .est-table{display:none}
.prop-sec-total{font-weight:700;margin:0 0 8px;text-align:right}
.prop-pick-err{background:#fde8e8;color:#8a1f11;padding:10px 12px;border-radius:10px;margin:0 0 14px}

</style></head><body>
<div class="wrap">
<header class="hdr">
<img src="{{ logo_url }}" alt="{{ brand_name }}">
<div><div class="brand">{{ brand_name }}</div><div class="muted">License {{ license }}</div></div>
<div class="meta">
  <div><b>{{ number }}</b>{% if q.version %} &middot; Version {{ q.version }}{% endif %}</div>
  <div>Date {{ est_date }}</div>
  {% if valid_until %}<div>Valid until {{ valid_until }}</div>{% endif %}
  <div class="noprint"><button type="button" class="btn-print" onclick="window.print()">Print / Save as PDF</button></div>
</div>
</header>
<h1>{{ q.title }}</h1>
{% if company %}<div>Prepared for <b>{{ company }}</b></div>{% endif %}
{% if bill_to or ship_to %}
<div class="card addr-grid" style="display:grid;grid-template-columns:1fr 1fr;gap:16px">
  {% if bill_to %}<div><div class="muted">Bill to</div><div class="pre">{{ bill_to }}</div></div>{% endif %}
  {% if ship_to %}<div><div class="muted">Ship to / job site</div><div class="pre">{{ ship_to }}</div></div>{% endif %}
</div>
{% endif %}
{% if customer_memo %}<h2>Message</h2><div class="card pre">{{ customer_memo }}</div>{% endif %}
{% if scope %}<h2>Scope</h2><div class="card pre">{{ scope }}</div>{% endif %}
{% if accepted %}
<div class="ok">Approved by {{ q.accepted_name }} on {{ q.accepted_at[:10] }}. Total {{ money(q.total) }}.</div>
{% endif %}
{% if not accepted %}
<aside class="prop-sticky noprint" id="prop-sticky">
  <div class="prop-sticky-tot">
    <div>Total Due <b id="sticky-tot">{{ money(totals.total) }}</b></div>
    <div class="prop-sticky-dep" id="sticky-dep-wrap"{% if not deposit %} style="display:none"{% endif %}><span id="sticky-dep-label">{{ deposit_label }}</span> <b id="sticky-dep">{{ money(deposit) if deposit else "$0.00" }}</b></div>
  </div>
  <a href="#est-form">Accept and Sign</a>
</aside>
{% endif %}
{% macro item_rows(items, allow_tick, as_monthly) %}
{% for ln in items %}
{% if ln._group_head %}
<tr class="kind-grouphead"><td class="item">{{ ln.group_label }}</td><td class="qty"></td><td class="rate"></td><td class="amt"></td></tr>
{% else %}
<tr class="kind-{{ ln.kind or 'item' }}">
<td class="item">{% if ln.line_no %}<span class="ln-no">{{ ln.line_no }}</span> {% endif %}{% if allow_tick and ln.optional and not accepted and (ln.kind or 'item') == 'item' %}<label class="addon-lab"><input type="checkbox" name="addon" value="{{ ln.idx }}" form="est-form" {% if ln.idx in selected %}checked{% endif %} onchange="foTot()"> <span class="ln-name">{{ ln.name }}</span> <em class="addon-tag">Option</em></label>{% else %}<span class="ln-name">{{ ln.name }}</span>{% if ln.optional %} <em class="addon-tag">Option</em>{% endif %}{% if as_monthly or ln.monthly %}<em class="addon-tag">Monthly</em>{% endif %}{% endif %}{% if ln.description and ln.description != ln.name %}<div class="desc">{{ ln.description }}</div>{% endif %}{% if (ln.kind or 'item') == 'item' or ln.monthly %}<div class="ln-foot"><span class="ln-meta">{{ ln.qty_rate_label }}</span><span class="ln-amt">{{ ln.amount_label }}</span></div>{% endif %}</td>
<td class="qty">{% if ln.qty_label %}{% if ln.group_type == 'labor' %}<span class="qty-hrs">Hrs</span> {{ ln.qty_label }}{% else %}{{ ln.qty_label }}{% endif %}{% endif %}</td>
<td class="rate">{% if ln.show_rate %}{{ ln.amount_label if (as_monthly or ln.monthly) and ln.amount_label else money(ln.rate) }}{% endif %}</td>
<td class="amt" data-amt="{{ ln.amt_value }}" data-kind="{{ ln.kind }}" data-taxable="{{ 1 if ln.taxable else 0 }}" data-monthly="{{ 1 if as_monthly or ln.monthly else 0 }}">{{ ln.amount_label }}</td>
</tr>
{% endif %}
{% endfor %}
{% endmacro %}
{% if pick_err %}<div class="prop-pick-err">Pick one package before you sign.</div>{% endif %}
{% if package_groups %}
<section class="est-block prop-gbb">
<h2>Choose a package</h2>
<p class="muted">Pick one. The total and payment schedule follow your pick.</p>
{% for g in package_groups %}
<div class="prop-gbb-row" data-package-group="{{ g.id }}">
{% for t in g.tiers %}
<label class="prop-gbb-card{% if t.package_recommended %} is-recommended{% endif %}">
{% if t.package_recommended %}<span class="prop-gbb-badge">Recommended</span>{% endif %}
<div class="prop-gbb-tier">{{ (t.package_tier or t.name)|capitalize }}</div>
<h3>{{ t.name }}</h3>
<div class="prop-gbb-price">{{ money(t.total) }}</div>
{% if t.scope %}<p class="prop-blurb">{{ t.scope }}</p>{% endif %}
{% if not t.section_total_only and t.item_list %}
<ul>
{% for ln in t.item_list %}
{% if (ln.kind or 'item') in ('item', '', 'monthly') %}<li>{{ ln.name }}{% if not t.hide_qty and ln.qty_label and ln.qty_label != '1' %} &middot; {{ ln.qty_label }}{% endif %}</li>{% endif %}
{% endfor %}
</ul>
{% endif %}
<div class="prop-split">{% if t.product %}<div>Product <b>{{ money(t.product) }}</b></div>{% endif %}{% if t.labor %}<div>Labor <b>{{ money(t.labor) }}</b></div>{% endif %}{% if t.services %}<div>Services <b>{{ money(t.services) }}</b></div>{% endif %}</div>
{% if not accepted and t.header_idx is not none %}
<input type="radio" name="package_{{ g.id }}" value="{{ t.header_idx }}" form="est-form" data-package-toggle {% if t.package_recommended %}checked{% endif %} onchange="foTot()">
{% endif %}
{% for ln in t.item_list %}
<span hidden class="amt" data-amt="{{ ln.amt_value }}" data-kind="{{ ln.kind }}" data-taxable="{{ 1 if ln.taxable else 0 }}" data-monthly="0"></span>
{% endfor %}
</label>
{% endfor %}
</div>
{% endfor %}
</section>
{% endif %}
{% for sec in required_sections %}
<section class="est-block prop-sec{% if sec.hide_qty %} prop-hide-qty{% endif %}{% if sec.hide_price %} prop-hide-price{% endif %}{% if sec.section_total_only %} prop-total-only{% endif %}">
{% if sec.name and (sec.name != 'Section' or required_sections|length > 1 or option_sections or package_groups) %}<h2>{{ sec.name }}</h2>{% endif %}
{% if sec.scope %}<p class="prop-blurb">{{ sec.scope }}</p>{% endif %}
<div class="prop-split"><div>Product <b>{{ money(sec.product) }}</b></div><div>Labor <b>{{ money(sec.labor) }}</b></div>{% if sec.services %}<div>Services <b>{{ money(sec.services) }}</b></div>{% endif %}</div>
{% if sec.section_total_only %}<div class="prop-sec-total">{{ money(sec.total) }}</div>{% endif %}
<div class="card est-card">
<table class="est-table">
<thead><tr><th>Item</th><th class="qty">Qty</th><th class="rate">Rate</th><th class="amt">Amount</th></tr></thead>
<tbody>
{{ item_rows(sec['item_list'], false, false) }}
{% if sec.show_subtotal %}
<tr class="kind-subtotal"><td class="item">{{ sec.subtotal_name }}</td><td class="qty"></td><td class="rate"></td><td class="amt">{{ money(sec.subtotal_amount) }}</td></tr>
{% endif %}
</tbody>
</table>
</div>
</section>
{% endfor %}
{% if option_sections or option_lines %}
<section class="est-block est-after">
<h2>Options</h2>
<p class="muted">Not included in the total above{% if not accepted %} unless you tick them{% endif %}.</p>
{% for sec in option_sections %}
<div class="prop-sec prop-opt card">
<div class="prop-opt-head">
  <h2>{{ sec.name }}</h2>
  {% if not accepted and sec.header_idx is not none %}
  <label class="addon-lab prop-addrm"><input type="checkbox" name="addon" value="{{ sec.header_idx }}" form="est-form" data-section-toggle {% if sec.header_idx in selected %}checked{% endif %} onchange="foTot()"><span class="prop-addrm-lab"> <span data-off>Add to quote</span><span data-on>Remove from quote</span></span></label>
  {% endif %}
</div>
{% if sec.scope %}<p class="prop-blurb">{{ sec.scope }}</p>{% endif %}
<div class="prop-split"><div>Product <b>{{ money(sec.product) }}</b></div><div>Labor <b>{{ money(sec.labor) }}</b></div>{% if sec.services %}<div>Services <b>{{ money(sec.services) }}</b></div>{% endif %}</div>
<table class="est-table">
<thead><tr><th>Item</th><th class="qty">Qty</th><th class="rate">Rate</th><th class="amt">Amount</th></tr></thead>
<tbody>
{{ item_rows(sec['item_list'], false, false) }}
</tbody>
</table>
</div>
{% endfor %}
{% if option_lines %}
<div class="card est-card">
<table class="est-table">
<thead><tr><th>Item</th><th class="qty">Qty</th><th class="rate">Rate</th><th class="amt">Amount</th></tr></thead>
<tbody>
{{ item_rows(option_lines, true, false) }}
</tbody>
</table>
</div>
{% endif %}
</section>
{% endif %}
<section class="est-block">
<div class="card est-card">
<div class="totals" data-tax="{{ totals.tax }}" data-discount="{{ totals.discount }}" data-deposit-min="{{ deposit_min }}" data-tax-mode="{{ tax_mode }}" data-tax-rate="{{ tax_rate_value }}">
  <div class="breakdown">
    <span>Subtotal</span><b id="sub">{{ money(totals.subtotal) }}</b>
    {% if totals.discount %}<span>Discount</span><b id="disc">{{ money(totals.discount) }}</b>{% endif %}
    {% if totals.tax or tax_rate %}<span>Sales tax{% if tax_rate %} ({{ tax_rate }}){% endif %}</span><b id="tax">{{ money(totals.tax) }}</b>{% endif %}
  </div>
  <div class="total" id="tot">{{ money(totals.total) }}</div>
  {% if deposit %}<div class="deposit"><span id="dep-label">{{ deposit_due_label }}:</span> <b id="dep">{{ money(deposit) }}</b></div>{% endif %}
  <div class="muted" id="tot-note">This is the total for the items above. Options and monthly items listed separately are not included{% if has_addons and not accepted %} unless you tick the options{% endif %}. Payments follow the schedule below.</div>
</div>
</div>
</section>
{% if schedule %}
<section class="est-block prop-pay" id="prop-pay">
<h2>Payment schedule</h2>
<div class="card est-card">
<table class="pay-table">
<thead><tr><th>Milestone</th><th class="amt">Amount</th></tr></thead>
<tbody>
{% for m in schedule %}
<tr data-ms-row><td>{{ m.name }}{% if m.mode == 'percent' and m.value_label %} ({{ m.value_label }}%){% endif %}</td><td class="amt" data-ms-amt>{{ money(m.amount) }}</td></tr>
{% endfor %}
</tbody>
</table>
</div>
</section>
{% endif %}
{% if monthly_lines or after_notes %}
<section class="est-block est-after">
<h2>Monthly</h2>
<p class="muted">Billed separately. Not included in the job total or deposit.</p>
<div class="card est-card">
<table class="est-table">
<thead><tr><th>Item</th><th class="qty">Qty</th><th class="rate">Rate / mo</th><th class="amt">Amount</th></tr></thead>
<tbody>
{{ item_rows(monthly_lines, false, true) }}
{{ item_rows(after_notes, false, false) }}
</tbody>
</table>
</div>
</section>
{% endif %}
{% if clarifications %}
<h2>Clarifications and exclusions</h2>
<div class="card pre">{{ clarifications }}</div>
{% endif %}
{% if terms %}
<h2>Terms and conditions</h2>
<details class="terms"{% if print_mode %} open{% endif %}>
<summary>View full terms</summary>
<div class="terms-body">{{ terms }}</div>
</details>
{% endif %}
{% if not accepted %}
<form method="post" action="/q/{{ q.token }}/accept" id="est-form" class="noprint" onsubmit="return estSubmit()">
<input type="hidden" name="signature" id="est-sig">
<h2>Accept and Sign</h2>
<input type="text" name="name" placeholder="Your full name" required maxlength="100">
<div class="muted">Sign below with your mouse, finger, or stylus</div>
<canvas id="est-pad" class="sig-pad" width="600" height="200" style="width:100%;height:160px;border:2px solid #ccc;border-radius:10px;background:#fff;touch-action:none;user-select:none;-webkit-user-select:none;-webkit-user-drag:none" draggable="false" aria-label="Signature pad"></canvas>
<button type="button" class="noprint" id="est-clear" style="background:#eee;color:#111;border:0;border-radius:10px;padding:12px;width:100%;font-size:1rem;margin-top:8px" onclick="estClear()">Clear signature</button>
{% if terms %}<label class="check"><input type="checkbox" name="agree_terms" value="1" required> I agree to the terms and conditions.</label>{% endif %}
<label class="check"><input type="checkbox" name="agree" value="1" required> I approve this estimate and price.</label>
<button class="btn" type="submit" id="est-accept" disabled>Accept and Sign</button>
</form>
<script type="application/json" id="prop-milestones">{{ milestones_json }}</script>
<script>
__SIG_PAD_JS__
var estPad=null,estDrawn=false;
(function(){var c=document.getElementById("est-pad");if(!c)return;estPad=foBindSigPad(c,{submit:document.getElementById("est-accept"),onChange:function(v){estDrawn=v}})})();
function estClear(){if(estPad)estPad.clear();else estDrawn=false}
function estSubmit(){var terms=document.querySelector("input[name=agree_terms]");if(terms&&!terms.checked){alert("Please agree to the terms and conditions");return false}var pkgs=document.querySelectorAll("[data-package-group]");for(var i=0;i<pkgs.length;i++){if(!pkgs[i].querySelector("input[data-package-toggle]:checked")){alert("Pick one package before you sign.");return false}}if(!(estPad&&estPad.hasInk())){alert("Please sign in the box");return false}document.getElementById("est-sig").value=estPad.dataURL();return true}
function foMoney(v){return "$"+(Number(v)||0).toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2})}
function foHalfUp(v){var sign=v<0?-1:1;var parts=Math.abs(Number(v)||0).toFixed(8).split(".");var whole=parseInt(parts[0],10);var frac=(parts[1]||"0")+"00000000";var cents=whole*100+parseInt(frac.slice(0,2),10);if(parseInt(frac.slice(2),10)>=500000)cents+=1;return sign*(cents/100)}
function foMiles(){try{var el=document.getElementById("prop-milestones");return el?JSON.parse(el.textContent||"[]"):[]}catch(e){return []}}function foSchedule(total){var miles=foMiles();if(!miles.length)miles=[{name:"Deposit",mode:"percent",value:50},{name:"Completion",mode:"percent",value:50}];var out=[],assigned=0;for(var i=0;i<miles.length;i++){var amt;if(i===miles.length-1)amt=foHalfUp(total-assigned);else if((miles[i].mode||"percent")==="amount")amt=foHalfUp(miles[i].value);else amt=foHalfUp(total*(Number(miles[i].value)||0)/100);out.push(amt);assigned+=amt}return out}function foTot(){var t=0,taxable=0;document.querySelectorAll("[data-amt]").forEach(function(cell){if((cell.getAttribute("data-kind")||"item")!=="item")return;if(cell.getAttribute("data-monthly")==="1")return;var sec=cell.closest(".prop-sec, .prop-opt");var secBox=sec&&sec.querySelector("input[data-section-toggle]");if(secBox&&!secBox.checked)return;var pkgCard=cell.closest(".prop-gbb-card");var pkgBox=pkgCard&&pkgCard.querySelector("input[data-package-toggle]");if(pkgBox&&!pkgBox.checked)return;var box=cell.closest("tr");var itemBox=box&&box.querySelector("input[name=addon]:not([data-section-toggle])");if(itemBox&&!itemBox.checked)return;var amt=parseFloat(cell.getAttribute("data-amt")||0);t+=amt;if(cell.getAttribute("data-taxable")==="1")taxable+=amt});var box=document.querySelector(".totals");var mode=(box&&box.getAttribute("data-tax-mode"))||"manual";var rate=parseFloat((box&&box.getAttribute("data-tax-rate"))||0);var tax=parseFloat((box&&box.getAttribute("data-tax"))||0);var disc=parseFloat((box&&box.getAttribute("data-discount"))||0);var min=parseFloat((box&&box.getAttribute("data-deposit-min"))||0);if(mode==="auto"){tax=Math.round(taxable*rate*100)/100;var taxEl=document.getElementById("tax");if(taxEl)taxEl.textContent=foMoney(tax)}var sub=document.getElementById("sub");if(sub)sub.textContent=foMoney(t);t=t-disc+tax;var tot=document.getElementById("tot");if(tot)tot.textContent=foMoney(t);var sticky=document.getElementById("sticky-tot");if(sticky)sticky.textContent=foMoney(t);var row=document.querySelector(".deposit");var dep=document.getElementById("dep");var depWrap=document.getElementById("sticky-dep-wrap");var stickyDep=document.getElementById("sticky-dep");var sched=foSchedule(t);var show=t>=min&&t>0;var depAmt=show&&sched.length?sched[0]:0;if(row&&dep){if(show){row.style.display="";dep.textContent=foMoney(depAmt)}else{row.style.display="none"}}if(depWrap&&stickyDep){if(show){depWrap.style.display="";stickyDep.textContent=foMoney(depAmt)}else{depWrap.style.display="none"}}document.querySelectorAll("[data-ms-amt]").forEach(function(cell,i){if(i<sched.length)cell.textContent=foMoney(sched[i])});}
</script>
{% endif %}
<div class="foot">{{ brand_name }} &middot; License {{ license }}</div>
</div>
</body></html>
'''
    CLIENT_HTML = inject_sig_js(CLIENT_HTML)

    def _quote_link_gone(row):
        if quote_is_archived(row):
            return (estimate_unavailable_html(quote_brand(row)), 410)
        try:
            import fieldops_security as _sec
            if _sec.token_block_reason(row):
                return (_sec.link_gone_html(quote_brand(row)), 410)
        except Exception:
            pass
        return None

    @app.route('/q/<token>')
    def quote_client(token):
        conn = fo.get_db()
        row = conn.execute('SELECT * FROM quotes WHERE token=?', (token,)).fetchone()
        if not row:
            conn.close()
            return ('This link is not valid.', 404)
        gone = _quote_link_gone(row)
        if gone:
            conn.close(); return gone
        # Only client opens count. Anyone with a session (Roland, Kelly previews) is skipped
        # for open tracking, last opened, and the alert.
        from flask import session as _sess
        client_open = not _sess.get('name')
        if client_open:
            record_open(conn, row['id'])
            row = conn.execute('SELECT * FROM quotes WHERE id=?', (row['id'],)).fetchone()
        company = ''
        if row['company_id']:
            co = conn.execute('SELECT name FROM companies WHERE id=?', (row['company_id'],)).fetchone()
            company = co['name'] if co else ''
        if client_open:
            try:
                send_open_alert(conn, row, company,
                                request.host_url.rstrip('/') + '/quotes/%d' % row['id'],
                                sender=getattr(fo, 'quote_open_sender', None))
            except Exception:
                pass
        conn.close()
        return _render_quote_client(row, company, print_mode=False)

    @app.route('/q/<token>/accept', methods=['POST'])
    def quote_client_accept(token):
        conn = fo.get_db()
        row = conn.execute('SELECT * FROM quotes WHERE token=?', (token,)).fetchone()
        if not row:
            conn.close(); return ('This link is not valid.', 404)
        gone = _quote_link_gone(row)
        if gone:
            conn.close(); return gone
        if row['status'] == 'accepted':
            conn.close(); return redirect('/q/' + token)
        name = (request.form.get('name') or '').strip()[:100]
        sig = request.form.get('signature') or ''
        if not name or not sig.startswith('data:image/png;base64,'):
            conn.close(); return redirect('/q/' + token)
        if (terms_of(row) or get_default_terms(conn)) and request.form.get('agree_terms') != '1':
            conn.close(); return redirect('/q/' + token)
        selected = []
        for v in request.form.getlist('addon'):
            try:
                selected.append(int(v))
            except ValueError:
                pass
        for key, val in request.form.items():
            if not (key or '').startswith('package_'):
                continue
            try:
                selected.append(int(val))
            except (TypeError, ValueError):
                pass
        if missing_package_picks(lines_of(row), selected):
            tok = token
            conn.close()
            return redirect('/q/' + tok + '?err=package')
        ip = (request.headers.get('X-Forwarded-For') or request.remote_addr or '').split(',')[0].strip()
        accept_quote(conn, row, selected, name, sig, ip, fo=fo)
        conn.commit(); conn.close()
        return redirect('/q/' + token)

    def _render_quote_client(row, company, print_mode=False):
        from flask import render_template_string, Response
        selected = set(range(len(lines_of(row)))) if row['status'] == 'accepted' else set()
        # Unsigned: recommended package is in the running total. Optionals stay out.
        sel_for_totals = selected if row['status'] == 'accepted' else None
        lines, totals, rate_label = decorate_client_lines(row, sel_for_totals)
        terms = terms_of(row) or ''
        if not terms:
            conn = fo.get_db(); terms = get_default_terms(conn); conn.close()
        dep_min = get_deposit_min()
        _qb = quote_brand(row)
        main_lines, after_lines = split_print_lines(lines)
        required_sections, option_sections, option_lines, monthly_lines, after_notes, package_groups = proposal_model(
            row, lines, sel_for_totals)
        manual_tax = has_manual_tax_lines(lines_of(row), sel_for_totals)
        miles = milestones_of(row)
        schedule = milestone_schedule(miles, totals['total'])
        dep_amt = deposit_of(totals['total'], min_amount=dep_min, milestones=miles)
        dep_label = deposit_heading(miles)
        dep_due = deposit_due_phrase(miles)
        ms_json = json.dumps(miles).replace('<', r'\u003c')
        html = render_template_string(
            CLIENT_HTML, q=row, company=company, lines=main_lines, after_lines=after_lines, money=money,
            totals=totals, accepted=row['status'] == 'accepted',
            selected=selected, has_addons=bool(option_sections or option_lines or package_groups),
            required_sections=required_sections, option_sections=option_sections,
            package_groups=package_groups or [],
            pick_err=(request.args.get('err') == 'package'),
            option_lines=option_lines, monthly_lines=monthly_lines, after_notes=after_notes,
            tax_mode='manual' if ((not manual_tax) and _rowcol(row, 'qbo_tax_amount', None) not in (None, '')) else 'auto',
            tax_rate_value=quote_tax_rate(row),
            terms=terms, clarifications=clarifications_of(row),
            est_date=estimate_date(row), valid_until=valid_until(row),
            deposit=dep_amt, deposit_min=dep_min, deposit_label=dep_label, deposit_due_label=dep_due,
            schedule=schedule, milestones_json=ms_json,
            scope=client_scope_of(row), number=quote_number(row),
            license=_qb['license'],
            brand_name=_qb['name'], logo_url=_qb['logo_url'],
            theme_css=fo.theme_style_tag(_qb) if hasattr(fo, 'theme_style_tag') else '',
            bill_to=bill_to_of(row), ship_to=ship_to_of(row),
            customer_memo=customer_memo_of(row), tax_rate=rate_label, print_mode=print_mode)
        if print_mode:
            html = html.replace('</style>', '@media screen{.print-hint{display:block;text-align:center;margin:8px 0 16px}}@media screen and (max-width:767px){.wrap{padding-bottom:calc(var(--fo-tabs,62px) + 28px + env(safe-area-inset-bottom,0px))}}@media print{.print-hint{display:none}}</style>')
            html = html.replace('<div class="wrap">', '<div class="wrap"><p class="print-hint noprint"><button class="btn" type="button" onclick="window.print()" style="max-width:280px;margin:0 auto;display:block">Print / Save as PDF</button></p>')
        return html

    @app.route('/q/<token>/print')
    def quote_client_print(token):
        conn = fo.get_db()
        row = conn.execute('SELECT * FROM quotes WHERE token=?', (token,)).fetchone()
        if not row:
            conn.close(); return ('This link is not valid.', 404)
        gone = _quote_link_gone(row)
        if gone:
            conn.close(); return gone
        company = ''
        if row['company_id']:
            co = conn.execute('SELECT name FROM companies WHERE id=?', (row['company_id'],)).fetchone()
            company = co['name'] if co else ''
        if not terms_of(row):
            # do not mutate; print the current default for older quotes
            pass
        terms_fallback = get_default_terms(conn)
        conn.close()
        # _render will refetch default if needed
        return _render_quote_client(row, company, print_mode=True)

    @app.route('/quotes/<int:qid>/print')
    def quote_office_print(qid):
        if not fo.is_office():
            return redirect('/')
        conn = fo.get_db()
        row = _office_quote(conn, qid)
        if not row:
            conn.close()
            try:
                import fieldops_orgs as _orgs
                return _orgs.not_found()
            except Exception:
                return ('', 404)
        company = ''
        if row['company_id']:
            co = conn.execute('SELECT name FROM companies WHERE id=?', (row['company_id'],)).fetchone()
            company = co['name'] if co else ''
        conn.close()
        return _render_quote_client(row, company, print_mode=True)

    # Enhance /quote home footer and prepend quotes. We wrap after platform registered.
    # Patch the existing muted sentence by providing extra + actions via a before-render hook already set.

    @app.before_request
    def _quote_area():
        pass

    # Monkeypatch platform quote_home output: we add a second route? Instead hook ops_page is hard.
    # We'll replace quote_home view function.
    def quote_home_rich():
        gate = office_only()
        if gate:
            return gate
        from flask import session
        session['fo_area'] = 'quote'
        conn = fo.get_db()
        extra = quote_home_extra(conn)
        # Keep the existing job estimates list by calling original logic inline
        rows = conn.execute(
            "SELECT id,title,customer,address,estimate_json,sale_amount,status,job_type FROM jobs WHERE org_id=? AND IFNULL(job_type,'')!='Office Task' ORDER BY created_at DESC",
            (_quote_org(),)
        ).fetchall()
        items = []
        for r in rows:
            try:
                est = fo.load_estimate(r)
            except Exception:
                continue
            if not est.get('ready') and not (r['sale_amount'] or 0):
                continue
            items.append((r, est, fo.est_stage(est) if hasattr(fo, 'est_stage') else 'draft'))
        conn.close()
        body = extra
        body += '<div class="plat-panel-h" style="margin:18px 0 10px"><h2 style="margin:0">Job estimates</h2></div>'
        if items:
            body += '<div class="plat-cards">'
            for r, est, st in items[:80]:
                lab = {'approved': 'Approved', 'lost': 'Lost', 'sent': 'Ready', 'draft': 'Draft'}.get(st, st or 'Draft')
                price = money(est.get('price') or r['sale_amount'] or 0)
                body += (
                    '<a class="plat-card" href="/job/%s/estimate"><b>%s</b> <span class="plat-pill">%s</span>'
                    '<div>%s</div><div class="muted">%s · %s</div></a>' % (
                        urllib.parse.quote(r['id']), h(r['id']), h(lab),
                        h(r['title'] or r['customer'] or ''), h(r['customer'] or ''), price))
            body += '</div>'
        else:
            body += '<div class="muted">No job estimates yet. New quotes appear in the list above.</div>'
        body += '<p class="muted">Catalog prices stay in the office. A quote freezes sell prices when you save it. The client sees one estimate, can tick optional add-ons, and signs on the link. The app does not send the link.</p>'
        actions = ('<a class="plat-btn plat-btn-ghost" href="/catalog">Catalog</a>'
                   '<a class="plat-btn plat-btn-ghost" href="/quote/terms">Default terms</a>'
                   '<a class="plat-btn plat-btn-gold" href="/quotes/new">+ Quote</a>')
        return page('Estimates', body, kicker='Quote', actions=actions)

    # Replace the platform /quote view
    app.view_functions['quote_home'] = quote_home_rich
    try:
        app.add_url_rule('/quotes', 'quotes_list', quote_home_rich)
    except Exception:
        pass

    def quote_settings_html():
        if not fo.may_estimate():
            return ''
        conn = fo.get_db()
        text_val = get_saved_terms(conn)
        min_amt = get_deposit_min(conn)
        templates = get_text_templates(conn)
        conn.close()
        live = bool(text_val)
        body = (
            '<form method="post" class="plat-form" style="margin:18px 0">'
            '<input type="hidden" name="action" value="save_quote_terms">'
            '<h2>Estimate terms and conditions</h2>'
        )
        if live:
            body += '<p class="muted">This text is copied onto a quote when you make the client link, so later edits here do not change a link that is already out. Nothing is sent.</p>'
            body += '<textarea name="quote_terms" rows="22" style="width:100%">' + fo.h(text_val) + '</textarea>'
            body += '<button class="plat-btn plat-btn-gold" type="submit" style="margin-top:10px">Save terms</button></form>'
        else:
            body += ('<p class="muted">No live default is set yet. Save the approved terms to use them on new client links. Nothing is sent.</p>')
            body += '<textarea name="quote_terms" rows="22" style="width:100%">' + fo.h(DEFAULT_TERMS) + '</textarea>'
            body += '<button class="plat-btn plat-btn-gold" type="submit" style="margin-top:10px">Save as live default</button></form>'
        body += (
            '<form method="post" class="plat-form" style="margin:28px 0">'
            '<input type="hidden" name="action" value="save_quote_templates">'
            '<h2>Clarification and exclusion templates</h2>'
            '<p class="muted">These one-click buttons appear on the estimate editor. Edit them for this company.</p>'
        )
        for i, tmpl in enumerate(templates):
            body += (
                '<div class="plat-row" style="margin:8px 0;gap:8px">'
                '<input name="tmpl_title" value="%s" placeholder="Title" style="max-width:220px">'
                '<textarea name="tmpl_body" rows="2" style="flex:1">%s</textarea></div>' % (
                    fo.h(tmpl.get('title') or ''), fo.h(tmpl.get('body') or ''))
            )
        body += (
            '<div class="plat-row" style="margin:8px 0;gap:8px">'
            '<input name="tmpl_title" value="" placeholder="New title" style="max-width:220px">'
            '<textarea name="tmpl_body" rows="2" style="flex:1" placeholder="New template text"></textarea></div>'
            '<button class="plat-btn plat-btn-gold" type="submit">Save templates</button></form>'
        )
        if fo.is_office():
            shown = fo.h('%g' % min_amt)
            body += (
                '<form method="post" class="plat-form" style="margin:28px 0">'
                '<input type="hidden" name="action" value="save_quote_deposit_min">'
                '<h2>Deposit on estimates</h2>'
                '<p class="muted">A 50% deposit is shown on the client estimate and PDF when the total is '
                'at least this amount. Estimates under this amount do not show a deposit line. '
                'The default is $1,000, which covers small service quotes without asking for a deposit to schedule.</p>'
                '<label>Ask for a 50% deposit when the total is at least ($)</label>'
                '<input name="quote_deposit_min" type="number" step="0.01" min="0" value="' + shown + '" style="max-width:200px">'
                '<button class="plat-btn plat-btn-gold" type="submit" style="margin-top:10px">Save deposit rule</button></form>'
            )
        return body

    def quote_settings_post():
        if not fo.may_estimate():
            return None
        action = request.form.get('action')
        if action == 'save_quote_deposit_min':
            if not fo.is_office():
                return 'Office only.'
            conn = fo.get_db()
            err = set_deposit_min(conn, request.form.get('quote_deposit_min'))
            if err:
                conn.close(); return err
            conn.commit(); conn.close()
            return 'Deposit rule saved. It applies to the client estimate and PDF.'
        if action == 'save_quote_templates':
            titles = request.form.getlist('tmpl_title')
            bodies = request.form.getlist('tmpl_body')
            tmpls = []
            for i, title in enumerate(titles):
                body = bodies[i] if i < len(bodies) else ''
                if (title or '').strip() or (body or '').strip():
                    tmpls.append({'title': (title or '').strip(), 'body': (body or '').strip()})
            conn = fo.get_db()
            set_text_templates(conn, tmpls)
            conn.commit(); conn.close()
            return 'Templates saved. They appear as one-click buttons on the estimate editor.'
        if action != 'save_quote_terms':
            return None
        conn = fo.get_db()
        err = set_default_terms(conn, request.form.get('quote_terms'))
        if err:
            conn.close(); return err
        conn.commit(); conn.close()
        return 'Terms saved. New client links will use this text. Already-sent quotes stay as they were.'

    fo.quote_settings_html = quote_settings_html
    fo.quote_settings_post = quote_settings_post

    @app.route('/quote/terms', methods=['GET', 'POST'])
    def quote_terms_page():
        gate = office_only()
        if gate:
            return gate
        msg = ''
        if request.method == 'POST':
            msg = quote_settings_post() or ''
        body = quote_settings_html()
        return page('Default terms', body or '<p class="muted">Terms are not available.</p>',
                    back='/quote', kicker='Quote', msg=msg)

    def quote_search(conn, like, hit, out, office):
        if not office and not fo.is_estimator():
            return
        needle = ' '.join(((like or '').strip('%') or '').lower().split())
        if not needle:
            return
        rows = conn.execute(
            "SELECT q.*, c.name AS company FROM quotes q "
            "LEFT JOIN companies c ON c.id=q.company_id "
            "WHERE q.org_id=? AND IFNULL(q.archived,0)=0 "
            "ORDER BY q.updated_at DESC LIMIT 200",
            (_quote_org(),)).fetchall()
        found = []
        for r in rows:
            if quote_is_archived(r):
                continue
            company = r['company'] if 'company' in r.keys() else ''
            if quote_matches_query(r, company or '', needle):
                found.append(r)
        if not found:
            return
        cards = []
        for r in found[:20]:
            number = quote_number(r)
            company = r['company'] if 'company' in r.keys() else ''
            cards.append(
                '<a class="card" href="/quotes/%d"><b>%s</b> %s<div class="muted">%s</div></a>' % (
                    r['id'], h(number), h(r['title'] or 'Quote'), h(company or '')))
        out.append('<h2>Estimates</h2>' + ''.join(cards))

    try:
        fo.SEARCH_HOOKS.append(quote_search)
    except Exception:
        pass

    fo.list_schedulable_estimates = list_schedulable_estimates
    fo.job_from_approved_estimate = job_from_approved_estimate
    fo.is_approved_estimate = is_approved_estimate

    def _office_api():
        if not fo.me():
            return fo.jsonify({'error': 'login required'}), 401
        if not fo.is_office():
            return fo.jsonify({'error': 'Office only'}), 403
        return None

    def _end_from_duration(start, duration):
        start = start or '08:00'
        try:
            hh, mm = [int(x) for x in start.split(':', 1)]
        except Exception:
            hh, mm = 8, 0
        raw = str(duration or '').strip()
        minutes = None
        if raw:
            if ':' in raw:
                try:
                    dh, dm = [int(x) for x in raw.split(':', 1)]
                    minutes = dh * 60 + dm
                except Exception:
                    minutes = None
            else:
                try:
                    minutes = int(round(float(raw) * 60))
                except (TypeError, ValueError):
                    minutes = None
        if minutes is None:
            return None
        total = max(0, min(hh * 60 + mm + minutes, 23 * 60 + 59))
        return '%02d:%02d' % (divmod(total, 60))

    @app.route('/api/schedule/estimates')
    def api_schedulable_estimates():
        gate = _office_api()
        if gate:
            return gate
        q = (request.args.get('q') or '').strip()
        conn = fo.get_db()
        rows = list_schedulable_estimates(conn, q=q)
        conn.close()
        return fo.jsonify({'estimates': rows, 'count': len(rows)})

    @app.route('/api/quotes/<int:qid>/approve', methods=['POST'])
    def api_mark_quote_approved(qid):
        gate = _office_api()
        if gate:
            return gate
        conn = fo.get_db()
        row = _office_quote(conn, qid)
        if not row:
            conn.close()
            return fo.jsonify({'error': 'Not found'}), 404
        row, err = mark_quote_approved(conn, row, name=fo.me() + ' (client said yes outside the portal)')
        if err:
            conn.close()
            return fo.jsonify({'error': err}), 400
        conn.commit()
        conn.close()
        return fo.jsonify({'ok': True, 'id': qid, 'status': 'accepted', 'scheduled': False})

    def _parse_qid(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return 0

    def _item_times(d, tray_all=False):
        tray = bool(d.get('tray_only') or d.get('unscheduled') or tray_all)
        day = (d.get('day') or d.get('date') or d.get('scheduled_date') or d.get('start_day') or '').strip() or None
        end_day = (d.get('end_day') or d.get('end_date') or '').strip() or None
        all_week = bool(d.get('all_week') or d.get('allweek'))
        days_n = d.get('days') or d.get('num_days') or d.get('duration_days')
        start = (d.get('start') or d.get('daily_start') or '').strip() or '08:00'
        end = (d.get('end') or d.get('daily_end') or '').strip() or None
        if not end:
            end = _end_from_duration(start, d.get('duration') or d.get('duration_hours')) or '16:00'
        try:
            import fieldops_ops as _ops
            people = _ops.names_from_payload(d)
        except Exception:
            people = []
        sub = (people[0] if people else (d.get('sub') or d.get('tech') or '').strip())
        if tray:
            day, end_day, all_week, days_n = None, None, False, None
            # Keep chosen people on an unscheduled job; only clear scheduling.
        return tray, day, start, end, sub, end_day, days_n, all_week, people

    def _customer_of(conn, row):
        if not row:
            return ''
        try:
            if row['company_id']:
                co = conn.execute('SELECT name FROM companies WHERE id=?', (row['company_id'],)).fetchone()
                if co and co['name']:
                    return co['name']
        except Exception:
            pass
        try:
            return row['title'] or ''
        except Exception:
            return ''

    def _batch_items(d):
        if not isinstance(d, dict):
            return None
        if d.get('items') is None and d.get('estimates') is None and d.get('quote_ids') is None:
            return None
        raw = d.get('items')
        if raw is None:
            raw = d.get('estimates')
        if raw is None:
            raw = [{'quote_id': q} for q in (d.get('quote_ids') or [])]
        if not isinstance(raw, list):
            return []
        out, seen = [], set()
        for it in raw:
            item = dict(it) if isinstance(it, dict) else {'quote_id': it}
            qid = _parse_qid(item.get('quote_id') or item.get('id') or 0)
            if qid and qid in seen:
                continue
            if qid:
                seen.add(qid)
            item['quote_id'] = qid
            out.append(item)
        return out

    def _schedule_one(conn, d, tray_all=False):
        """Create or reuse one job from an approved estimate. Does not commit or notify."""
        qid = _parse_qid(d.get('quote_id') or d.get('id') or 0)
        if not qid:
            return None, {'ok': False, 'quote_id': 0, 'error': 'Pick an estimate'}, 400
        tray, day, start, end, sub, end_day, days_n, all_week, people = _item_times(d, tray_all)
        if day and not tray:
            try:
                import fieldops_ops as _ops
                start_d, end_d, err = _ops.resolve_span(day, end_day, days_n, all_week)
                if err:
                    return None, {'ok': False, 'quote_id': qid, 'error': err}, 400
                terr = _ops.span_time_error(start_d, end_d, start, end)
                if terr:
                    return None, {'ok': False, 'quote_id': qid, 'error': terr}, 400
            except Exception:
                pass
        row = _office_quote(conn, qid)
        if not row:
            # Do not include a number or customer — the quote may belong to another company.
            return None, {'ok': False, 'quote_id': qid, 'error': 'Not found'}, 404
        if not is_approved_estimate(row):
            fail = {'ok': False, 'quote_id': qid,
                    'error': 'This estimate is not approved yet. Mark it as Approved first.',
                    'number': quote_number(row), 'customer': _customer_of(conn, row)}
            return None, fail, 400
        people = people or ([sub] if sub else [])
        if people:
            try:
                import fieldops_orgs as _orgs
                oid = _orgs.current_org_id()
                for person in people:
                    if not _orgs.user_can_org(conn, person, oid):
                        fail = {'ok': False, 'quote_id': qid, 'error': 'That person is not on this company',
                                'number': quote_number(row), 'customer': _customer_of(conn, row)}
                        return None, fail, 400
            except Exception:
                pass
        job, err = job_from_approved_estimate(
            conn, row, fo=fo, tech=sub or (people[0] if people else ''), scheduled_date=day, created_by=fo.me())
        if err or not job:
            fail = {'ok': False, 'quote_id': qid, 'error': err or 'Could not create the job',
                    'number': quote_number(row), 'customer': _customer_of(conn, row)}
            return None, fail, 400
        placed = False
        warning = None
        try:
            import fieldops_ops as _ops
            if people:
                _ops.set_assignees(conn, job['id'], people)
        except Exception:
            pass
        if day and not tray:
            try:
                import fieldops_ops as _ops
                if end_day or all_week or days_n or len(people) > 1:
                    slots, serr = _ops.place_job_span(
                        conn, job['id'], day, end_day, sub, start, end,
                        days=days_n, all_week=all_week, replace=True, subs=people or None)
                else:
                    slot, serr = _ops.place_job(conn, job['id'], day, sub, start, end, subs=people or None)
                    slots = [slot] if slot else []
                if serr:
                    warning = serr
                else:
                    placed = True
            except Exception:
                fo.app.logger.exception('place from estimate failed')
        job = conn.execute('SELECT * FROM jobs WHERE id=?', (job['id'],)).fetchone()
        end_out = None
        try:
            end_out = job['scheduled_end'] if job and 'scheduled_end' in job.keys() else None
        except Exception:
            end_out = None
        result = {
            'ok': True,
            'job_id': job['id'],
            'quote_id': qid,
            'number': quote_number(row),
            'customer': job['customer'] or '',
            'scheduled': bool(placed or job['scheduled_date']),
            'day': job['scheduled_date'] or None,
            'end_day': end_out or None,
            'tech': job['tech'] or '',
            'techs': people or ([job['tech']] if job['tech'] else []),
            'redirect': ('/schedule' if placed else '/schedule?from_quote=%d' % qid),
        }
        if warning:
            result['warning'] = warning
            result['scheduled'] = False
            result['redirect'] = '/schedule?from_quote=%d' % qid
        return result, None, 200

    @app.route('/api/schedule/from-estimate', methods=['POST'])
    def api_job_from_estimate():
        gate = _office_api()
        if gate:
            return gate
        d = request.get_json(silent=True) or request.form or {}
        if hasattr(d, 'to_dict'):
            d = d.to_dict(flat=True)
        tray_all = bool(d.get('tray_only') or d.get('unscheduled'))
        items = _batch_items(d)
        if items is not None:
            if not items:
                return fo.jsonify({'error': 'Pick an estimate', 'ok': False,
                                   'created': [], 'failed': [], 'created_count': 0, 'failed_count': 0}), 400
            created, failed = [], []
            conn = fo.get_db()
            try:
                for item in items:
                    try:
                        result, fail, status = _schedule_one(conn, item, tray_all)
                        if fail:
                            try:
                                conn.rollback()
                            except Exception:
                                pass
                            failed.append(fail)
                        else:
                            conn.commit()
                            created.append(result)
                    except Exception:
                        fo.app.logger.exception('from-estimate item failed')
                        try:
                            conn.rollback()
                        except Exception:
                            pass
                        failed.append({'ok': False,
                                       'quote_id': _parse_qid(item.get('quote_id') or item.get('id') or 0),
                                       'error': 'Could not create the job'})
            finally:
                conn.close()
            body = {
                'ok': bool(created),
                'created': created,
                'failed': failed,
                'created_count': len(created),
                'failed_count': len(failed),
                'jobs': created + failed,
                'redirect': '/schedule',
            }
            # Nothing is sent. Partial success keeps the jobs that worked.
            return fo.jsonify(body), (200 if created else 400)

        try:
            qid = int(d.get('quote_id') or d.get('id') or 0)
        except (TypeError, ValueError):
            qid = 0
        if not qid:
            return fo.jsonify({'error': 'Pick an estimate'}), 400
        conn = fo.get_db()
        result, fail, status = _schedule_one(conn, d, tray_all)
        if fail:
            try:
                conn.rollback()
            except Exception:
                pass
            conn.close()
            return fo.jsonify({'error': fail['error']}), status
        conn.commit()
        conn.close()
        # Never push or send a notice. Assigning a sub only places the job.
        return fo.jsonify(result)
