"""Office how-to guide at /help/guide. Subs keep the simple /help page."""
import os, tempfile, unittest, shutil, sys, re

TMP = tempfile.mkdtemp(prefix='fo-guide-test-')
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
import fieldops_guide as guide


class GuideTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.c = fo.app.test_client()

    def login(self, name='Roland', pw='TestPass1234'):
        r = self.c.post('/login', data={'name': name, 'password': pw}, follow_redirects=False)
        self.assertIn(r.status_code, (302, 303), name)

    def add_user(self, name, role, pw='GuideUser9!xx'):
        self.login()
        r = self.c.post('/users', data={'name': name, 'role': role, 'password': pw}, follow_redirects=True)
        self.assertIn('User added', r.get_data(as_text=True), r.get_data(as_text=True)[:400])
        self.c.get('/logout')
        return name, pw

    def test_office_sees_guide_from_help_button_and_more(self):
        self.login()
        home = self.c.get('/').get_data(as_text=True)
        self.assertIn('href="/help/guide"', home)
        self.assertIn('fo-help-btn', home)
        self.assertIn('>Help</span>', home)
        more = self.c.get('/more').get_data(as_text=True)
        self.assertIn('href="/help/guide"', more)
        self.assertIn('Guide', more)
        r = self.c.get('/help/guide')
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('fo-help-btn', html)
        self.assertRegex(html, r'href="/help/guide"[^>]*(class="[^"]*\bon\b|aria-current="page")')
        self.assertNotIn('\u2014', html)
        self.assertNotIn('\u2013', html)
        for sec in guide.SECTIONS:
            self.assertIn('id="%s"' % sec['id'], html)
            self.assertIn(fo.h(sec['title']), html)
            self.assertTrue(3 <= len(sec['steps']) <= 6, sec['id'])
            if guide.image_ready(sec.get('image') or ''):
                self.assertIn('/static/guide/%s' % sec['image'], html)
            elif sec.get('image') or sec.get('shot'):
                self.assertIn('Screenshot coming', html)
                self.assertIn('static/guide/%s' % sec['image'], html)
            else:
                self.assertNotIn('/static/guide/quote-ready', html)
        self.assertNotIn('Screenshot coming', html)
        # no real client names from leftover live shots
        for banned in ('Hartley Dental', 'Park Towers', 'Interra', 'All Star', 'Westchase'):
            self.assertNotIn(banned, html)
        # existing /help request inbox still works for office
        help_page = self.c.get('/help')
        self.assertEqual(help_page.status_code, 200)
        self.assertIn('Need help', help_page.get_data(as_text=True))

    def test_estimator_can_open_guide_and_sub_cannot(self):
        name, pw = self.add_user('Guide Estimator', 'estimator')
        self.login(name, pw)
        r = self.c.get('/help/guide')
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:300])
        self.assertIn('Sign in and change your password', r.get_data(as_text=True))
        more = self.c.get('/more').get_data(as_text=True)
        self.assertIn('href="/help/guide"', more)
        self.assertIn('Guide', more)
        home = self.c.get('/').get_data(as_text=True)
        self.assertIn('fo-help-btn', home)
        self.c.get('/logout')
        self.login('Woody Rodriguez', 'TestPass1234')
        r = self.c.get('/help/guide', follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))
        self.assertTrue((r.headers.get('Location') or '').endswith('/help'))
        help_page = self.c.get('/help')
        self.assertEqual(help_page.status_code, 200)
        html = help_page.get_data(as_text=True)
        self.assertIn('Need help', html)
        self.assertNotIn('href="/help/guide"', html)
        self.assertNotIn('href="/help/guide"', html)
        self.assertNotIn('Import leads', html)
        home = self.c.get('/').get_data(as_text=True)
        self.assertNotIn('href="/help/guide"', home)
        self.assertNotIn('href="/help/guide"', home)

    def test_twelve_sections_and_reused_shots_exist(self):
        self.assertEqual(len(guide.SECTIONS), 12)
        ready = [s['image'] for s in guide.SECTIONS if guide.image_ready(s.get('image') or '')]
        pending = [s['image'] for s in guide.SECTIONS if (s.get('image') or s.get('shot')) and not guide.image_ready(s.get('image') or '')]
        quote = next(s for s in guide.SECTIONS if s['id'] == 'quote-ready')
        self.assertFalse(quote.get('image'))
        self.assertFalse(quote.get('shot'))
        self.assertEqual(pending, [])
        self.assertEqual(set(ready), {
            'sign-in-desktop.png',
            'switch-companies-desktop.png',
            'today-desktop.png',
            'customers-sites-desktop.png',
            'leads-import-desktop.png',
            'sales-desktop.png',
            'schedule-desktop.png',
            'floor-plans-desktop.png',
            'orders-desktop.png',
            'tickets-desktop.png',
            'phone-tabs-office.png',
        })


if __name__ == '__main__':
    unittest.main()
