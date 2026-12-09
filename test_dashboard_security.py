"""Offline HTTP regressions: no SMTP, Telegram, scrapers, or Git mutations."""
import http.client
import json
import re
import threading
import unittest
import tempfile
from pathlib import Path
from storage import Repository
from unittest.mock import patch
from urllib.parse import urlencode

import dashboard_server as dashboard
from dashboard_auth import AuthStore, hash_password, verify_password, safe_next


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict('os.environ', {
            'DATABASE_URL': '', 'JOB_HUNTER_DB': str(Path(self.temp.name) / 'test.sqlite3'),
            'DASHBOARD_ADMIN_USERNAME': 'owner',
            'DASHBOARD_PASSWORD_HASH': hash_password('test-password'),
            'DASHBOARD_COOKIE_SECURE': 'false', 'RENDER': '',
            'DASHBOARD_PUBLIC_ORIGIN': '', 'DASHBOARD_BOT_SYNC_TOKEN': 'test-service-token',
        })
        self.env.start()
        dashboard.DashboardHandler.auth = AuthStore()
        self.server = dashboard.ThreadedHTTPServer(('127.0.0.1', 0), dashboard.DashboardHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.cookie = ''

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.env.stop()
        self.temp.cleanup()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        h = dict(headers or {})
        if self.cookie:
            h.setdefault('Cookie', self.cookie)
        conn.request(method, path, body=body, headers=h)
        response = conn.getresponse()
        result = (response.status, dict(response.getheaders()), response.read().decode())
        conn.close()
        return result

    def login(self, password='test-password'):
        status, headers, body = self.request('GET', '/login?next=%2Fresume-builder.html')
        nonce = re.search("name='nonce' value='([^']+)'", body).group(1)
        self.cookie = headers['Set-Cookie'].split(';')[0]
        result = self.request('POST', '/login', urlencode({'username':'owner','password':password,'nonce':nonce,'next':'/resume-builder.html'}), {'Content-Type':'application/x-www-form-urlencoded'})
        if result[0] == 303:
            self.cookie = result[1]['Set-Cookie'].split(';')[0]
        return result

    def csrf(self):
        return json.loads(self.request('GET', '/api/session')[2])['csrf']

    def test_background_icon_and_second_tab_preserve_login_form(self):
        _, headers, body = self.request('GET', '/login')
        original_nonce = re.search("name='nonce' value='([^']+)'", body).group(1)
        self.cookie = headers['Set-Cookie'].split(';')[0]
        status, headers, _ = self.request('GET', '/favicon.ico')
        self.assertEqual(status, 204)
        self.assertNotIn('Location', headers)
        self.assertNotIn('Set-Cookie', headers)
        _, headers, second_form = self.request('GET', '/login?next=%2Fresume-builder.html')
        self.cookie = headers['Set-Cookie'].split(';')[0]
        self.assertIn(original_nonce, second_form)
        result = self.request('POST', '/login', urlencode({
            'username':'owner', 'password':'test-password', 'nonce':original_nonce,
        }), {'Content-Type':'application/x-www-form-urlencoded'})
        self.assertEqual(result[0], 303)
        self.assertIn('job_hunter_session=', result[1]['Set-Cookie'])

    def test_missing_or_mismatched_login_cookie_remains_rejected(self):
        for cookie in ('', 'login_nonce=' + 'a' * 43):
            self.cookie = cookie
            status, _, _ = self.request('POST', '/login', urlencode({
                'username':'owner', 'password':'test-password', 'nonce':'b' * 43,
            }), {'Content-Type':'application/x-www-form-urlencoded'})
            self.assertEqual(status, 403)

    def test_all_private_entrypoints_require_login(self):
        for path in ('/', '/index.html', '/resume-builder.html', '/api/data', '/api/export', '/api/resume/base', '/api/send-email?email=hr@acme.test'):
            self.assertEqual(self.request('GET', path)[0], 303, path)
        self.assertEqual(self.request('HEAD', '/index.html')[0], 303)
        self.assertEqual(self.request('POST', '/api/track', '{}')[0], 401)

    def test_login_cookie_csrf_logout_and_expiration(self):
        status, headers, _ = self.login()
        self.assertEqual(status, 303)
        self.assertEqual(headers['Location'], '/resume-builder.html')
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertIn('SameSite=Lax', headers['Set-Cookie'])
        csrf = self.csrf()
        self.assertEqual(self.request('POST', '/api/track', '{}')[0], 403)
        self.assertEqual(self.request('POST', '/logout', headers={'X-CSRF-Token':csrf,'Origin':'https://evil.test'})[0], 403)
        self.assertEqual(self.request('POST', '/logout', headers={'X-CSRF-Token':csrf})[0], 303)
        self.assertEqual(self.request('GET', '/api/data')[0], 303)
        self.login()
        for session in dashboard.DashboardHandler.auth.sessions.values():
            session['expires'] = 0
        self.assertEqual(self.request('GET', '/api/data')[0], 303)

    def test_rate_limit_and_password_storage(self):
        for _ in range(5):
            self.assertEqual(self.login('wrong')[0], 401)
        self.assertEqual(self.login()[0], 429)
        encoded = hash_password('example')
        self.assertTrue(verify_password('example', encoded))
        self.assertFalse(verify_password('wrong', encoded))
        self.assertEqual(safe_next('//evil.test'), '/')
        self.assertEqual(safe_next('/\\evil.test'), '/')

    def test_get_email_is_read_only_and_confirmation_is_single_use(self):
        self.login()
        Repository().mutate(lambda h:h['shown_jobs'].update({'test-job':{'title':'Engineer','company':'Acme'}}))
        with patch('email_sender.send_application_email',return_value=(True,'Success')) as send:
            url = '/api/send-email?' + urlencode({'id':'test-job','email':'recruiter@acme.test','title':'Engineer','comp':'Acme','pitch':'Hello'})
            status, _, body = self.request('GET', url)
            self.assertEqual(status, 200)
            send.assert_not_called()
            key = re.search("name='action' value='([^']+)'",body).group(1)
            payload = urlencode({'action':key,'csrf':self.csrf()})
            headers = {'Content-Type':'application/x-www-form-urlencoded'}
            self.assertEqual(self.request('POST','/auth/action',payload,headers)[0],200)
            self.assertEqual(send.call_count,1)
            self.assertEqual(self.request('POST','/auth/action',payload,headers)[0],409)
            _, _, body = self.request('GET',url)
            key = re.search("name='action' value='([^']+)'",body).group(1)
            self.assertEqual(self.request('POST','/auth/action',urlencode({'action':key,'csrf':self.csrf()}),headers)[0],409)
            self.assertEqual(send.call_count,1)

    def test_service_token_is_limited_to_rejection(self):
        headers = {'Authorization':'Bearer test-service-token','Content-Type':'application/json'}
        self.assertEqual(self.request('POST','/api/sync','{}',headers)[0],401)
        with patch.object(dashboard.DashboardHandler,'handle_dashboard_post',lambda handler:handler.reply(200,'ok')):
            self.assertEqual(self.request('POST','/api/reject-job','{}',headers)[0],200)

    def test_secure_cookie_and_no_cors(self):
        dashboard.DashboardHandler.auth.secure = True
        self.assertIn('Secure',self.request('GET','/login')[1]['Set-Cookie'])
        status, headers, _ = self.request('OPTIONS','/api/data')
        self.assertEqual(status,403)
        self.assertNotIn('Access-Control-Allow-Origin',headers)

    def test_form_origin_policy_and_rejected_origins(self):
        _, headers, _ = self.request('GET', '/login')
        self.assertEqual(headers['Referrer-Policy'], 'same-origin')
        for origin in ('null', 'https://evil.test'):
            self.assertEqual(self.request('POST', '/login', '', {'Origin': origin})[0], 403)
        origin = f'http://127.0.0.1:{self.server.server_port}'
        # A same-origin request passes the origin check and reaches nonce validation.
        status, _, body = self.request('POST', '/login', '', {'Origin': origin})
        self.assertEqual(status, 403)
        self.assertIn('Sign in again', body)

    def test_authenticated_pages_static_files_and_form_csrf(self):
        self.login()
        for path in ('/', '/resume-builder.html', '/auth.js', '/api/resume/base'):
            self.assertEqual(self.request('GET',path)[0],200,path)
        status, _, body = self.request('GET','/reject?title=%3Cscript%3Ealert(1)%3C%2Fscript%3E')
        self.assertEqual(status,200)
        self.assertNotIn('<script>alert(1)</script>',body)
        self.assertIn('/auth.js',body)
        with patch.object(dashboard.DashboardHandler,'handle_dashboard_post',lambda handler:handler.reply(200,'ok')):
            self.assertEqual(self.request('POST','/api/reject-job',urlencode({'csrf':self.csrf()}),{'Content-Type':'application/x-www-form-urlencoded'})[0],200)

    def test_get_status_and_rejection_links_do_not_mutate(self):
        self.login()
        with patch.object(dashboard,'save_history_raw') as save:
            for path in ('/api/quick-applied?id=x','/api/quick-reject?id=x&reason=no','/reject?id=x&reason=no'):
                self.assertEqual(self.request('GET',path)[0],200)
            save.assert_not_called()

    def test_refresh_never_invokes_git(self):
        with patch('subprocess.run') as run:
            success, _ = dashboard.safe_git_pull_rebase()
            self.assertTrue(success)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
