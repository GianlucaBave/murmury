"""Sources picked per call: a call links folders, documents and searches from each connected source, and reads only
those when it starts. Gianluca, 15 Dec 2026: "ho la call con questo cliente, voglio collegare il folder del cliente,
le conversazioni su Outlook con quel cliente, SharePoint con i documenti legali".

The MCP server is real (tests/fake_mcp_server.py, run as a program); the preferences are the test ones."""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from copilot import connectors, managed, material, theme
from copilot.call_sources import ChooseDialog, default_choice, describe, earlier_choice, folder_tree
from copilot.connectors import mcp, sources

SERVER = str(Path(__file__).parent / "fake_mcp_server.py")


@pytest.fixture(scope="module")
def application():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("MURMURY_MCP_CONFIG", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("MURMURY_MANAGED_CONFIG", str(tmp_path / "managed.json"))
    monkeypatch.setenv("FAKE_MCP_MARKER", str(tmp_path / "write-tool-called"))
    managed.reset()
    yield
    for connector in connectors.registered():
        if connector.id.startswith("mcp:"):
            connectors.unregister(connector.id)
    managed.reset()


def write_mcp(tmp_path, servers: dict) -> None:
    (tmp_path / "mcp.json").write_text(json.dumps({"mcpServers": servers}))


FAKE = {"command": sys.executable, "args": [SERVER]}


# --- folders on this computer ------------------------------------------------------------------------------------

def test_a_folder_gives_its_documents_and_its_subfolders_documents(tmp_path):
    client = tmp_path / "Acme"
    (client / "Legal").mkdir(parents=True)
    (client / "offer.pdf").write_text("x")
    (client / "Legal" / "contract.docx").write_text("x")
    (client / "notes.doc").write_text("old Word: not read")
    (client / "~$offer.docx").write_text("Office lock file")
    (client / ".hidden").mkdir()
    (client / ".hidden" / "draft.md").write_text("x")
    found, more = material.files_in(client)
    assert [p.relative_to(client).as_posix() for p in found] == ["Legal/contract.docx", "offer.pdf"]
    assert not more
    other = tmp_path / "pricing.md"
    other.write_text("x")
    assert material.expand([str(client), str(other), str(client / "offer.pdf")]) == [
        str(client / "Legal" / "contract.docx"), str(client / "offer.pdf"), str(other)]


def test_a_huge_folder_is_cut_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(material, "FOLDER_FILES", 3)
    for i in range(5):
        (tmp_path / f"{i}.md").write_text("x")
    found, more = material.files_in(tmp_path)
    assert len(found) == 3 and more


# --- what the call reads from a source ---------------------------------------------------------------------------

def test_a_call_reads_only_what_it_picked():
    spec = {**FAKE, "resources": ["file:///secret.md"], "tools": [{"name": "lookup", "arguments": {"query": "x"}}]}
    assert mcp.call_spec(spec, {}) is None  # not used in this call: not even contacted
    picked = mcp.call_spec(spec, {"folders": [{"prefix": "note://p", "name": "p"}],
                                  "searches": [{"tool": "lookup", "argument": "query", "topic": "Acme"}]})
    assert picked["resources"] == [] and picked["folders"] == ["note://p"] and picked["list_resources"] is True
    assert picked["tools"] == [{"name": "lookup", "arguments": {"query": "Acme"}, "title": "Acme"}]
    assert picked["command"] == sys.executable  # how to reach the server is kept

    found = mcp.McpServer("handbook", picked).fetch({})
    names = [s.name for s in found if s.text]
    assert names == ["handbook: Pricing", "handbook: Acme"]  # the folder's note and the search, not Support


def test_only_the_sources_a_call_uses_are_registered(tmp_path):
    write_mcp(tmp_path, {"clients": FAKE, "wiki": FAKE})
    assert mcp.register_configured() == 2  # without a call's choice: as before, every server
    used = mcp.register_configured({"clients": {"resources": [{"uri": "note://support", "name": "Support"}]}})
    assert used == 1
    assert [c.id for c in connectors.registered() if c.id.startswith("mcp:")] == ["mcp:clients"]
    texts = [s.text for s in connectors.load_all()]
    assert any("4 hours" in t for t in texts) and not any("49 euro" in t for t in texts)


def test_new_and_earlier_calls_start_from_the_source_settings():
    spec = {**FAKE, "resources": ["file:///secret.md"], "tools": [{"name": "lookup", "arguments": {"query": "Q3"}}]}
    new = default_choice(spec)
    assert new == {"resources": [{"uri": "file:///secret.md", "name": "secret.md"}], "folders": [],
                   "searches": [{"tool": "lookup", "argument": "query", "topic": "Q3"}]}
    assert earlier_choice(spec)["folders"] == [{"prefix": "", "name": "Everything it lists"}]  # read as before
    assert earlier_choice({**spec, "list_resources": False})["folders"] == []
    assert describe(earlier_choice(spec)) == "everything it lists · secret.md · search “Q3”"
    assert describe({}) == "Not used in this call"
    everything = mcp.call_spec(FAKE, earlier_choice(FAKE))
    assert len([s for s in mcp.McpServer("x", everything).fetch({}) if s.text]) == 2


def test_a_source_lists_its_documents_and_searches():
    found = sources.browse("handbook", FAKE)
    assert not found.problem
    assert {r["uri"] for r in found.resources} == {"note://pricing", "note://support"}
    assert found.search == [("lookup", "query")]
    broken = sources.browse("broken", {"command": "/nonexistent/server"})
    assert broken.problem and not broken.resources


# --- picking in the call form -----------------------------------------------------------------------------------

SHAREPOINT = [{"uri": f"https://acme.sharepoint.com/sites/sales/{p}", "name": p.rsplit("/", 1)[-1]} for p in
              ("Clients/Acme/offer.pdf", "Clients/Acme/Legal/contract.docx", "Clients/Brightdesk/offer.pdf",
               "Pricing.xlsx")]


def test_documents_are_shown_as_their_folders():
    root = folder_tree(SHAREPOINT)
    assert list(root["folders"]) == ["Clients"] and [f["name"] for f in root["files"]] == ["Pricing.xlsx"]
    acme = root["folders"]["Clients"]["folders"]["Acme"]
    assert acme["prefix"] == "https://acme.sharepoint.com/sites/sales/Clients/Acme/"
    assert [f["name"] for f in acme["files"]] == ["offer.pdf"] and list(acme["folders"]) == ["Legal"]


def items(dialog):
    found = {}

    def visit(item):
        found[item.text(0).removeprefix("📁 ")] = item
        for i in range(item.childCount()):
            visit(item.child(i))
    for i in range(dialog.tree.topLevelItemCount()):
        visit(dialog.tree.topLevelItem(i))
    return found


def choose(application, choice=None, search=(("search", "query"),)):
    contents = sources.Contents(resources=SHAREPOINT, search=list(search))
    dialog = ChooseDialog("SharePoint", {}, choice, browse=lambda name, spec: contents)
    for _ in range(200):
        application.processEvents()
        if dialog.tree.topLevelItemCount():
            break
        __import__("time").sleep(0.005)
    return dialog


def test_ticking_a_folder_links_the_folder_and_a_search_is_kept(application):
    dialog = choose(application)
    found = items(dialog)
    found["Acme"].setCheckState(0, Qt.CheckState.Checked)
    found["Pricing.xlsx"].setCheckState(0, Qt.CheckState.Checked)
    dialog.topic.setText("  anna@acme.com ")
    dialog.add_search()
    picked = dialog.result_choice()
    assert picked["folders"] == [{"prefix": "https://acme.sharepoint.com/sites/sales/Clients/Acme/",
                                  "name": "Clients/Acme"}]
    assert picked["resources"] == [{"uri": SHAREPOINT[3]["uri"], "name": "Pricing.xlsx"}]
    assert picked["searches"] == [{"tool": "search", "argument": "query", "topic": "anna@acme.com"}]
    assert describe(picked) == "Clients/Acme · Pricing.xlsx · search “anna@acme.com”"
    dialog.deleteLater()


def test_a_folder_with_one_document_unticked_keeps_the_others_one_by_one(application):
    dialog = choose(application, {"folders": [{"prefix": "https://acme.sharepoint.com/sites/sales/Clients/Acme/",
                                               "name": "Clients/Acme"}]})
    found = items(dialog)
    assert found["Acme"].checkState(0) == Qt.CheckState.Checked  # the saved choice, shown again
    found["contract.docx"].setCheckState(0, Qt.CheckState.Unchecked)
    picked = dialog.result_choice()
    assert picked["folders"] == [] and [r["name"] for r in picked["resources"]] == ["offer.pdf"]
    dialog.deleteLater()


def test_a_source_that_cannot_connect_keeps_the_calls_choice(application):
    kept = {"resources": [{"uri": "x://a", "name": "a"}], "folders": [], "searches": []}
    dialog = ChooseDialog("Outlook", {}, kept, browse=lambda n, s: sources.Contents(problem="Sign in first"))
    for _ in range(200):
        application.processEvents()
        if dialog.state.text() == "Sign in first":
            break
        __import__("time").sleep(0.005)
    assert dialog.state.text() == "Sign in first"
    assert dialog.result_choice() == kept
    dialog.deleteLater()


# --- the call keeps its sources -----------------------------------------------------------------------------------

@pytest.fixture
def dialog(application, monkeypatch, tmp_path):
    from copilot.setup import SetupDialog, settings_store

    monkeypatch.setenv("MURMURY_TEST_SETTINGS", "1")
    store = settings_store()
    store.clear()
    store.setValue("tour_done", "true")
    monkeypatch.setattr(theme, "watch", lambda callback: None)
    monkeypatch.setattr(SetupDialog, "check_connection", lambda self: None)
    monkeypatch.setattr(SetupDialog, "scan_services", lambda self: None)
    write_mcp(tmp_path, {"SharePoint": {"url": "https://mcp.example.com/mcp", "tools": [
        {"name": "search", "arguments": {"query": "pricing"}}]}, "Outlook": {"url": "https://mail.example.com/mcp"}})
    made = SetupDialog()
    made.service_scanned("anthropic", ["claude-sonnet-5-5"])
    yield made
    made.close()
    made.deleteLater()
    application.processEvents()
    store.clear()
    store.sync()


def test_a_call_keeps_the_sources_it_picked(dialog, tmp_path):
    dialog.new_call()
    assert dialog.call_sources.choices() == {"SharePoint": {"resources": [], "folders": [], "searches": [
        {"tool": "search", "argument": "query", "topic": "pricing"}]}}  # what SharePoint's settings name
    assert dialog.start.isEnabled()  # a source is enough: no document needed
    dialog.call_name.setText("Acme renewal")
    acme = {"resources": [], "folders": [{"prefix": "https://x/Acme/", "name": "Acme"}],
            "searches": [{"tool": "search", "argument": "query", "topic": "from:acme.com"}]}
    dialog.call_sources.chosen = {"Outlook": acme}
    dialog.call_sources.changed.emit()
    folder = tmp_path / "Acme"
    folder.mkdir()
    (folder / "offer.md").write_text("Offer: 40 seats.")
    dialog.add_paths([str(folder)])
    dialog.back_to_calls()

    call = next(c for c in dialog.saved_calls() if c["name"] == "Acme renewal")
    assert call["material"] == {"Outlook": acme} and call["docs"] == [str(folder)]
    assert dialog.summary.text() == "1 folder, 1 source"
    dialog.open_call(call["id"])
    assert dialog.call_sources.choices() == {"Outlook": acme}
    config = dialog.config()
    assert config.material == {"Outlook": acme} and config.docs == [str(folder / "offer.md")]


def test_a_call_saved_before_keeps_reading_everything(dialog):
    calls = [{"id": "old", "name": "Old call", "docs": [], "situation": "", "vocabulary": "", "provider": "anthropic",
              "model": "claude-sonnet-5-5"}]
    dialog.settings.setValue("calls", json.dumps(calls))
    dialog.open_call("old")
    picked = dialog.call_sources.choices()
    assert picked["Outlook"]["folders"] == [{"prefix": "", "name": "Everything it lists"}]
    assert picked["SharePoint"]["searches"][0]["topic"] == "pricing"
    assert not dialog.call_sources.touched()


def test_a_call_with_nothing_chosen_needs_something_to_answer_from(dialog):
    dialog.new_call()
    dialog.call_sources.clear("SharePoint")
    assert dialog.call_sources.choices() == {} and not dialog.start.isEnabled()
    assert "pick from a source" in dialog.summary.text()
