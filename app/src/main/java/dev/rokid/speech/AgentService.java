package dev.rokid.speech;

import android.app.*;
import android.content.Intent;
import android.os.IBinder;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

public final class AgentService extends Service {
    private final ScheduledExecutorService poller = Executors.newSingleThreadScheduledExecutor();
    private Agent agent;
    private NotificationManager notifications;

    @Override public void onCreate() {
        super.onCreate();
        agent = new Agent(this);
        notifications = getSystemService(NotificationManager.class);
        notifications.createNotificationChannel(new NotificationChannel(
            "agent", "Agent session", NotificationManager.IMPORTANCE_LOW
        ));
        notifications.createNotificationChannel(new NotificationChannel(
            "results", "Task results", NotificationManager.IMPORTANCE_DEFAULT
        ));
        startForeground(1, notification("agent", "Rokid Speech Agent", "Watching for backend task updates").build());
        poller.scheduleWithFixedDelay(this::poll, 0, 3, TimeUnit.SECONDS);
    }

    private Notification.Builder notification(String channel, String title, String text) {
        PendingIntent open = PendingIntent.getActivity(
            this, 0, new Intent(this, MainActivity.class), PendingIntent.FLAG_IMMUTABLE
        );
        return new Notification.Builder(this, channel)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title).setContentText(text).setContentIntent(open);
    }

    private void poll() {
        String endpoint = agent.setting(3);
        String token = agent.setting(4);
        if (token.isBlank()) {
            return;
        }
        try {
            String result = JsonHttp.request(endpoint, "/tasks", token, null);
            JSONArray tasks = new JSONArray(result);
            if (!endpoint.equals(agent.setting(3)) || !token.equals(agent.setting(4))) {
                return;
            }
            var edit = agent.state.edit().putString("tasks", result).remove("task_error");
            for (int i = 0; i < tasks.length(); i++) {
                JSONObject task = tasks.getJSONObject(i);
                String id = task.getString("id");
                String status = task.getString("status");
                if (status.equals("queued") || status.equals("running")) {
                    continue;
                }
                String seen = "notified_" + id;
                if (!agent.state.getBoolean(seen, false) && notifications.areNotificationsEnabled()) {
                    notifications.notify(id, 2, notification(
                        "results", "Task " + status, task.getString("goal")
                    ).setAutoCancel(true).build());
                    edit.putBoolean(seen, true);
                }
            }
            edit.apply();
        } catch (Exception error) {
            agent.state.edit().putString("task_error", error.getMessage()).apply();
        }
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        return START_STICKY;
    }

    @Override public IBinder onBind(Intent intent) {
        return null;
    }

    @Override public void onDestroy() {
        poller.shutdownNow();
        super.onDestroy();
    }
}
