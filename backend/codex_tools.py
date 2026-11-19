"""Expose the existing backend tool registry to Codex over MCP stdio."""
import json
import sys

from tools import TOOLS


def handle(method, params):
    if method == "initialize":
        return {
            "protocolVersion": params["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "rokid_tools", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [
            {
                "name": schema["name"], "description": schema["description"],
                "inputSchema": schema["parameters"],
            }
            for schema, _ in TOOLS.values()
        ]}
    if method == "tools/call":
        try:
            output = TOOLS[params["name"]][1](**params.get("arguments", {}))
            return {"content": [{"type": "text", "text": json.dumps(output)}]}
        except Exception as error:
            return {
                "content": [{"type": "text", "text": type(error).__name__}],
                "isError": True,
            }
    raise KeyError(method)


def serve():
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            response["result"] = handle(request["method"], request.get("params", {}))
        except KeyError:
            response["error"] = {"code": -32601, "message": "Method not found"}
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    serve()
