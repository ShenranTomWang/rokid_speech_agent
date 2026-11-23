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
from urllib.parse import urlencode, urlsplit

from codex_options import task_options

FIELDS = (
    "frontend_provider", "frontend_model", "frontend_url", "frontend_key", "backend_model",
    "backend_url", "backend_key", "backend_permission",
)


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
        self.pending = None
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS app_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")

    def load(self):
        with self.lock:
            saved = dict(self.db.execute("SELECT name, value FROM app_settings"))
        model, permission = task_options({})
        defaults = {
            "frontend_provider": os.getenv("FRONTEND_PROVIDER", "rokid"),
            "frontend_model": os.getenv("FRONTEND_MODEL", "gpt-4o-mini"),
            "frontend_url": os.getenv("FRONTEND_OPENAI_URL", "https://api.openai.com/v1"),
            "frontend_key": os.getenv("FRONTEND_OPENAI_KEY", ""),
            "backend_model": model,
            "backend_permission": permission,
            "backend_url": os.getenv("BACKEND_OPENAI_URL", ""),
            "backend_key": os.getenv("BACKEND_OPENAI_KEY", ""),
        }
        return {name: saved.get(name, defaults[name]) for name in FIELDS}

    def public(self):
        return {
            name: bool(value) if name.endswith("_key") else value
            for name, value in self.load().items()
        }

    def save(self, body):
        with self.lock, self.db:
            values = self.load()
            for name in FIELDS:
                if name not in body:
                    continue
                if not isinstance(body[name], str) or len(body[name]) > 2048 or "\r" in body[name] or "\n" in body[name]:
                    raise ValueError("Invalid value for " + name)
                values[name] = body[name].strip()
            task_options({"model": values["backend_model"], "permission": values["backend_permission"]})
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
            return self.public()

    def defaults(self):
        values = self.load()
        return {"model": values["backend_model"], "permission": values["backend_permission"]}

    def pair_code(self, public_url):
        import qrcode
        import qrcode.image.svg

        base = endpoint(public_url)
        code = secrets.token_urlsafe(24)
        url = base + "/#" + urlencode({"rokid_pair": code})
        image = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage)
        svg = io.BytesIO()
        image.save(svg)
        with self.lock:
            self.pending = (digest(code), time.monotonic() + 300)
        return {
            "qr": "data:image/svg+xml;base64," + base64.b64encode(svg.getvalue()).decode(),
            "expires_in": 300,
        }

    def redeem(self, code):
        if not isinstance(code, str) or len(code) != 32:
            raise ValueError("Invalid pairing code")
        with self.lock, self.db:
            if (
                self.pending is None or time.monotonic() >= self.pending[1]
                or not hmac.compare_digest(digest(code), self.pending[0])
            ):
                raise ValueError("Pairing code is invalid, expired or already used")
            token = secrets.token_urlsafe(32)
            self.db.execute(
                "INSERT OR REPLACE INTO app_settings(name, value) VALUES ('device_digest', ?)", (digest(token),)
            )
            self.pending = None
        return {"token": token}

    def accepts_device(self, authorization):
        if not authorization.startswith("Bearer ") or len(authorization) != 50:
            return False
        with self.lock:
            row = self.db.execute("SELECT value FROM app_settings WHERE name='device_digest'").fetchone()
        return row is not None and hmac.compare_digest(row[0], digest(authorization[7:]))

    def revoke(self):
        with self.lock, self.db:
            self.db.execute("DELETE FROM app_settings WHERE name='device_digest'")
            self.pending = None
        return {"ok": True}

    def frontend(self, body):
        values = self.load()
        if not isinstance(body.get("messages"), list) or body.get("stream", False):
            raise ValueError("Expected a non-streaming chat completion with messages")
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
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=80) as response:
                return 200, json.load(response)
        except urllib.error.HTTPError as error:
            return 502, {"error": f"Frontend model endpoint returned HTTP {error.code}"}
        except (urllib.error.URLError, TimeoutError, ValueError):
            return 502, {"error": "Frontend model endpoint failed"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
