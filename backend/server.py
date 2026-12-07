"""Single-process durable task server. Run behind a TLS reverse proxy."""
import hmac
import json
import os
import signal
from pathlib import Path
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from notifications import configured_sender, deliver
from codex_options import task_options
from codex_runner import CodexRunError, InputRequest, complete, subscription_models
from public_tunnel import PublicTunnel
from settings_app import ModelStream, Settings, endpoint

ACTIVE = ("queued", "running", "awaiting_input")


def public_task(task):
    guidance = [entry for entry in json.loads(task["guidance"]) if isinstance(entry, str)]
    return {**task, "guidance": json.dumps(guidance)}


class Tasks:
    def __init__(self, path, complete, notify=False, defaults=None):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.complete = complete
        self.notify = notify
        self.defaults = defaults or dict
        with self.db:
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, goal TEXT NOT NULL, status TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 0, guidance TEXT NOT NULL DEFAULT '[]',
                    output TEXT NOT NULL DEFAULT ''
                )
            """)
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS notification_outbox (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, retry_at INTEGER NOT NULL DEFAULT 0
                )
            """)
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS completion_receipts (
                    task_id TEXT PRIMARY KEY REFERENCES tasks(id)
                )
            """)
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS task_answers (
                    task_id TEXT NOT NULL REFERENCES tasks(id),
                    revision INTEGER NOT NULL,
                    answer TEXT NOT NULL,
                    PRIMARY KEY (task_id, revision)
                )
            """)
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(tasks)")}
            if "source_task_id" not in columns:
                self.db.execute("ALTER TABLE tasks ADD COLUMN source_task_id TEXT REFERENCES tasks(id)")
            if "source_message" not in columns:
                self.db.execute("ALTER TABLE tasks ADD COLUMN source_message TEXT NOT NULL DEFAULT ''")
            for name in ("model", "permission"):
                if name not in columns:
                    self.db.execute(f"ALTER TABLE tasks ADD COLUMN {name} TEXT")
            model, permission = task_options({}, self.defaults())
            self.db.execute(
                "UPDATE tasks SET model=COALESCE(model, ?), permission=COALESCE(permission, ?)",
                (model, permission),
            )
            self.db.execute("UPDATE tasks SET status='queued' WHERE status='running'")
        for task in self.list():
            if task["status"] == "queued":
                self.pool.submit(self.run, task["id"], task["revision"])

    def list(self, active_only=False):
        query = "SELECT * FROM tasks"
        if active_only:
            query += " WHERE status IN (?, ?, ?)"
        with self.lock:
            rows = self.db.execute(query + " ORDER BY rowid DESC", ACTIVE if active_only else ())
            return [dict(row) for row in rows]

    def pending_completions(self):
        with self.lock:
            rows = self.db.execute("""
                SELECT t.id, t.goal, t.status, t.output, t.source_message
                FROM tasks AS t
                WHERE t.status IN ('completed', 'failed', 'cancelled')
                    AND NOT EXISTS (SELECT 1 FROM completion_receipts AS r WHERE r.task_id=t.id)
                ORDER BY t.rowid LIMIT 20
            """)
            return [dict(row) for row in rows]

    def acknowledge_completions(self, ids):
        with self.lock, self.db:
            self.db.executemany("""
                INSERT OR IGNORE INTO completion_receipts(task_id)
                SELECT id FROM tasks WHERE id=? AND status IN ('completed', 'failed', 'cancelled')
            """, [(task_id,) for task_id in ids])

    def get(self, task_id):
        with self.lock:
            row = self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise KeyError("Unknown task")
            return dict(row)

    def task_options(self, overrides, source=None):
        defaults = self.defaults()
        if overrides.get("permission") == "full_access" and defaults.get("permission") != "full_access":
            raise ValueError("Enable Full access in the backend settings first")
        return task_options(overrides, {**defaults, **(source or {})})

    def create(self, goal, source_task_id=None, source_message="", options=None, follow_up=None):
        task_id = str(uuid.uuid4())
        with self.lock, self.db:
            source = self.get(source_task_id) if source_task_id is not None else None
            if follow_up is not None:
                if source["status"] in ACTIVE:
                    raise ValueError("Only ended tasks can receive a follow-up")
                goal = source["goal"]
            elif source is not None and source["status"] != "completed":
                raise ValueError("Only completed tasks can be reused")
            model, permission = self.task_options(options or {}, source)
            guidance = [] if follow_up is None else [{"user_follow_up": follow_up}]
            self.db.execute(
                """
                INSERT INTO tasks(id, goal, status, source_task_id, source_message, model, permission, guidance)
                VALUES (?, ?, 'queued', ?, ?, ?, ?, ?)
                """,
                (task_id, goal, source_task_id, source_message, model, permission, json.dumps(guidance)),
            )
        self.pool.submit(self.run, task_id, 0)
        return self.get(task_id)

    def control(self, task_id, action, instruction="", options=None):
        with self.lock:
            task = self.get(task_id)
            if task["status"] not in ACTIVE:
                raise ValueError("Task has already ended")
            revision = task["revision"] + 1
            guidance = json.loads(task["guidance"])
            if action == "steer":
                guidance.append(instruction)
            status = "queued" if action == "steer" else "cancelled"
            model, permission = self.task_options(options or {}, task) if action == "steer" else (
                task["model"], task["permission"],
            )
            with self.db:
                self.db.execute(
                    "UPDATE tasks SET status=?, revision=?, guidance=?, model=?, permission=?, output='' WHERE id=?",
                    (status, revision, json.dumps(guidance), model, permission, task_id),
                )
            if action == "steer":
                self.pool.submit(self.run, task_id, revision)
            return self.get(task_id)

    def answer(self, task_id, revision, answer):
        with self.lock:
            task = self.get(task_id)
            receipt = self.db.execute(
                "SELECT answer FROM task_answers WHERE task_id=? AND revision=?",
                (task_id, revision),
            ).fetchone()
            if receipt is not None and receipt["answer"] == answer:
                return
            if task["status"] != "awaiting_input" or task["revision"] != revision:
                raise ValueError("This task question is no longer open")
            guidance = json.loads(task["guidance"])
            guidance.append({"question": task["output"], "user_answer": answer})
            with self.db:
                self.db.execute(
                    "INSERT INTO task_answers(task_id, revision, answer) VALUES (?, ?, ?)",
                    (task_id, revision, answer),
                )
                self.db.execute(
                    "UPDATE tasks SET status='queued', revision=?, guidance=?, output='' WHERE id=?",
                    (revision + 1, json.dumps(guidance), task_id),
                )
            self.pool.submit(self.run, task_id, revision + 1)

    def run(self, task_id, revision):
        with self.lock, self.db:
            changed = self.db.execute(
                "UPDATE tasks SET status='running' WHERE id=? AND revision=? AND status='queued'",
                (task_id, revision),
            ).rowcount
            if not changed:
                return
            task = self.get(task_id)

        def current():
            record = self.get(task_id)
            return record["revision"] == revision and record["status"] == "running"

        try:
            prior_tasks = []
            source_id = task["source_task_id"]
            while source_id is not None:
                source = self.get(source_id)
                prior_tasks.append(source)
                source_id = source["source_task_id"]
            output = self.complete({**task, "prior_tasks": prior_tasks[::-1]}, current)
            if isinstance(output, InputRequest):
                status, output = "awaiting_input", output.question
            else:
                status = "completed"
        except CodexRunError as error:
            status, output = "failed", str(error)
        except Exception as error:
            status = "failed"
            output = f"Backend request failed ({type(error).__name__})."
        with self.lock, self.db:
            changed = self.db.execute(
                "UPDATE tasks SET status=?, output=? WHERE id=? AND revision=? AND status='running'",
                (status, output, task_id, revision),
            ).rowcount
            if changed and self.notify and status != "awaiting_input":
                self.db.execute(
                    "INSERT INTO notification_outbox(id, status) VALUES (?, ?)", (task_id, status)
                )

    def next_notification(self):
        with self.lock:
            return self.db.execute("""
                SELECT id, status FROM notification_outbox
                WHERE retry_at <= CAST(strftime('%s', 'now') AS INTEGER) ORDER BY rowid LIMIT 1
            """).fetchone()

    def defer_notification(self, task_id):
        with self.lock, self.db:
            self.db.execute("""
                UPDATE notification_outbox SET retry_at=CAST(strftime('%s', 'now') AS INTEGER)+60 WHERE id=?
            """, (task_id,))

    def ack_notification(self, task_id):
        with self.lock, self.db:
            self.db.execute("DELETE FROM notification_outbox WHERE id=?", (task_id,))


