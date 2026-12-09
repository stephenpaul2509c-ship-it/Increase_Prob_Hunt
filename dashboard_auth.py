"""Owner authentication and request guards for the dashboard HTTP handler."""
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import threading
import time
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

COOKIE = "job_hunter_session"
MAX_BODY = 1024 * 1024
ACTION_LOCK = threading.Lock()


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f"scrypt${salt}${digest}"


def verify_password(password, encoded):
    try:
        algorithm, salt, expected = encoded.split("$")
        if algorithm != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def safe_next(value):
    return value if value.startswith("/") and not value.startswith("//") and "\\" not in value and not any(ord(c) < 32 for c in value) else "/"


class AuthStore:
    def __init__(self):
        config = {}
        config_path = Path(__file__).with_name(".dashboard_auth.json")
        if config_path.exists():
            config = json.loads(config_path.read_text(encoding="utf-8"))
        self.username = os.getenv("DASHBOARD_ADMIN_USERNAME") or config.get("username", "")
        self.password_hash = os.getenv("DASHBOARD_PASSWORD_HASH") or config.get("password_hash", "")
        if not self.username or not self.password_hash:
            raise RuntimeError("Dashboard login is not configured. Set DASHBOARD_ADMIN_USERNAME and DASHBOARD_PASSWORD_HASH.")
        self.secure = bool(os.getenv("RENDER")) or os.getenv("DASHBOARD_COOKIE_SECURE", "false").lower() == "true"
        self.origin = os.getenv("DASHBOARD_PUBLIC_ORIGIN", "").rstrip("/")
        self.bot_token = os.getenv("DASHBOARD_BOT_SYNC_TOKEN", "")
        if self.origin.startswith("https://"):
            self.secure = True
        self.sessions = {}
        self.failures = []
        self.lock = threading.Lock()

    def create_session(self):
        with self.lock:
            now = time.time()
            self.sessions = {k: v for k, v in self.sessions.items() if v["expires"] > now}
            token = secrets.token_urlsafe(32)
            self.sessions[token] = {"csrf": secrets.token_urlsafe(32), "expires": now + 8 * 3600, "actions": {}}
            return token

    def login(self, username, password):
        # Global owner-account limit also works behind a proxy without trusting forwarded IPs.
        with self.lock:
            now = time.time()
            self.failures = [t for t in self.failures if now - t < 900]
            if len(self.failures) >= 5:
                return "limited"
            valid = verify_password(password, self.password_hash)
            if not hmac.compare_digest(username, self.username) or not valid:
                self.failures.append(now)
                return "invalid"
            self.failures.clear()
            return "ok"


def page(title, content):
    return ("<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title><style>body{{font:16px system-ui;background:#0b1220;color:#e2e8f0;max-width:480px;margin:8vh auto;padding:24px}}"
            "input,button{box-sizing:border-box;width:100%;padding:12px;margin:8px 0;border-radius:8px}button{background:#6366f1;color:white;border:0;cursor:pointer}a{color:#a5b4fc}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style></head>"
            f"<body><h1>{html.escape(title)}</h1>{content}</body></html>")


