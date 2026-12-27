---
title: Sources
description: Bring documents from Notion, SharePoint, a wiki or a shared folder into a call through MCP servers, read-only and with each person's own access.
---

# Sources

Sources are your company's tools, connected through the [Model Context Protocol](https://modelcontextprotocol.io)
(MCP), the open standard many apps use to give AI assistants context. Before a call starts, Murmury reads what
each source offers and adds it to the call material, next to the documents you dropped.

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

Some servers search rather than list documents. For those, Murmury asks what to look up before each call, such
as "Acme renewal" or "pricing 2027", and calls the server's read-only search tool with those words. Use
**Choose lookup** or **Change lookup** on the server's row.

### Remove a server

Press **Remove** on its row. This also signs you out and deletes the secrets Murmury stored for it. Servers set by your organization are shown but
cannot be removed.

## Servers set by your organization

IT can list the servers for everyone with `mcp_servers` in the [managed settings](managed-settings.md). They show
on the Sources page with "set by your organization". When the managed settings are locked, people cannot add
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

## Use a SQLite price list

Murmury can read a local SQLite file without an MCP server. It opens the database read-only and runs your
query once, before the call. The result is a snapshot. If a price changes during the call, start a new call
to pick up the change.

### Try a small shop database

In a new database called `shop.db` in your home folder, run this SQL with a SQLite editor and save the changes.
With the SQLite command line, open a terminal in your home folder, run `sqlite3 shop.db`, paste the SQL and
enter `.quit` on its own line.

```sql
CREATE TABLE prices (item TEXT, price_usd INTEGER);
INSERT INTO prices VALUES ('Desk lamp', 29), ('Notebook', 4);
```

Create `sqlite.json` next to [`mcp.json`](mcp-json.md). Create the folder if needed.

| System | File |
|---|---|
| Windows | `%APPDATA%\Murmury\sqlite.json` |
| macOS | `~/Library/Application Support/Murmury/sqlite.json` |
| Linux | `~/.config/murmury/sqlite.json` or `$XDG_CONFIG_HOME/murmury/sqlite.json` if set |

If you set `MURMURY_MCP_CONFIG`, use the folder containing the file it points to.

```json
[
  {
    "label": "Shop prices",
    "path": "~/shop.db",
    "query": "SELECT item, price_usd FROM prices ORDER BY item"
  }
]
```

Save this list in `sqlite.json`. Each entry gives the source a name (`label`), points to a database file
(`path`) and selects the rows and columns to include in the call (`query`). The `~` stands for your home
folder. For a different location on Windows, you can use forward slashes, for example `C:/Data/shop.db`.

Turn on sources in **Answer style**, choose **Start Listening** and ask “How much is the desk lamp in US
dollars?” Look for **$29** with **Shop prices** as the source.

### Limits and managed settings

Murmury keeps the first 200 rows and warns if there are more. It shortens text longer than 500 characters
per cell. Use `WHERE` to select the products you need and `ORDER BY` to put the most useful rows first.

If IT locks the [managed settings](managed-settings.md) and sets `mcp_servers`, Murmury ignores
`sqlite.json` and registers no SQLite sources.
