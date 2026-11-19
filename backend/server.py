"""Single-process durable task server. Run behind a TLS reverse proxy."""
import hmac
import json
import os
import sqlite3
import threading
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from notifications import configured_sender, deliver
from tools import TOOLS

ACTIVE = ("queued", "running")


class Tasks:
    def __init__(self, path, complete, notify=False):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.complete = complete
        self.notify = notify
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
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(tasks)")}
            if "source_task_id" not in columns:
                self.db.execute("ALTER TABLE tasks ADD COLUMN source_task_id TEXT REFERENCES tasks(id)")
            if "source_message" not in columns:
                self.db.execute("ALTER TABLE tasks ADD COLUMN source_message TEXT NOT NULL DEFAULT ''")
            self.db.execute("UPDATE tasks SET status='queued' WHERE status='running'")
        for task in self.list():
            if task["status"] == "queued":
                self.pool.submit(self.run, task["id"], task["revision"])

    def list(self, active_only=False):
        query = "SELECT * FROM tasks"
        if active_only:
            query += " WHERE status IN (?, ?)"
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

    def create(self, goal, source_task_id=None, source_message=""):
        task_id = str(uuid.uuid4())
        with self.lock, self.db:
            if source_task_id is not None and self.get(source_task_id)["status"] != "completed":
                raise ValueError("Only completed tasks can be reused")
            self.db.execute(
                """
                INSERT INTO tasks(id, goal, status, source_task_id, source_message)
                VALUES (?, ?, 'queued', ?, ?)
                """,
                (task_id, goal, source_task_id, source_message),
            )
        self.pool.submit(self.run, task_id, 0)
        return self.get(task_id)

    def control(self, task_id, action, instruction=""):
        with self.lock:
            task = self.get(task_id)
            if task["status"] not in ACTIVE:
                raise ValueError("Task has already ended")
            revision = task["revision"] + 1
            guidance = json.loads(task["guidance"])
            if action == "steer":
                guidance.append(instruction)
            status = "queued" if action == "steer" else "cancelled"
            with self.db:
                self.db.execute(
                    "UPDATE tasks SET status=?, revision=?, guidance=? WHERE id=?",
                    (status, revision, json.dumps(guidance), task_id),
                )
            if action == "steer":
                self.pool.submit(self.run, task_id, revision)
            return self.get(task_id)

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
            status = "completed"
        except Exception as error:
            status = "failed"
            output = f"Backend request failed ({type(error).__name__})."
        with self.lock, self.db:
            changed = self.db.execute(
                "UPDATE tasks SET status=?, output=? WHERE id=? AND revision=? AND status='running'",
                (status, output, task_id, revision),
            ).rowcount
            if changed and self.notify:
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


def complete(task, current):
    messages = [
        {"role": "system", "content": "Complete the delegated task. Follow the latest steering instructions."},
    ]
    for session in [*task.get("prior_tasks", []), task]:
        messages.append({"role": "user", "content": session["goal"]})
        messages.extend({"role": "user", "content": item} for item in json.loads(session["guidance"]))
        if session["status"] == "completed":
            messages.append({"role": "assistant", "content": session["output"]})
    for _ in range(12):
        if not current():
            return ""
        body = {
            "model": os.environ["BACKEND_MODEL"],
            "messages": messages,
            "tools": [{"type": "function", "function": schema} for schema, _ in TOOLS.values()],
        }
        base = os.environ.get("BACKEND_OPENAI_URL", "https://api.openai.com/v1").rstrip("/")
        key = os.environ.get("BACKEND_OPENAI_KEY", "")
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(
            base + "/chat/completions", json.dumps(body).encode(), headers
        )
        with urllib.request.urlopen(request, timeout=90) as response:
            message = json.load(response)["choices"][0]["message"]
        calls = message.get("tool_calls") or []
        if not calls:
            if not message.get("content"):
                raise ValueError("Empty model result")
            return message["content"]
        messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": calls})
        for call in calls:
            if not current():
                return ""
            function = call["function"]
            try:
                result = TOOLS[function["name"]][1](**json.loads(function["arguments"]))
            except Exception as error:
                result = {"error": type(error).__name__}
            messages.append({
                "role": "tool", "tool_call_id": call["id"], "content": json.dumps(result),
            })
    raise RuntimeError("Tool iteration limit reached")


def serve():
    token = os.environ["AGENT_TOKEN"]
    if not token:
        raise ValueError("AGENT_TOKEN must be nonempty")
    os.environ["BACKEND_MODEL"]
    sender = configured_sender()
    tasks = Tasks(os.getenv("TASK_DB", "tasks.sqlite"), complete, notify=sender is not None)
    if sender is not None:
        threading.Thread(target=deliver, args=(tasks, sender), daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def dispatch(self):
            if not hmac.compare_digest(
                self.headers.get("Authorization", "").encode(), f"Bearer {token}".encode()
            ):
                return 401, {"error": "Unauthorized"}
            route = urlsplit(self.path)
            path = route.path.strip("/").split("/")
            if self.command == "GET" and path == ["tasks"]:
                return 200, tasks.list(active_only=parse_qs(route.query).get("status") == ["active"])
            if self.command == "GET" and path == ["task-completions"]:
                return 200, tasks.pending_completions()
            if self.command != "POST" or (
                path[0] != "tasks" and path != ["task-completions", "ack"]
            ):
                return 404, {"error": "Unknown route"}
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                raise ValueError("Invalid request size")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError("Expected an object")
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
                    required_text(body, "goal"), source_message=invoking_message(body)
                )
            if len(path) == 3 and path[2] == "reuse":
                return 201, tasks.create(
                    required_text(body, "instruction"), source_task_id=path[1],
                    source_message=invoking_message(body),
                )
            if len(path) == 3 and path[2] in ("steer", "cancel"):
                instruction = required_text(body, "instruction") if path[2] == "steer" else ""
                return 200, tasks.control(path[1], path[2], instruction)
            return 404, {"error": "Unknown route"}

        def do_GET(self):
            try:
                status, data = self.dispatch()
            except KeyError as error:
                status, data = 404, {"error": error.args[0]}
            except ValueError as error:
                status, data = 400, {"error": str(error)}
            self.reply(status, data)

        do_POST = do_GET

    bind = os.getenv("AGENT_BIND", "127.0.0.1")
    port = int(os.getenv("AGENT_PORT", "8787"))
    ThreadingHTTPServer((bind, port), Handler).serve_forever()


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


if __name__ == "__main__":
    serve()
