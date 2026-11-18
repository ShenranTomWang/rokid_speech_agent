package dev.rokid.speech;

import android.content.Context;
import android.content.Intent;
import android.os.Bundle;
import android.speech.RecognitionListener;
import android.speech.RecognizerIntent;
import android.speech.SpeechRecognizer;
import java.util.function.Consumer;

/** Uses the firmware's Android on-device recognition provider when it exposes one. */
final class DeviceAsr implements RecognitionListener {
    private SpeechRecognizer recognizer;
    private final Consumer<String> result;
    private final Consumer<String> status;

    DeviceAsr(Consumer<String> result, Consumer<String> status) {
        this.result = result;
        this.status = status;
    }

    void start(Context context) {
        close();
        if (!SpeechRecognizer.isOnDeviceRecognitionAvailable(context)) {
            status.accept("This firmware does not expose an Android on-device dictation service.");
            return;
        }
        recognizer = SpeechRecognizer.createOnDeviceSpeechRecognizer(context);
        recognizer.setRecognitionListener(this);
        Intent request = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
            .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            .putExtra(RecognizerIntent.EXTRA_PREFER_OFFLINE, true);
        recognizer.startListening(request);
        status.accept("Listening…");
    }

    void close() {
        if (recognizer != null) {
            recognizer.destroy();
            recognizer = null;
        }
    }

    @Override public void onResults(Bundle data) {
        var matches = data.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION);
        if (matches != null && !matches.isEmpty()) {
            result.accept(matches.get(0));
        } else {
            status.accept("No speech recognized.");
        }
    }

    @Override public void onError(int code) {
        status.accept("On-device recognition error " + code);
    }

    @Override public void onReadyForSpeech(Bundle data) {}
    @Override public void onBeginningOfSpeech() {}
    @Override public void onRmsChanged(float rms) {}
    @Override public void onBufferReceived(byte[] buffer) {}
    @Override public void onEndOfSpeech() {}
    @Override public void onPartialResults(Bundle data) {}
    @Override public void onEvent(int type, Bundle data) {}
}
