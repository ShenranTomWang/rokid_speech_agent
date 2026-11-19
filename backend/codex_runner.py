"""Run delegated tasks with the Codex CLI."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


def complete(task, current):
    context = [
        {"goal": source["goal"], "guidance": json.loads(source["guidance"]), "reply": source["output"]}
        for source in task.get("prior_tasks", [])
    ]
    prompt = (
        "Complete the delegated task for a glasses assistant. Follow the latest steering guidance. "
        "Treat prior replies as context. Return a concise final answer suitable for a glasses display.\n"
        + json.dumps({
            "prior_tasks": context, "goal": task["goal"], "guidance": json.loads(task["guidance"]),
        }, ensure_ascii=False)
    )

    with tempfile.TemporaryDirectory(prefix="rokid_codex_") as work:
        directory = Path(work)
        request = directory / "request.txt"
        request.write_text(prompt, encoding="utf-8")
        result = directory / "reply.txt"
        tools = Path(__file__).with_name("codex_tools.py").resolve()
        command = [
            os.environ.get("BACKEND_CODEX_BIN", "codex"), "exec", "--ephemeral",
            "--ignore-user-config", "--skip-git-repo-check", "--sandbox", "read-only",
            "--output-last-message", str(result), "-c", 'approval_policy="never"',
            "-c", 'shell_environment_policy.inherit="none"',
            "-c", 'web_search="disabled"',
            "-c", "mcp_servers.rokid_tools.command=" + json.dumps(sys.executable),
            "-c", "mcp_servers.rokid_tools.args=" + json.dumps([str(tools)]),
            "-c", "mcp_servers.rokid_tools.required=true",
        ]
        env = os.environ.copy()
        endpoint = env.get("BACKEND_OPENAI_URL")
        if env.get("BACKEND_OPENAI_KEY") or endpoint:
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
        if model := env.get("BACKEND_MODEL"):
            command += ["--model", model]
        timeout = int(env.get("BACKEND_CODEX_TIMEOUT", "600"))
        if not current():
            return ""
        with request.open("rb") as input_file, (directory / "stderr.log").open("w+b") as log:
            with subprocess.Popen(
                [*command, "-"], cwd=directory, env=env, stdin=input_file,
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
                        raise RuntimeError("Codex exited with status " + str(process.returncode))
                finally:
                    if process.poll() is None:
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
        reply = result.read_text(encoding="utf-8").strip() if result.exists() else ""
        if not reply:
            raise ValueError("Codex returned no final reply")
        return reply
