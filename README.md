# Rokid Speech Agent

The AIUI frontend uses Rokid's host speech recognition, keeps a local chat history across page launches, and defaults to Rokid’s native AIUI model and supports a custom OpenAI-compatible chat endpoint. It delegates longer work to a Python task server. Tasks run independently of the glasses page and are persisted in SQLite. The chat panel shows task badges while work is active.

## Preview and run on glasses

Install Node.js 20+ and the Rokid CLI with `npm install -g @yodaos-pkg/aix-cli`. From the repository root:

```sh
aix check ./aiui
aix preview ./aiui --dev --launch
aix pack ./aiui -o /tmp/rokid_speech_agent.aix
```

With the glasses connected and authorized in Developer Mode:

```sh
adb devices -l
aix device
aix install ./aiui
aix launch-page ./aiui
```

Target hardware is Rokid AI Glasses Gen 1, firmware `1.29.013`. Confirm that its installed AIUI runtime supports the package, microphone capture, speech recognition and key input. To check offline dictation separately from the network-dependent model, disable glasses networking, press **Enter** to start live transcription and **Enter** again to finish, and verify an original sentence appears as a **YOU** message. App speech access and offline recognition on that firmware require hardware verification.

## Glasses controls

Press **Enter** to start live speech recognition and again to finish. The draft user message shows interim text when supported by the host. Press **Backspace** while recording to discard the draft. The demo uses a simulated amplitude to shape the green dot. Live mode uses speech activity events because the host recognition API does not report audio amplitude. **Up** and **Down** move the cursor between messages and the new-message composer. Press **Enter** on a selected message to record a reply to it. Active tasks appear as badges at the top right.

## Laptop development frontend

With the AIX and Codex CLIs installed, run this from the repository root:

```sh
python3 backend/dev_frontend.py
```

