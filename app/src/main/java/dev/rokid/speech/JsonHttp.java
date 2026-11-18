package dev.rokid.speech;

import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import org.json.JSONArray;
import org.json.JSONObject;

final class JsonHttp {
    static JSONObject object(Object... fields) {
        JSONObject result = new JSONObject();
        try {
            for (int i = 0; i < fields.length; i += 2) {
                result.put((String) fields[i], fields[i + 1]);
            }
        } catch (org.json.JSONException error) {
            throw new IllegalArgumentException(error);
        }
        return result;
    }

    static JSONArray array(String value) {
        try {
            return new JSONArray(value);
        } catch (org.json.JSONException error) {
            throw new IllegalStateException(error);
        }
    }

    static String request(String base, String path, String token, JSONObject body) throws IOException {
        if (!base.startsWith("https://") && !base.matches("http://127[.]0[.]0[.]1(:[0-9]+)?(/.*)?")) {
            throw new IOException("Endpoint must use HTTPS or localhost through adb reverse.");
        }
        URL url = new URL(base.replaceAll("/+$", "") + path);
        HttpURLConnection connection = (HttpURLConnection) url.openConnection();
        try {
            connection.setConnectTimeout(8000);
            connection.setReadTimeout(60000);
            connection.setInstanceFollowRedirects(false);
            if (!token.isBlank()) {
                connection.setRequestProperty("Authorization", "Bearer " + token);
            }
            if (body != null) {
                connection.setRequestMethod("POST");
                connection.setRequestProperty("Content-Type", "application/json");
                connection.setDoOutput(true);
                try (var stream = connection.getOutputStream()) {
                    stream.write(body.toString().getBytes(StandardCharsets.UTF_8));
                }
            }
            int code = connection.getResponseCode();
            if (code < 200 || code >= 300) {
                throw new IOException("Endpoint returned HTTP " + code);
            }
            try (var stream = connection.getInputStream()) {
                var output = new java.io.ByteArrayOutputStream();
                byte[] buffer = new byte[8192];
                int count;
                while ((count = stream.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                return new String(output.toByteArray(), StandardCharsets.UTF_8);
            }
        } finally {
            connection.disconnect();
        }
    }
}
