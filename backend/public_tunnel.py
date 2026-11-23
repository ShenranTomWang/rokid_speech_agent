"""Manage a Cloudflare Quick Tunnel for the glasses-only listener."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading

ADDRESS = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com(?=\s|[|]|$)")


class PublicTunnel:
    def __init__(self, port):
        self.port = port
        self.url = ""
        self.process = None
        self.closing = False
        self.config = None
        self.reader = None

    def __enter__(self):
        self.config = tempfile.TemporaryDirectory(prefix="rokid_tunnel_")
        path = Path(self.config.name) / "cloudflared.yml"
        path.write_text("{}\n", encoding="utf-8")
        command = [
            os.getenv("CLOUDFLARED_BIN", "cloudflared"), "tunnel", "--config", str(path),
            "--no-autoupdate", "--protocol", "http2", "--url", f"http://127.0.0.1:{self.port}",
        ]
        env = {
            name: value for name, value in os.environ.items()
            if not name.startswith(("AGENT_", "BACKEND_", "FRONTEND_", "OPENAI_", "CODEX_", "ROKID_"))
        }
        try:
            self.process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", env=env,
            )
        except OSError as error:
            self.config.cleanup()
            print(f"Could not start cloudflared ({error}). Install it to enable glasses pairing.", flush=True)
            return self
        self.reader = threading.Thread(target=self.read_output, daemon=True)
        self.reader.start()
        return self

    def read_output(self):
        address = ""
        registered = False
        with self.process.stdout as output:
            for line in output:
                match = ADDRESS.search(line)
                if match and "|" in line:
                    address = match.group()
                if "Registered tunnel connection" in line:
                    registered = True
                if address and registered and not self.url:
                    self.url = address
                    print(f"Glasses HTTPS tunnel: {self.url}", flush=True)
        self.url = ""
        if not self.closing:
            print("Glasses HTTPS tunnel stopped. Restart the backend to obtain a new address.", flush=True)

    def __exit__(self, *exc):
        self.closing = True
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.reader.join(timeout=2)
        self.config.cleanup()
