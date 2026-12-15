#!/usr/bin/env python3
"""Native Qt window for the CAN AI console: no browser, no HTTP server.

It uses core.py, which talks to the always-running CAN container over Socket.IO. Closing this window
leaves the container (and the CAN buses) untouched.
"""
import html
import sys
import time

from PyQt5 import QtCore, QtGui, QtWidgets
from PyQt5.QtCore import Qt

import core
from core import state, store
from decode import clean_rule

BG, SIDE, BOX, LINE, TEXT, DIM = "#212121", "#171717", "#2f2f2f", "#3a3a3a", "#ececec", "#9b9b9b"
OK, NOK, TX, AMBER, MINE_BG, OTHER = "#3ecf8e", "#ff6b6b", "#6cb6ff", "#ffd54a", "#0f2a1d", "#6b6b6b"
MONO = "Liberation Mono"
HTML_ROLE, WRAP_ROLE, ITEM_ROLE = Qt.UserRole + 1, Qt.UserRole + 2, Qt.UserRole + 3

STYLE = f"""
* {{ color:{TEXT}; }}
QMainWindow, QDialog, QWidget#root {{ background:{BG}; }}
QWidget#side {{ background:{SIDE}; }}
QLabel#dim, QLabel.dim {{ color:{DIM}; }}
QPushButton {{ background:{BOX}; border:1px solid {LINE}; border-radius:8px; padding:4px 10px; }}
QPushButton:hover {{ border-color:{DIM}; }}
QPushButton:disabled {{ color:{DIM}; }}
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QTextBrowser {{
    background:{BOX}; border:1px solid {LINE}; border-radius:8px; padding:3px 6px; selection-background-color:#555; }}
QPlainTextEdit#chatInput {{ border-radius:16px; padding:6px 12px; }}
QTextBrowser#chat {{ background:{BG}; border:0; }}
QLineEdit#rxId {{ border-color:{OK}; color:{OK}; font-weight:bold; }}
QTableWidget {{ background:#111; border:0; gridline-color:#111; }}
QHeaderView::section {{ background:#111; color:{DIM}; border:0; padding:2px 8px; }}
QTableWidget::item {{ padding:0 8px; }}
QTreeWidget {{ background:{SIDE}; border:0; }}
QTreeWidget::item {{ padding:2px; }}
QScrollArea {{ border:0; background:transparent; }}
QFrame#card {{ background:{BOX}; border-radius:10px; border-left:4px solid {LINE}; }}
QFrame#card[verdict="OK"] {{ border-left-color:{OK}; }}
QFrame#card[verdict="NOK"] {{ border-left-color:{NOK}; }}
QSplitter::handle {{ background:{LINE}; }}
QToolButton {{ background:{BOX}; border:1px solid {LINE}; border-radius:10px; padding:1px 8px; }}
"""


def dark_palette():
    """Dark colours for every widget, including the standard dialogs (file chooser, message boxes)."""
    palette = QtGui.QPalette()
    for role, colour in ((QtGui.QPalette.Window, BG), (QtGui.QPalette.WindowText, TEXT),
                         (QtGui.QPalette.Base, BOX), (QtGui.QPalette.AlternateBase, SIDE),
                         (QtGui.QPalette.Text, TEXT), (QtGui.QPalette.Button, BOX),
                         (QtGui.QPalette.ButtonText, TEXT), (QtGui.QPalette.ToolTipBase, BOX),
                         (QtGui.QPalette.ToolTipText, TEXT), (QtGui.QPalette.PlaceholderText, DIM),
                         (QtGui.QPalette.Highlight, "#2d6a4f"), (QtGui.QPalette.HighlightedText, TEXT),
                         (QtGui.QPalette.Link, TX)):
        palette.setColor(role, QtGui.QColor(colour))
    for role in (QtGui.QPalette.Text, QtGui.QPalette.ButtonText, QtGui.QPalette.WindowText):
        palette.setColor(QtGui.QPalette.Disabled, role, QtGui.QColor(DIM))
    return palette


def guarded(fn):
    """Show errors from a button handler in a dialog instead of crashing the window."""
    def wrapper(self, *_):
        try:
            return fn(self)
        except (ValueError, OSError, RuntimeError, KeyError) as error:
            QtWidgets.QMessageBox.warning(self, "CAN AI Console", str(error))
    return wrapper


def dim_label(text=""):
    label = QtWidgets.QLabel(text)
    label.setProperty("class", "dim")
    label.setStyleSheet(f"color:{DIM};")
    return label


def panel_header(title, *widgets):
    box = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(box)
    row.setContentsMargins(10, 6, 10, 6)
    label = QtWidgets.QLabel(f"<b>{title}</b>")
    row.addWidget(label)
    row.addStretch()
    for widget in widgets:
        row.addWidget(widget)
    return box, row


