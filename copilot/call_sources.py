"""Sources for one call: from each connected source, the folders, documents and searches this call needs.

The Sources page lists the connected sources (the person's own, and the ones the company gives everyone). In a
call, the person picks from each one what the call is about: the client's folder on SharePoint, a contract, the
mail with the client's address, a chat. The choice is saved with the call, so it stays linked: a folder is read
as it is when the call starts, new files included. A source the call does not use is not contacted.

A call's choice, saved in its "material": {server: {"resources": [{"uri", "name"}], "folders": [{"prefix",
"name"}], "searches": [{"tool", "argument", "topic"}]}} (read by connectors.mcp.call_spec).
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .connectors import mail, sources

EVERYTHING = {"prefix": "", "name": "Everything it lists"}


def default_choice(spec: dict) -> dict:
    """What a new call uses from a server: the documents and searches set in mcp.json or by the company for every
    call. Nothing else until the person chooses."""
    resources = [{"uri": str(u), "name": str(u).rstrip("/").rsplit("/", 1)[-1] or str(u)}
                 for u in spec.get("resources") or []]
    searches = []
    for call in spec.get("tools") or []:
        if isinstance(call, dict) and isinstance(call.get("arguments"), dict) and len(call["arguments"]) == 1:
            (argument, topic), = call["arguments"].items()
            searches.append({"tool": str(call.get("name")), "argument": str(argument), "topic": str(topic)})
    return {"resources": resources, "folders": [], "searches": searches}


def earlier_choice(spec: dict) -> dict:
    """What a call saved before calls chose their sources read from a server: everything it listed as well."""
    choice = default_choice(spec)
    if spec.get("list_resources") is not False:
        choice["folders"] = [dict(EVERYTHING)]
    return choice


def is_empty(choice: dict | None) -> bool:
    return not choice or not any(choice.get(k) for k in ("resources", "folders", "searches"))


def describe(choice: dict | None) -> str:
    """One short line: what the call reads from this source."""
    if is_empty(choice):
        return "Not used in this call"
    parts = []
    folders, resources, searches = choice.get("folders") or [], choice.get("resources") or [], choice.get("searches") or []
    if any(f.get("prefix") == "" for f in folders):
        parts.append("everything it lists")
    elif folders:
        parts.append(folders[0]["name"] if len(folders) == 1 else f"{len(folders)} folders")
    if resources:
        parts.append(resources[0]["name"] if len(resources) == 1 else f"{len(resources)} documents")
    mails = [s for s in searches if isinstance(s.get("mail"), dict)]
    searches = [s for s in searches if not isinstance(s.get("mail"), dict)]
    if mails:
        parts.append(mail.describe(mails[0]["mail"]) if len(mails) == 1 else f"{len(mails)} mail searches")
    if searches:
        topics = ", ".join(f"“{s['topic']}”" for s in searches[:2]) + (" …" if len(searches) > 2 else "")
        parts.append(f"search {topics}")
    return " · ".join(parts)


def folder_tree(resources: list[dict]) -> dict:
    """The resources as folders, from their addresses: {"folders": {name: subtree}, "files": [resource],
    "prefix": str}. The part every address shares is the top, so a server's one root folder is not a level."""
    def parent(uri: str) -> list[str]:
        return uri.rsplit("/", 1)[0].split("/") if "/" in uri else []

    parents = [parent(r["uri"]) for r in resources]
    common = parents[0] if parents else []
    for p in parents[1:]:
        n = 0
        while n < min(len(common), len(p)) and common[n] == p[n]:
            n += 1
        common = common[:n]
    root = {"folders": {}, "files": [], "prefix": "/".join(common) + "/" if common else ""}
    for resource, p in zip(resources, parents):
        node = root
        for depth, part in enumerate(p[len(common):]):
            prefix = "/".join(p[:len(common) + depth + 1]) + "/"
            node = node["folders"].setdefault(part, {"folders": {}, "files": [], "prefix": prefix})
        node["files"].append(resource)
    return root


