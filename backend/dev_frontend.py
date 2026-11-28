"""Serve the real AIX preview and a loopback-only laptop control panel."""
import argparse
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading
from urllib.parse import urlsplit

from server import required_text, serve
from settings_app import endpoint


class DevFrontend:
    def __init__(self, port, token):
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.token = token
        self.lock = threading.Lock()
        self.pending = ""
        self.page = self.build_preview()

    def build_preview(self):
        backend = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix="rokid_dev_") as directory:
            root = Path(directory)
            source = root / "aiui"
            shutil.copytree(backend.parent / "aiui", source)
            config = {
                "devPreview": True,
                "modelProvider": "custom",
                "modelUrl": self.url + "/dev/model",
                "modelKey": self.token,
                "taskUrl": self.url,
                "taskToken": self.token,
            }
            (source / "config.js").write_text("export default " + json.dumps(config) + ";\n", encoding="utf-8")
            preview = root / "preview.html"
            subprocess.run(["aix", "preview", str(source), "--html-out", str(preview)], check=True)
            html = preview.read_text(encoding="utf-8")
        marker = '<div class="controls-panel"'
        if html.count(marker) != 1:
            raise RuntimeError("The AIX preview template no longer has its expected controls panel")
        controls = (backend / "dev_controls.html").read_text(encoding="utf-8")
        return html.replace(marker, controls.replace("__DEV_TOKEN__", self.token) + marker).encode()

    def handler(self, base, settings):
        preview = self

        class Handler(base):
            admin_enabled = False

            def do_GET(self):
                if (self.headers.get("Host") != f"127.0.0.1:{preview.port}"
                        or self.headers.get("Origin", preview.url) != preview.url):
                    self.reply(403, {"error": "Use the local preview URL"})
                    return
                if self.command == "GET" and urlsplit(self.path).path == "/":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(preview.page)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Frame-Options", "DENY")
                    self.end_headers()
                    self.wfile.write(preview.page)
                    return
                if not hmac.compare_digest(
                    self.headers.get("Authorization", "").encode(), f"Bearer {preview.token}".encode(),
                ):
                    self.reply(401, {"error": "Unauthorized"})
                    return
                super().do_GET()

            do_POST = do_GET

            def dispatch(self):
                path = urlsplit(self.path).path
                if path == "/dev/settings" and self.command == "GET":
                    saved = settings.dev_frontend()
                    if saved is None:
                        return 200, {"saved": False}
                    return 200, {
                        "saved": True, "url": saved["frontend_url"], "model": saved["frontend_model"],
                        "has_key": bool(saved["frontend_key"]),
                    }
                if self.command == "POST":
                    if path == "/dev/settings":
                        body = self.body()
                        key = body.get("key", "")
                        if not isinstance(key, str) or "\r" in key or "\n" in key:
                            raise ValueError("Invalid API key")
                        saved = settings.save_dev_frontend(
                            endpoint(required_text(body, "url")), required_text(body, "model"), key.strip(),
                        )
                        return 200, {"has_key": bool(saved["frontend_key"])}
                    if path == "/dev/model/chat/completions":
                        overrides = settings.dev_frontend()
                        if overrides is None:
                            return 409, {"error": "Save frontend API settings in the control panel first"}
                        return settings.frontend(self.body(limit=2_000_000), overrides)
                    if path == "/dev/send":
                        text = required_text(self.body(), "text")
                        with preview.lock:
                            if preview.pending:
                                return 409, {"error": "The previous message is still queued"}
                            preview.pending = text
                        return 202, {"ok": True}
                    if path == "/dev/input":
                        with preview.lock:
                            text, preview.pending = preview.pending, ""
                        return 200, {"text": text}
                return super().dispatch()

        return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8790)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    token = secrets.token_urlsafe(32)
    os.environ["AGENT_TOKEN"] = token
    os.environ.setdefault("TASK_DB", str(Path(__file__).resolve().parent.parent / "dev_tasks.sqlite"))
    if os.environ["TASK_DB"] != ":memory:":
        descriptor = os.open(os.environ["TASK_DB"], os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
    serve(DevFrontend(args.port, token))


if __name__ == "__main__":
    main()
