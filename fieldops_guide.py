"""In-app how-to guide for office and estimator users.

Subs keep the simple /help page for job help requests. This guide is a
separate page at /help/guide.
"""
from __future__ import annotations

import os

GUIDE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static', 'guide')

# Each section has 3-6 steps and one screenshot. Missing image files render
# as placeholders until the listed shot is captured into static/guide/.
SECTIONS = [
    {
        'id': 'sign-in',
        'title': 'Sign in and change your password',
        'steps': [
            'Open Field Ops in your browser or from the icon on your phone.',
            'Type your name and the password Roland gave you, then tap Log in.',
            'To change your password, open More, then Users. This is for office logins stored in the app.',
            'Find your name under Database users, tap Set password, type a new password, and save.',
            'Use at least 10 characters, with letters and numbers or symbols. Logins set in Render, such as Roland, cannot be changed on this page.',
        ],
        'image': 'sign-in-desktop.png',
        'alt': 'The Field Ops sign-in page on a computer.',
        'caption': 'The sign-in page. Type your name and password, then log in.',
        'shot': {
            'url': '/login',
            'login': 'logged out (no session)',
            'org': 'n/a',
            'viewport': '1280x800',
            'file': 'static/guide/sign-in-desktop.png',
            'notes': 'Capture the login form only. Do not type a password. No client data on this page.',
        },
    },
    {
        'id': 'switch-companies',
        'title': 'Switch companies (Angy)',
        'steps': [
            'If you work in both companies, True Sense and Datacom buttons appear next to the logo at the top of the screen.',
            'Tap the company you want to work in. The selected button is filled in.',
            'Lists, leads, jobs, quotes, and Today then show only that company. Switch back the same way.',
            'Lucy has Datacom only, so she will not see the switcher. That is expected.',
        ],
        'image': 'switch-companies-desktop.png',
        'alt': 'The top bar with True Sense and Datacom company buttons, Datacom selected.',
        'caption': 'Company buttons next to the logo. Angy uses these to switch. Lucy will not see them.',
        'shot': {
            'url': '/',
            'login': 'Angy (office, both companies)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/switch-companies-desktop.png',
            'notes': 'Show the header clearly with Datacom selected. Today content may be empty or sample only. No real client names, phones, or addresses.',
        },
    },
    {
        'id': 'today',
        'title': 'Today',
        'steps': [
            'Tap Today in the top bar on a computer, or the Today tab at the bottom of your phone.',
            'The top cards show jobs for today, work in progress, and items waiting on you.',
            'Needs you lists drafts, quotes ready for Roland, and other follow-ups. Open one to finish it.',
            'Today\'s jobs are the visits on the calendar for this day. Tap a job to open it.',
            'Recent activity is notes from jobs in the company you are working in right now.',
        ],
        'image': 'today-desktop.png',
        'alt': 'The Today page on a computer, with summary cards, Needs you, and today\'s jobs.',
        'caption': 'Today on a computer, shown with demo jobs. Datacom uses different colors. Your counts will match the company you have selected.',
        'shot': {
            'url': '/',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/today-desktop.png',
            'notes': 'Prefer Datacom. Use sample or empty Today. Never show real client names, phones, or addresses. Office money totals are fine.',
        },
    },
    {
        'id': 'customers-sites',
        'title': 'Customers and sites',
        'steps': [
            'Open Customers from the top bar or the Customers tab on your phone.',
            'Search for a company, or tap + Company to add one. Add the name, phone, and billing address if you have them.',
            'Open a company to see contacts, sites, opportunities, and jobs in one place.',
            'Tap + Site to add a job site, such as a building or a second address. A company can have more than one site.',
            'Tap + Contact to add a person at that company. Office notes stay inside Field Ops and are not sent to the client.',
        ],
        'image': 'customers-sites-desktop.png',
        'alt': 'A company page with contacts, sites, opportunities, and jobs.',
        'caption': 'A company page with sites and contacts, shown with demo data (ABC Warehouse). Prefer a Datacom sample when this picture is retaken.',
        'shot': {
            'url': '/customers/<sample Datacom company id>',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/customers-sites-desktop.png',
            'notes': 'Use a Datacom sample company, or keep the demo ABC Warehouse style. No real phones, emails, or street addresses. 555 numbers are fine.',
        },
    },
    {
        'id': 'leads-import',
        'title': 'Leads and importing leads',
        'steps': [
            'Open Leads from the Sales bar, or open More and tap Leads.',
            'The list is only for the company you have selected. Lucy always sees Datacom. Angy sees the company she switched to.',
            'To add leads from a file, tap Import leads. Upload or paste a JSON or CSV file, then import.',
            'New leads are added to the current company only. Check the list after you import. Do not import the same file twice unless you mean to.',
            'Open a lead to add a note, start a survey, or turn it into a fuller opportunity.',
        ],
        'image': 'leads-import-desktop.png',
        'alt': 'The Leads page with the Import leads panel open.',
        'caption': 'Import leads on the Leads page. Imports go into the company you have selected.',
        'shot': {
            'url': '/leads#import-leads',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/leads-import-desktop.png',
            'notes': 'Open the Import leads panel. Do not import a file. Hide or avoid real lead names, phones, and addresses. An empty Datacom list plus the open panel is ideal.',
        },
    },
    {
        'id': 'sales-opportunities',
        'title': 'Sales and opportunities',
        'steps': [
            'Open Sales from the area switch at the top, or open More and tap Sales.',
            'The home page shows open work, recent opportunities, and activity for the current company only.',
            'Tap + Opportunity to add one, or open a lead and continue it. Pick the company, site, and contact when you can.',
            'Open Opportunities to move a deal through the stages, log a call or note, and add a follow-up task.',
            'When a client accepts a quote, that opportunity is marked Won. You do not need to change that by hand.',
        ],
        'image': 'sales-desktop.png',
        'alt': 'The Sales home page with pipeline totals and a list of recent opportunities.',
        'caption': 'Sales home, shown with demo opportunities. Dollar amounts are fine in this office guide. Retake on Datacom with sample data when you can.',
        'shot': {
            'url': '/sales',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/sales-desktop.png',
            'notes': 'Datacom Sales home. Sample or empty is fine. No real client names. Office totals may show.',
        },
    },
    {
        'id': 'quote-ready',
        'title': 'Create a quote and send it for Roland\'s OK',
        'steps': [
            'Open Quote, or start a quote from the opportunity or job you are working on.',
            'Add the items, quantities, and prices. Check the total before you leave the page.',
            'Save your work. A draft stays in Field Ops and is not sent to the client.',
            'When the quote is ready, tap Ready for Roland. It then shows up in office Needs you on Today.',
            'Nothing is sent to the client at this step. Roland reviews it and, when it is time, sends the client link.',
        ],
        'image': 'quote-ready-desktop.png',
        'alt': 'A quote page with items and a Ready for Roland button.',
        'caption': 'A quote ready to mark for Roland. Nothing is sent to the client at this step.',
        'shot': {
            'url': '/quotes/<sample Datacom quote id>',
            'login': 'Lucy or Angy (office), or an estimator if a sample quote exists',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/quote-ready-desktop.png',
            'notes': 'Show line items, the total, and the Ready for Roland button. Use a sample Datacom customer only. Prices are OK in this office guide. Never use this shot in sub help.',
        },
    },
    {
        'id': 'jobs-schedule',
        'title': 'Jobs and scheduling a sub',
        'steps': [
            'Open Jobs to see active work for the current company. Tap a job to open it, or tap New Job to add one.',
            'On a new job, add the customer, site or address, type of work, and any notes the sub will need.',
            'Open Schedule (under More on a phone, or next to Jobs on a computer). Use Day or Week to see openings.',
            'Assign the sub on the job, then place it on a day. On a computer you can drag a job onto the board. On a phone, tap the job, then tap the day.',
            'The sub sees the job on My Jobs and on their schedule. If the plan changes, move it on the board and the sub gets the update.',
        ],
        'image': 'schedule-desktop.png',
        'alt': 'The week schedule with jobs placed on days for each sub.',
        'caption': 'The week schedule, shown with demo jobs. Use this board to place a job on a day for a sub.',
        'shot': {
            'url': '/schedule',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/schedule-desktop.png',
            'notes': 'Week view preferred. Datacom only. Sample or empty board is fine. No real client names or addresses. Sub first names already in the app are OK.',
        },
    },
    {
        'id': 'floor-plans',
        'title': 'Floor plans',
        'steps': [
            'Open Floor Plans from More, or from the Floor Plans link in the top bar.',
            'Search by client, site, or job ID, then tap Open plan. You can also start a new plan and attach it to a job.',
            'Place cameras and other devices on the drawing. Adjust the coverage if the tool offers it.',
            'Save as you go. Office can use the plan for a quote or a materials list. Subs can open the same plan on the job.',
        ],
        'image': 'floor-plans-desktop.png',
        'alt': 'The Floor Plans list with a search box and a plan card.',
        'caption': 'The Floor Plans list, shown with a demo survey (Screenshot Client). Retake on Datacom with sample data when you can.',
        'shot': {
            'url': '/floor-plans',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/floor-plans-desktop.png',
            'notes': 'List view is enough. Use a Datacom sample or a clearly demo name such as Screenshot Client. No real site addresses.',
        },
    },
    {
        'id': 'material-orders',
        'title': 'Material orders (ADI)',
        'steps': [
            'Open Orders from More when you need parts from ADI, or start a request from the job or plan.',
            'Confirm the ADI account for the company you are in. Datacom uses 44125. True Sense uses 463208.',
            'The ship-to address is the ADI branch at 7425 Pinemont Dr, Houston, TX 77040, unless the request says otherwise.',
            'Add each part number, quantity, and a short description. Mark urgent only when it truly is.',
            'Submit the request. It goes to the office queue. Nothing is ordered from ADI until the office OKs it.',
        ],
        'image': 'orders-desktop.png',
        'alt': 'The Orders page with the ADI account and a list of material requests.',
        'caption': 'Orders, where ADI requests wait for the office to OK them. Capture this on Datacom so the account shows 44125.',
        'shot': {
            'url': '/orders',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/orders-desktop.png',
            'notes': 'Must show Datacom ADI account 44125 and the Pinemont ship-to. Empty queue is fine. If a request is visible, use a sample job only, never a real client name. No prices required.',
        },
    },
    {
        'id': 'service-tickets',
        'title': 'Service tickets',
        'steps': [
            'Open Service tickets from More when a client needs a repair or a service visit.',
            'Tap + Ticket, choose the company and site, and write a short description of the problem.',
            'Set the status and priority. Use the filters at the top to find open, scheduled, or waiting-parts tickets.',
            'Open a ticket to add notes, schedule a sub, or move it to in progress, resolved, or closed.',
        ],
        'image': 'tickets-desktop.png',
        'alt': 'The Service tickets list with status filters and open tickets.',
        'caption': 'Service tickets, shown with demo sites. Retake on Datacom with sample tickets when you can.',
        'shot': {
            'url': '/tickets',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '1280x800',
            'file': 'static/guide/tickets-desktop.png',
            'notes': 'Open list with filters visible. Datacom sample or empty. No real client names or phone numbers.',
        },
    },
    {
        'id': 'phone-tabs',
        'title': 'The phone tab bar',
        'steps': [
            'On a phone, four tabs stay at the bottom: Today, Jobs, Customers, and More.',
            'Today, Jobs, and Customers open those pages. More holds Schedule, Floor Plans, Leads, Sales, Quote, Orders, Tickets, Users, Settings, and this Guide.',
            'If you are an estimator, the tabs are Today, Quotes, Customers, and More.',
            'On a computer, the same pages are in the top bar. Use the Help button at the top to open this guide at any time.',
            'Subs have a simpler bar: My Jobs, Floor Plans, and Help. Their Help page is for asking the office about a job, not this guide.',
        ],
        'image': 'phone-tabs-office.png',
        'alt': 'A phone view of Today with the bottom tab bar: Today, Jobs, Customers, and More.',
        'caption': 'The office tab bar at the bottom of the phone. Estimators see Quotes in place of Jobs.',
        'shot': {
            'url': '/',
            'login': 'Lucy or Angy (office)',
            'org': 'Datacom (org 2)',
            'viewport': '390x844',
            'file': 'static/guide/phone-tabs-office.png',
            'notes': 'Must show the bottom tab bar (Today, Jobs, Customers, More), not the desktop top nav squeezed onto a phone. Datacom theme. Today content may be empty or sample only. No real client details.',
        },
    },
]


