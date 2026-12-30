import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from copilot import connectors, managed
from copilot.connectors import sources

GUIDE = Path(__file__).resolve().parents[1] / "docs" / "mcp-sources.md"
NAV = Path(__file__).resolve().parents[1] / "docs" / "nav.json"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    store: dict[tuple[str, str], str] = {}
    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_password=lambda service, account: store.get((service, account)),
        set_password=lambda service, account, value: store.__setitem__((service, account), value),
        delete_password=lambda service, account: store.pop((service, account))))
    connectors._keychain_cache.clear()
    managed.reset()
    yield store
    connectors._keychain_cache.clear()
    managed.reset()


def examples() -> list[str]:
    return re.findall(r"```json\s*\n(.*?)\n```", GUIDE.read_text(encoding="utf-8"), re.DOTALL)


def test_every_json_example_parses_with_the_documented_server_name_and_kind():
    actual = []
    for example in examples():
        servers = sources.parse(example)
        actual.append({
            name: "http" if spec.get("url") else "command" if spec.get("command") else "unknown"
            for name, spec in servers.items()
        })

    assert actual == [
        {"Notion": "http"},
        {"Handbook": "command"},
        {"Company wiki": "http"},
    ]


def test_guide_is_in_the_connect_your_tools_sidebar_group():
    groups = json.loads(NAV.read_text(encoding="utf-8"))["groups"]
    connect = next(group for group in groups if group["title"] == "Connect your tools")
    assert "mcp-sources" in connect["pages"]


def test_windows_folder_example_uses_read_only_tools_and_windows_paths():
    handbook = sources.parse(examples()[1])["Handbook"]

    assert handbook["command"] == "cmd.exe"
    assert handbook["args"][:5] == [
        "/d", "/c", "npx", "-y", "@modelcontextprotocol/server-filesystem",
    ]
    assert handbook["args"][5] == r"C:\Users\you\Handbook"
    assert handbook["tools"] == [
        {
            "name": "directory_tree",
            "arguments": {"path": r"C:\Users\you\Handbook"},
            "title": "Handbook files",
        },
        {
            "name": "read_text_file",
            "arguments": {"path": r"C:\Users\you\Handbook\overview.md"},
            "title": "Handbook overview",
        },
    ]


def test_adding_the_company_wiki_never_writes_its_token_to_mcp_json(tmp_path, isolated):
    wiki = sources.parse(examples()[2])["Company wiki"]
    token = "offline-test-token"
    wiki["headers"]["Authorization"] = f"Bearer {token}"

    sources.add({"Company wiki": wiki})

    config = (tmp_path / "mcp.json").read_text(encoding="utf-8")
    saved = json.loads(config)["mcpServers"]["Company wiki"]
    assert token not in config
    assert saved["headers"]["Authorization"] == "${keychain:Company-wiki-Authorization}"
    assert isolated[("murmury-connectors", "mcp:Company-wiki-Authorization")] == f"Bearer {token}"


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_sources_page_links_to_the_guide(qapp, monkeypatch):
    from copilot import sources_page
    from copilot.sources_page import SourcesPage

    monkeypatch.setattr(sources, "icon", lambda spec, server_icons=None: None)
    page = SourcesPage()
    try:
        href = re.search(r'<a href="([^"]+)"', page.help_text.text()).group(1)
        assert page.help_text.openExternalLinks()
        assert href == sources_page.GUIDE
        assert href.endswith("/docs/mcp-sources.md")
        assert GUIDE.is_file()
    finally:
        page.deleteLater()
