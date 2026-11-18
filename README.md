# Rokid Speech Agent

Native Android app for display-equipped, APK-capable Rokid glasses running Android 12 or newer. The app runs the frontend agent loop on the glasses and calls your chosen OpenAI-compatible model host. The conversation persists across launches, with the latest 40 chat messages supplied to the model. A foreground service monitors task status while Android allows the app to run and posts Android notifications for terminal results.

```text
Speech → on-device ASR → frontend agent → chat display
                             │
                             ├─ delegate / list / steer / cancel
                             ↓
                      persistent task server → backend LLM → tools
                             │
                             └─ task status / result → display + notification
```

## Build and run

Use Android Studio with the Gradle JDK set to 17 and Android SDK Platform 35. On this Mac, the SDK is under `~/Library/Android/sdk`. For a terminal build:

```sh
export JAVA_HOME=/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home
export ANDROID_HOME="$HOME/Library/Android/sdk"
export PATH="$ANDROID_HOME/platform-tools:$PATH"
export ADB_LIBUSB=1
./gradlew assembleDebug
adb devices
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

For local development, run the backend with Python 3.9 or newer:

```sh
export AGENT_TOKEN="$(openssl rand -hex 32)"
export BACKEND_MODEL=gpt-4o
export BACKEND_OPENAI_URL=https://api.openai.com/v1
read -rs 'BACKEND_OPENAI_KEY?Backend OpenAI API key: '
export BACKEND_OPENAI_KEY
python3 backend/server.py
```

In another terminal, run `adb reverse tcp:8787 tcp:8787`. In app **Settings**, set the task server to `http://127.0.0.1:8787` and enter the value of `AGENT_TOKEN`. For use away from the laptop, deploy the server behind HTTPS and enter its public URL. The server is single-tenant. Keep the same database between restarts using `TASK_DB` if needed.

Enter the **Frontend API base URL**, **Frontend API key**, and **Frontend model** in the app. Both model hosts must support OpenAI Chat Completions with function calling. Backend model credentials stay on the server. The development app stores its frontend credentials in private Android app storage. For a shared build, configure a proxy with a scoped token to keep provider credentials off the device.

## Speech and notifications

**Speak** uses Android's on-device recognition API. It can use Rokid's built-in model if the target firmware exposes it through that API. Rokid's public Glass3 sample documents offline phrase commands and an online dictation SDK. A device-specific dictation adapter in `DeviceAsr.java` requires the exact glasses model, firmware, and the supported vendor API if it is exposed separately. Typed messages run through the same agent. The app requires microphone permission for speech and notification permission on Android 13 or newer. Force-stopping the app stops notification polling until the app is opened again.

- [Rokid Glass3 voice SDK sample](https://github.com/RokidSupport/glass3_sdk_demo/blob/main/glassdemo/README.en.md)
- [OpenAI function calling](https://developers.openai.com/api/docs/guides/function-calling)

### Rokid AI Glasses (Gen 1), firmware 1.29.013

Rokid documents free-form speech recognition for agents running inside AIUI. Its API documentation does not establish offline operation or whether firmware 1.29.013 exposes the same provider to independently installed Android APKs. A device check is required before relying on built-in ASR for this APK.

With USB debugging enabled and the glasses authorized, check the build and look for Android recognition providers:

```sh
adb devices -l
adb shell getprop ro.product.model
adb shell getprop ro.build.display.id
adb shell cmd package query-services --brief -a android.speech.RecognitionService
```

The last command is an inventory check. To verify offline dictation, install the debug APK, disable the glasses' network connections, open the app, grant microphone permission and tap **Speak**. Say an original sentence. The transcript should appear as a **You** message before any model request completes. The APK reports an error if Android does not expose an on-device provider or recognition fails. Re-enable networking for normal agent use.

- [Rokid AIUI speech recognition API](https://open.rokid.com/aiui/api/ai/speech-recognition?lang=en-US&version=0.19.0)

## Customize agent tools

- `app/src/main/java/dev/rokid/speech/FrontendTools.java` defines the frontend tools and their handlers. `Agent.java` holds the conversational instructions.
- `backend/tools.py` pairs each backend function schema with a Python handler. The included `utc_time` tool shows the contract. Register your own search, retrieval, specialized computation, or API integrations there. Keep added handlers bounded and safe to retry.
- `backend/server.py` holds backend task instructions and the worker loop. Steering requeues the same task ID with updated guidance. Cancellation suppresses stale results and stops further model and tool calls when the worker regains control. In-flight calls may finish. Interrupted jobs rerun from their stored goal and guidance after a server restart.