class _Arrived(QObject):
    contents = Signal(object)
    senders = Signal(list, str)


class ChooseDialog(QDialog):
    """Pick, for one call, the folders and documents of one source and what to search it for."""

    FOLDER, FILE = 1, 2

    def __init__(self, server: str, spec: dict, choice: dict | None, parent=None,
                 browse: Callable[[str, dict], sources.Contents] | None = None,
                 recent: Callable[[str, dict, dict], tuple[list, str]] | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"{server} in this call")
        self.setMinimumSize(520, 520)
        self.server, self.spec, self.choice = server, spec, dict(choice or {})
        self.recent = recent or sources.recent_senders
        self.searches: list[dict] = [dict(s) for s in self.choice.get("searches") or []]
        box = QVBoxLayout(self)
        box.addWidget(QLabel(f"What this call needs from {server}", objectName="section"))
        self.state = QLabel(f"Reading what {server} has…", objectName="muted", wordWrap=True)
        box.addWidget(self.state)
        self.filter = QLineEdit(placeholderText="Filter folders and documents")
        self.filter.textChanged.connect(self.apply_filter)
        box.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        box.addWidget(self.tree, 1)

        self.search_title = QLabel("Search it for", objectName="section")
        self.search_note = QLabel("A client's name, an email address or a chat: what matches is read when the call "
                                  "starts.", objectName="muted", wordWrap=True)
        self.search_tool = QComboBox()
        self.topic = QLineEdit(placeholderText="e.g. Acme, or anna@acme.com")
        self.topic.returnPressed.connect(self.add_search)
        add = QPushButton("Add", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
        add.clicked.connect(self.add_search)
        row = QHBoxLayout()
        row.addWidget(self.search_tool)
        row.addWidget(self.topic, 1)
        row.addWidget(add)
        self.search_list = QVBoxLayout()
        for w in (self.search_title, self.search_note):
            box.addWidget(w)
        box.addLayout(row)
        self.search_widgets = [self.search_title, self.search_note, self.search_tool, self.topic, add]
        for w in self.search_widgets:
            w.hide()

        # mail: from these people, in this period, about these words
        self.mail_box = QWidget()
        mbox = QVBoxLayout(self.mail_box)
        mbox.setContentsMargins(0, 0, 0, 0)
        mbox.addWidget(QLabel("Mail", objectName="section"))
        mbox.addWidget(QLabel("Only the mail you pick is read: from these people, in this period. Threads are read "
                              "in full when the call starts.", objectName="muted", wordWrap=True))
        who = QHBoxLayout()
        who.addWidget(QLabel("From"))
        self.mail_from = QLineEdit(placeholderText="anna@acme.com, acme.com")
        self.mail_from.setToolTip("Addresses or whole domains, separated by commas")
        who.addWidget(self.mail_from, 1)
        self.suggest = QPushButton("Who wrote recently", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
        self.suggest.setToolTip("List the people who wrote to you most in the last 3 months, to tick")
        self.suggest.clicked.connect(self.suggest_senders)
        who.addWidget(self.suggest)
        mbox.addLayout(who)
        self.people = QListWidget()
        self.people.setMaximumHeight(130)
        self.people.hide()
        mbox.addWidget(self.people)
        when = QHBoxLayout()
        when.addWidget(QLabel("Since"))
        self.mail_since = QComboBox()
        for days, label in mail.PERIODS.items():
            self.mail_since.addItem(label, days)
        self.mail_since.setCurrentIndex(self.mail_since.findData(90))
        when.addWidget(self.mail_since)
        self.mail_words = QLineEdit(placeholderText="Words, optional: renewal, contract")
        when.addWidget(self.mail_words, 1)
        add_mail = QPushButton("Add", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
        add_mail.clicked.connect(self.add_mail)
        when.addWidget(add_mail)
        mbox.addLayout(when)
        self.mail_box.hide()
        box.addWidget(self.mail_box)
        box.addLayout(self.search_list)  # what was picked: searches and mail
        self.filler = QWidget()  # takes the room the document list leaves when the source has none
        box.addWidget(self.filler, 1)
        self.filler.hide()

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        self.use = QPushButton("Use in this call", objectName="save", cursor=Qt.CursorShape.PointingHandCursor)
        self.use.clicked.connect(self.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(self.use)
        box.addLayout(buttons)
        self.show_searches()

        self.arrived = _Arrived(self)
        self.arrived.contents.connect(self.show_contents)
        self.arrived.senders.connect(self.show_senders)
        browse = browse or sources.browse

        def run() -> None:
            found = browse(server, spec)
            try:
                self.arrived.contents.emit(found)
            except RuntimeError:  # the dialog was closed meanwhile
                pass
        threading.Thread(target=run, daemon=True).start()

    # --- what the source has ----------------------------------------------------------------------------------

    def show_contents(self, found: sources.Contents) -> None:
        self.contents = found
        if found.problem:
            self.state.setText(found.problem)
            self.filter.hide()
            self.tree.hide()
            return
        self.state.setText(f"{len(found.resources)} document{'s' * (len(found.resources) != 1)}. Tick a folder to "
                           "link it: the documents added to it later are read too." if found.resources else
                           "" if found.mail or found.search else f"{self.server} lists no documents and has no search.")
        self.state.setVisible(bool(self.state.text()))
        self.filler.setVisible(not found.resources)
        self.filter.setVisible(bool(found.resources))
        self.tree.setVisible(bool(found.resources))
        self.tree.clear()
        root = folder_tree(found.resources)
        chosen_uris = {r["uri"] for r in self.choice.get("resources") or []}
        prefixes = [f["prefix"] for f in self.choice.get("folders") or []]

        def fill(parent, node) -> None:
            for name in sorted(node["folders"], key=str.lower):
                sub = node["folders"][name]
                item = QTreeWidgetItem(parent, [f"📁 {name}"])
                item.setData(0, Qt.ItemDataRole.UserRole, (self.FOLDER, sub["prefix"], name))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                item.setCheckState(0, Qt.CheckState.Unchecked)
                fill(item, sub)
            for resource in sorted(node["files"], key=lambda r: r["name"].lower()):
                item = QTreeWidgetItem(parent, [resource["name"]])
                item.setToolTip(0, resource["uri"])
                item.setData(0, Qt.ItemDataRole.UserRole, (self.FILE, resource["uri"], resource["name"]))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                linked = resource["uri"] in chosen_uris or any(resource["uri"].startswith(p) for p in prefixes)
                item.setCheckState(0, Qt.CheckState.Checked if linked else Qt.CheckState.Unchecked)

        fill(self.tree.invisibleRootItem(), root)
        self.tree.expandToDepth(0)
        if found.mail:  # a mailbox: people, period and words instead of a bare search
            self.mail_box.show()
        elif found.search:
            for tool, argument in found.search:
                self.search_tool.addItem(tool, (tool, argument))
            self.search_tool.setVisible(len(found.search) > 1)
            for w in self.search_widgets:
                if w is not self.search_tool:
                    w.show()

    def apply_filter(self, text: str) -> None:
        text = text.strip().lower()

        def visit(item: QTreeWidgetItem) -> bool:
            shown = any([visit(item.child(i)) for i in range(item.childCount())])
            shown = shown or not text or text in item.text(0).lower()
            item.setHidden(not shown)
            return shown
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))

    # --- mail -------------------------------------------------------------------------------------------------

    def suggest_senders(self) -> None:
        how = getattr(getattr(self, "contents", None), "mail", None)
        if not how:
            return
        self.suggest.setEnabled(False)
        self.suggest.setText("Looking…")

        def run() -> None:
            found, problem = self.recent(self.server, self.spec, how)
            try:
                self.arrived.senders.emit(found, problem)
            except RuntimeError:
                pass
        threading.Thread(target=run, daemon=True).start()

    def show_senders(self, found: list, problem: str) -> None:
        self.suggest.setEnabled(True)
        self.suggest.setText("Who wrote recently")
        self.people.clear()
        if problem or not found:
            self.people.addItem(problem or "No one wrote in the last 3 months")
        for address, count in found:
            item = QListWidgetItem(f"{address}  ·  {count}")
            item.setData(Qt.ItemDataRole.UserRole, address)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.people.addItem(item)
        self.people.show()

    def add_mail(self) -> None:
        how = getattr(getattr(self, "contents", None), "mail", None)
        if not how:
            return
        typed = [s.strip().lower() for s in self.mail_from.text().replace(";", ",").split(",") if s.strip()]
        ticked = [self.people.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.people.count())
                  if self.people.item(i).checkState() == Qt.CheckState.Checked]
        senders = list(dict.fromkeys(typed + [t for t in ticked if t]))
        words = " ".join(self.mail_words.text().split())[:120]
        if not senders and not words:
            self.mail_from.setFocus()
            return  # the whole mailbox is never read: say whose mail, or about what
        picked = {"from": senders, "since_days": self.mail_since.currentData(), "words": words,
                  "how": {k: how[k] for k in ("kind", "dialect", "follow")}}
        self.searches.append({"tool": how["tool"], "argument": how["argument"], "topic": mail.describe(picked),
                              "mail": picked})
        self.mail_from.clear()
        self.mail_words.clear()
        for i in range(self.people.count()):
            if self.people.item(i).flags() & Qt.ItemFlag.ItemIsUserCheckable:
                self.people.item(i).setCheckState(Qt.CheckState.Unchecked)
        self.show_searches()

    # --- searches ---------------------------------------------------------------------------------------------

    def add_search(self) -> None:
        topic = " ".join(self.topic.text().split())[:120]
        data = self.search_tool.currentData()
        if not topic or not data:
            return
        tool, argument = data
        if not any(s["topic"] == topic and s["tool"] == tool for s in self.searches):
            self.searches.append({"tool": tool, "argument": argument, "topic": topic})
        self.topic.clear()
        self.show_searches()

    def remove_search(self, index: int) -> None:
        del self.searches[index]
        self.show_searches()

    def show_searches(self) -> None:
        while self.search_list.count():
            item = self.search_list.takeAt(0)
            if widget := item.widget():
                widget.deleteLater()
        for index, search in enumerate(self.searches):
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.addWidget(QLabel(search["topic"][:1].upper() + search["topic"][1:] if search.get("mail")
                                  else f"Search “{search['topic']}”"))
            line.addStretch(1)
            remove = QPushButton("✕", objectName="remove", cursor=Qt.CursorShape.PointingHandCursor)
            remove.setToolTip("Remove")
            remove.clicked.connect(lambda _=False, i=index: self.remove_search(i))
            line.addWidget(remove)
            self.search_list.addWidget(row)

    # --- the result -------------------------------------------------------------------------------------------

    def result_choice(self) -> dict:
        """The choice as ticked: a fully ticked folder is linked as a folder, otherwise its ticked documents."""
        if not hasattr(self, "contents") or self.contents.problem:
            return {**self.choice, "searches": self.searches}  # nothing to show: keep what was chosen before
        resources, folders = [], []

        def visit(item: QTreeWidgetItem, path: str) -> None:
            kind, key, name = item.data(0, Qt.ItemDataRole.UserRole)
            state = item.checkState(0)
            if kind == self.FILE:
                if state == Qt.CheckState.Checked:
                    resources.append({"uri": key, "name": name})
                return
            label = f"{path}/{name}" if path else name
            if state == Qt.CheckState.Checked:
                folders.append({"prefix": key, "name": label})
            elif state == Qt.CheckState.PartiallyChecked:
                for i in range(item.childCount()):
                    visit(item.child(i), label)
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i), "")
        return {"resources": resources, "folders": folders, "searches": self.searches}


