"""Optional server-side Rokid Cloud delivery for finished tasks."""
import json
import logging
import os
import time
import urllib.request


def configured_sender():
    names = ("ROKID_SK", "ROKID_ACCOUNT_ID", "ROKID_AGENT_ID")
    values = [os.getenv(name, "").strip() for name in names]
    if not any(values):
        return None
    if not all(values):
        raise ValueError("Set ROKID_SK, ROKID_ACCOUNT_ID, and ROKID_AGENT_ID together")
    secret, account, agent = values

    def send(task_id, status):
        data = {
            "message_id": task_id,
            "account_id": account,
            "message": {"agent_id": agent, "content": f"Speech Agent task {status}. Open Speech Agent to view it."},
        }
        request = urllib.request.Request(
            "https://rcs.rokid.com/metis/callback/message",
            json.dumps(data).encode(),
            {"Authorization": f"Bearer {secret}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            result = json.load(response)
        if result.get("code") != 1 or result.get("data", {}).get("success") is not True:
            raise ValueError("Rokid did not accept the notification")

    return send


def deliver(tasks, send):
    while True:
        record = tasks.next_notification()
        if record is not None:
            try:
                send(record["id"], record["status"])
            except Exception as error:
                logging.warning("Rokid task notification failed (%s)", type(error).__name__)
                tasks.defer_notification(record["id"])
            else:
                tasks.ack_notification(record["id"])
                continue
        time.sleep(3)
