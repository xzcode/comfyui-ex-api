"""Global API accounts and official local Sign in with ChatGPT (SIWC).
Run this file with the same interpreter/OS user as ComfyUI to manage accounts.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import requests
from filelock import FileLock

ROOT = Path.home() / ".config" / "comfyui-ex-api"
LEGACY_CONFIG = Path(__file__).with_name("config.local.json")
ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
AUTHORIZE = ISSUER + "/api/accounts/authorize"
TOKEN = ISSUER + "/api/accounts/oauth/token"
JWKS = ISSUER + "/.well-known/jwks.json"
DISCOVERY = ISSUER + "/.well-known/openid-configuration"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPES = {"resource.invoke", "chatgpt.tokens.use.direct"}


class AuthError(RuntimeError):
    pass


class Bearer(requests.auth.AuthBase):
    def __init__(self, token):
        self.token = token

    def __call__(self, request):
        request.headers["Authorization"] = "Bearer " + self.token
        return request


def _plain(request):
    # Explicit auth disables implicit netrc credentials.
    return request


def _root():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    if ROOT.is_symlink() or not ROOT.is_dir():
        raise AuthError("EX API: invalid credential directory")
    if os.name == "posix":
        if ROOT.stat().st_uid != os.getuid():
            raise AuthError("EX API: credential directory owner mismatch")
        ROOT.chmod(0o700)
    return ROOT


def _read(path, default=None):
    if path.is_symlink():
        raise AuthError("EX API: credential symlinks are not supported")
    try:
        if not path.exists():
            return default
        if os.name == "posix":
            if path.stat().st_uid != os.getuid():
                raise AuthError("EX API: credential file owner mismatch")
            path.chmod(0o600)
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError()
        return data
    except (OSError, ValueError):
        raise AuthError("EX API: invalid local configuration") from None


def _write(path, value):
    _root()
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".credentials-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if os.name == "posix":
                os.fchmod(f.fileno(), 0o600)
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        if os.name == "posix":
            d = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(d)
            finally:
                os.close(d)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def _name(account):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", account):
        raise AuthError("EX API: invalid account alias")
    return account


def _path(account):
    return _root() / ("chatgpt-" + _name(account) + ".json")


def _lock(path):
    return FileLock(str(path) + ".lock", timeout=30)


def _host_id():
    path = _root() / "host.json"
    with _lock(path):
        data = _read(path)
        if data is None:
            data = {"host_id": "urn:uuid:" + str(uuid.uuid4())}
            _write(path, data)
        return data["host_id"]


def _timeout(cfg):
    try:
        value = float(cfg.get("timeout_seconds", 600))
        if not 0 < value < float("inf"):
            raise ValueError()
        return value
    except (TypeError, ValueError):
        raise AuthError("EX API: invalid timeout_seconds") from None


def api_credentials(account="default"):
    account = _name(account)
    global_config = _read(_root() / "api-accounts.json", {})
    profiles = global_config.get("accounts", {})
    if not isinstance(profiles, dict):
        raise AuthError("EX API: invalid API accounts configuration")
    if account == "default":
        legacy = _read(LEGACY_CONFIG, {})
        cfg = {**legacy, **profiles.get("default", {})}
        key = os.getenv("EX_OPENAI_API_KEY") or cfg.get("api_key") or os.getenv("OPENAI_API_KEY") or ""
        base = os.getenv("EX_OPENAI_BASE_URL") or cfg.get("base_url") or os.getenv("OPENAI_BASE_URL") or RESOURCE
    else:
        cfg = profiles.get(account)
        if not isinstance(cfg, dict):
            raise AuthError("EX API: API account not configured: " + account)
        key = cfg.get("api_key") or ""
        base = cfg.get("base_url") or RESOURCE
    if not isinstance(key, str) or not isinstance(base, str):
        raise AuthError("EX API: invalid API account")
    key, base = key.strip(), base.rstrip("/")
    url = urlsplit(base)
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or (url.scheme != "https" and not (
                url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1", "::1"}
            ))):
        raise AuthError("EX API: base URL must be HTTPS or HTTP loopback, without credentials or query")
    if not key:
        raise AuthError("EX API: configure API key for " + account)
    return key, base, _timeout(cfg)


def _json_request(method, url, **kwargs):
    try:
        with requests.request(method, url, timeout=(15, 45), allow_redirects=False, **kwargs) as r:
            try:
                body = r.json()
            except ValueError:
                body = {}
            if not 200 <= r.status_code < 300:
                error = body.get("error") if isinstance(body, dict) else None
                code = error.get("code") if isinstance(error, dict) else error
                if not isinstance(code, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", code):
                    code = "unknown_error"
                raise AuthError(f"EX API: HTTP {r.status_code} ({code})")
            if not isinstance(body, dict):
                raise AuthError("EX API: unexpected authentication response")
            return body
    except requests.RequestException:
        raise AuthError("EX API: authentication network error; credentials retained") from None


def _exchange(params):
    return _json_request("POST", TOKEN, data=params, auth=_plain)


def _token_record(body, old=None):
    old = old or {}
    try:
        scopes = body.get("scope", " ".join(old.get("scopes", []))).split()
        if not PLAN_SCOPES.issubset(scopes) or "offline_access" not in scopes:
            raise AuthError("EX API: ChatGPT plan permission not granted")
        if body.get("token_type", "Bearer").lower() != "bearer":
            raise ValueError()
        expires_in = float(body["expires_in"])
        if not 0 < expires_in < float("inf"):
            raise ValueError()
        access, refresh = body["access_token"], body["refresh_token"]
        if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh:
            raise ValueError()
        return {**old, "access_token": access, "refresh_token": refresh,
                "id_token": body.get("id_token") or old.get("id_token"),
                "scopes": scopes, "expires_at": time.time() + expires_in}
    except (KeyError, ValueError, TypeError, AttributeError):
        raise AuthError("EX API: incomplete token response") from None


def _validate_identity(id_token, client, nonce):
    # Import lazily: existing API-only users need no JWT operations.
    import jwt
    try:
        signing_key = jwt.PyJWKClient(JWKS, timeout=20).get_signing_key_from_jwt(id_token)
        claims = jwt.decode(id_token, signing_key.key, algorithms=["RS256"],
                            issuer=ISSUER, audience=client,
                            options={"require": ["iss", "aud", "exp", "sub", "nonce"]})
        if not isinstance(claims["nonce"], str) or not hmac.compare_digest(claims["nonce"], nonce):
            raise ValueError()
        if claims.get("azp", client) != client:
            raise ValueError()
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            raise ValueError()
        return claims
    except Exception:
        raise AuthError("EX API: ID token validation failed") from None


def _b64url(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def login(account="default", reconsent=False):
    path = _path(account)
    host = _host_id()
    with _lock(path):
        old = _read(path, {})
        client = old.get("client_id", "dynamic_agent_client")
        state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
        result = {}

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass  # Do not log authorization codes.

            def do_GET(self):
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query, keep_blank_values=True)
                states = query.get("state", [])
                valid = (parsed.path == "/auth/callback" and len(states) == 1
                         and hmac.compare_digest(states[0], state))
                if valid and not result:
                    result.update({k: v[0] for k, v in query.items() if len(v) == 1})
                self.send_response(200 if valid else 400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(b"Authorization received. Return to EX API." if valid else b"Invalid callback.")

        with HTTPServer(("127.0.0.1", 0), Callback) as listener:
            listener.timeout = 1
            redirect = f"http://127.0.0.1:{listener.server_port}/auth/callback"
            params = dict(client_id=client, ext_agent_host_id=host, response_type="code",
                          redirect_uri=redirect, scope=SCOPES, resource=RESOURCE, state=state,
                          nonce=nonce, code_challenge_method="S256",
                          code_challenge=_b64url(hashlib.sha256(verifier.encode()).digest()))
            if client == "dynamic_agent_client":
                params["agent_name_hint"] = "ComfyUI EX API"
            else:
                if old.get("id_token"):
                    params["id_token_hint"] = old["id_token"]
                if old.get("email"):
                    params["login_hint"] = old["email"]
            if reconsent:
                params["prompt"] = "consent"
            if not webbrowser.open(AUTHORIZE + "?" + urlencode(params)):
                raise AuthError("EX API: could not launch system browser")
            deadline = time.monotonic() + 300
            while not result and time.monotonic() < deadline:
                listener.handle_request()
        if not result or result.get("error") or not result.get("code"):
            raise AuthError("EX API: authorization cancelled, denied, or timed out")
        issued = result.get("client_id", client)
        if not isinstance(issued, str) or not issued or issued == "dynamic_agent_client":
            raise AuthError("EX API: missing issued OAuth client ID")
        if client != "dynamic_agent_client" and issued != client:
            raise AuthError("EX API: unexpected OAuth client ID")
        body = _exchange(dict(grant_type="authorization_code", client_id=issued,
                              code=result["code"], code_verifier=verifier,
                              redirect_uri=redirect, resource=RESOURCE))
        claims = _validate_identity(body.get("id_token"), issued, nonce)
        if old and (old.get("subject") != claims["sub"] or old.get("issuer") != ISSUER):
            raise AuthError("EX API: account identity mismatch; use a new alias")
        record = _token_record(body)
        record.update(client_id=issued, subject=claims["sub"], issuer=ISSUER,
                      email=claims.get("email", ""), host_id=host)
        _write(path, record)
        return record.get("email", "")


def chatgpt_credentials(account="default"):
    path = _path(account)
    with _lock(path):
        record = _read(path, {})
        if not record.get("refresh_token") or not PLAN_SCOPES.issubset(record.get("scopes", [])):
            raise AuthError("EX API: connect ChatGPT account using ex_auth.py login --account " + account)
        if record.get("host_id") != _host_id():
            raise AuthError("EX API: OAuth record belongs to another host; reauthorize")
        if float(record.get("expires_at", 0)) <= time.time() + 60:
            body = _exchange(dict(grant_type="refresh_token", client_id=record["client_id"],
                                  refresh_token=record["refresh_token"], resource=RESOURCE))
            updated = _token_record(body, record)
            # Identity hints remain tied to the original verified account.
            updated["id_token"] = record.get("id_token")
            _write(path, updated)
            record = updated
        return record["access_token"], RESOURCE, 600.0


def models(account="default"):
    token, base, _ = chatgpt_credentials(account)
    body = _json_request("GET", base + "/models", auth=Bearer(token))
    return [(row["slug"], row.get("display_name", row["slug"]))
            for row in body.get("models", []) if row.get("visibility") == "list" and row.get("slug")]


def logout(account="default"):
    path = _path(account)
    confirmed = False
    with _lock(path):
        record = _read(path, {})
        if not record:
            return True
        if record.get("refresh_token"):
            try:
                discovery = _json_request("GET", DISCOVERY, auth=_plain)
                url = discovery.get("revocation_endpoint", "")
                parsed = urlsplit(url)
                if parsed.scheme != "https" or parsed.netloc != "auth.openai.com":
                    raise AuthError("EX API: unexpected revocation endpoint")
                with requests.post(url, auth=_plain, allow_redirects=False, timeout=(15, 45),
                                   data={"token": record["refresh_token"],
                                         "token_type_hint": "refresh_token",
                                         "client_id": record["client_id"]}) as response:
                    confirmed = response.status_code == 200
            except (AuthError, requests.RequestException):
                pass
        else:
            confirmed = True
        for key in ("access_token", "refresh_token", "id_token", "scopes", "expires_at"):
            record.pop(key, None)
        _write(path, record)
    return confirmed


def status():
    rows = []
    for path in sorted(_root().glob("chatgpt-*.json")):
        with _lock(path):
            data = _read(path, {})
        rows.append({"account": path.stem[len("chatgpt-"):],
                     "email": data.get("email", ""),
                     "connected": bool(data.get("refresh_token")),
                     "access_expires_at": data.get("expires_at")})
    return rows


def main():
    parser = argparse.ArgumentParser(description="ComfyUI EX API global account manager")
    parser.add_argument("action", choices=["login", "logout", "status", "models", "add-api"])
    parser.add_argument("--account", default="default")
    parser.add_argument("--base-url", default=RESOURCE)
    parser.add_argument("--consent", action="store_true")
    args = parser.parse_args()
    try:
        if args.action == "login":
            login(args.account, args.consent)
            print("ChatGPT account connected:", args.account)
            print("Manage plan usage: https://chatgpt.com/settings/usage")
        elif args.action == "logout":
            if not logout(args.account):
                print("Local sign-out completed; remote revocation NOT confirmed. Disconnect the app in ChatGPT Settings.")
            else:
                print("Signed out.")
        elif args.action == "status":
            print(json.dumps(status(), indent=2, ensure_ascii=False))
        elif args.action == "models":
            for slug, name in models(args.account):
                print(slug, "-", name)
        elif args.action == "add-api":
            import getpass
            alias = _name(args.account)
            key = getpass.getpass("API key (hidden): ").strip()
            if not key:
                raise AuthError("Empty API key")
            path = _root() / "api-accounts.json"
            with _lock(path):
                data = _read(path, {"accounts": {}})
                data.setdefault("accounts", {})[alias] = {"api_key": key, "base_url": args.base_url}
                _write(path, data)
            print("API account saved:", alias)
    except AuthError as e:
        parser.exit(1, str(e) + "\n")


if __name__ == "__main__":
    main()