Open [the laptop preview](http://127.0.0.1:8790/). Save the frontend's OpenAI-compatible base URL, API key, and model in the control panel, then use **Send message** to submit typed input. To reply to a message, select it in the glasses preview before sending. Delegated task requests and replies use the local backend and its normal Codex configuration. Set `BACKEND_OPENAI_URL` and `BACKEND_OPENAI_KEY` in the launch environment if your Codex backend requires a custom provider.

The launcher binds to loopback and stores tasks and frontend API settings in `dev_tasks.sqlite` by default. The database is owner-only and contains the saved frontend key. The panel restores the settings on reload and after restarting the launcher. Leaving the key field blank keeps the saved key when the base URL matches. Restart the launcher after changing source files to rebuild the preview.

## Mock demo

Set `demo: true` in `aiui/config.js` to preview the workflow with local simulated events. Press **Enter** on the glasses or click the recording prompt in the AIX browser preview to run a four-second recording simulation. The first simulated query starts a task that finishes after 12 seconds. The reply appears in chat under **Subagent - <task title>** using the delegated task goal as a short heading. Every other query starts another task. Demo mode uses no microphone, model API, task server, or saved conversation. Both modes use a green inline recording dot.

## Task server and model configuration

Install `uv` and `cloudflared` (on macOS, `brew install cloudflared`). Run these commands from the repository root. The backend requires Python 3.9 or newer.

```sh
export AGENT_TOKEN="$(openssl rand -hex 32)"
printf '%s\n' "$AGENT_TOKEN"
uv sync --project backend --locked
uv run --project backend --locked python backend/server.py
```

Install the Codex CLI on the server and authenticate its service account with `codex login`. By default each worker invokes `codex exec --approve-for-me --model gpt-6.2-sol` in a temporary workspace and saves the final reply in SQLite. Set `BACKEND_MODEL` to override the deployment’s default model, `BACKEND_CODEX_BIN` to select a CLI executable, or `BACKEND_CODEX_TIMEOUT` to change the 600-second execution limit.

To use an API key, set `BACKEND_OPENAI_KEY` in the server environment. Set `BACKEND_OPENAI_URL` to override the default OpenAI API base URL. A custom endpoint must support the OpenAI Responses API. Delegated tasks use Codex’s built-in tools. Use Codex CLI 0.166.0 or later for GPT-6.2 Sol.

The user can request a Codex model ID and permission mode when delegating, reusing, or steering a task. The tools accept optional `model` and `permission` fields. `approve_for_me` uses automatic review. `read_only` and `workspace_write` run within their respective sandboxes without interactive approval. Reuse and steering inherit the existing task’s settings unless explicitly overridden.

The backend starts a Cloudflare Quick Tunnel automatically and uses its public HTTPS address in the pairing QR. The settings UI stays on the local listener. Quick Tunnel addresses change when the backend restarts, so pair again after a restart.

1. Open `http://127.0.0.1:8787/` on the backend computer and unlock the settings UI with `AGENT_TOKEN`.
2. Under **Glasses chat model**, keep **Rokid native** to use the AIUI runtime’s model without a separate provider key, or choose **Custom endpoint** and enter the model ID, Chat Completions base URL, and API key. Configure delegated Codex separately.
3. Save the settings. Once the server prints `Glasses HTTPS tunnel:`, select **Generate pairing QR**. On the glasses, press **Enter** on the **Pairing required** screen and scan the QR. If the tunnel is unavailable, check the server log and confirm `cloudflared` is on your `PATH`.

For a deployment with an existing stable HTTPS reverse proxy, set `AGENT_PUBLIC_URL` at startup to skip the Quick Tunnel. Route device endpoints through that proxy and keep admin routes local.

The one-time QR expires after five minutes. Pairing grants one logical glasses installation access to tasks and the frontend model proxy. Pairing another installation or revoking access invalidates the previous glasses token. Model keys stay server-side in the task database, so protect the database and backups as credentials. Saving changed settings revokes the glasses token and invalidates any outstanding QR. The glasses return to the pairing screen on the next authenticated request. Generate and scan a fresh QR to resume. Saving identical settings keeps the current pairing. Backend model and permission defaults apply to new tasks. Existing tasks keep their selections unless steered with an override.

Paired glasses check the frontend provider at the start of each turn. In native mode, the app uses AIUI's `LanguageModel` for chat and history compaction. The app handles native tool-call events and supplies results as text in the next model request. In custom mode, it uses Chat Completions function calling through the backend. If the native model is unavailable on the target runtime, choose **Custom endpoint**.

Private builds can opt into a direct endpoint with `modelProvider: 'custom'` and the usual model settings in `aiui/config.js`. QR pairing takes precedence.

Earlier values saved on the same AIUI installation still work, and explicitly configured fields override them. Treat packages built with keys as private and keep credentials out of version control. Use a scoped token and keep the provider key on the proxy for a shared deployment. Chat history is stored in AIUI local storage. Custom frontend endpoints need Chat Completions with function calling. Browser preview requests also require the configured endpoints to allow the preview origin when they are cross-origin.

The server is single-tenant. Set `TASK_DB` to the persistent database location as needed.

## Task completion

To receive completion notifications even while the page is closed, set `ROKID_SK`, `ROKID_ACCOUNT_ID` (with glasses bound to that account), and `ROKID_AGENT_ID` on the server. It queues a Rokid Cloud notification in the same SQLite transaction as each completion or failure, and retries failed sends with the task ID as the deduplication key. Keep Rokid credentials off the device and out of the repository.

Finished tasks stay in SQLite after delivery. Acknowledgment clears them from the pending inbox. The page appends the backend's final reply directly to chat under **Subagent - <task title>**, without calling the frontend model. New results quote the user message that triggered delegation or reuse. Older records may lack the original message. On open, reconnect, and during visible polling, the page fetches pending results. If an acknowledgment is lost, task IDs prevent duplicate chat entries. The inbox replays existing unacknowledged results from the same database. Acknowledgments apply to this single-tenant deployment and assume one logical frontend. Rokid push acceptance is independent of the frontend receipt.

## Frontend web search

Set `searchKey` in the private AIUI configuration to enable `web_search`. The glasses call Brave over HTTPS and receive up to five results with titles, URLs, and snippets. The frontend model uses those results to answer with source URLs. Browser preview is subject to Brave's CORS policy. Verify live search on glasses. Task delegation, status, steering, and cancellation use the task server.

## Frontend context and memory

Live chat history survives page reopen in the AIUI installation. The frontend sends recent messages and a rolling semantic summary under `[n history messages not shown]`. The default request budget is 48,000 serialized characters. Set `contextCharacters` in the private AIUI configuration to tune this estimate for the model's context size. Old messages remain available as exact text.

- `search_history` searches the archived portion of chat. `peek_history` returns up to 100 messages immediately before the recent context. Each saves its full output as a local file and returns a short preview.
- `read_file` returns a page of text and an optional continuation offset. Start at offset `"0"`.
- `facts.md` is the persistent Markdown file for important facts. The agent creates it with `write_file` and updates it with `edit_file`. The model receives a bounded excerpt automatically. Editing requires a matching read result from the current turn, and the file must still match the read snapshot.
- AIUI stores these files and chat history in its local storage. They are scoped to this installation and subject to its storage quota.

## Customize tools

- Frontend tools live in `aiui/tools/`. Add one JavaScript file per tool, call `register({ name, description, fields }, handler)`, and import the module from `aiui/tools/index.js`. A handler receives decoded arguments and a context containing settings, the cancellation signal, and a task-server request function. Use the latter for delegation-related tools.
- `list_active_tasks` lists queued and running tasks. `list_all_tasks` includes historical tasks and final replies. `reuse_task` queues a follow-up with a new ID, using the completed task’s goal, steering instructions, and final reply as context. Earlier records remain available.
- Steering requeues the same task ID with revised guidance. Cancellation suppresses stale results. In-flight provider requests may finish. Interrupted jobs rerun from their stored goal and guidance after a restart.

[AIUI CLI](https://open.rokid.com/aiui/tools/cli) · [Speech recognition](https://open.rokid.com/aiui/api/ai/speech-recognition) · [Rokid Cloud notifications](https://open.rokid.com/aiui/cloud/notifications)
