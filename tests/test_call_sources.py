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


def test_a_folder_finds_every_format_a_single_file_can_have(tmp_path):
    from copilot.setup import SUFFIXES, TYPES

    assert SUFFIXES == material.SUFFIXES == {f".{s}" for s in __import__("re").findall(r"\*\.(\w+)", TYPES)}
    for suffix in SUFFIXES:
        (tmp_path / f"file{suffix}").write_text("x")
    assert {p.suffix for p in material.files_in(tmp_path)[0]} == SUFFIXES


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


# --- mail: from these people, in this period --------------------------------------------------------------------

MAIL = {"command": sys.executable, "args": [str(Path(__file__).parent / "fake_mail_server.py")]}


class FixedDay(__import__("datetime").date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 15)


@pytest.fixture
def fixed_day(monkeypatch):
    from copilot.connectors import mail
    monkeypatch.setattr(mail, "date", FixedDay)


def test_a_gmail_like_server_is_searched_by_sender_and_period(fixed_day):
    from copilot.connectors import mail

    found = sources.browse("Gmail", MAIL)
    assert found.mail == {"kind": "gmail", "tool": "search_threads", "argument": "query", "dialect": "gmail",
                          "follow": "get_thread"}
    picked = {"from": ["anna@acme.com", "acme.com"], "since_days": 90, "words": "", "how": found.mail}
    assert mail.query_text(picked, "gmail") == "from:(anna@acme.com OR acme.com) after:2026/09/16"
    assert mail.query_text(picked, "kql") == "(from:anna@acme.com OR from:acme.com) received>=2026-09-16"
    assert mail.query_text({**picked, "from": ["anna@acme.com"], "words": "renewal"}, "plain") == "anna@acme.com renewal"
    graph = mail.tool_call({"from": ["anna@acme.com"], "since_days": 30}, {"kind": "graph", "tool": "fetch",
                                                                            "dialect": "kql"}, "Acme")
    assert graph["arguments"]["entityUrls"] == [
        "/me/messages?$top=25&$select=subject,from,toRecipients,receivedDateTime,body"
        '&$search="from%3Aanna%40acme.com%20received%3E%3D2026-11-15"']


def test_only_the_picked_mail_is_read_in_full(fixed_day, tmp_path):
    choice = {"searches": [{"tool": "search_threads", "argument": "query", "topic": "mail from acme.com",
                            "mail": {"from": ["acme.com"], "since_days": 90, "words": "",
                                     "how": {"kind": "gmail", "dialect": "gmail", "follow": "get_thread"}}}]}
    found = mcp.McpServer("Gmail", mcp.call_spec(MAIL, choice)).fetch({})
    texts = {s.name: s.text for s in found if s.text}
    assert sorted(texts) == ["Gmail: mail from acme.com: Acme renewal", "Gmail: mail from acme.com: Legal review"]
    assert "40 seats" in texts["Gmail: mail from acme.com: Acme renewal"]  # the full thread, not the preview
    assert not any("Brightdesk" in t or "pilot" in t for t in texts.values())  # other clients, older mail
    assert not (tmp_path / "write-tool-called").exists()


def test_the_people_who_wrote_recently_are_offered_without_automatic_senders(fixed_day):
    found, problem = sources.recent_senders("Gmail", MAIL, sources.browse("Gmail", MAIL).mail)
    assert problem == ""
    assert found == [("anna@acme.com", 1), ("luca@acme.com", 1), ("sara@brightdesk.io", 1)]


def test_mail_is_picked_by_people_and_period_in_choose(application):
    how = {"kind": "gmail", "tool": "search_threads", "argument": "query", "dialect": "gmail", "follow": "get_thread"}
    contents = sources.Contents(mail=how)
    dialog = ChooseDialog("Gmail", {}, None, browse=lambda n, s: contents,
                          recent=lambda n, s, h: ([("anna@acme.com", 12), ("luca@acme.com", 3)], ""))
    for _ in range(200):
        application.processEvents()
        if not dialog.mail_box.isHidden():
            break
        __import__("time").sleep(0.005)
    assert not dialog.mail_box.isHidden() and dialog.search_title.isHidden()
    dialog.add_mail()
    assert dialog.searches == []  # nobody and no words: the whole mailbox is never read
    dialog.suggest_senders()
    for _ in range(200):
        application.processEvents()
        if dialog.people.count():
            break
        __import__("time").sleep(0.005)
    dialog.people.item(1).setCheckState(Qt.CheckState.Checked)
    dialog.mail_from.setText("Anna@Acme.com")
    dialog.mail_since.setCurrentIndex(dialog.mail_since.findData(180))
    dialog.add_mail()
    picked = dialog.result_choice()["searches"]
    assert picked == [{"tool": "search_threads", "argument": "query",
                       "topic": "mail from anna@acme.com, luca@acme.com, last 6 months",
                       "mail": {"from": ["anna@acme.com", "luca@acme.com"], "since_days": 180, "words": "",
                                "how": {"kind": "gmail", "dialect": "gmail", "follow": "get_thread"}}}]
    assert describe({"searches": picked}) == "mail from anna@acme.com, luca@acme.com, last 6 months"
    dialog.deleteLater()


def test_a_tool_that_answers_only_in_structured_content_is_still_read():
    from copilot.mcp_client import Client

    class Transport:
        def request(self, message, timeout):
            method = message["method"]
            result = ({"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}} if method == "initialize" else
                      {"tools": [{"name": "retrieve", "annotations": {"readOnlyHint": True}}]}
                      if method == "tools/list" else {"content": [], "structuredContent": {"results": ["Q3 plan"]}})
            return {"jsonrpc": "2.0", "id": message["id"], "result": result}

        def notify(self, message):
            pass

        def close(self):
            pass

    with Client(Transport()) as client:
        assert client.call_read_only_tool("retrieve", {"query": "x"}) == "results:\n  - Q3 plan"
        assert client.call_read_only_tool("retrieve", {"query": "x"}, as_json=True) == '{"results": ["Q3 plan"]}'


def test_mail_threads_are_found_when_the_server_answers_only_in_structured_content(monkeypatch):
    from copilot import mcp_client

    answers = {"search_threads": {"threads": [{"id": "t1"}]}, "get_thread": {"subject": "Renewal", "body": "40 seats"}}

    class Transport:
        def request(self, message, timeout):
            method, params = message["method"], message.get("params") or {}
            result = ({"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}} if method == "initialize" else
                      {"tools": [{"name": n, "annotations": {"readOnlyHint": True}} for n in answers]}
                      if method == "tools/list" else {"content": [], "structuredContent": answers[params["name"]]})
            return {"jsonrpc": "2.0", "id": message["id"], "result": result}

        def notify(self, message):
            pass

        def close(self):
            pass

    monkeypatch.setattr(mcp.McpServer, "transport", lambda self: Transport())
    spec = {"list_resources": False, "tools": [{"name": "search_threads", "arguments": {}, "title": "mail",
                                                "follow": {"name": "get_thread", "argument": "threadId"}}]}
    [found] = mcp.McpServer("Gmail", spec).fetch({})
    assert found.name == "Gmail: mail: Renewal" and "40 seats" in found.text
