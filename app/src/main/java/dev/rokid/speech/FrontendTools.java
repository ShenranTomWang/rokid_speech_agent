package dev.rokid.speech;

import static dev.rokid.speech.JsonHttp.object;
import org.json.JSONArray;
import org.json.JSONObject;

final class FrontendTools {
    interface Backend {
        String request(String path, JSONObject body) throws Exception;
    }

    static JSONArray definitions() {
        return new JSONArray()
            .put(tool("delegate", "Start a backend task", "goal"))
            .put(tool("list_tasks", "Read all backend tasks and results"))
            .put(tool("steer_task", "Revise a running task using its exact ID", "task_id", "instruction"))
            .put(tool("cancel", "Cancel a running task at the user's request", "task_id"));
    }

    private static JSONObject tool(String name, String description, String... fields) {
        JSONObject properties = object();
        for (String field : fields) {
            try {
                properties.put(field, object("type", "string"));
            } catch (org.json.JSONException error) {
                throw new IllegalArgumentException(error);
            }
        }
        return object("type", "function", "function", object(
            "name", name, "description", description, "parameters", object(
                "type", "object", "properties", properties, "required", new JSONArray(java.util.Arrays.asList(fields)),
                "additionalProperties", false
            )
        ));
    }

    static String run(String name, JSONObject args, Backend backend) throws Exception {
        return switch (name) {
            case "delegate" -> backend.request("/tasks", object("goal", args.getString("goal")));
            case "list_tasks" -> backend.request("/tasks", null);
            case "steer_task" -> backend.request(
                taskPath(args) + "/steer", object("instruction", args.getString("instruction"))
            );
            case "cancel" -> backend.request(taskPath(args) + "/cancel", object());
            default -> throw new IllegalArgumentException("Unknown tool");
        };
    }

    private static String taskPath(JSONObject args) throws Exception {
        return "/tasks/" + java.util.UUID.fromString(args.getString("task_id"));
    }
}