def image_path(filename):
    return os.path.join(GUIDE_DIR, filename)


def image_ready(filename):
    return bool(filename) and os.path.isfile(image_path(filename))


def register(fo):
    from flask import redirect, request

    app = fo.app
    h = fo.h

    def office_or_estimator():
        if not fo.me():
            return redirect('/login')
        if not (fo.is_office() or fo.is_estimator()):
            return redirect('/help')
        return None

    def figure_html(sec):
        fn = sec['image']
        alt = sec.get('alt') or sec['title']
        cap = sec.get('caption') or ''
        if image_ready(fn):
            return (
                '<figure class="fo-guide-fig">'
                '<img src="/static/guide/%s" alt="%s">'
                '<figcaption>%s</figcaption></figure>'
                % (h(fn), h(alt), h(cap))
            )
        shot = sec.get('shot') or {}
        return (
            '<figure class="fo-guide-fig fo-guide-ph" data-file="%s" data-url="%s" '
            'data-login="%s" data-org="%s" data-viewport="%s">'
            '<div class="fo-guide-ph-box"><b>Screenshot coming</b>'
            '<div>%s</div><small>%s</small></div>'
            '<figcaption>%s</figcaption></figure>'
            % (
                h(shot.get('file') or ('static/guide/' + fn)),
                h(shot.get('url') or ''),
                h(shot.get('login') or ''),
                h(shot.get('org') or ''),
                h(shot.get('viewport') or ''),
                h(alt),
                h(shot.get('file') or fn),
                h(cap or 'A picture of this page will appear here.'),
            )
        )

    def section_html(sec):
        steps = ''.join('<li>%s</li>' % h(s) for s in sec['steps'])
        return (
            '<section class="fo-guide-sec" id="%s">'
            '<h2>%s</h2>'
            '<ol class="fo-guide-steps">%s</ol>'
            '%s</section>'
            % (h(sec['id']), h(sec['title']), steps, figure_html(sec))
        )

    @app.route('/help/guide')
    def help_guide():
        gate = office_or_estimator()
        if gate:
            return gate
        toc = ''.join(
            '<a class="fo-guide-toc-link" href="#%s">%s</a>' % (h(s['id']), h(s['title']))
            for s in SECTIONS
        )
        body = (
            '<style>'
            '.fo-guide{max-width:760px}'
            '.fo-guide-intro{margin:0 0 18px;color:var(--muted,#555);line-height:1.45}'
            '.fo-guide-toc{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 28px}'
            '.fo-guide-toc-link{display:inline-block;padding:6px 10px;border:1px solid var(--line,#ddd);'
            'border-radius:999px;text-decoration:none;color:var(--ink,#111);font-size:.9rem;font-weight:600;'
            'background:var(--card,#fff)}'
            '.fo-guide-toc-link:hover{border-color:var(--accent,#333)}'
            '.fo-guide-sec{margin:0 0 36px;padding:18px 0 8px;border-top:1px solid var(--line,#e5e5e5)}'
            '.fo-guide-sec h2{font-family:var(--display,Georgia,serif);font-size:1.45rem;margin:0 0 12px;'
            'color:var(--heading,#111);border:0}'
            '.fo-guide-steps{margin:0 0 16px;padding-left:22px}'
            '.fo-guide-steps li{margin:0 0 8px;line-height:1.45}'
            '.fo-guide-fig{margin:0;padding:0}'
            '.fo-guide-fig img{display:block;width:100%%;height:auto;border:1px solid var(--line,#e5e5e5);'
            'border-radius:12px;background:var(--card,#fff)}'
            '.fo-guide-fig figcaption{margin-top:8px;color:var(--muted,#555);font-size:.9rem;line-height:1.4}'
            '.fo-guide-ph-box{border:2px dashed var(--line,#ccc);border-radius:12px;background:var(--soft,#f7f7f4);'
            'min-height:200px;display:flex;flex-direction:column;align-items:center;justify-content:center;'
            'text-align:center;padding:24px;color:var(--ink,#111);gap:8px}'
            '.fo-guide-ph-box b{font-size:1.05rem}'
            '.fo-guide-ph-box small{color:var(--muted,#555)}'
            '</style>'
            '<div class="fo-guide">'
            '<p class="fo-guide-intro">This guide is for office work in Field Ops. Lucy works in Datacom only. '
            'Angy can switch between True Sense and Datacom. Open Help at the top of the screen, or open More and '
            'tap Guide, whenever you need these steps.</p>'
            '<nav class="fo-guide-toc" aria-label="Guide sections">%s</nav>'
            '%s</div>'
            % (toc, ''.join(section_html(s) for s in SECTIONS))
        )
        return fo.ops_page('Guide', body, back='/more')

    fo.guide_sections = SECTIONS
    fo.guide_image_ready = image_ready
