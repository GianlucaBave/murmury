---
title: Sources
description: Bring documents from Notion, SharePoint, a wiki or a shared folder into a call through MCP servers, read-only and with each person's own access.
---

# Sources

Sources are your company's tools, connected through the [Model Context Protocol](https://modelcontextprotocol.io)
(MCP), the open standard many apps use to give AI assistants context. You connect a source once, on the
Sources page. Then each call picks what it needs from it, such as the client's folder on SharePoint, the mail with
the client or a contract, and Murmury reads that when the call starts, next to the documents you dropped.

## The rules every source follows

- **Read-only.** Murmury reads resources. It calls a tool only when the server marks it read-only
  (`readOnlyHint`), so it cannot write, send or delete anything through a source.
- **Each person's own access.** Everyone connects with their own account, so a call sees only what that person
  may already see.
- **Nothing kept.** What a source returns stays in memory for the call, like the documents.
- **Secrets stay in the credential store.** Tokens and sign-ins go to the macOS Keychain or Windows Credential
  Manager, never into a file.
- **Limits.** At most 50 resources and 300,000 characters (about 75,000 tokens) per server; anything beyond
  that is left out with a warning.

## The Sources page

> **Next release:** The Sources page, signing in and lookups are in the source code on GitHub and come with
> the next version of the app. In Murmury 0.2, add servers by editing [`mcp.json`](mcp-json.md).

Open the home screen and choose **Sources** in the sidebar. Each server shows its icon, where it comes from
(yours, or set by your organization), whether it connects, and what Murmury can read from it.

### Add a server

Paste a server's address, like `https://mcp.example.com/mcp`, or its JSON in the shape other MCP apps use
(a `"mcpServers"` block or a single server), give it a name, and press **Add**. If your IT gave you a client ID
for that server, enter it in the same form. Or pick one of the servers under **Ready to add**: **Microsoft
Learn** (Microsoft's documentation, no account) or **Notion** (your Notion pages, sign in with your Notion
account).

A token you paste goes to the credential store, never into the file. A server that runs a program on your
computer (a `"command"`) is added only after you confirm it, because the program runs with your permissions.

Press **Check** on a row to connect to the server and count what Murmury can read from it.

### Sign in

When a server needs an account, its row shows **Sign in**. Your browser opens, you sign in there (never in
Murmury), and the tokens go to the credential store. Murmury refreshes them when they expire. **Sign out**
forgets the sign-in on this computer.

This is the MCP authorization flow other MCP apps use: OAuth 2.1 with PKCE, with the answer coming back to
`http://127.0.0.1` on your computer. Murmury registers itself when the server allows it, as Notion does. For
servers where the company must register the app first, such as Microsoft 365 or Google Workspace, IT gives
Murmury a client ID. See [Sign-in options](mcp-json.md#oauth).

### Choose what to look up

Some servers search rather than list documents. For those, Murmury asks what to look up, such as "Acme
renewal" or "pricing 2027", and calls the server's read-only search tool with those words. Use **Choose lookup**
or **Change lookup** on the server's row. This is what a new call starts with; each call can change it.

## Pick what each call needs

> **Next release:** Picking sources in each call is in the source code on GitHub and comes with the next
> version of the app. In Murmury 0.2, every call reads every source.

A call with a client needs that client's material, not the whole company's. In the call form, under **From your
sources**, every connected source has a row with what the call uses from it, and **Choose**:

- **Folders and documents.** Murmury lists what the source has, as folders. Tick a folder to link it: the call
  reads the folder as it is when the call starts, so documents added to it later are read too. Or tick single
  documents. The filter box finds a folder or a document by name.
- **Searches.** When the source can search, such as a mailbox, a chat app or a wiki, add the words to search for:
  the client's name, an email address, a chat's name. Each search runs when the call starts, and what it finds is
  read.

- **Mail.** For a mailbox, **Choose** asks whose mail and from when instead of a bare search: **From** takes
  addresses or whole domains (`anna@example.com, example.com`), **Who wrote recently** lists the people who wrote to
  you most in the last 3 months to tick, **Since** sets the period (counted back from the day of the call), and
  words are optional. Murmury never reads the whole mailbox: a mail search needs people or words. It knows
  Google's Gmail server (each thread found is then read in full), Microsoft's Work IQ server (`/me/messages`
  with a search) and other mail servers whose read-only search describes itself as mail.

The choice is saved with the call, so the next call with the same client starts with it. **✕** on a row stops
using that source in this call. A source the call does not use is not contacted at all.

A new call starts with what the source's settings name for every call (`resources` and `tools` in
[mcp.json](mcp-json.md), or in your organization's settings), and nothing else. A call saved before this release
keeps reading everything its sources list, until you change it.

For a folder on your computer or a network share, you don't need a source: use **+ Folder** next to the
documents (see [Documents](documents.md#folders)).

### Remove a server

Press **Remove** on its row. This also signs you out and deletes the secrets Murmury stored for it. Servers set by your organization are shown but
cannot be removed.

## Servers set by your organization

IT can list the servers for everyone with `mcp_servers` in the [managed settings](managed-settings.md). They show
on the Sources page with "set by your organization", and in every call form, where each person picks what that
call needs, within their own access. When the managed settings are locked, people cannot add
their own servers, and their own `mcp.json` is ignored.

## Which servers to use

Any server that follows the MCP specification works, over HTTP or as a program on the computer. Common
choices:

| You keep documents in | Use |
|---|---|
| Notion | Notion's hosted server, `https://mcp.notion.com/mcp` (ready on the Sources page) |
| A folder on the computer or a network share | `@modelcontextprotocol/server-filesystem` (see the [example](mcp-json.md#a-shared-folder)) |
| SharePoint, OneDrive, Outlook | An MCP server for Microsoft 365 that your company runs or approves, with a client ID from IT |
| Google Drive, Gmail | An MCP server for Google Workspace that your company runs or approves |
| An internal wiki or knowledge base | Its MCP server, or one your developers build with an MCP SDK |

The [mcp.json reference](mcp-json.md) has every option and complete examples.
