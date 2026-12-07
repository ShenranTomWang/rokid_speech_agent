"""Settings, device pairing, and frontend model proxy."""
import base64
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPResponse
from urllib.parse import urlencode, urlsplit

from codex_options import task_options

FIELDS = (
    "frontend_provider", "frontend_model", "frontend_url", "frontend_key", "backend_model",
    "backend_provider", "backend_url", "backend_key", "backend_permission",
)


@dataclass
class ModelStream:
    response: HTTPResponse


def endpoint(value):
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Base URLs must use HTTPS without embedded credentials")
    if parsed.query or parsed.fragment or any(character.isspace() for character in value):
        raise ValueError("Base URLs cannot contain a query, fragment, or whitespace")
    return value.rstrip("/")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Settings:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.RLock()
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS app_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS revoked_devices (digest TEXT PRIMARY KEY)")
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS pending_pairing (
                    id INTEGER PRIMARY KEY CHECK(id = 1), digest TEXT NOT NULL, expires_at REAL NOT NULL
                )
            """)

    def load(self):
        with self.lock:
            saved = dict(self.db.execute("SELECT name, value FROM app_settings"))
        model, permission = task_options({})
        backend_url = os.getenv("BACKEND_OPENAI_URL", "")
        backend_key = os.getenv("BACKEND_OPENAI_KEY", "")
        provider = saved.get("backend_provider") or os.getenv("BACKEND_PROVIDER") or (
            "custom" if saved.get("backend_url", backend_url) or saved.get("backend_key", backend_key) else "chatgpt"
        )
        defaults = {
            "frontend_provider": os.getenv("FRONTEND_PROVIDER", "rokid"),
            "frontend_model": os.getenv("FRONTEND_MODEL", "gpt-4o-mini"),
            "frontend_url": os.getenv("FRONTEND_OPENAI_URL", "https://api.openai.com/v1"),
            "frontend_key": os.getenv("FRONTEND_OPENAI_KEY", ""),
            "backend_provider": provider,
            "backend_model": os.getenv("BACKEND_MODEL") or ("auto" if provider == "chatgpt" else model),
            "backend_permission": permission,
            "backend_url": backend_url,
            "backend_key": backend_key,
        }
        return {name: saved.get(name, defaults[name]) for name in FIELDS}

    def public(self):
        return {
            name: bool(value) if name.endswith("_key") else value
            for name, value in self.load().items()
        }

    def save(self, body):
        with self.lock, self.db:
            previous = self.load()
            values = dict(previous)
            for name in FIELDS:
                if name not in body:
                    continue
                if not isinstance(body[name], str) or len(body[name]) > 2048 or "\r" in body[name] or "\n" in body[name]:
                    raise ValueError("Invalid value for " + name)
                values[name] = body[name].strip()
            task_options({"model": values["backend_model"], "permission": values["backend_permission"]})
            if values["backend_provider"] not in ("chatgpt", "custom"):
                raise ValueError("Choose ChatGPT sign-in or Custom endpoint for Codex")
            if values["frontend_provider"] not in ("rokid", "custom"):
                raise ValueError("Choose Rokid native or Custom endpoint")
            if values["frontend_provider"] == "custom":
                if not values["frontend_model"]:
                    raise ValueError("Frontend model is required for a custom endpoint")
                values["frontend_url"] = endpoint(values["frontend_url"])
            if values["backend_url"]:
                values["backend_url"] = endpoint(values["backend_url"])
            self.db.executemany(
                "INSERT OR REPLACE INTO app_settings(name, value) VALUES (?, ?)", values.items()
            )
            changed = values != previous
            if changed:
                self.revoke_device()
                self.db.execute("DELETE FROM pending_pairing")
            return {**self.public(), "pairing_required": changed}

    def defaults(self):
        values = self.load()
        return {"model": values["backend_model"], "permission": values["backend_permission"]}

    def dev_frontend(self):
        with self.lock:
            row = self.db.execute("SELECT value FROM app_settings WHERE name='dev_frontend'").fetchone()
            return json.loads(row[0]) if row else None

    def save_dev_frontend(self, url, model, key):
        with self.lock, self.db:
            previous = self.dev_frontend()
            if not key and previous and previous["frontend_url"] == url:
                key = previous["frontend_key"]
            overrides = {"frontend_url": url, "frontend_model": model, "frontend_key": key}
            self.db.execute(
                "INSERT OR REPLACE INTO app_settings(name, value) VALUES ('dev_frontend', ?)",
                (json.dumps(overrides),),
            )
        return overrides

    def pair_code(self, public_url):
        import qrcode
        import qrcode.image.svg

        base = endpoint(public_url)
        code = secrets.token_urlsafe(24)
        url = base + "/#" + urlencode({"rokid_pair": code})
        image = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage)
        svg = io.BytesIO()
        image.save(svg)
        with self.lock, self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO pending_pairing(id, digest, expires_at) VALUES (1, ?, ?)",
                (digest(code), time.time() + 300),
            )
        return {
            "qr": "data:image/svg+xml;base64," + base64.b64encode(svg.getvalue()).decode(),
            "expires_in": 300,
        }

    def redeem(self, code):
        if not isinstance(code, str) or len(code) != 32:
            raise ValueError("Invalid pairing code")
        with self.lock, self.db:
            consumed = self.db.execute(
                "DELETE FROM pending_pairing WHERE id=1 AND digest=? AND expires_at>?",
                (digest(code), time.time()),
            ).rowcount
            if not consumed:
                raise ValueError("Pairing code is invalid, expired or already used")
            token = secrets.token_urlsafe(32)
            self.revoke_device()
            self.db.execute(
                "INSERT OR REPLACE INTO app_settings(name, value) VALUES ('device_digest', ?)", (digest(token),)
            )
        return {"token": token, "frontend": self.frontend_connection()}

    def frontend_connection(self):
        values = self.load()
        connection = {"provider": values["frontend_provider"]}
        if connection["provider"] == "custom":
            connection.update(url=values["frontend_url"], model=values["frontend_model"], key=values["frontend_key"])
        return connection

    def accepts_device(self, authorization):
        if not authorization.startswith("Bearer ") or len(authorization) != 50:
            return False
        with self.lock:
            row = self.db.execute("SELECT value FROM app_settings WHERE name='device_digest'").fetchone()
        return row is not None and hmac.compare_digest(row[0], digest(authorization[7:]))

    def device_revoked(self, authorization):
        if not authorization.startswith("Bearer ") or len(authorization) != 50:
            return False
        with self.lock:
            return self.db.execute(
                "SELECT 1 FROM revoked_devices WHERE digest=?", (digest(authorization[7:]),),
            ).fetchone() is not None

    def revoke_device(self):
        self.db.execute("""
            INSERT OR IGNORE INTO revoked_devices(digest)
            SELECT value FROM app_settings WHERE name='device_digest'
        """)
        self.db.execute("DELETE FROM app_settings WHERE name='device_digest'")

    def revoke(self):
        with self.lock, self.db:
            self.revoke_device()
            self.db.execute("DELETE FROM pending_pairing")
        return {"ok": True}

    def frontend(self, body, overrides=None):
        values = {**self.load(), **(overrides or {})}
        if not isinstance(body.get("messages"), list) or not isinstance(body.get("stream", False), bool):
            raise ValueError("Expected a chat completion with messages")
        base = endpoint(values["frontend_url"])
        headers = {"Content-Type": "application/json"}
        if values["frontend_key"]:
            headers["Authorization"] = "Bearer " + values["frontend_key"]
        payload = {**body, "model": values["frontend_model"]}
        if urlsplit(base).hostname == "api.deepseek.com":
            payload["thinking"] = {"type": "disabled"}
        request = urllib.request.Request(
            base + "/chat/completions", json.dumps(payload).encode(), headers,
        )
        try:
            response = urllib.request.build_opener(NoRedirect()).open(request, timeout=80)
            if body.get("stream") and response.headers.get_content_type() == "text/event-stream":
                return 200, ModelStream(response)
            with response:
                return 200, json.load(response)
        except urllib.error.HTTPError as error:
            message = f"Frontend model endpoint returned HTTP {error.code}"
            with error:
                if error.code == 429:
                    try:
                        payload = json.loads(error.read(8192))
                        details = payload.get("error") if isinstance(payload, dict) else None
                    except (OSError, ValueError):
                        details = None
                    if isinstance(details, dict):
                        if "insufficient_quota" in (details.get("code"), details.get("type")):
                            message += " (insufficient quota). Check API billing and usage limits."
                        elif "rate_limit_exceeded" in (details.get("code"), details.get("type")):
                            message += " (rate limit exceeded). Wait before retrying."
            return 502, {"error": message}
        except (urllib.error.URLError, TimeoutError, ValueError):
            return 502, {"error": "Frontend model endpoint failed"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