def serve(dev=None):
    token = os.environ["AGENT_TOKEN"]
    if not token:
        raise ValueError("AGENT_TOKEN must be nonempty")
    sender = configured_sender()
    db_path = os.getenv("TASK_DB", str(Path(__file__).resolve().parent.parent / "tasks.sqlite"))
    settings = Settings(db_path)
    tasks = Tasks(
        db_path, lambda task, current: complete(task, current, settings.load()),
        notify=sender is not None, defaults=settings.defaults,
    )
    page = Path(__file__).with_name("settings.html").read_bytes()
    configured = os.getenv("AGENT_PUBLIC_URL")
    public_url = endpoint(configured) if configured else ""
    tunnel = None
    if sender is not None:
        threading.Thread(target=deliver, args=(tasks, sender), daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        admin_enabled = True
        def reply(self, status, data):
            if isinstance(data, ModelStream):
                with data.response as upstream:
                    self.send_response(status)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache, no-transform")
                    self.send_header("X-Accel-Buffering", "no")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.close_connection = True
                    try:
                        while chunk := upstream.read1(8192):
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    except OSError:
                        pass
                return
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def dispatch(self):
            route = urlsplit(self.path)
            path = route.path.strip("/").split("/")
            auth = self.headers.get("Authorization", "")
            admin = hmac.compare_digest(auth.encode(), f"Bearer {token}".encode())
            if path == ["pair"] and self.command == "POST":
                return 200, settings.redeem(self.body().get("code"))
            if path[0] == "admin":
                if not self.admin_enabled:
                    return 404, {"error": "Unknown route"}
                if not admin:
                    return 401, {"error": "Unauthorized"}
                if path == ["admin", "settings"]:
                    return 200, settings.save(self.body()) if self.command == "POST" else settings.public()
                if self.command == "GET" and path == ["admin", "models"]:
                    try:
                        return 200, subscription_models()
                    except OSError:
                        return 503, {"error": "Could not start the Codex CLI on the backend host."}
                if self.command == "POST" and path == ["admin", "pair"]:
                    address = public_url or (tunnel.url if tunnel is not None else "")
                    if not address:
                        return 503, {"error": "Public HTTPS tunnel is unavailable. Check the backend log and retry."}
                    return 200, settings.pair_code(address)
                if self.command == "POST" and path == ["admin", "revoke"]:
                    return 200, settings.revoke()
                return 404, {"error": "Unknown admin route"}
            if not admin and not settings.accepts_device(auth):
                if settings.device_revoked(auth):
                    return 401, {"error": "Pairing revoked", "code": "pairing_revoked"}
                return 401, {"error": "Unauthorized"}
            if self.command == "GET" and path == ["frontend", "settings"]:
                return 200, settings.frontend_connection()
            if self.command == "POST" and path == ["frontend", "chat", "completions"]:
                return settings.frontend(self.body(limit=2_000_000))
            if self.command == "GET" and path == ["tasks"]:
                active_only = parse_qs(route.query).get("status") == ["active"]
                return 200, [public_task(task) for task in tasks.list(active_only=active_only)]
            if self.command == "GET" and path == ["task-completions"]:
                return 200, tasks.pending_completions()
            if self.command != "POST" or (
                path[0] != "tasks" and path != ["task-completions", "ack"]
            ):
                return 404, {"error": "Unknown route"}
            body = self.body()
            if path == ["task-completions", "ack"]:
                ids = body.get("ids")
                if not isinstance(ids, list) or not 1 <= len(ids) <= 20:
                    raise ValueError("Expected between 1 and 20 completion IDs")
                if any(not isinstance(task_id, str) or len(task_id) != 36 for task_id in ids):
                    raise ValueError("Invalid completion ID")
                tasks.acknowledge_completions(ids)
                return 200, {"ok": True}
            if path == ["tasks"]:
                return 201, tasks.create(
                    required_text(body, "goal"), source_message=invoking_message(body), options=body,
                )
            if len(path) == 3 and path[2] == "reuse":
                return 201, tasks.create(
                    required_text(body, "instruction"), source_task_id=path[1],
                    source_message=invoking_message(body), options=body,
                )
            if len(path) == 3 and path[2] == "answer":
                revision = body.get("revision")
                if type(revision) is not int or not 0 <= revision < 2**63:
                    raise ValueError("Invalid question revision")
                tasks.answer(path[1], revision, required_text(body, "answer"))
                return 200, {"ok": True}
            if len(path) == 3 and path[2] == "follow-up":
                task = tasks.create(
                    "", source_task_id=path[1], follow_up=required_text(body, "instruction"),
                )
                return 201, public_task(task)
            if len(path) == 3 and path[2] in ("steer", "cancel"):
                instruction = required_text(body, "instruction") if path[2] == "steer" else ""
                return 200, public_task(tasks.control(path[1], path[2], instruction, options=body))
            return 404, {"error": "Unknown route"}

        def body(self, limit=65536):
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= limit:
                raise ValueError("Invalid request size")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Expected an object")
            return body

        def do_GET(self):
            if self.admin_enabled and self.command == "GET" and urlsplit(self.path).path == "/":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'none'; connect-src 'self'; img-src data:; "
                    "style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
                )
                self.end_headers()
                self.wfile.write(page)
                return
            try:
                status, data = self.dispatch()
            except KeyError as error:
                status, data = 404, {"error": error.args[0]}
            except ValueError as error:
                status, data = 400, {"error": str(error)}
            self.reply(status, data)

        do_POST = do_GET

    if dev is not None:
        with ThreadingHTTPServer(("127.0.0.1", dev.port), dev.handler(Handler, settings)) as local:
            print(f"Dev frontend: {dev.url}/", flush=True)
            local.serve_forever()
        return

    bind = os.getenv("AGENT_BIND", "127.0.0.1")
    port = int(os.getenv("AGENT_PORT", "8787"))
    device_port = int(os.getenv("AGENT_DEVICE_PORT", "0"))
    class GlassesHandler(Handler):
        admin_enabled = False

    with ThreadingHTTPServer((bind, port), Handler) as local:
        print(f"Settings UI: http://{bind}:{local.server_port}/", flush=True)
        if public_url and not device_port:
            local.serve_forever()
            return
        with ThreadingHTTPServer(("127.0.0.1", device_port), GlassesHandler) as glasses:
            print(f"Glasses HTTP listener: http://127.0.0.1:{glasses.server_port}/", flush=True)
            listener = threading.Thread(target=glasses.serve_forever, daemon=True)
            listener.start()
            try:
                if public_url:
                    local.serve_forever()
                else:
                    with PublicTunnel(glasses.server_port) as tunnel:
                        local.serve_forever()
            finally:
                glasses.shutdown()
                listener.join()


def invoking_message(body):
    value = body.get("source_message", "")
    if not isinstance(value, str):
        raise ValueError("source_message must be a string")
    return value


def required_text(body, key):
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is required")
    return value.strip()


def stop(signum, frame):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    try:
        serve()
    except KeyboardInterrupt:
        pass
