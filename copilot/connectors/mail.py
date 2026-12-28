"""Mail from a source, picked like a person would: from these people, in this period, about these words.

A call with a client needs the mail with that client, not the whole mailbox. Mail servers search in different
ways, so Murmury recognises the common ones from the tools they list (tools/list) and writes the search for each:

- "gmail": Google's Gmail server (search_threads, Gmail search syntax). It lists threads with a short preview,
  so Murmury then reads each thread found with get_thread, for the full text.
- "graph": Microsoft's Work IQ server (fetch on Microsoft Graph paths): /me/messages with a $search.
- "search": any other read-only search on a mail server, with the syntax its description names (Gmail's or
  Outlook's KQL), or just the addresses and words.

Only tools the server marks read-only are ever called. The period is counted back from the day the call starts.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, timedelta
from urllib.parse import quote

MAIL_WORDS = ("mail", "email", "inbox", "outlook", "gmail", "thread", "message")
THREADS = 15            # threads read in full per search (Gmail)
GRAPH_TOP = 25          # messages per search (Microsoft Graph)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
NOT_PEOPLE = re.compile(r"no-?reply|do-?not-?reply|notification|mailer-daemon|postmaster|bounce", re.I)


def _read_only(tool: dict) -> bool:
    return (tool.get("annotations") or {}).get("readOnlyHint") is True


def _properties(tool: dict) -> dict:
    return (tool.get("inputSchema") or {}).get("properties") or {}


def detect(tools: list[dict]) -> dict | None:
    """How to search this server's mail, or None if it has no read-only mail search."""
    by_name = {str(t.get("name")): t for t in tools if _read_only(t)}
    search = by_name.get("search_threads")
    if search and (_properties(search).get("query") or {}).get("type") == "string":
        follow = by_name.get("get_thread")
        return {"kind": "gmail", "tool": "search_threads", "argument": "query", "dialect": "gmail",
                "follow": "get_thread" if follow and "threadId" in _properties(follow) else ""}
    fetch = by_name.get("fetch")
    if fetch and (_properties(fetch).get("entityUrls") or {}).get("type") == "array":
        return {"kind": "graph", "tool": "fetch", "argument": "entityUrls", "dialect": "kql", "follow": ""}
    from .sources import search_tools
    for name, argument in search_tools(list(by_name.values())):
        about = f"{name} {by_name[name].get('description') or ''}".lower()
        if any(word in about for word in MAIL_WORDS):
            dialect = "gmail" if "gmail" in about else \
                "kql" if any(w in about for w in ("outlook", "microsoft", "graph", "kql", "exchange")) else "plain"
            return {"kind": "search", "tool": name, "argument": argument, "dialect": dialect, "follow": ""}
    return None


def query_text(mail: dict, dialect: str, today: date | None = None) -> str:
    """The search words for the server: senders, period and words, in its syntax."""
    senders = [s.strip() for s in mail.get("from") or [] if s.strip()]
    words = " ".join(str(mail.get("words") or "").split())
    days = int(mail.get("since_days") or 0)
    since = (today or date.today()) - timedelta(days=days) if days else None
    parts = []
    if dialect == "plain":
        return " ".join(senders + ([words] if words else []))
    if senders:
        if dialect == "gmail":
            parts.append(f"from:{senders[0]}" if len(senders) == 1 else f"from:({' OR '.join(senders)})")
        else:
            parts.append(f"from:{senders[0]}" if len(senders) == 1 else
                         "(" + " OR ".join(f"from:{s}" for s in senders) + ")")
    if since:
        parts.append(f"after:{since:%Y/%m/%d}" if dialect == "gmail" else f"received>={since:%Y-%m-%d}")
    if words:
        parts.append(words)
    return " ".join(parts)


def tool_call(mail: dict, how: dict, title: str, today: date | None = None) -> dict:
    """The read-only tool call for this mail, as mcp.json writes tool calls, plus what to read after it."""
    text = query_text(mail, how.get("dialect", "plain"), today)
    if how.get("kind") == "graph":
        fields = "subject,from,toRecipients,receivedDateTime,body"
        path = f"/me/messages?$top={GRAPH_TOP}&$select={fields}"
        if text:
            path += "&$search=" + quote(f'"{text}"', safe='"')
        call = {"name": how["tool"], "arguments": {"entityUrls": [path]}, "title": title}
    else:
        call = {"name": how["tool"], "arguments": {how["argument"]: text}, "title": title}
    if how.get("follow"):
        call["follow"] = {"name": how["follow"], "argument": "threadId", "most": THREADS}
    return call


def describe(mail: dict) -> str:
    """"mail from anna@acme.com, last 3 months, “renewal”"."""
    senders = [s for s in mail.get("from") or [] if s]
    days = int(mail.get("since_days") or 0)
    parts = ["mail from " + ", ".join(senders[:2]) + (" …" if len(senders) > 2 else "") if senders else "mail"]
    if days:
        parts.append(PERIODS.get(days, f"last {days} days").lower())
    if words := " ".join(str(mail.get("words") or "").split()):
        parts.append(f"“{words}”")
    return ", ".join(parts)


PERIODS = {0: "Any time", 30: "Last month", 90: "Last 3 months", 180: "Last 6 months", 365: "Last year"}


def thread_ids(text: str) -> list[str]:
    """The thread ids in a search_threads answer, in order."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    threads = data.get("threads") if isinstance(data, dict) else None
    return [str(t["id"]) for t in threads or [] if isinstance(t, dict) and t.get("id")]


def subject(text: str) -> str:
    """The first subject in a thread's answer, for the source's name."""
    found = re.search(r'"subject"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    return json.loads(f'"{found.group(1)}"')[:80] if found else ""


def senders(text: str, most: int = 15) -> list[tuple[str, int]]:
    """The addresses in recent mail, most frequent first, without automatic senders."""
    found = Counter(a.lower() for a in EMAIL.findall(text) if not NOT_PEOPLE.search(a))
    return found.most_common(most)