def clock(ms):
    return time.strftime("%H:%M:%S", time.localtime((ms or 0) / 1000)) + f".{int(ms or 0) % 1000:03d}"


# ------------------------------------------------------------------ left column
class FilesPanel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("side")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        buttons = []
        for text, slot in (("+ Folder", self.new_folder), ("+ Plik", self.new_file), ("Wgraj", self.upload)):
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(slot)
            buttons.append(button)
        header, _ = panel_header("Pliki", *buttons)
        layout.addWidget(header)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.menu)
        self.tree.itemChanged.connect(self.toggled)
        self.tree.itemDoubleClicked.connect(self.opened)
        layout.addWidget(self.tree)
        self.refresh()

    def refresh(self):
        data = store.tree()
        self.tree.blockSignals(True)
        self.tree.clear()
        always = QtWidgets.QTreeWidgetItem(["Zawsze czytane przez AI"])
        projects = QtWidgets.QTreeWidgetItem(["Projekty: zaznacz, by AI je czytało"])
        for group in (always, projects):
            group.setFlags(Qt.ItemIsEnabled)
            group.setForeground(0, QtGui.QBrush(QtGui.QColor(DIM)))
            self.tree.addTopLevelItem(group)
        for name in data["files"]:
            self.file_item(always, "", name)
        for folder in data["folders"]:
            item = QtWidgets.QTreeWidgetItem(projects, [folder["name"]])
            item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
            item.setCheckState(0, Qt.Checked if folder["name"] in state.projects else Qt.Unchecked)
            item.setData(0, ITEM_ROLE, ("folder", folder["name"], None))
            if folder["name"] in state.projects:
                item.setForeground(0, QtGui.QBrush(QtGui.QColor(OK)))
            for name in folder["files"]:
                self.file_item(item, folder["name"], name)
        self.tree.expandAll()
        self.tree.blockSignals(False)

    @staticmethod
    def file_item(parent, folder, name):
        item = QtWidgets.QTreeWidgetItem(parent, [name])
        item.setData(0, ITEM_ROLE, ("file", folder, name))
        return item

    def target_folder(self):
        item = self.tree.currentItem()
        kind = item.data(0, ITEM_ROLE) if item else None
        return kind[1] if kind and kind[0] in ("folder", "file") else ""

    def toggled(self, item):
        kind = item.data(0, ITEM_ROLE)
        if kind and kind[0] == "folder":
            names = [self.tree.topLevelItem(1).child(i).data(0, ITEM_ROLE)[1]
                     for i in range(self.tree.topLevelItem(1).childCount())
                     if self.tree.topLevelItem(1).child(i).checkState(0) == Qt.Checked]
            core.set_projects(names)

    def opened(self, item):
        kind = item.data(0, ITEM_ROLE)
        if kind and kind[0] == "file":
            self.edit(kind[1], kind[2])

    def edit(self, folder, name):
        try:
            text = store.read_text(folder, name)
        except (ValueError, OSError) as error:
            return QtWidgets.QMessageBox.warning(self, "CAN AI Console", str(error))
        editable = not name.lower().endswith((".xlsx", ".xlsm", ".docx"))
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle(f"{folder + '/' if folder else ''}{name}" + ("" if editable else " (podgląd)"))
        dialog.resize(900, 650)
        box = QtWidgets.QVBoxLayout(dialog)
        editor = QtWidgets.QPlainTextEdit(text)
        editor.setFont(QtGui.QFont(MONO, 10))
        editor.setReadOnly(not editable)
        box.addWidget(editor)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Close if editable
            else QtWidgets.QDialogButtonBox.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.accepted.connect(dialog.accept)
        box.addWidget(buttons)
        if dialog.exec_() == QtWidgets.QDialog.Accepted and editable:
            store.save(folder, name, editor.toPlainText().encode(), overwrite=True)

    def menu(self, position):
        item = self.tree.itemAt(position)
        kind = item.data(0, ITEM_ROLE) if item else None
        menu = QtWidgets.QMenu(self)
        if kind and kind[0] == "file":
            menu.addAction("Otwórz", lambda: self.edit(kind[1], kind[2]))
            menu.addAction("Usuń", lambda: self.delete(kind[1], kind[2]))
        elif kind:
            menu.addAction("Nowy plik", lambda: self.create_file(kind[1]))
            menu.addAction("Wgraj do folderu", lambda: self.upload_to(kind[1]))
            menu.addAction("Usuń folder", lambda: self.delete(kind[1], None))
        else:
            menu.addAction("Nowy folder", self.new_folder)
        menu.exec_(self.tree.viewport().mapToGlobal(position))

    def delete(self, folder, name):
        what = name or f"folder {folder} razem z plikami"
        if QtWidgets.QMessageBox.question(self, "CAN AI Console", f"Przenieść do kosza: {what}?") \
                != QtWidgets.QMessageBox.Yes:
            return
        try:
            store.delete(folder, name)
            if name is None:
                core.set_projects([p for p in state.projects if p != folder])
        except (ValueError, OSError) as error:
            QtWidgets.QMessageBox.warning(self, "CAN AI Console", str(error))
        self.refresh()

    def create_file(self, folder):
        name, ok = QtWidgets.QInputDialog.getText(self, "Nowy plik", "Nazwa pliku:", text="notatka.txt")
        if ok and name:
            try:
                saved = store.save(folder, name, b"")
            except (ValueError, OSError) as error:
                return QtWidgets.QMessageBox.warning(self, "CAN AI Console", str(error))
            self.refresh()
            self.edit(folder, saved)

    def upload_to(self, folder):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Wgraj pliki")
        for path in paths:
            try:
                with open(path, "rb") as handle:
                    store.save(folder, path.rsplit("/", 1)[-1], handle.read())
            except (ValueError, OSError) as error:
                QtWidgets.QMessageBox.warning(self, "CAN AI Console", f"{path}: {error}")
        self.refresh()

    @guarded
    def new_folder(self):
        name, ok = QtWidgets.QInputDialog.getText(self, "Nowy folder", "Nazwa folderu (projektu):")
        if ok and name:
            store.mkdir(name)
            self.refresh()

    @guarded
    def new_file(self):
        self.create_file(self.target_folder())

    @guarded
    def upload(self):
        self.upload_to(self.target_folder())