class CallSources(QWidget):
    """The call form's list of connected sources, each with what this call uses from it and Choose."""

    changed = Signal()

    def __init__(self, group_factory: Callable[[], QWidget], open_sources: Callable[[], None],
                 icon: Callable[[str], object] | None = None):
        super().__init__()
        self.group_factory, self.open_sources, self.icon = group_factory, open_sources, icon
        self.entries: dict[str, sources.Entry] = {}
        self.chosen: dict[str, dict] = {}
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(4)
        self.dialog: ChooseDialog | None = None
        self.reload()

    def reload(self) -> None:
        """The sources as the Sources page has them now."""
        found, _, _ = sources.entries()
        self.entries = {e.name: e for e in found if not e.ignored}
        self.rebuild()

    def set_choices(self, choices: dict | None, earlier: bool = False) -> None:
        """A call's choices. None: a new call (each source's defaults); earlier: a call saved before calls chose
        their sources, which read everything (kept, so the call reads what it did)."""
        self.reload()
        if choices is None:
            make = earlier_choice if earlier else default_choice
            choices = {name: make(entry.spec) for name, entry in self.entries.items()}
        self.chosen = {name: c for name, c in choices.items() if not is_empty(c)}
        self.initial = self.choices()
        self.rebuild()

    def touched(self) -> bool:
        """The person changed what the call reads since it was opened."""
        return self.choices() != getattr(self, "initial", {})

    def choices(self) -> dict:
        """What the call reads, from the sources that are still connected."""
        return {name: c for name, c in self.chosen.items() if name in self.entries and not is_empty(c)}

    def rebuild(self) -> None:
        while self.box.count():
            item = self.box.takeAt(0)
            if widget := item.widget():
                widget.setParent(None)
                widget.deleteLater()
        if not self.entries:
            row = QHBoxLayout()
            note = QLabel("Connect SharePoint, Outlook, Notion or a shared folder once on Sources, then pick here "
                          "what each call needs.", objectName="muted", wordWrap=True)
            go = QPushButton("Sources", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            go.clicked.connect(self.open_sources)
            holder = QWidget()
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(note, 1)
            row.addWidget(go)
            holder.setLayout(row)
            self.box.addWidget(holder)
            return
        group = self.group_factory()
        for name in self.entries:
            label = QWidget()
            line = QHBoxLayout(label)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(8)
            if self.icon:
                from .sources_page import picture
                glyph = QLabel()
                glyph.setPixmap(picture(name, self.icon(name), 18))
                line.addWidget(glyph)
            text = QVBoxLayout()
            text.setSpacing(0)
            text.addWidget(QLabel(name))
            what = QLabel(describe(self.chosen.get(name)), objectName="muted")
            what.setAccessibleName(f"chosen:{name}")
            text.addWidget(what)
            line.addLayout(text)
            choose = QPushButton("Choose", objectName="link", cursor=Qt.CursorShape.PointingHandCursor)
            choose.setToolTip(f"Pick the folders, documents and searches this call needs from {name}")
            choose.clicked.connect(lambda _=False, n=name: self.choose(n))
            controls = [choose]
            if not is_empty(self.chosen.get(name)):
                clear = QPushButton("✕", objectName="remove", cursor=Qt.CursorShape.PointingHandCursor)
                clear.setToolTip("Don't use it in this call")
                clear.clicked.connect(lambda _=False, n=name: self.clear(n))
                controls.append(clear)
            group.add(label, *controls)
        self.box.addWidget(group)

    def choose(self, name: str) -> None:
        entry = self.entries.get(name)
        if entry is None:
            return
        self.dialog = ChooseDialog(name, entry.spec, self.chosen.get(name), self.window())
        if self.dialog.exec() == QDialog.DialogCode.Accepted:
            self.chosen[name] = self.dialog.result_choice()
            self.rebuild()
            self.changed.emit()
        self.dialog = None

    def clear(self, name: str) -> None:
        self.chosen.pop(name, None)
        self.rebuild()
        self.changed.emit()
