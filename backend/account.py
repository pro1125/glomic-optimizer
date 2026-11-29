"""Optional online account for glomicoptimizer.netlify.app (register with an emailed code, sign in, sign out).

Privacy/safety rules:
  * The app works fully without an account; nothing here runs unless the user uses the Login page.
  * HTTPS only, one fixed host. The frontend can never choose the URL.
  * Passwords and codes are sent once and never stored or logged. The session token is protected with
    Windows DPAPI / the macOS Keychain (secure_store) and never reaches the log or the UI.
  * The email itself is sent by the website's server (Gmail credentials live only there, never in this app).
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import secure_store
from .results import result

API_BASE = "https://glomicoptimizer.netlify.app/api"
MAX_RESPONSE = 64 * 1024
TIMEOUT = 15
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
USER_RE = re.compile(r"^[A-Za-z0-9_]{3,20}$")
CODE_RE = re.compile(r"^\d{6}$")

# Friendly text for the error codes the website returns; unknown codes fall back to the server message.
FRIENDLY = {
    "invalid_code": "That code is not correct.",
    "code_expired": "That code has expired. Request a new one.",
    "too_many_attempts": "Too many wrong attempts. Request a new code.",
    "invalid_credentials": "Email or password is not correct.",
    "rate_limited": "Too many tries. Please wait a minute and try again.",
    "not_verified": "This email is not verified yet. Create the account again to get a new code.",
}


def _api_base() -> str:
    base = API_BASE
    override = os.environ.get("GLOMIC_API_BASE", "")
    if override:  # development only: loopback hosts may use http
        u = urlparse(override)
        if u.hostname in ("localhost", "127.0.0.1") and u.scheme in ("http", "https"):
            base = override.rstrip("/")
    return base


def default_transport(method, path, body=None, token=None):
    """-> (http_status, parsed_json_or_None). Raises OSError on network failure."""
    url = _api_base() + path
    if not url.startswith("https://") and not url.startswith("http://localhost") and not url.startswith("http://127.0.0.1"):
        raise OSError("Insecure address refused.")
    headers = {"Accept": "application/json", "User-Agent": "GlomicGameOptimizer/2.0", "X-Glomic-Client": "app"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # nosec - fixed https host, default TLS verification
            raw, status = r.read(MAX_RESPONSE + 1), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(MAX_RESPONSE + 1), e.code
    if len(raw) > MAX_RESPONSE:
        raise OSError("Response too large.")
    try:
        return status, json.loads(raw.decode("utf-8") or "null")
    except ValueError:
        return status, None


class Account:
    def __init__(self, data_dir, transport=None, log=None):
        self._path = os.path.join(str(data_dir), "session.bin")
        self._t = transport or default_transport
        self._log = log
        self._lock = threading.Lock()
        self._token = None
        self._user = None
        self._load()

    # ---- session persistence (DPAPI-protected, best effort) --------------------------------
    def _load(self):
        raw = secure_store.load(self._path)
        if raw is None:
            return
        try:
            d = json.loads(raw.decode("utf-8"))
            if isinstance(d.get("token"), str) and isinstance(d.get("user"), dict):
                self._token, self._user = d["token"], self._safe_user(d["user"])
        except ValueError:
            pass

    def _save(self):
        if not self._token:
            secure_store.remove(self._path)
            return
        secure_store.save(self._path, json.dumps({"token": self._token, "user": self._user}).encode("utf-8"))

    @staticmethod
    def _safe_user(u):
        return {"id": str(u.get("id", ""))[:64], "email": str(u.get("email", ""))[:254], "username": str(u.get("username", ""))[:20]}

    def _note(self, msg, status="success"):
        if self._log:
            try:
                self._log.record("account", msg, status)  # never includes email, password, code or token
            except Exception:
                pass

    # ---- calls ---------------------------------------------------------------------------------
    def _call(self, method, path, body=None, auth=False):
        try:
            code, data = self._t(method, path, body, self._token if auth else None)
        except OSError:
            return None, result("failed", "Can't reach the Glomic server. Check your internet connection and try again.", offline=True)
        if not isinstance(data, dict):
            if code == 404:
                msg = "The account service is not live on the Glomic website yet (HTTP 404). Nothing was sent. Try again later."
            elif code >= 500:
                msg = f"The Glomic server had a problem (HTTP {code}). Please try again later."
            else:
                msg = f"The Glomic server sent an unexpected reply (HTTP {code}). Please try again later."
            return None, result("failed", msg, http_status=code)
        if code >= 400 or not data.get("ok"):
            err = data.get("error") if isinstance(data.get("error"), dict) else {}
            ecode = str(err.get("code", ""))[:40]
            msg = FRIENDLY.get(ecode) or str(err.get("message", "The request was not accepted."))[:200]
            return None, result("failed", msg, error_code=ecode)
        return data, None

    def status(self, check=False):
        with self._lock:
            if self._token and check:
                data, err = self._call("GET", "/auth/me", auth=True)
                if data and isinstance(data.get("user"), dict):
                    self._user = self._safe_user(data["user"])
                    self._save()
                elif err and not err.get("offline") and err.get("error_code") in ("invalid_token", "session_expired", "invalid_credentials"):
                    self._token = self._user = None
                    self._save()
            return {"logged_in": bool(self._token), "user": self._user, "persisted": secure_store.available()}

    def register(self, email, username, password):
        email, username = self._email(email), self._username(username)
        self._password(password)
        with self._lock:
            data, err = self._call("POST", "/auth/register", {"email": email, "username": username, "password": password})
        if err:
            self._note("Account registration", "failed")
            return err
        self._note("Account registration started")
        return result("success", "If this address can be registered, a 6-digit code was just emailed to it.", resend_after=int(data.get("resend_after", 60)))

    def verify(self, email, code):
        email = self._email(email)
        if not isinstance(code, str) or not CODE_RE.match(code.strip()):
            raise ValueError("The code is 6 digits.")
        with self._lock:
            data, err = self._call("POST", "/auth/verify", {"email": email, "code": code.strip()})
            if err:
                self._note("Account verification", "failed")
                return err
            return self._finish(data, "Account created and signed in.")

    def resend(self, email):
        email = self._email(email)
        with self._lock:
            data, err = self._call("POST", "/auth/resend", {"email": email})
        if err:
            return err
        return result("success", "If a code can be sent to this address, a new one is on its way.", resend_after=int(data.get("resend_after", 60)))

    def login(self, email, password):
        email = self._email(email)
        if not isinstance(password, str) or not 1 <= len(password) <= 128:
            raise ValueError("Enter your password.")
        with self._lock:
            data, err = self._call("POST", "/auth/login", {"email": email, "password": password})
            if err:
                self._note("Account sign-in", "failed")
                return err
            return self._finish(data, "Signed in.")

    def logout(self):
        with self._lock:
            if self._token:
                self._call("POST", "/auth/logout", auth=True)  # best effort; local sign-out always happens
            self._token = self._user = None
            self._save()
        self._note("Account sign-out")
        return result("success", "Signed out.")

    def _finish(self, data, msg):
        tok, user = data.get("token"), data.get("user")
        if not isinstance(tok, str) or not 20 <= len(tok) <= 4096 or not isinstance(user, dict):
            return result("failed", "The Glomic server sent an unexpected reply. Please try again later.")
        self._token, self._user = tok, self._safe_user(user)
        self._save()
        self._note(msg)
        return result("success", msg, account=self.status_local())

    def status_local(self):
        return {"logged_in": bool(self._token), "user": self._user, "persisted": secure_store.available()}

    # ---- validation (client-side convenience; the server validates again) ---------------------
    @staticmethod
    def _email(e):
        if not isinstance(e, str) or not EMAIL_RE.match(e.strip()):
            raise ValueError("Enter a valid email address.")
        return e.strip().lower()

    @staticmethod
    def _username(u):
        if not isinstance(u, str) or not USER_RE.match(u.strip()):
            raise ValueError("Username: 3-20 letters, numbers or underscores.")
        return u.strip()

    @staticmethod
    def _password(p):
        if not isinstance(p, str) or not 8 <= len(p) <= 128:
            raise ValueError("Password must be 8-128 characters.")
        return p