# ------------------------------------------------------------------ middle column: terminal
class DataDelegate(QtWidgets.QStyledItemDelegate):
    """Draws the data column as rich text so single bytes can be coloured."""

    def document(self, index, width, font):
        doc = QtGui.QTextDocument()
        doc.setDefaultFont(font)
        doc.setDocumentMargin(0)
        doc.setHtml(index.data(HTML_ROLE) or "")
        doc.setTextWidth(max(width, 10) if index.data(WRAP_ROLE) else -1)
        return doc

    def paint(self, painter, option, index):
        opt = QtWidgets.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        QtWidgets.QApplication.style().drawControl(QtWidgets.QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        doc = self.document(index, option.rect.width() - 16, option.font)
        painter.save()
        painter.setClipRect(option.rect)
        top = max(0, (option.rect.height() - int(doc.size().height())) // 2)
        painter.translate(option.rect.topLeft() + QtCore.QPoint(8, top))
        doc.drawContents(painter)
        painter.restore()

    def sizeHint(self, option, index):
        width = self.parent().columnWidth(index.column()) - 16
        doc = self.document(index, width, option.font)
        return QtCore.QSize(int(doc.idealWidth()) + 16, int(doc.size().height()) + 4)


class TerminalPanel(QtWidgets.QWidget):
    COLUMNS = ["Kier.", "Bus", "ID", "Len", "Dane", "Ile", "ms", "Czas"]

    def __init__(self):
        super().__init__()
        self.paused, self._keys, self.fresh_pending = False, [], False
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.status = QtWidgets.QLabel()
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("filtr ID")
        self.filter.setFixedWidth(90)
        self.filter.textChanged.connect(lambda: self.refresh(True))
        self.pause = QtWidgets.QPushButton("Pauza")
        self.pause.clicked.connect(self.toggle_pause)
        reset = QtWidgets.QPushButton("Reset")
        reset.setToolTip("Czyści terminal i wyniki")
        reset.clicked.connect(self.reset)
        header, _ = panel_header("Terminal CAN", self.status, self.filter, self.pause, reset)
        layout.addWidget(header)

        bar = QtWidgets.QWidget()
        bar_row = QtWidgets.QHBoxLayout(bar)
        bar_row.setContentsMargins(10, 2, 10, 6)
        self.bus = QtWidgets.QComboBox()
        self.bus.addItems(["can0", "can1"])
        self.tx = QtWidgets.QLineEdit()
        self.tx.setFixedWidth(110)
        self.rx = QtWidgets.QLineEdit()
        self.rx.setObjectName("rxId")
        self.rx.setFixedWidth(110)
        self.auto = QtWidgets.QCheckBox("AI wysyła samo")
        for text, widget in (("Magistrala", self.bus), ("ID wysyłane do modułu", self.tx),
                             ("ID odbierane z modułu", self.rx)):
            bar_row.addWidget(dim_label(text))
            bar_row.addWidget(widget)
        bar_row.addWidget(self.auto)
        bar_row.addStretch()
        self.bus.activated.connect(self.save_module)
        self.tx.editingFinished.connect(self.save_module)
        self.rx.editingFinished.connect(self.save_module)
        self.auto.clicked.connect(self.save_module)
        layout.addWidget(bar)

        self.table = QtWidgets.QTableWidget(0, len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setFont(QtGui.QFont(MONO, 10))
        self.table.setItemDelegateForColumn(4, DataDelegate(self.table))
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        head.setSectionResizeMode(4, QtWidgets.QHeaderView.Stretch)
        head.setStretchLastSection(False)
        head.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        head.sectionResized.connect(lambda *_: self.fit_mine())
        layout.addWidget(self.table, 1)

        self.errors = QtWidgets.QLabel()
        self.errors.setStyleSheet(f"color:{NOK}; padding:0 10px;")
        layout.addWidget(self.errors)

        send = QtWidgets.QWidget()
        send_row = QtWidgets.QHBoxLayout(send)
        send_row.setContentsMargins(10, 6, 10, 6)
        self.send_bus = QtWidgets.QComboBox()
        self.send_bus.addItems(["can0", "can1"])
        self.send_id = QtWidgets.QLineEdit()
        self.send_id.setPlaceholderText("ID (hex)")
        self.send_id.setFixedWidth(110)
        self.send_data = QtWidgets.QLineEdit()
        self.send_data.setPlaceholderText("dane hex, np. 22 F1 90")
        self.ext, self.fd, self.brs = (QtWidgets.QCheckBox(t) for t in ("EXT", "FD", "BRS"))
        self.ext.setChecked(True)
        self.fd.setChecked(True)
        send_button = QtWidgets.QPushButton("Wyślij")
        send_button.clicked.connect(self.send)
        self.send_data.returnPressed.connect(self.send)
        for widget in (self.send_bus, self.send_id):
            send_row.addWidget(widget)
        send_row.addWidget(self.send_data, 1)
        for widget in (self.ext, self.fd, self.brs, send_button):
            send_row.addWidget(widget)
        layout.addWidget(send)

    # -- module bar
    @guarded
    def save_module(self):
        core.save_module({"bus": self.bus.currentText(), "tx": self.tx.text(), "rx": self.rx.text(),
                          "auto": self.auto.isChecked()})

    def show_module(self, module):
        """Copy the stored module settings into the bar, except for the field being typed in."""
        for widget, value in ((self.tx, module["tx"]), (self.rx, module["rx"])):
            if not widget.hasFocus() and widget.text() != value:
                widget.setText(value)
        if self.bus.currentText() != module["bus"]:
            self.bus.setCurrentText(module["bus"])
            self.send_bus.setCurrentText(module["bus"])
        if self.auto.isChecked() != module["auto"]:
            self.auto.setChecked(module["auto"])
        if not self.send_id.text():
            self.send_id.setText(module["tx"])

    # -- buttons
    def toggle_pause(self):
        self.paused = not self.paused
        self.pause.setText("Wznów" if self.paused else "Pauza")
        self.refresh(True)

    def reset(self):
        core.reset()
        self.errors.clear()

    @guarded
    def send(self):
        core.transmit({"interface": self.send_bus.currentText(), "canId": self.send_id.text(),
                       "data": self.send_data.text(), "isExtendedId": self.ext.isChecked(),
                       "isFd": self.fd.isChecked(), "bitrateSwitch": self.brs.isChecked()})

    # -- the table: one row per direction, bus and ID, updated in place
    def fit_mine(self):
        for i, key in enumerate(self._keys):
            if self.table.item(i, 4) is not None and self.table.item(i, 4).data(WRAP_ROLE):
                self.table.resizeRowToContents(i)

    def refresh(self, force=False):
        if self.paused and not force:
            return
        with state.lock:
            rows = [dict(r) for r in state.table.values()]
            module = dict(state.module)
        now = time.time() * 1000

        def mine(r):
            return r["canId"] == (module["tx"] if r["dir"] == "TX" else module["rx"])

        def order(r):
            return (0 if mine(r) and r["dir"] == "TX" else 1 if mine(r) else 2,
                    r["canId"].rjust(8, "0"), r["interface"], r["dir"])

        rows.sort(key=order)
        keys = [(r["dir"], r["interface"], r["canId"]) for r in rows]
        if keys != self._keys:
            self.table.setRowCount(len(rows))
            self._keys = keys
        wanted = self.filter.text().strip().upper()
        self.fresh_pending = False
        for i, r in enumerate(rows):
            is_mine = mine(r)
            cells = [r["dir"], r["interface"], r["canId"], str(len(r["data"])), None, str(r["count"]),
                     "" if r["period"] is None else str(r["period"]), clock(r["time"])]
            colour = QtGui.QColor(OK if is_mine else OTHER)
            font = QtGui.QFont(MONO, 10)
            font.setBold(is_mine)
            spans = []
            for n, byte in enumerate(r["data"]):
                at = r["changed"].get(n) if is_mine and r["dir"] == "RX" else None
                if at is None:
                    spans.append(f'<span style="color:{colour.name()}">{html.escape(byte)}</span>')
                elif now - at < 500:
                    self.fresh_pending = True
                    spans.append(f'<span style="background-color:{AMBER};color:#111">{html.escape(byte)}</span>')
                else:
                    spans.append(f'<span style="color:{AMBER}">{html.escape(byte)}</span>')
            for c, text in enumerate(cells):
                item = self.table.item(i, c)
                if item is None:
                    item = QtWidgets.QTableWidgetItem()
                    item.setFlags(Qt.ItemIsEnabled)
                    self.table.setItem(i, c, item)
                if text is not None and item.text() != text:
                    item.setText(text)
                item.setForeground(QtGui.QBrush(colour))
                item.setFont(font)
                item.setBackground(QtGui.QBrush(QtGui.QColor(MINE_BG)) if is_mine else QtGui.QBrush())
                if c == 4:
                    markup = f'<span style="white-space:pre-wrap">{" ".join(spans)}</span>'
                    if item.data(HTML_ROLE) != markup:
                        item.setData(HTML_ROLE, markup)
                    item.setData(WRAP_ROLE, is_mine)
            self.table.setRowHidden(i, bool(wanted) and wanted not in r["canId"])
        self.table.viewport().update()
        self.fit_mine()

    def show_errors(self, texts):
        self.errors.setText("\n".join(texts[-3:]))


# ------------------------------------------------------------------ middle column: chat
class ChatInput(QtWidgets.QPlainTextEdit):
    submitted = QtCore.pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            self.submitted.emit()
        else:
            super().keyPressEvent(event)


class ChatWorker(QtCore.QThread):
    done = QtCore.pyqtSignal(object)
    failed = QtCore.pyqtSignal(str)

    def __init__(self, message):
        super().__init__()
        self.message = message

    def run(self):
        try:
            self.done.emit(core.run_chat(self.message))
        except Exception as error:  # shown to the user, never allowed to kill the thread silently
            self.failed.emit(str(error))


def markdown_html(text):
    """Qt's markdown importer drops raw HTML and images, so model output cannot inject markup."""
    doc = QtGui.QTextDocument()
    doc.setMarkdown(text)
    page = doc.toHtml()
    start = page.find(">", page.find("<body")) + 1
    return page[start:page.rfind("</body>")]


class ChatPanel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.frames, self.worker = [], None
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.view = QtWidgets.QTextBrowser()
        self.view.setObjectName("chat")
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self.link)
        layout.addWidget(self.view, 1)
        self.chips = QtWidgets.QHBoxLayout()
        self.chips.setContentsMargins(10, 0, 10, 0)
        layout.addLayout(self.chips)
        bottom = QtWidgets.QHBoxLayout()
        bottom.setContentsMargins(10, 6, 10, 8)
        self.input = ChatInput()
        self.input.setObjectName("chatInput")
        self.input.setPlaceholderText("Napisz polecenie… (Enter wysyła, Shift+Enter nowa linia)")
        self.input.setFixedHeight(56)
        self.input.submitted.connect(self.submit)
        self.go = QtWidgets.QPushButton("➤")
        self.go.clicked.connect(self.submit)
        clear = QtWidgets.QPushButton("Wyczyść")
        clear.clicked.connect(self.clear)
        bottom.addWidget(self.input, 1)
        bottom.addWidget(self.go)
        bottom.addWidget(clear)
        layout.addLayout(bottom)
        for message in state.chat:
            self.add(message)

    # -- rendering
    def add(self, m, waiting=False):
        if m["role"] == "user":
            body = (f'<table width="80%" align="right"><tr><td bgcolor="{BOX}" style="padding:6px">'
                    f'{html.escape(m["text"]).replace(chr(10), "<br>")}</td></tr></table><br clear="all">')
        else:
            body = f'<div>{markdown_html(m["text"]) if not waiting else html.escape(m["text"])}</div>'
            for x in m.get("exchanges", []):
                body += (f'<div style="color:{TX};font-family:{MONO}">→ {x["interface"]} {x["canId"]}  '
                         f'{html.escape(x["data"])}  {html.escape(x["label"])}</div>')
                for data in x["rx"] or ["(brak odpowiedzi)"]:
                    body += (f'<div style="color:{OK};font-family:{MONO}">← {x["rxId"]}  '
                             f'{html.escape(data)}</div>')
            for frame in m.get("frames", []):
                self.frames.append(frame)
                label = (f'{frame["interface"]} {frame["canId"]} {frame["data"]}'
                         f' {"EXT" if frame.get("isExtendedId") else ""} {"FD" if frame.get("isFd") else ""}')
                body += (f'<div style="font-family:{MONO}"><a href="send:{len(self.frames) - 1}" '
                         f'style="color:{TX}">[Wyślij]</a> {html.escape(label)} — '
                         f'{html.escape(str(frame.get("label", "")))}</div>')
            notes = []
            if m.get("rules"):
                notes.append("Ustawione przeliczenia: " + ", ".join(m["rules"]))
            if m.get("rejected"):
                notes.append("Odrzucone: " + "; ".join(m["rejected"]))
            if m.get("files") is not None and not waiting:
                notes.append("Przeczytane pliki: " + (", ".join(m["files"]) or "żadne"))
            if m.get("cut"):
                notes.append("UWAGA, ucięte (za duże): " + ", ".join(m["cut"]))
            if notes:
                body += f'<div style="color:{DIM}"><small>{html.escape(chr(10).join(notes)).replace(chr(10), "<br>")}</small></div>'
            body += "<br>"
        self.view.append(body)
        self.view.verticalScrollBar().setValue(self.view.verticalScrollBar().maximum())

    def link(self, url):
        text = url.toString()
        if not text.startswith("send:"):
            return
        try:
            core.transmit(self.frames[int(text[5:])])
        except (ValueError, IndexError, OSError) as error:
            QtWidgets.QMessageBox.warning(self, "CAN AI Console", str(error))

    # -- actions
    def submit(self):
        message = self.input.toPlainText().strip()
        if not message or self.worker is not None:
            return
        self.add({"role": "user", "text": message})
        self.input.clear()
        self.input.setEnabled(False)
        self.go.setEnabled(False)
        self.view.append(f'<div style="color:{DIM}">Analizuję…</div>')
        self.worker = ChatWorker(message)
        self.worker.done.connect(self.answered)
        self.worker.failed.connect(lambda error: self.answered(None, error, message))
        self.worker.start()

    def answered(self, entry, error=None, message=""):
        self.worker.wait()
        self.worker = None
        self.input.setEnabled(True)
        self.go.setEnabled(True)
        self.input.setFocus()
        if entry is not None:
            self.add(entry)
        else:
            self.view.append(f'<div style="color:{NOK}">Błąd: {html.escape(error)}</div>')
            self.input.setPlainText(message)

    def clear(self):
        if QtWidgets.QMessageBox.question(self, "CAN AI Console", "Wyczyścić rozmowę?") \
                == QtWidgets.QMessageBox.Yes:
            core.clear_chat()
            self.view.clear()

    def show_projects(self, projects, toggle):
        while self.chips.count():
            item = self.chips.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for name in projects:
            chip = QtWidgets.QToolButton()
            chip.setText(f"projekt: {name} ✕")
            chip.clicked.connect(lambda _=False, n=name: toggle(n))
            self.chips.addWidget(chip)
        self.chips.addStretch()


# ------------------------------------------------------------------ right column
class RuleDialog(QtWidgets.QDialog):
    def __init__(self, parent, rule=None):
        super().__init__(parent)
        self.setWindowTitle("Przeliczenie (bajty liczone od 0)")
        self.name = QtWidgets.QLineEdit()
        self.fields = {"name": self.name}
        form = QtWidgets.QFormLayout(self)
        self.bool_fields = {}

        def line(key, label, value=""):
            widget = QtWidgets.QLineEdit(str(value))
            self.fields[key] = widget
            form.addRow(label, widget)

        form.addRow("Nazwa", self.name)
        line("canId", "CAN ID (hex)")
        self.iface = QtWidgets.QComboBox()
        self.iface.addItems(["dowolny", "can0", "can1"])
        form.addRow("Interfejs", self.iface)
        line("match", "Początek danych (hex)")
        line("startByte", "Pierwszy bajt", 0)
        line("length", "Liczba bajtów", 2)
        self.endian = QtWidgets.QComboBox()
        self.endian.addItems(["little endian (Intel)", "big endian (Motorola)"])
        form.addRow("Kolejność", self.endian)
        self.signed = QtWidgets.QCheckBox("ze znakiem")
        form.addRow("", self.signed)
        for key, label, value in (("bitStart", "Pierwszy bit", ""), ("bitLength", "Liczba bitów", ""),
                                  ("scale", "Mnożnik", 1), ("offset", "Offset", 0), ("unit", "Jednostka", ""),
                                  ("lower", "Limit dolny", ""), ("upper", "Limit górny", ""),
                                  ("source", "Źródło", "")):
            line(key, label, value)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        if rule:
            for key, widget in self.fields.items():
                value = rule.get(key)
                widget.setText("" if value is None else str(value))
            self.iface.setCurrentText(rule["interface"] or "dowolny")
            self.endian.setCurrentIndex(0 if rule["endian"] == "little" else 1)
            self.signed.setChecked(rule["signed"])

    def rule(self):
        raw = {key: widget.text() for key, widget in self.fields.items()}
        raw["interface"] = "" if self.iface.currentIndex() == 0 else self.iface.currentText()
        raw["endian"] = "little" if self.endian.currentIndex() == 0 else "big"
        raw["signed"] = self.signed.isChecked()
        return clean_rule(raw)


class Card(QtWidgets.QFrame):
    def __init__(self, panel):
        super().__init__()
        self.setObjectName("card")
        self.panel, self.rule = panel, None
        box = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLabel()
        self.title.setStyleSheet("font-weight:bold")
        self.tag = QtWidgets.QLabel()
        self.tag.setStyleSheet("font-weight:bold")
        remove = QtWidgets.QToolButton()
        remove.setText("✕")
        remove.clicked.connect(self.remove)
        for widget in (self.title, self.tag, remove):
            top.addWidget(widget)
        top.setStretch(0, 1)
        box.addLayout(top)
        self.value = QtWidgets.QLabel()
        self.value.setStyleSheet("font-size:22px")
        box.addWidget(self.value)
        self.lines = [dim_label() for _ in range(4)]
        for label in self.lines:
            label.setWordWrap(True)
            box.addWidget(label)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.rule:
            self.panel.edit(self.rule)

    def remove(self):
        state.set_rules([], drop=[self.rule["name"]])

    def update_rule(self, rule):
        self.rule = rule
        res = rule["result"]
        verdict = res["verdict"] if res and res["verdict"] else ""
        self.setProperty("verdict", verdict)
        self.style().unpolish(self)
        self.style().polish(self)
        self.title.setText(rule["name"])
        self.tag.setText(verdict)
        self.tag.setStyleSheet(f"font-weight:bold;color:{OK if verdict == 'OK' else NOK}")
        self.value.setText(f"{res['value']} {rule['unit']}" if res else "—")
        last = rule["startByte"] + rule["length"] - 1
        bytes_ = f"B{rule['startByte']}" + (f"–B{last}" if rule["length"] > 1 else "")
        limits = "brak limitów" if rule["lower"] is None and rule["upper"] is None else \
            f"limity: {'−∞' if rule['lower'] is None else rule['lower']} … " \
            f"{'∞' if rule['upper'] is None else rule['upper']} {rule['unit']}"
        self.lines[0].setText(
            f"ID {rule['canId']}{' [' + rule['match'] + ']' if rule['match'] else ''} · {bytes_} · "
            f"{rule['endian']} endian{' · signed' if rule['signed'] else ''}"
            f"{' · bity %s+%s' % (rule['bitStart'], rule['bitLength']) if rule['bitLength'] else ''}"
            f" · ×{rule['scale']} +{rule['offset']}")
        self.lines[1].setText(limits)
        self.lines[2].setText(f"raw {res['raw']} · próbek {res['count']} · min {res['min']} · max {res['max']}"
                              f" · NOK {res['nok']}" if res else "")
        self.lines[3].setText(f"źródło: {rule['source']}" if rule["source"] else "")
        for label in self.lines:
            label.setVisible(bool(label.text()))


class ResultsPanel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("side")
        self.cards, self.signature = {}, None
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        add = QtWidgets.QPushButton("+ Przeliczenie")
        add.clicked.connect(lambda: self.edit(None))
        header, _ = panel_header("Wyniki", add)
        layout.addWidget(header)
        self.verdict = QtWidgets.QLabel()
        self.verdict.setContentsMargins(10, 0, 10, 4)
        layout.addWidget(self.verdict)
        self.hint = dim_label("Brak przeliczeń. Poproś AI albo dodaj ręcznie.")
        self.hint.setContentsMargins(10, 4, 10, 4)
        layout.addWidget(self.hint)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QtWidgets.QWidget()
        inner.setObjectName("side")
        self.box = QtWidgets.QVBoxLayout(inner)
        self.box.setContentsMargins(10, 4, 10, 10)
        self.box.addStretch()
        scroll.setWidget(inner)
        layout.addWidget(scroll, 1)

    def edit(self, rule):
        dialog = RuleDialog(self, rule)
        while dialog.exec_() == QtWidgets.QDialog.Accepted:
            try:
                state.set_rules([dialog.rule()], drop=[rule["name"]] if rule else [])
                return
            except (ValueError, TypeError) as error:
                QtWidgets.QMessageBox.warning(self, "CAN AI Console", str(error))

    def show_rules(self, rules):
        names = [r["name"] for r in rules]
        if names != list(self.cards):
            for card in self.cards.values():
                card.deleteLater()
            self.cards = {}
            for rule in rules:
                self.cards[rule["name"]] = Card(self)
                self.box.insertWidget(self.box.count() - 1, self.cards[rule["name"]])
        for rule in rules:
            self.cards[rule["name"]].update_rule(rule)
        self.hint.setVisible(not rules)
        limited = [r for r in rules if r["lower"] is not None or r["upper"] is not None]
        failed = sum(1 for r in limited if r["result"] and r["result"]["nok"])
        missing = sum(1 for r in limited if not r["result"])
        if not limited:
            text, colour = "", DIM
        elif failed:
            text, colour = f"NEGATYWNY — {failed} poza limitem (od resetu)", NOK
        elif missing:
            text, colour = f"Czekam na pomiary: {missing}", DIM
        else:
            text, colour = f"OK — {len(limited)} w limitach", OK
        self.verdict.setText(text)
        self.verdict.setStyleSheet(f"color:{colour};font-weight:bold")


# ------------------------------------------------------------------ window
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CAN AI Console")
        self.resize(1600, 900)
        self.files, self.terminal = FilesPanel(), TerminalPanel()
        self.chat, self.results = ChatPanel(), ResultsPanel()
        middle = QtWidgets.QSplitter(Qt.Vertical)
        middle.addWidget(self.terminal)
        middle.addWidget(self.chat)
        middle.setStretchFactor(0, 2)
        middle.setStretchFactor(1, 1)
        middle.setSizes([600, 300])
        root = QtWidgets.QSplitter(Qt.Horizontal)
        for widget in (self.files, middle, self.results):
            root.addWidget(widget)
        root.setStretchFactor(1, 1)
        root.setSizes([290, 940, 370])
        root.setObjectName("root")
        self.setCentralWidget(root)
        self._seq, self._version, self._projects = -1, -1, None
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(150)
        self.tick()

    def toggle_project(self, name):
        core.set_projects([p for p in state.projects if p != name])

    def tick(self):
        """Pull whatever changed in the shared state (read by polling, so no cross-thread signals)."""
        with state.lock:
            seq, version = state.seq, state.version
        if version != self._version:
            self._version = version
            snap = state.snapshot()
            self.terminal.status.setText(
                ("● kontener · " + " · ".join(f"{n} {'?' if up is None else '✓' if up else '✗'}"
                                              for n, up in snap["can"].items())) if snap["bridge"]
                else "● kontener niedostępny")
            self.terminal.status.setStyleSheet(f"color:{OK if snap['bridge'] else NOK}")
            self.terminal.show_module(snap["module"])
            self.results.show_rules(snap["rules"])
            if snap["projects"] != self._projects:
                self._projects = snap["projects"]
                self.files.refresh()
                self.chat.show_projects(self._projects, self.toggle_project)
        if seq != self._seq or self.terminal.fresh_pending:
            if seq != self._seq:
                with state.lock:
                    errors = []
                    for entry in reversed(state.log):
                        if entry["seq"] <= self._seq:
                            break
                        if entry["dir"] == "ERR":
                            errors.append(f"{clock(entry['time'])}  {entry['text']}")
                if errors:
                    self.terminal.show_errors(errors[::-1])
            self._seq = seq
            self.terminal.refresh()

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("can-ai-console")
    app.setDesktopFileName("can-ai-console")
    app.setStyle("Fusion")
    app.setPalette(dark_palette())
    app.setStyleSheet(STYLE)
    app.setFont(QtGui.QFont(app.font().family(), 10))
    core.DATA.mkdir(parents=True, exist_ok=True)
    lock = QtCore.QLockFile(str(core.DATA / "native.lock"))
    if not lock.tryLock(200):
        QtWidgets.QMessageBox.information(None, "CAN AI Console", "Aplikacja już działa.")
        return 1
    core.start()
    window = MainWindow()
    window.show()
    if "--screenshot" in sys.argv:
        path = sys.argv[sys.argv.index("--screenshot") + 1]
        QtCore.QTimer.singleShot(4000, lambda: (window.grab().save(path), app.quit()))
    code = app.exec_()
    core.stop()
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
