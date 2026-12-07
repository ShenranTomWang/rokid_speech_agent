"""Run delegated tasks with the Codex CLI."""
import json
from dataclasses import dataclass
import os
from pathlib import Path
from queue import Empty, Queue
import re
import signal
import subprocess
import tempfile
import threading
import time

from codex_options import DEFAULT_MODEL, PERMISSIONS, task_options


def subscription_env():
    return {
        name: value for name, value in os.environ.items()
        if name not in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL")
    }


def subscription_models():
    command = [
        os.environ.get("BACKEND_CODEX_BIN", "codex"), "-c", 'forced_login_method="chatgpt"',
        "-c", 'model_provider="openai"', "app-server", "--listen", "stdio://",
    ]
    with tempfile.TemporaryDirectory(prefix="rokid_models_") as directory, subprocess.Popen(
        command, cwd=directory, env=subscription_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
    ) as process:
        lines = Queue()

        def read_messages():
            for line in process.stdout:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=read_messages, daemon=True).start()
        try:
            deadline = time.monotonic() + 12

            def send(message):
                process.stdin.write(json.dumps(message) + "\n")
                process.stdin.flush()

            def result(request_id):
                while True:
                    line = lines.get(timeout=max(0, deadline - time.monotonic()))
                    if line is None:
                        raise ValueError("Codex could not load models")
                    message = json.loads(line)
                    if message.get("id") == request_id:
                        if "error" in message:
                            raise ValueError("Codex could not load models")
                        return message["result"]

            send({"id": 1, "method": "initialize", "params": {
                "clientInfo": {"name": "rokid_speech_agent", "version": "1.0.0"},
            }})
            result(1)
            send({"method": "initialized"})
            send({"id": 2, "method": "model/list", "params": {"limit": 100}})
            return [
                {"id": model["model"], "name": model["displayName"]}
                for model in result(2)["data"] if not model.get("hidden")
            ]
        except (Empty, OSError, ValueError, KeyError) as error:
            raise ValueError("Could not load Codex models. Check codex login on the backend host.") from error
        finally:
            if process.poll() is None:
                process.kill()


@dataclass(frozen=True)
class InputRequest:
    question: str


class CodexRunError(RuntimeError):
    pass


def codex_failure(log, status, custom_provider):
    size = log.seek(0, os.SEEK_END)
    log.seek(max(0, size - 16_384))
    tail = log.read().decode("utf-8", errors="replace")
    if re.search(r"\b401\s+Unauthorized\b|Missing bearer|not logged in", tail, re.IGNORECASE):
        if custom_provider:
            return "Codex authentication failed. Check BACKEND_OPENAI_KEY and BACKEND_OPENAI_URL."
        return "Codex authentication failed. Run codex login on the backend host or set BACKEND_OPENAI_KEY."
    return f"Codex exited with status {status}."


def complete(task, current, settings=None):
    context = [
        {"goal": source["goal"], "guidance": json.loads(source["guidance"]), "reply": source["output"]}
        for source in task.get("prior_tasks", [])
    ]
    prompt = (
        "Complete the delegated task for a glasses assistant. Follow the latest steering guidance. "
        "Use any user_answer in guidance as the user's response to its paired question. "
        "Treat user_follow_up in current guidance as the user's latest request about the prior task. "
        "Treat prior replies as context. Return a concise final answer suitable for a glasses display. "
        "If progress requires information or a decision from the user, return kind 'question' "
        "with a single concise question in text. The user can answer it directly from the glasses. "
        "Otherwise return kind 'answer' with the final answer in text.\n"
        + json.dumps({
            "prior_tasks": context, "goal": task["goal"], "guidance": json.loads(task["guidance"]),
        }, ensure_ascii=False)
    )

    with tempfile.TemporaryDirectory(prefix="rokid_codex_") as work:
        directory = Path(work)
        request = directory / "request.txt"
        request.write_text(prompt, encoding="utf-8")
        result = directory / "reply.txt"
        schema = directory / "reply_schema.json"
        schema.write_text(json.dumps({
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["answer", "question"]},
                "text": {"type": "string"},
            },
            "required": ["kind", "text"],
            "additionalProperties": False,
        }), encoding="utf-8")
        model, permission = task_options({}, task)
        command = [
            os.environ.get("BACKEND_CODEX_BIN", "codex"), "exec", "--ephemeral",
            "--ignore-user-config", "--skip-git-repo-check",
            *PERMISSIONS[permission],
            "--output-schema", str(schema), "--output-last-message", str(result),
            "-c", 'shell_environment_policy.inherit="none"',
        ]
        provider = settings.get("backend_provider") if settings is not None else os.getenv("BACKEND_PROVIDER")
        if not provider:
            provider = "custom" if os.getenv("BACKEND_OPENAI_URL") or os.getenv("BACKEND_OPENAI_KEY") else "chatgpt"
        custom_provider = provider == "custom"
        env = os.environ.copy() if custom_provider else subscription_env()
        if custom_provider and settings is not None:
            for name, field in (("BACKEND_OPENAI_URL", "backend_url"), ("BACKEND_OPENAI_KEY", "backend_key")):
                if settings[field]:
                    env[name] = settings[field]
                else:
                    env.pop(name, None)
        if custom_provider:
            endpoint = env.get("BACKEND_OPENAI_URL")
            command += ["--model", DEFAULT_MODEL if model == "auto" else model]
            command += [
                "-c", 'model_provider="rokid_api"',
                "-c", 'model_providers.rokid_api.name="OpenAI Responses"',
                "-c", "model_providers.rokid_api.base_url=" + json.dumps(
                    (endpoint or "https://api.openai.com/v1").rstrip("/")
                ),
                "-c", 'model_providers.rokid_api.wire_api="responses"',
            ]
            if env.get("BACKEND_OPENAI_KEY"):
                command += ["-c", 'model_providers.rokid_api.env_key="BACKEND_OPENAI_KEY"']
        else:
            command += ["-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"']
            if model != "auto":
                command += ["--model", model]
        timeout = int(env.get("BACKEND_CODEX_TIMEOUT", "600"))
        if not current():
            return ""
        with request.open("rb") as input_file, (directory / "stderr.log").open("w+b") as log:
            with subprocess.Popen(
                [*command, "-"], cwd=Path.home(), env=env, stdin=input_file,
                stdout=subprocess.DEVNULL, stderr=log, start_new_session=True,
            ) as process:
                deadline = time.monotonic() + timeout
                try:
                    while process.poll() is None:
                        if not current():
                            return ""
                        if time.monotonic() >= deadline:
                            raise TimeoutError("Codex task timed out")
                        time.sleep(0.2)
                    if process.returncode:
                        raise CodexRunError(codex_failure(log, process.returncode, custom_provider))
                finally:
                    if process.poll() is None:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
        reply = result.read_text(encoding="utf-8").strip() if result.exists() else ""
        if not reply:
            raise ValueError("Codex returned no final reply")
        message = json.loads(reply)
        text = message["text"].strip()
        if not text or message["kind"] not in ("answer", "question"):
            raise ValueError("Codex returned an invalid reply")
        return InputRequest(text) if message["kind"] == "question" else text
