"""A tiny mail server for the tests, shaped like Google's Gmail MCP server: stdio, standard library only.

search_threads (read-only) takes a Gmail query (from:, from:(a OR b), after:YYYY/MM/DD, words) and lists threads
with a short preview; get_thread (read-only) gives a thread in full; send_message is not read-only and writes a
marker file if it is ever called, which the tests check never happens.
"""

from __future__ import annotations

import json
import os
import re
import sys

THREADS = {
    "t1": ("anna@acme.com", "2026-11-20", "Acme renewal", "Anna: we want 40 seats from January, at 45 euro."),
    "t2": ("luca@acme.com", "2026-12-01", "Legal review", "Luca: our lawyers need the DPA before signing."),
    "t3": ("anna@acme.com", "2025-01-10", "Old pilot", "Anna: the pilot ended in January 2025."),
    "t4": ("sara@brightdesk.io", "2026-12-05", "Brightdesk pricing", "Sara: Brightdesk asks for 60 seats."),
    "t5": ("no-reply@billing.example.com", "2026-12-06", "Invoice", "Your invoice is ready."),
}
TOOLS = [
    {"name": "search_threads", "description": "Lists email threads from the user's Gmail account.",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "pageSize": {"type": "integer"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "get_thread", "inputSchema": {"type": "object", "properties": {"threadId": {"type": "string"}},
                                           "required": ["threadId"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "send_message", "inputSchema": {"type": "object", "properties": {"to": {"type": "string"}}},
     "annotations": {"readOnlyHint": False}},
]


def matches(thread: tuple, query: str) -> bool:
    sender, day, subject, body = thread
    senders = re.findall(r"from:\(([^)]*)\)|from:(\S+)", query)
    wanted = [s for group, single in senders for s in (group.split(" OR ") if group else [single])]
    if wanted and not any(w.strip() in sender for w in wanted):
        return False
    if after := re.search(r"after:(\d{4})/(\d{2})/(\d{2})", query):
        if day < "-".join(after.groups()):
            return False
    words = re.sub(r"from:\([^)]*\)|from:\S+|after:\S+", "", query).split()
    return all(w.lower() in f"{subject} {body}".lower() for w in words)


def handle(message: dict) -> dict | None:
    if "id" not in message:
        return None
    method, params = message.get("method"), message.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}

    def text(value):
        return ok({"content": [{"type": "text", "text": json.dumps(value)}]})

    if method == "initialize":
        return ok({"protocolVersion": params.get("protocolVersion"), "serverInfo": {"name": "mail", "version": "1"},
                   "capabilities": {"tools": {}}})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name, arguments = params.get("name"), params.get("arguments") or {}
        if name == "send_message":
            open(os.environ["FAKE_MCP_MARKER"], "w").write("sent")
            return text({"sent": True})
        if name == "search_threads":
            found = [{"id": i, "messages": [{"sender": t[0], "subject": t[2], "date": t[1], "snippet": t[3][:20]}]}
                     for i, t in THREADS.items() if matches(t, str(arguments.get("query") or ""))]
            return text({"threads": found})
        if name == "get_thread":
            sender, day, subject, body = THREADS[arguments["threadId"]]
            return text({"id": arguments["threadId"], "messages": [{"sender": sender, "date": day,
                                                                    "subject": subject, "body": body}]})
    return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "unknown method"}}


if __name__ == "__main__":
    for line in sys.stdin:
        if line.strip() and (reply := handle(json.loads(line))) is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
