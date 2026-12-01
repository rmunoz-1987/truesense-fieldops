"""Static asset URLs include a per-file v= token so deploys do not need Ctrl+F5."""
import os, tempfile, unittest, shutil, sys, re, hashlib
from flask import url_for

TMP = tempfile.mkdtemp(prefix='fo-static-test-')
os.environ['DATA_DIR'] = TMP
os.environ['DB_PATH'] = os.path.join(TMP, 'fieldops.db')
os.environ['UPLOAD_FOLDER'] = os.path.join(TMP, 'uploads')
os.environ['ROLAND_PASSWORD'] = 'TestPass1234'
os.environ['OFFICE_NAMES'] = 'Roland'
os.environ['WOODY_RODRIGUEZ_PASSWORD'] = 'TestPass1234'
os.environ['SECRET_KEY'] = 'test-secret-local-only'
os.environ.pop('RENDER', None)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fieldops_app as fo


def file_hash(filename):
    path = os.path.join(fo.app.static_folder, filename)
    with open(path, 'rb') as f:
        return hashlib.md5(f.read()).hexdigest()[:10]


class StaticVersionTests(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        self.c = fo.app.test_client()

    def login(self):
        r = self.c.post('/login', data={'name': 'Roland', 'password': 'TestPass1234'}, follow_redirects=False)
        self.assertIn(r.status_code, (302, 303))

    def test_static_urls_carry_content_hash(self):
        js_hash = file_hash('quote-editor.js')
        css_hash = file_hash('quote-editor.css')
        self.assertNotEqual(js_hash, css_hash)
        self.assertEqual(fo.static_url('quote-editor.js'), '/static/quote-editor.js?v=%s' % js_hash)
        self.assertEqual(fo.static_url('quote-editor.css'), '/static/quote-editor.css?v=%s' % css_hash)
        with fo.app.test_request_context():
            self.assertEqual(url_for('static', filename='quote-editor.js'), '/static/quote-editor.js?v=%s' % js_hash)
            # caller-supplied v is left alone
            self.assertEqual(url_for('static', filename='quote-editor.js', v='keep'), '/static/quote-editor.js?v=keep')
        # already-versioned text is not double-stamped
        already = '/static/quote-editor.js?v=%s' % js_hash
        self.assertEqual(fo.version_static_urls(already), already)

    def test_rendered_pages_and_phone_shell_use_versioned_links(self):
        js_hash = file_hash('quote-editor.js')
        css_hash = file_hash('quote-editor.css')
        logo_hash = file_hash('logo.png')
        dc_hash = file_hash('datacom-logo.png')
        icon_hash = file_hash('icons/icon-192.png')

        self.login()
        home = self.c.get('/').get_data(as_text=True)
        self.assertIn('/static/logo.png?v=%s' % logo_hash, home)
        self.assertIn('/static/icons/icon-192.png?v=%s' % icon_hash, home)
        self.assertNotRegex(home, r'/static/logo\.png(?!\?v=)')
        self.assertNotIn('\u2014', home)

        editor = self.c.get('/quotes/new').get_data(as_text=True)
        self.assertIn('/static/quote-editor.css?v=%s' % css_hash, editor)
        self.assertIn('/static/quote-editor.js?v=%s' % js_hash, editor)
        self.assertNotRegex(editor, r'/static/quote-editor\.(css|js)(?!\?v=)')

        r = self.c.post('/org/switch', data={'org_id': 2, 'next': '/'}, follow_redirects=True)
        dc_home = r.get_data(as_text=True)
        self.assertIn('/static/datacom-logo.png?v=%s' % dc_hash, dc_home)
        self.assertNotRegex(dc_home, r'/static/datacom-logo\.png(?!\?v=)')

        man = self.c.get('/manifest.webmanifest')
        self.assertEqual(man.status_code, 200)
        self.assertEqual(man.headers.get('Cache-Control'), 'no-cache')
        body = man.get_data(as_text=True)
        self.assertIn('/static/icons/icon-192.png?v=%s' % icon_hash, body)
        self.assertIn('/static/icons/icon-512.png?v=', body)
        self.assertNotRegex(body, r'/static/icons/icon-192\.png(?!\?v=)')

        sw = self.c.get('/sw.js')
        self.assertEqual(sw.status_code, 200)
        self.assertEqual(sw.headers.get('Cache-Control'), 'no-cache')
        sw_js = sw.get_data(as_text=True)
        self.assertIn('/static/logo.png?v=%s' % logo_hash, sw_js)
        self.assertIn('/static/icons/icon-192.png?v=%s' % icon_hash, sw_js)
        self.assertIn("V='fo-v6-", sw_js)
        # network first, then cache, so a deploy is not stuck behind an old copy
        self.assertIn("fetch(r).then(res=>{if(res.ok)", sw_js)
        self.assertNotIn('caches.match(r).then(m=>m||fetch(r)', sw_js)

        offline = self.c.get('/offline').get_data(as_text=True)
        self.assertIn('/static/icons/icon-192.png?v=%s' % icon_hash, offline)

        ver = self.c.get('/static/quote-editor.js?v=%s' % js_hash)
        self.assertEqual(ver.status_code, 200)
        self.assertEqual(ver.headers.get('Cache-Control'), 'public, max-age=31536000, immutable')
        bare = self.c.get('/static/quote-editor.js')
        self.assertEqual(bare.status_code, 200)
        self.assertEqual(bare.headers.get('Cache-Control'), 'public, max-age=0, must-revalidate')
        ver.close(); bare.close()
        self.c.get('/logout')


if __name__ == '__main__':
    unittest.main(verbosity=2)
