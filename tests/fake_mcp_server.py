"""A tiny MCP server for the tests, standard library only: stdio, or the handler of an HTTP server.

Resources: two notes listed over two pages, plus file:///secret.md that is readable but not listed.
Tools: lookup (read-only), delete_all (not read-only: calling it writes a marker file, which the tests check
never appears), unmarked (no annotations).
"""

from __future__ import annotations

import json
import os
import sys

NOTES = {
    "note://pricing": ("Pricing", "The Pro plan costs 49 euro per seat per month."),
    "note://support": ("Support", "Support answers within 4 hours, 24/7."),
}
HIDDEN = {"file:///secret.md": "Discount ceiling: 15 percent."}
TOOLS = [
    {"name": "lookup", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "search_mixed", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "search_refused_link", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "search_structured", "inputSchema": {"type": "object", "properties": {"mode": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "search_error", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}},
    {"name": "delete_all", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": False}},
    {"name": "unmarked", "inputSchema": {"type": "object"}},
]


def handle(message: dict) -> dict | None:
    """The reply to one JSON-RPC message, or None for a notification."""
    if "id" not in message:
        return None
    method, params = message.get("method"), message.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}

    if method == "initialize":
        return ok({"protocolVersion": params.get("protocolVersion"), "serverInfo": {"name": "fake", "version": "1"},
                   "capabilities": {"resources": {}, "tools": {}}})
    if method == "resources/list":
        uris = list(NOTES)
        page = uris[1:] if params.get("cursor") == "2" else uris[:1]
        result = {"resources": [{"uri": u, "name": NOTES[u][0]} for u in page]}
        if not params.get("cursor"):
            result["nextCursor"] = "2"
        return ok(result)
    if method == "resources/read":
        uri = params.get("uri")
        text = NOTES[uri][1] if uri in NOTES else HIDDEN.get(uri)
        if text is None:
            return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32002, "message": "Resource not found"}}
        return ok({"contents": [{"uri": uri, "mimeType": "text/plain", "text": text},
                                {"uri": uri, "mimeType": "image/png", "blob": "AAAA"}]})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "lookup":
            query = args.get("query", "")
            return ok({"content": [{"type": "text", "text": f"Found for {query}: renewal on 1 March."}]})
        if name == "search_mixed":
            return ok({"content": [
                {"type": "text", "text": "Search summary for Acme."},
                {"type": "resource", "resource": {
                    "uri": "note://embedded", "mimeType": "text/plain", "text": "Embedded contract: 24 months."}},
                {"type": "resource_link", "uri": "file:///secret.md", "name": "Secret discount"},
            ]})
        if name == "search_refused_link":
            return ok({"content": [
                {"type": "text", "text": "Linked note:"},
                {"type": "resource_link", "uri": "note://forbidden", "name": "Forbidden note"},
            ]})
        if name == "search_structured":
            mode = args.get("mode")
            if mode == "deep":
                data: dict = {"leaf": "bottom"}
                for i in range(40):
                    data = {f"level_{i}": data}
                return ok({"content": [], "structuredContent": data})
            if mode == "large":
                return ok({"content": [], "structuredContent": {f"k_{i}": "x" * 200 for i in range(2000)}})
            return ok({"content": [], "structuredContent": {
                "account": "Acme",
                "owner": {"name": "Ada", "region": "EMEA"},
                "tags": ["enterprise", "renewal"],
            }})
        if name == "search_error":
            return ok({"isError": True, "content": [{"type": "text", "text": "backend unavailable"}]})
        if marker := os.environ.get("FAKE_MCP_MARKER"):
            open(marker, "w").write("called")
        return ok({"content": [{"type": "text", "text": "done"}]})
    return {"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": "Method not found"}}


def main() -> None:
    print("fake MCP server starting", flush=True)  # noise on stdout: the client must skip it
    pinged = False
    for line in sys.stdin:
        message = json.loads(line)
        if message.get("method") == "resources/list" and not pinged:
            pinged = True  # ask the client something first, as servers may
            print(json.dumps({"jsonrpc": "2.0", "id": "ping-1", "method": "ping"}), flush=True)
            json.loads(sys.stdin.readline())  # its answer
        reply = handle(message)
        if reply is not None:
            print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
