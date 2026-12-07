# Rokid Speech Agent

The AIUI frontend uses Rokid's host speech recognition, keeps a local chat history across page launches, and defaults to Rokid’s native AIUI model and supports a custom OpenAI-compatible chat endpoint. It delegates longer work to a Python task server. Tasks run independently of the glasses page and are persisted in SQLite. The chat panel shows task badges while work is active.

## Install on Rokid glasses

Install Node.js 20+, Android Platform Tools (`adb`), and the Rokid CLI (`npm install -g @yodaos-pkg/aix-cli`). From the repository root, build the package with the default `aiui/config.js` so the glasses can obtain their settings through QR pairing:

```sh
mkdir -p dist
aix check ./aiui
aix pack ./aiui -o dist/rokid_speech_agent.aix
```

Connect the glasses with a USB data cable, enable USB debugging on the glasses, and accept the computer authorization prompt. In the `adb devices -l` output, the glasses should show as `device`. Then check Rokid Developer Mode, enable it if needed, and install and launch the package:

```sh
adb devices -l
aix device
aix device set-dev
aix install ./dist/rokid_speech_agent.aix
aix launch-page ./dist/rokid_speech_agent.aix
```

Start the [task server](#task-server-and-model-configuration) and generate a pairing QR in its settings UI. On the glasses, press **Enter** on the **Pairing required** screen and scan that QR to connect the app. The laptop development frontend is a separate preview. For a later update, rebuild and install the new package using the same project agent ID.

Target hardware is Rokid AI Glasses Gen 1, firmware `1.29.013`. Confirm that its installed AIUI runtime supports the package, microphone capture, speech recognition and key input. To check offline dictation separately from the network-dependent model, disable glasses networking, press **Enter** to start live transcription and **Enter** again to finish, and verify an original sentence appears as a **YOU** message. App speech access and offline recognition on that firmware require hardware verification.

## Install wirelessly without a USB data cable

### Use AIUI Studio and the Hi Rokid app

This is Rokid's documented cable-free route. You’ll need a Rokid account, the Hi Rokid phone app connected to your glasses, and internet access. This uses Studio's cloud resource sync for device testing.

1. Sign in to [AIUI Studio Global](https://aiui-global.rokid.com/) with the Rokid account you use in Hi Rokid. Create a project using **Local import** and select this repository’s `aiui` folder. Use the default `aiui/config.js` so the upload contains no API keys. [Rokid Studio quickstart](https://open.rokid.com/aiui/guide/quickstart/quickstart?lang=en-US&version=0.19.0)
2. In Studio, open **Build & Review**, choose **AIX Packaging**, and save the agent information. Wait for the upload to finish. Use the name **Rokid Speech Agent** when prompted. [Rokid device debugging guide](https://open.rokid.com/aiui/guide/debug/real_device_debug?lang=en-US&version=latest)
3. In **Hi Rokid**, connect your glasses and open **Settings → Developer Options → AIUI → Update glasses resource**. Wait for the app to confirm that the glasses downloaded the resource package. Then say **“Hi Rokid, open the Rokid Speech Agent.”** If that menu is missing, check that the phone app is current, the glasses are connected, and you’re signed in to the same account as Studio. [Rokid device debugging guide](https://open.rokid.com/aiui/guide/debug/real_device_debug?lang=en-US&version=latest)
4. Start the [task server](#task-server-and-model-configuration) and generate its pairing QR. On the glasses, press **Enter** at **Pairing required** and scan the backend QR. For an app update, package and save a new version in the same Studio project, then repeat the resource update in Hi Rokid.

### Install the local package over Wi-Fi ADB, if available

Use this option if the glasses themselves expose Android **Wireless debugging → Pair device with pairing code**. The **Glasses ADB debugging** toggle in Hi Rokid alone does not supply a wireless pairing address. Availability of Android Wireless debugging on the Gen 1 target firmware is unverified. If you can’t open the pairing screen, use the Studio route above. [Android wireless debugging](https://developer.android.com/tools/adb#connect-to-a-device-over-wi-fi)

1. Put your computer and glasses on the same Wi-Fi network. Enable **Wireless debugging** on the glasses and open the pairing-code screen. Run the commands below with the addresses shown on the glasses. Enter the pairing code when prompted. The pairing port and the debugging port can differ.

   ```sh
   adb pair GLASSES_IP:PAIRING_PORT
   adb connect GLASSES_IP:DEBUGGING_PORT
   adb devices -l
   ```

2. Once the glasses appear as `device`, install and launch the package from the repository root. Use the serial shown by `adb devices -l` in each command. Run `set-dev` only if `aix device` reports that Rokid Developer Mode is off. [Rokid CLI reference](https://open.rokid.com/aiui/tools/cli?lang=en-US&version=latest)

   ```sh
   aix device -s GLASSES_SERIAL
   aix device set-dev -s GLASSES_SERIAL
   aix install ./dist/rokid_speech_agent.aix -s GLASSES_SERIAL
   aix launch-page ./dist/rokid_speech_agent.aix -s GLASSES_SERIAL
   ```

3. Scan the task server’s pairing QR as described above.

## Glasses controls

Press **Enter** to start speech recognition. The host chooses the language and sends a final transcript when recognition ends. Press **Enter** again to stop listening and request the final transcript. Press **Backspace** while recording to discard the draft. The green dot uses speech activity events because the host recognition API does not report audio amplitude. **Up** and **Down** move the cursor between messages and the new-message composer. Press **Enter** on a selected message to record a reply to it. Active tasks appear as badges at the top right.

## Laptop development frontend

With the AIX and Codex CLIs installed, run this from the repository root:

```sh
python3 backend/dev_frontend.py
```

Open [the laptop preview](http://127.0.0.1:8790/). Save the frontend's OpenAI-compatible base URL, API key, and model in the control panel, then use **Send message** to submit typed input. To reply to a message, select it in the glasses preview before sending. Delegated task requests and replies use the local backend and its normal Codex configuration. Set `BACKEND_OPENAI_URL` and `BACKEND_OPENAI_KEY` in the launch environment if your Codex backend requires a custom provider.

The launcher binds to loopback and stores tasks and frontend API settings in `dev_tasks.sqlite` by default. The database is owner-only and contains the saved frontend key. The panel restores the settings on reload and after restarting the launcher. Leaving the key field blank keeps the saved key when the base URL matches. Restart the launcher after changing source files to rebuild the preview.

## Task server and model configuration

Install `uv` and `cloudflared` (on macOS, `brew install cloudflared`). Run these commands from the repository root. The backend requires Python 3.9 or newer.

```sh
export AGENT_TOKEN="$(openssl rand -hex 32)"
printf '%s\n' "$AGENT_TOKEN"
uv sync --project backend --locked
uv run --project backend --locked python backend/server.py
```

Install the Codex CLI on the server and run `codex login` to sign in with your ChatGPT account. **ChatGPT sign-in** is the default for delegated tasks. In the backend settings, choose **Codex default** or select a model from the CLI’s catalog for that account. Each task runs in a temporary workspace and saves its reply in SQLite. Set `BACKEND_MODEL` to override the default model, `BACKEND_CODEX_BIN` to select a CLI executable, or `BACKEND_CODEX_TIMEOUT` to change the 600-second execution limit.

For an API-key setup, select **Custom Responses API endpoint** and enter the model, base URL, and key in the backend settings. A blank base URL uses `https://api.openai.com/v1`. For environment-only setup, including the laptop dev frontend, use `BACKEND_PROVIDER=custom` with `BACKEND_OPENAI_KEY` and optionally `BACKEND_OPENAI_URL`. Existing custom configurations continue to select the custom provider until another provider is saved. Delegated tasks use Codex’s built-in tools.

The user can request a Codex model ID and permission mode when delegating, reusing, or steering a task. The tools accept optional `model` and `permission` fields. `approve_for_me` uses automatic review. `read_only` and `workspace_write` run within their respective sandboxes without interactive approval. Reuse and steering inherit the existing task’s settings unless explicitly overridden.

To allow delegated Codex tasks to read, write, edit, and execute outside their temporary workspace, choose **Full access (no Codex sandbox)** under **Default task permission** in backend settings. For a laptop dev launch, set `BACKEND_PERMISSION=full_access` before starting the server. Full access runs without Codex approval prompts and uses the backend server account’s OS permissions. A saved backend setting takes precedence over the environment default.

The backend starts a Cloudflare Quick Tunnel automatically and uses its public HTTPS address in the pairing QR. The settings UI stays on the local listener. Quick Tunnel addresses change when the backend restarts, so pair again after a restart.

1. Open `http://127.0.0.1:8787/` on the backend computer and unlock the settings UI with `AGENT_TOKEN`.
2. Under **Glasses chat model**, keep **Rokid native** to use the AIUI runtime’s model without a separate provider key, or choose **Custom endpoint** and enter the model ID, Chat Completions base URL, and API key. Configure delegated Codex separately.
3. Save the settings. Once the server prints `Glasses HTTPS tunnel:`, select **Generate pairing QR**. On the glasses, press **Enter** on the **Pairing required** screen and scan the QR. If the tunnel is unavailable, check the server log and confirm `cloudflared` is on your `PATH`.

To keep glasses paired across backend reboots, use a stable HTTPS hostname and the same database file on each start. Set `AGENT_PUBLIC_URL` to the stable URL and `AGENT_DEVICE_PORT=8788`, then point your HTTPS reverse proxy or named tunnel at `http://127.0.0.1:8788`. The settings UI stays on port 8787. Pair once using a QR generated for the stable hostname. A device previously paired to a Quick Tunnel needs to scan that QR once to update its saved address.

The one-time QR expires after five minutes. An unredeemed QR remains valid for the rest of that window across a backend restart at the same address. Once redeemed, the glasses save the pairing in local storage and reuse it after closing and reopening the frontend. Temporary network failures leave the pairing saved. Pairing grants one logical glasses installation access to tasks and the frontend model proxy. Pairing another installation, explicitly revoking access, or saving changed settings revokes the previous glasses token. When the backend confirms revocation, the glasses return to the pairing screen. Generate and scan a fresh QR to resume. Saving identical settings keeps the current pairing. Model keys stay server-side in the task database, so protect the database and backups as credentials. Backend model and permission defaults apply to new tasks. Existing tasks keep their selections unless steered with an override.

Paired glasses check the frontend provider at the start of each turn. In native mode, the app uses AIUI's `LanguageModel` for chat and history compaction. The app handles native tool-call events and supplies results as text in the next model request. In custom mode, it uses Chat Completions function calling through the backend. If the native model is unavailable on the target runtime, choose **Custom endpoint**.

Private builds can opt into a direct endpoint with `modelProvider: 'custom'` and the usual model settings in `aiui/config.js`. QR pairing takes precedence.

Earlier values saved on the same AIUI installation still work, and explicitly configured fields override them. Treat packages built with keys as private and keep credentials out of version control. Use a scoped token and keep the provider key on the proxy for a shared deployment. Chat history is stored in AIUI local storage. Custom frontend endpoints need Chat Completions with function calling. Browser preview requests also require the configured endpoints to allow the preview origin when they are cross-origin.

The server is single-tenant. By default it opens `tasks.sqlite` from the repository root regardless of the launch directory. If your existing database is elsewhere, set `TASK_DB` to its absolute path before restarting.

## Task completion

To receive completion notifications even while the page is closed, set `ROKID_SK`, `ROKID_ACCOUNT_ID` (with glasses bound to that account), and `ROKID_AGENT_ID` on the server. It queues a Rokid Cloud notification in the same SQLite transaction as each completion or failure, and retries failed sends with the task ID as the deduplication key. Keep Rokid credentials off the device and out of the repository.

Finished tasks stay in SQLite after delivery. Acknowledgment clears them from the pending inbox. The page appends the backend's final reply directly to chat under **Subagent - <task title>**, without calling the frontend model. New results quote the user message that triggered delegation or reuse. Older records may lack the original message. On open, reconnect, and during visible polling, the page fetches pending results. If an acknowledgment is lost, task IDs prevent duplicate chat entries. The inbox replays existing unacknowledged results from the same database. Acknowledgments apply to this single-tenant deployment and assume one logical frontend. Rokid push acceptance is independent of the frontend receipt.

## Frontend web search

Set `searchKey` in the private AIUI configuration to enable `web_search`. The glasses call Brave over HTTPS and receive up to five results with titles, URLs, and snippets. The frontend model uses those results to answer with source URLs. Browser preview is subject to Brave's CORS policy. Verify live search on glasses. Task delegation, status, steering, and cancellation use the task server.

## Frontend context and memory

Live chat history survives page reopen in the AIUI installation. The frontend sends recent messages and a rolling semantic summary under `[n history messages not shown]`. The default request budget is 48,000 serialized characters. Set `contextCharacters` in the private AIUI configuration to tune this estimate for the model's context size. Old messages remain available as exact text.

- `search_history` searches the archived portion of chat. `peek_history` returns up to 100 messages immediately before the recent context. Each saves its full output as a local file and returns a short preview.
- `read_file` reads saved history results and tool outputs that exceeded the inline size limit. Start at offset `"0"` and follow `next_offset` to continue.
- `facts.md` is the persistent Markdown file for important facts. The agent uses `read_memory` and `edit_memory` to read and update it. The model receives a bounded excerpt automatically. Editing requires a matching read result from the current turn, and the file must still match the read snapshot. For empty memory, read it first and then pass an empty `old_text`.
- AIUI stores these files and chat history in its local storage. They are scoped to this installation and subject to its storage quota.

## Customize tools

- Frontend tools live in `aiui/tools/`. Add one JavaScript file per tool, call `register({ name, description, fields }, handler)`, and import the module from `aiui/tools/index.js`. A handler receives decoded arguments and a context containing settings, the cancellation signal, and a task-server request function. Use the latter for delegation-related tools.
- `list_active_tasks` lists queued and running tasks. `list_all_tasks` includes historical tasks and final replies. `reuse_task` queues a follow-up with a new ID, using the completed task’s goal, steering instructions, and final reply as context. Earlier records remain available.
- Steering requeues the same task ID with revised guidance. Cancellation suppresses stale results. In-flight provider requests may finish. Interrupted jobs rerun from their stored goal and guidance after a restart.

[AIUI CLI](https://open.rokid.com/aiui/tools/cli) · [Speech recognition](https://open.rokid.com/aiui/api/ai/speech-recognition) · [Rokid Cloud notifications](https://open.rokid.com/aiui/cloud/notifications)
