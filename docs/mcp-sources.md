---
title: MCP sources guide
description: Connect Notion, a local folder or a company wiki through the Sources page, with tested examples and troubleshooting steps.
---

# Connect document sources

Murmury reads documents through MCP servers on the **Sources** page. Add a server there, sign in if it needs an
account, then check what it can read. Murmury only calls tools the server marks read-only. For every available
setting, see the [mcp.json reference](mcp-json.md).

## Notion

Open **Sources** from Murmury's sidebar. Under **Ready to add**, find **Notion** and choose **Add**.
Alternatively, choose **Add a server**, give the server a name, and paste this configuration:

```json
{
  "Notion": {
    "url": "https://mcp.notion.com/mcp"
  }
}
```

Choose **Add**. When the row says **Sign in to connect**, choose **Sign in**. Complete Notion's sign-in in the
browser and return to Murmury; it checks the connection again automatically. You should see **Connected** and a
**Choose lookup** button. Choose it and enter words to search for before each call, such as `Acme renewal`. The
row should then show **Connected · 1 lookup before each call**. To check again later, choose **Check**; a
successful check shows **Connected** and what Murmury can read.

If sign-in fails, read the message shown on the row and try **Sign in** again. If **Check** says it cannot
connect, confirm the address and network access, then check again. If it reports that no read-only search or
documents are available, Murmury has nothing it can safely read from that server; ask the server owner to enable
a read-only search tool. See [Sources troubleshooting](troubleshooting.md#sources) for other messages.

## A folder on this computer

Install Node.js on this computer so `npx` is available. Open **Sources**, choose **Add a server**, give it a name,
replace the example path with the folder you want Murmury to read, and paste:

```json
{
  "Handbook": {
    "command": "cmd.exe",
    "args": [
      "/d",
      "/c",
      "npx",
      "-y",
      "@modelcontextprotocol/server-filesystem",
      "C:\\Users\\you\\Handbook"
    ],
    "tools": [
      {
        "name": "directory_tree",
        "arguments": {"path": "C:\\Users\\you\\Handbook"},
        "title": "Handbook files"
      },
      {
        "name": "read_text_file",
        "arguments": {"path": "C:\\Users\\you\\Handbook\\overview.md"},
        "title": "Handbook overview"
      }
    ]
  }
}
```

Choose **Add** and confirm the command when Murmury asks; Murmury starts this program on your computer. Choose
**Check** on the new row. A successful check shows **Connected · 2 lookups before each call**. The first lookup
lists the folder tree; the second reads the example file. Replace `overview.md` with a text file that exists in
your folder. The filesystem server can access only the folder you pass to it. The `cmd.exe` wrapper lets Murmury
start Node's `npx` command on Windows, including when the folder path contains spaces. On macOS or Linux, use
that computer's absolute folder path and the `npx` command form documented in the [mcp.json reference](mcp-json.md).

If **Check** cannot connect, confirm Node.js is installed, `npx` is available, and both paths are correct. If
Murmury says a configured tool is not read-only, check the tool name against the filesystem server's tools;
Murmury only calls tools marked read-only. Then try **Check** again. See
[Sources troubleshooting](troubleshooting.md#sources) for other messages.

## A company wiki with a token

On **Sources**, choose **Add a server** and paste the wiki settings with its real token in the `Authorization`
header. Choose **Add**. Murmury saves the token in the credential store and writes a keychain placeholder in
`mcp.json`. The saved settings look like this:

```json
{
  "Company wiki": {
    "url": "https://wiki.example.com/mcp",
    "headers": {
      "Authorization": "${keychain:Company-wiki-Authorization}"
    }
  }
}
```

Never put the real token in `mcp.json` or share that file with a token in it. The placeholder refers to the
credential stored by Murmury when you add the server in the Sources page.

## For IT

IT can provide and restrict the available servers with `mcp_servers` in
[managed settings](managed-settings.md). When the list is locked, people can use the servers IT provides but
cannot add their own.
