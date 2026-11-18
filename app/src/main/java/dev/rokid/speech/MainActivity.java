package dev.rokid.speech;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.widget.*;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final java.util.concurrent.ExecutorService TURNS = Executors.newSingleThreadExecutor();
    private Agent agent;
    private DeviceAsr asr;
    private EditText input;
    private TextView chat;
    private TextView tasks;
    private TextView status;
    private ScrollView conversation;

    private final SharedPreferences.OnSharedPreferenceChangeListener changed = (state, key) -> {
        if ("chat".equals(key)) {
            renderChat();
        }
        if ("tasks".equals(key) || "task_error".equals(key)) {
            renderTasks();
        }
        if ("turn_status".equals(key)) {
            status.setText(state.getString("turn_status", ""));
        }
    };

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        agent = new Agent(this);
        LinearLayout root = column();
        int pad = Math.round(12 * getResources().getDisplayMetrics().density);
        root.setPadding(pad, pad, pad, pad);
        setContentView(root);

        LinearLayout header = new LinearLayout(this);
        TextView title = new TextView(this);
        title.setText("Rokid Speech Agent");
        title.setTextSize(20);
        header.addView(title, new LinearLayout.LayoutParams(0, -2, 1));
        header.addView(button("Settings", this::settings));
        root.addView(header);

        conversation = new ScrollView(this);
        chat = new TextView(this);
        chat.setTextSize(16);
        conversation.addView(chat);
        root.addView(conversation, new LinearLayout.LayoutParams(-1, 0, 3));

        TextView taskTitle = new TextView(this);
        taskTitle.setText("Backend tasks");
        root.addView(taskTitle);
        ScrollView taskScroll = new ScrollView(this);
        tasks = new TextView(this);
        taskScroll.addView(tasks);
        root.addView(taskScroll, new LinearLayout.LayoutParams(-1, 0, 2));

        status = new TextView(this);
        root.addView(status);
        LinearLayout composer = new LinearLayout(this);
        input = new EditText(this);
        input.setHint("Message");
        input.setSingleLine();
        composer.addView(input, new LinearLayout.LayoutParams(0, -2, 1));
        composer.addView(button("Speak", this::speak));
        composer.addView(button("Send", () -> {
            String text = input.getText().toString();
            if (!text.isBlank()) {
                input.setText("");
                send(text);
            }
        }));
        root.addView(composer);

        asr = new DeviceAsr(this::send, status::setText);
        agent.state.registerOnSharedPreferenceChangeListener(changed);
        renderChat();
        renderTasks();
        startForegroundService(new Intent(this, AgentService.class));
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 2);
        }
    }

    private LinearLayout column() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        return layout;
    }

    private Button button(String label, Runnable action) {
        Button button = new Button(this);
        button.setText(label);
        button.setOnClickListener(view -> action.run());
        return button;
    }

    private void send(String text) {
        TURNS.execute(() -> {
            agent.state.edit().putString("turn_status", "Thinking…").apply();
            try {
                agent.reply(text.strip());
                agent.state.edit().remove("turn_status").apply();
            } catch (Exception error) {
                agent.state.edit().putString("turn_status", "Chat error: " + error.getMessage()).apply();
            }
        });
    }

    private void renderChat() {
        var history = JsonHttp.array(agent.state.getString("chat", "[]"));
        var lines = new StringBuilder();
        for (int i = 0; i < history.length(); i++) {
            var message = history.optJSONObject(i);
            lines.append(message.optString("role").equals("user") ? "You" : "Agent")
                .append("  ").append(message.optString("content")).append("\n\n");
        }
        chat.setText(lines.toString());
        conversation.post(() -> conversation.fullScroll(View.FOCUS_DOWN));
    }

    private void renderTasks() {
        var records = JsonHttp.array(agent.state.getString("tasks", "[]"));
        var lines = new StringBuilder(agent.state.getString("task_error", ""));
        for (int i = 0; i < records.length(); i++) {
            var task = records.optJSONObject(i);
            lines.append(task.optString("status")).append("  ").append(task.optString("goal")).append("\n");
            String output = task.optString("output");
            if (!output.isEmpty()) {
                lines.append(output).append("\n");
            }
            lines.append("\n");
        }
        tasks.setText(lines.length() == 0 ? "No tasks yet" : lines.toString());
    }

    private void settings() {
        String[] labels = {"Frontend API base URL", "Frontend API key", "Frontend model", "Task server URL", "Task server token"};
        LinearLayout fields = column();
        EditText[] entries = new EditText[labels.length];
        for (int i = 0; i < labels.length; i++) {
            TextView label = new TextView(this);
            label.setText(labels[i]);
            fields.addView(label);
            EditText entry = new EditText(this);
            entry.setSingleLine();
            if (i == 1 || i == 4) {
                entry.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
            }
            entry.setText(agent.setting(i));
            fields.addView(entry);
            entries[i] = entry;
        }
        ScrollView scroll = new ScrollView(this);
        scroll.addView(fields);
        new AlertDialog.Builder(this).setTitle("Agent settings").setView(scroll)
            .setNegativeButton("Cancel", null)
            .setPositiveButton("Save", (dialog, button) -> {
                var edit = agent.state.edit();
                for (int i = 0; i < entries.length; i++) {
                    edit.putString(Agent.KEYS[i], entries[i].getText().toString().strip());
                }
                edit.remove("tasks").remove("task_error").apply();
            }).show();
    }

    private void speak() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
        } else {
            asr.start(this);
        }
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request == 1 && results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) {
            asr.start(this);
        }
    }

    @Override protected void onStop() {
        asr.close();
        super.onStop();
    }

    @Override protected void onDestroy() {
        agent.state.unregisterOnSharedPreferenceChangeListener(changed);
        super.onDestroy();
    }
}
