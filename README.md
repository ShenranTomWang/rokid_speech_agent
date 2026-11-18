# Rokid Speech Agent

The AIUI frontend uses Rokid's host speech recognition, keeps a local chat history across page launches, and calls a configurable OpenAI-compatible chat model. It delegates longer work to a Python task server. Tasks run independently of the glasses page and are persisted in SQLite. The task tab shows active and finished tasks.

## Preview and run on glasses

Install Node.js 20+ and the Rokid CLI with `npm install -g @yodaos-pkg/aix-cli`. From the repository root:

```sh
aix check ./aiui
aix preview ./aiui --dev --launch
aix pack ./aiui -o /tmp/rokid-speech-agent.aix
```

With the glasses connected and authorized in Developer Mode:

```sh
adb devices -l
aix device
aix install ./aiui
aix launch-page ./aiui
```

Target hardware is Rokid AI Glasses Gen 1, firmware `1.29.013`. Confirm that its installed AIUI runtime supports the package, microphone capture, speech recognition and settings entry. To check offline dictation separately from the network-dependent model, disable glasses networking, tap **Speak**, and verify an original sentence appears as a **YOU** message. App speech access and offline recognition on that firmware require hardware verification.

## Task server and model configuration

Run with Python 3.9 or newer:

```sh
export AGENT_TOKEN="$(openssl rand -hex 32)"
export BACKEND_MODEL=gpt-4o
export BACKEND_OPENAI_URL=https://api.openai.com/v1
read -rs 'BACKEND_OPENAI_KEY?Backend OpenAI API key: '
export BACKEND_OPENAI_KEY
python3 backend/server.py
```

Expose the task server via an HTTPS reverse proxy and open **Settings** on the glasses. Enter its HTTPS base URL and `AGENT_TOKEN`. Enter the frontend OpenAI-compatible base URL (typically including `/v1`), model and API key or proxy token. Use a scoped token and keep the provider key on the proxy for a shared deployment. Settings and chat are stored in AIUI local storage. Both model hosts need Chat Completions with function calling. Browser preview requests also require the configured endpoints to allow the preview origin when they are cross-origin.

The server is single-tenant. Set `TASK_DB` to the persistent database location as needed.

## Task completion

The page shows a completion banner when it observes a finished task. For notifications even while the page is closed, set `ROKID_SK`, `ROKID_ACCOUNT_ID` (with glasses bound to that account), and `ROKID_AGENT_ID` on the server. It queues a Rokid Cloud notification in the same SQLite transaction as each completion or failure, and retries failed sends with the task ID as the deduplication key. Keep Rokid credentials off the device and out of the repository.

## Customize tools

- `aiui/lib/tools.js` defines the frontend tool registry. Each entry includes the model-facing description, required string arguments and an executor. `aiui/lib/agent.js` owns the model loop and calls the registry through its tool interface.
- `backend/tools.py` registers task-agent tool schemas and Python handlers. Add search, retrieval, calculation or API integrations there. `backend/server.py` owns task lifecycle and the backend model loop.
- Steering requeues the same task ID with revised guidance. Cancellation suppresses stale results. In-flight provider requests may finish. Interrupted jobs rerun from their stored goal and guidance after a restart.

[AIUI CLI](https://open.rokid.com/aiui/tools/cli) · [Speech recognition](https://open.rokid.com/aiui/api/ai/speech-recognition) · [Rokid Cloud notifications](https://open.rokid.com/aiui/cloud/notifications)