class AuthenticatedDashboardMixin:
    auth = None

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, fmt, *args):
        # Query strings may contain private outreach text and action identifiers.
        super().log_message("%s %s", self.command, urlsplit(self.path).path)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        # Native form POSTs need their same-origin Origin header preserved.
        # no-referrer can turn it into "null", blocking legitimate logins.
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        super().end_headers()

    def reply(self, status, content, content_type="text/html; charset=utf-8", headers=None):
        raw = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def redirect(self, location, cookie=None):
        headers = {"Location": location}
        if cookie:
            headers["Set-Cookie"] = cookie
        self.reply(303, "", headers=headers)

    def cookie(self, token, age=28800):
        return f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={age}" + ("; Secure" if self.auth.secure else "")

    def session(self):
        try:
            cookies = SimpleCookie(self.headers.get("Cookie", ""))
            token = cookies[COOKIE].value if COOKIE in cookies else ""
        except Exception:
            token = ""
        with self.auth.lock:
            session = self.auth.sessions.get(token)
            if session and session["expires"] > time.time():
                self.session_token = token
                return session
        return None

    def require_session(self):
        session = self.session()
        if not session:
            if self.command in ("GET", "HEAD"):
                self.redirect("/login?" + urlencode({"next": safe_next(self.path)}))
            else:
                self.reply(401, '{"error":"Login required"}', "application/json")
        return session

    def body(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > MAX_BODY or self.headers.get("Transfer-Encoding"):
                raise ValueError()
        except ValueError:
            self.close_connection = True
            self.reply(413, "Request too large or invalid length")
            return None
        return self.rfile.read(length)

    def same_origin(self):
        origin = self.headers.get("Origin")
        expected = self.auth.origin or (("https" if self.auth.secure else "http") + "://" + self.headers.get("Host", ""))
        return not origin or origin == expected

    def do_OPTIONS(self):
        self.reply(403, "Cross-origin access is disabled")

    def do_HEAD(self):
        if self.require_session():
            self.reply(405, "Use GET")

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/favicon.ico":
            # Browsers request this independently of the visible page. Never
            # redirect it to /login and overwrite the visible form's cookie.
            self.reply(204, "", "image/x-icon")
            return
        if parsed.path == "/login":
            target = safe_next(parse_qs(parsed.query).get("next", ["/"])[0])
            try:
                nonce = SimpleCookie(self.headers.get("Cookie", ""))["login_nonce"].value
            except Exception:
                nonce = ""
            # Reuse the browser's nonce across tabs; expired cookies are absent
            # and receive a fresh nonce. CSRF and origin checks still apply.
            if not re.fullmatch(r"[A-Za-z0-9_-]{43}", nonce):
                nonce = secrets.token_urlsafe(32)
            form = ("<form method='post' action='/login'><label>Username<input name='username' autocomplete='username' required></label>"
                    "<label>Password<input type='password' name='password' autocomplete='current-password' required maxlength='256'></label>"
                    f"<input type='hidden' name='next' value='{html.escape(target, quote=True)}'>"
                    f"<input type='hidden' name='nonce' value='{nonce}'><button>Sign in</button></form>")
            cookie = f"login_nonce={nonce}; Path=/; HttpOnly; SameSite=Strict; Max-Age=600" + ("; Secure" if self.auth.secure else "")
            self.reply(200, page("Admin login", form), headers={"Set-Cookie": cookie})
            return
        session = self.require_session()
        if not session:
            return
        if parsed.path == "/api/session":
            self.reply(200, json.dumps({"username": self.auth.username, "csrf": session["csrf"]}), "application/json")
            return
        action = parsed.path in ("/api/send-email", "/api/quick-applied") or (parsed.path in ("/reject", "/api/quick-reject") and parse_qs(parsed.query).get("reason"))
        if action:
            key = secrets.token_urlsafe(24)
            with self.auth.lock:
                now = time.time()
                session["actions"] = {k: v for k, v in session["actions"].items() if v[1] > now}
                if len(session["actions"]) >= 20:
                    session["actions"].pop(next(iter(session["actions"])))
                session["actions"][key] = (self.path, now + 600)
            fields = parse_qs(parsed.query)
            preview = "\n".join(f"{k}: {v[0]}" for k, v in fields.items() if k in ("email", "title", "comp", "pitch", "reason"))
            title = "Confirm email application" if parsed.path == "/api/send-email" else "Confirm job update"
            self.reply(200, page(title, f"<pre>{html.escape(preview)}</pre><form method='post' action='/auth/action'><input type='hidden' name='action' value='{key}'><input type='hidden' name='csrf' value='{session['csrf']}'><button>Confirm</button></form><a href='/'>Cancel</a>"))
            return
        self.handle_dashboard_get()

    def do_POST(self):
        path = urlsplit(self.path).path
        bearer = self.headers.get("Authorization", "")
        if path == "/api/reject-job" and self.auth.bot_token and hmac.compare_digest(bearer, "Bearer " + self.auth.bot_token):
            raw = self.body()
            if raw is not None:
                self.rfile = io.BytesIO(raw)
                self.handle_dashboard_post()
            return
        if not self.same_origin():
            self.reply(403, "Origin rejected")
            return
        if path == "/login":
            raw = self.body()
            if raw is None:
                return
            form = parse_qs(raw.decode("utf-8", errors="replace"))
            try:
                nonce = SimpleCookie(self.headers.get("Cookie", ""))["login_nonce"].value
            except Exception:
                nonce = ""
            if not nonce or not hmac.compare_digest(nonce, form.get("nonce", [""])[0]):
                self.reply(403, page("Sign in again", "<p>The login form expired or its cookie is unavailable. Open a fresh login form and make sure cookies are allowed for this site.</p><a href='/login'>Return to login</a>"))
                return
            result = self.auth.login(form.get("username", [""])[0], form.get("password", [""])[0][:256])
            if result != "ok":
                self.reply(429 if result == "limited" else 401, page("Login failed", "<p>Too many attempts. Try again in 15 minutes.</p>" if result == "limited" else "<p>Invalid username or password.</p><a href='/login'>Try again</a>"))
                return
            if self.session():
                with self.auth.lock:
                    self.auth.sessions.pop(self.session_token, None)
            self.redirect(safe_next(form.get("next", ["/"])[0]), self.cookie(self.auth.create_session()))
            return
        session = self.require_session()
        if not session:
            return
        raw = self.body()
        if raw is None:
            return
        form = parse_qs(raw.decode("utf-8", errors="replace")) if "application/x-www-form-urlencoded" in self.headers.get("Content-Type", "") else {}
        csrf = self.headers.get("X-CSRF-Token", "") or form.get("csrf", [""])[0]
        if not hmac.compare_digest(csrf, session["csrf"]):
            self.reply(403, '{"error":"Invalid CSRF token"}', "application/json")
            return
        if path == "/logout":
            with self.auth.lock:
                self.auth.sessions.pop(self.session_token, None)
            self.redirect("/login", self.cookie("", 0))
            return
        if path == "/auth/action":
            with self.auth.lock:
                action = session["actions"].pop(form.get("action", [""])[0], None)
            if not action or action[1] < time.time():
                self.reply(409, "Confirmation expired or already used. Return to the dashboard.")
                return
            self.path = action[0]
            with ACTION_LOCK:
                self.handle_dashboard_get()
            return
        self.rfile = io.BytesIO(raw)
        self.handle_dashboard_post()
