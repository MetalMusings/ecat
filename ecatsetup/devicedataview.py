"""The window's side of shared device data (PROTOTYPE; devicedata.py has the
rest): remembering a fact for a device type where it is learnt, and the
Device data dialog (what is in use and where it comes from, Share, Fetch,
going through a shared file's facts one by one, Try / Undo for a setting,
Report)."""

import html
import os
import re
import urllib.parse

from PyQt5.QtCore import QTimer, Qt, QUrl
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QApplication, QSplitter, QWidget, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                             QFormLayout, QHBoxLayout, QInputDialog, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                             QGridLayout, QRadioButton, QScrollArea, QTextBrowser, QVBoxLayout)

from . import devicedata, measured, quirks, settings, testmode, tool, tuning
from .gui import TITLE, label
from .i18n import N_, ntr, tr

# where each card is, from the main window: (the tab's page, the card, the card shown
# instead while it is hidden, when it shows). devicedata.KINDS names a fact's card by
# these ids
_BENCH = N_("It shows on the Workbench while the workbench runs: Start the workbench.")
CARDS = {
    "settings": (lambda w: w.bus_page, lambda w: w.slave_page.settings_card, None, ""),
    "process-data": (lambda w: w.bus_page, lambda w: w.slave_page.pd_card, None, ""),
    "homing": (lambda w: w.bus_page, lambda w: w.slave_page.homing_card, lambda w: w.slave_page.op_card,
               N_("It shows for a CiA 402 drive with homing among its modes: tick Homing (hm) under "
               "Operation and synchronization.")),
    "sdo": (lambda w: w.test_page, lambda w: w.test_page.sdo_card, None, ""),
    "switches": (lambda w: w.test_page, lambda w: w.test_page.switches,
                 lambda w: w.test_page.start_card, _BENCH),
    "move": (lambda w: w.test_page, lambda w: w.test_page.move, lambda w: w.test_page.start_card, _BENCH),
    "response": (lambda w: w.test_page, lambda w: w.test_page.response,
                 lambda w: w.test_page.start_card, _BENCH),
    "sync": (lambda w: w.live_page, lambda w: w.live_page.sync, lambda w: w.live_page.source,
             N_("It shows under Bus, Run while something runs: the workbench, or a watched LinuxCNC.")),
    # the bring-up card's rows (bringup.py)
    "operation": (lambda w: w.bus_page, lambda w: w.slave_page.op_card, None, ""),
    "source": (lambda w: w.bus_page, lambda w: w.slave_page.title, None, ""),     # the top card's marks
    "workbench": (lambda w: w.test_page, lambda w: w.test_page.start_card, None, ""),
    "diagnose": (lambda w: w.trouble_page, lambda w: w.trouble_page, None, ""),
}
CARD_NAMES = {"settings": N_("Settings"), "process-data": N_("Process data"), "homing": N_("Homing by the drive"),
              "sdo": "SDO", "switches": N_("Switches"), "move": N_("Move"), "response": N_("Response"),
              "sync": N_("Synchronization"), "operation": N_("Operation and synchronization"),
              "source": N_("ESI file"), "workbench": N_("Workbench"),
              "diagnose": N_("Diagnose")}
UNKNOWNS_SETTING = "device-data-unknowns"
NOTHING_TO_SHARE = (
    N_("Nothing local about %s yet: what came with the program is shared already.\n\n"
    "Write what is learnt about the device under Notes above (what its manual says that "
    "matters: commands, inputs, homing, tuning objects, error codes), or remember a setting on "
    "the Settings card (Remember for the device type...), then share it here.\n\n"
    "Pin names and scales are never shared."))

KINDS = [("tried", N_("Tried on this machine")), ("manual", N_("The device's manual")),
         ("observed", N_("Seen by the program on this machine")), ("other", N_("Somewhere else"))]
URL_MAX = 7000      # longer prefilled links are cut by browsers: the post is copied instead


def device(win, position):
    """(slave, (vendor, product), name, revision text) of a configured slave, or None."""
    s = win.session.slave(position) if isinstance(position, int) and position >= 0 else None
    ident = quirks.identity(s) if s else None
    if not ident:
        return None
    rev = (s.get("identity") or {}).get("revision")
    b = win.session.bus.get(position) if getattr(win.session, "bus", None) else None
    if b is not None and getattr(b, "info", None) and b.info.get("revision") is not None:
        rev = "0x%08X" % b.info["revision"]
    return s, ident, str(s.get("device") or s.get("name") or "device"), rev


class SourceDialog(QDialog):
    """Where a fact comes from (and, for a command, what it does)."""

    def __init__(self, parent, what, value, revision, note=None, path=None, kind=None,
                 note_label=None):
        super().__init__(parent)
        fk = devicedata.kind(path) if path else None
        self.setWindowTitle(tr("Remember for this device type - %s") % TITLE)
        self.revision = revision
        lay = QVBoxLayout(self)
        lay.addWidget(label("<b>%s</b>%s" % (what, "" if value is None else ": %s" % value), wrap=True))
        lay.addWidget(label(tr("Kept in the local device file for the device (vendor and product), so that "
                            "the next one of these devices starts from it, here or anywhere it is shared. "
                            "Say where it comes from: others weigh it by that."), "hint", wrap=True))
        form = QFormLayout()
        self.note = None
        if note is not None:
            self.note = QLineEdit(note)
            label_, hint = note_label or (tr("What it does:"), tr("what it does, such as: sets the position to zero"))
            self.note.setPlaceholderText(hint)
            form.addRow(label_, self.note)
        self.kind = QComboBox()
        for k, text in KINDS:
            self.kind.addItem(tr(text), k)
        if kind is not None and self.kind.findData(kind) >= 0:
            self.kind.setCurrentIndex(self.kind.findData(kind))
        form.addRow(tr("Where it comes from:"), self.kind)
        self.ref = QLineEdit()
        self.ref.setPlaceholderText(tr("the manual's name, version and section; or what was done"))
        form.addRow(tr("Reference:"), self.ref)
        # experience holds in the machine it comes from: say which (docs/development.md
        # "Device facts: properties, advice, ..."); a list says whether it is all there is
        self.context = None
        if fk is not None and fk.sort == devicedata.EXPERIENCE:
            self.context = QLineEdit()
            self.context.setPlaceholderText(tr("the machine: such as plasma cutter, CSP, 500 us"))
            form.addRow(tr("Where it worked:"), self.context)
        self.listing = None
        if fk is not None and fk.listing:
            self.listing = QComboBox()
            self.listing.addItem(tr("Only these (a list such as the manual's)"), "closed")
            self.listing.addItem(tr("These worked; there may be more"), "open")
            if kind in ("observed", "tried"):
                self.listing.setCurrentIndex(1)
            form.addRow(tr("The list:"), self.listing)
        if fk is not None:
            lay.addWidget(label({
                devicedata.PROPERTY: tr("This is %s: it holds for every one of these devices."),
                devicedata.EXPERIENCE: tr("This is %s: a value that worked in a machine, not a rule for others.")}.get(
                    fk.sort, tr("This is %s.")) % tr(devicedata.SORTS[fk.sort]), "hint", wrap=True))
        lay.addLayout(form)
        ok = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok.button(QDialogButtonBox.Ok).setText(tr("Remember"))
        ok.accepted.connect(self.accept)
        ok.rejected.connect(self.reject)
        lay.addWidget(ok)

    def source(self):
        src = {"kind": self.kind.currentData(), "ref": self.ref.text().strip(),
               "date": devicedata.today(), "revision": self.revision}
        if self.context is not None:
            src["context"] = self.context.text().strip()
        if self.listing is not None:
            src["list"] = self.listing.currentData()
        return src


# the typed value of a fact that is text the user gives (remember(note=...)), by kind
NOTE_LABELS = {}


def remember(win, parent, position, path, value, what, note=None, ask=True, kind=None):
    """Remember one fact of a slave's device type, asking where it comes from.
    With note (the text field's start): value None takes the text typed (a command,
    what an error code means); a mapping value gets it as its note (a tuning object).
    Returns the file or None."""
    d = device(win, position)
    if d is None:
        win.status(tr("This SubDevice has no vendor and product: nothing to remember it for"))
        return None
    _, ident, name, rev = d
    shown = None if note is not None and not isinstance(value, dict) else devicedata.text(value)
    dlg = SourceDialog(parent, what, shown, rev, note, path=path, kind=kind,
                       note_label=NOTE_LABELS.get(path[0]))
    if ask and dlg.exec_() != QDialog.Accepted:
        return None
    if note is not None and isinstance(value, dict):
        typed = dlg.note.text().strip() or note
        value = dict(value, note=typed) if typed else value
    elif note is not None:
        value = dlg.note.text().strip() or note
        if not value:
            if path[0] != "commands":
                win.status(tr("Nothing kept: no text was given"))
                return None
            value = tr("a command")
    try:
        path_ = devicedata.remember(ident, name, path, value, dlg.source())
    except devicedata.Error as e:
        QMessageBox.warning(parent, TITLE, str(e))
        return None
    win.status(tr("Remembered for %s: %s (%s)") % (name, devicedata.label(path), path_))
    return path_


class ReportDialog(QDialog):
    """A report on a shared file: worked / partly / did not work, own words."""

    def __init__(self, parent, entry, used, revision):
        super().__init__(parent)
        self.setWindowTitle(tr("Report - %s") % TITLE)
        self.entry, self.used, self.revision = entry, used, revision
        lay = QVBoxLayout(self)
        lay.addWidget(label(tr("How the shared file #%s worked:") % entry.get("discussion"), wrap=True))
        self.buttons = []
        for r in devicedata.RESULTS:
            b = QRadioButton(r[0].upper() + r[1:])
            b.result = r
            self.buttons.append(b)
            lay.addWidget(b)
        self.buttons[0].setChecked(True)
        form = QFormLayout()
        self.firmware = QLineEdit()
        self.firmware.setPlaceholderText(tr("if known"))
        form.addRow(tr("Firmware:"), self.firmware)
        lay.addLayout(form)
        self.words = QPlainTextEdit()
        self.words.setPlaceholderText(tr("In words: the machine, what was used, what happened"))
        lay.addWidget(self.words, 1)
        lay.addWidget(label(tr("The report is copied and the thread opens in the browser: paste it there as "
                            "a comment (GitHub does not take a comment from a link). It can be edited "
                            "later, or another added."), "hint", wrap=True))
        ok = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok.button(QDialogButtonBox.Ok).setText(tr("Copy and open the thread"))
        ok.accepted.connect(self.accept)
        ok.rejected.connect(self.reject)
        lay.addWidget(ok)

    def text(self):
        result = next(b.result for b in self.buttons if b.isChecked())
        return devicedata.report(self.entry["path"], result, self.used, self.revision,
                                 self.firmware.text().strip(), self.words.toPlainText())


def open_url(url):
    QDesktopServices.openUrl(QUrl(url))


def show_card(win, position, card):
    """Bring a card into view, for the chosen slave: the card owns the fact. A card
    hidden now (no homing mode, no workbench running) is not there to show: the card
    that leads to it is shown instead, and the status line says when it shows.
    Returns (the card shown, why the card itself is not, or "")."""
    if card not in CARDS:
        return None, ""
    page, widget, instead, when = CARDS[card]
    if isinstance(position, int):
        win.select_slave(position)
    tab = page(win)
    win.show_tab(tab)
    QApplication.processEvents()
    w = widget(win)
    why = ""
    # a card of the advanced view: asked for by name, so the view turns expert
    if not getattr(win, "expert", True) and _in_expert_box(w):
        win.set_expert(True)
        win.status(tr("Advanced view on, to show the %s card") % tr(CARD_NAMES.get(card, card)))
        QApplication.processEvents()
    if not w.isVisibleTo(tab):
        why = tr("The %s card is not shown now. %s") % (tr(CARD_NAMES.get(card, card)), tr(when))
        w = instead(win) if instead else tab
        win.status(why)
    win.raise_()
    win.activateWindow()
    # after the tab is laid out: scrolling at once uses the old geometry
    reveal(w)
    QTimer.singleShot(50, lambda: reveal(w))
    return w, why


def _in_expert_box(w):
    from .gui import ExpertBox
    p = w
    while p is not None:
        if isinstance(p, ExpertBox):
            return True
        p = p.parentWidget()
    return False


def reveal(w):
    try:
        p = w.parentWidget()
        while p is not None and not isinstance(p, QScrollArea):
            p = p.parentWidget()
        if p is not None:
            p.ensureWidgetVisible(w, 0, 0)
    except RuntimeError:        # the window went meanwhile
        pass


def _mark(src, mine):
    """Where a fact comes from, short, for the page."""
    if not mine:
        return tr("came with the program")
    if not src:
        return tr("local")
    return devicedata.source_text(src)


def page_html(name, ident, revision, esi_line, now, own, unknown=(), timing=None, other=None):
    """The device's page: its facts grouped by section, each with its value, where
    it comes from, its card and (yours) Forget. other: (label, raw) of a shared
    file shown the same way, each fact marked against what is in use."""
    raw = other[1] if other else now
    srcs = (raw or {}).get("sources") or {}
    rows = {sec: [] for sec in devicedata.SECTIONS + (N_("Timing"),)}
    for p in devicedata.facts(raw):
        k = devicedata.kind(p)
        if other and not k.share:
            continue
        if not other and p == ("notes",):
            continue            # the dialog's own field above the page
        rows[k.section].append((p, k))
    out = ["<h3 style='margin-bottom:2px'>%s</h3>" % _html(name),
           tr("<p style='margin-top:0'>vendor 0x%08X, product 0x%08X%s<br>%s</p>") % (
               ident[0], ident[1], tr(", revision %s") % _html(revision) if revision else "", _html(esi_line))]
    if other:
        out.append(tr("<p><b>%s</b>: as it would change what is in use. Choose its facts one by one "
                   "below.</p>") % _html(other[0]))
    for sec in devicedata.SECTIONS + (N_("Timing"),):
        lines = []
        for p, k in rows.get(sec, []):
            v = devicedata.get(raw, p)
            key = devicedata.key(p)
            mine = devicedata.get(own, p) is not None
            links = []
            if k.card:
                links.append(tr("<a href='card:%s'>%s card</a>") % (k.card, tr(CARD_NAMES.get(k.card, k.card))))
            if mine and not other:
                links.append(tr("<a href='forget:%s'>forget</a>") % _html(key))
            if other:
                state = devicedata.differs_text(p, devicedata.get(now, p), v)
                mark = "%s; <i>%s</i>" % (_html(devicedata.source_text(srcs.get(key))
                                                if srcs.get(key) else tr("no source given")), _html(state))
            else:
                mark = _html(_mark(srcs.get(key), mine))
            sort = "" if k.sort == devicedata.PROPERTY else \
                " <span style='color:#6b7280'>(%s)</span>" % _html(tr(devicedata.SORTS[k.sort]))
            lines.append("<tr><td>%s%s</td><td><tt>%s</tt></td><td>%s</td><td>%s</td></tr>" % (
                _html(tr(k.label).format(*p)), sort, _html(devicedata.text(v)), mark, " &middot; ".join(links)))
        if sec == "Timing" and timing and not other:
            lines.append(tr("<tr><td>Measured SYNC0 periods</td><td><tt>%s</tt></td><td>%s</td><td>"
                         "<a href='card:sync'>Synchronisation card</a></td></tr>") % (_html(timing), tr("measured")))
        for usec, text, card in unknown if not other else ():
            if usec == sec:
                lines.append("<tr><td colspan='3'><i style='color:#b45309'>%s</i></td><td>%s</td></tr>" % (
                    _html(text), tr("<a href='card:%s'>%s card</a>") % (card, tr(CARD_NAMES.get(card, card)))
                    if card else ""))
        if lines:
            out.append("<h4 style='margin-bottom:2px'>%s</h4><table cellspacing='0' cellpadding='3' "
                       "width='100%%'>%s</table>" % (_html(tr(sec)), "".join(lines)))
    return "".join(out)


class DeviceDataDialog(QDialog):
    """A device type's facts: in use (shipped and yours, each with its source),
    Share yours, Fetch shared ones and go through a file's facts one by one."""

    def __init__(self, win, position):
        # a window of its own, not kept above the main window: its card links bring a card
        # into view there (MainWindow keeps the reference and closes it with itself)
        super().__init__(None)
        self.setWindowFlags(Qt.Window)
        self.win, self.position = win, position
        self.slave, self.ident, self.name, self.revision = device(win, position)
        self.setWindowTitle(tr("Notes and device data: %s - %s") % (self.name, TITLE))
        # no taller than the screen: the notes and the page scroll, the window is resized freely
        screen = QApplication.primaryScreen()
        height = screen.availableGeometry().height() - 80 if screen is not None else 760
        self.resize(980, max(400, min(760, height)))
        self.files, self.rows, self.at, self.used, self.imports = [], [], 0, [], []
        # everything in a scroll area: a wrapped text's height never holds the window's
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.addWidget(label(tr("<b>%s</b> &nbsp; vendor 0x%08X, product 0x%08X%s &nbsp; "
                            "<span style='color:#b45309'>prototype</span>") % (
                                self.name, self.ident[0], self.ident[1],
                                tr(", revision %s") % self.revision if self.revision else ""), wrap=True))

        # the notes: the program's, then yours to write (what the manual says that matters);
        # above the rest of what is known, the split between them dragged as wanted
        split = self.split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        top = QWidget()
        lay_all, lay = lay, QVBoxLayout(top)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(label(tr("<b>Notes on this device</b>: what is worth knowing beyond the "
                            "standards and its own data. A sentence that names an object (0x2010) "
                            "shows as its tooltip in the window."), wrap=True))
        self.program_notes = QTextBrowser()
        self.program_notes.setMinimumHeight(60)
        lay.addWidget(self.program_notes, 2)
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText(
            tr("Notes, such as: 0x2007:03-06 give IN3-IN6 their function (manual 2.2.7). "
            "A blank line starts a new paragraph."))
        self.notes_edit.setMinimumHeight(90)
        lay.addWidget(self.notes_edit, 1)
        row = QHBoxLayout()
        self.notes_save = QPushButton(tr("Save the notes"))
        self.notes_save.setToolTip(tr("Keep them in the local device file for this device type; empty: "
                                   "no local notes"))
        self.notes_save.clicked.connect(self.save_notes)
        row.addWidget(self.notes_save)
        row.addStretch(1)
        lay.addLayout(row)
        split.addWidget(top)

        rest = QWidget()
        lay = QVBoxLayout(rest)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(label(tr("<b>The rest that is known about this device type</b>, grouped; each fact "
                            "is changed on its card."), wrap=True), 1)
        self.unknown_box = QCheckBox(tr("Show what is not known yet"))
        try:
            self.unknown_box.setChecked(bool(settings.load().get(UNKNOWNS_SETTING, True)))
        except (OSError, ValueError, AttributeError):
            self.unknown_box.setChecked(True)
        self.unknown_box.toggled.connect(self.unknown_toggled)
        row.addWidget(self.unknown_box)
        lay.addLayout(row)
        self.page = QTextBrowser()
        self.page.setOpenLinks(False)
        self.page.anchorClicked.connect(self.link)
        self.page.setMinimumHeight(60)
        lay.addWidget(self.page, 1)
        split.addWidget(rest)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        lay = lay_all
        lay.addWidget(split, 1)
        row = QHBoxLayout()
        self.share_button = QPushButton(tr("Share..."))
        self.share_button.setToolTip(tr("Post the local notes and settings for this device (not the pin names or "
                                     "scales) so that others can use them; needs a GitHub account"))
        self.share_button.clicked.connect(self.share)
        row.addWidget(self.share_button)
        # the slave's pins and settings kept for the device type (moved here from the slave
        # page, the user 2026-12-17): the next proposal for one starts from them
        self.quirk_button = QPushButton(tr("Save as device file..."))
        self.quirk_button.setToolTip(
            tr("Save this SubDevice's pins and settings as a local device file for the device "
               "(vendor and product), so the next proposal for one starts from them"))
        self.quirk_button.clicked.connect(self.save_quirk)
        row.addWidget(self.quirk_button)
        self.whole_button = QPushButton(tr("Show the whole shared file"))
        self.whole_button.setCheckable(True)
        self.whole_button.setToolTip(tr("Show the chosen shared file above, grouped like the local one, each fact marked "
                                     "against what is in use"))
        self.whole_button.toggled.connect(lambda _: self.show_facts())
        row.addWidget(self.whole_button)
        row.addStretch(1)
        lay.addLayout(row)

        lay.addWidget(label(tr("<b>Shared by others</b>: fetched only when asked for; nothing is used until it "
                            "is chosen, fact by fact."), wrap=True))
        row = QHBoxLayout()
        self.fetch_button = QPushButton(tr("Fetch shared data"))
        self.fetch_button.clicked.connect(self.fetch)
        row.addWidget(self.fetch_button)
        self.open_button = QPushButton(tr("Open a file..."))
        self.open_button.setToolTip(tr("A device file from elsewhere, such as a forum post: checked, then its facts "
                                    "one by one like a fetched one"))
        self.open_button.clicked.connect(lambda: self.open_file())
        row.addWidget(self.open_button)
        self.paste_button = QPushButton(tr("Paste..."))
        self.paste_button.setToolTip(tr("Paste a device file, or a post with one in a ```yaml block"))
        self.paste_button.clicked.connect(lambda: self.paste())
        row.addWidget(self.paste_button)
        self.fetched = label("", "hint")
        row.addWidget(self.fetched, 1)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.file_box = QComboBox()
        self.file_box.currentIndexChanged.connect(self.file_chosen)
        row.addWidget(self.file_box, 1)
        self.thread_button = QPushButton(tr("Open the thread"))
        self.thread_button.clicked.connect(lambda: open_url(self.entry()["url"]) if self.entry() else None)
        row.addWidget(self.thread_button)
        self.report_button = QPushButton(tr("Report..."))
        self.report_button.clicked.connect(self.report)
        row.addWidget(self.report_button)
        lay.addLayout(row)
        self.file_info = label("", "hint", wrap=True)
        lay.addWidget(self.file_info)

        # one fact at a time
        self.step = label("", None, wrap=True)
        self.step.setTextFormat(Qt.RichText)
        lay.addWidget(self.step)
        row = QHBoxLayout()
        self.use_button = QPushButton(tr("Use it"))
        self.use_button.setToolTip(tr("Put this fact into the local device file, with where it came from "
                                   "(shared notes go under the local ones, headed by where they came from)"))
        self.use_button.clicked.connect(self.use)
        self.try_button = QPushButton(tr("Try it"))
        self.try_button.setToolTip(tr("Write the setting into the drive's RAM now (the drive's own value is kept "
                                   "and put back with Undo, or when the workbench stops)"))
        self.try_button.clicked.connect(self.try_it)
        self.undo_button = QPushButton(tr("Undo"))
        self.undo_button.clicked.connect(self.undo)
        self.back_button = QPushButton(tr("Back"))
        self.back_button.clicked.connect(lambda: self.go(self.at - 1))
        self.skip_button = QPushButton(tr("Skip"))
        self.skip_button.clicked.connect(lambda: self.go(self.at + 1))
        for b in (self.use_button, self.try_button, self.undo_button, self.back_button, self.skip_button):
            row.addWidget(b)
        row.addStretch(1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.show_notes()
        self.show_facts()
        self.show_files()

    # -- in use

    def esi_line(self):
        try:
            dev = self.win.session.esi_device(self.position)
        except (AttributeError, KeyError, TypeError, ValueError):
            dev = None
        if dev is None:
            return tr("No ESI file for it.")
        return tr("ESI file: %s (%s)%s") % (dev.name, os.path.basename(dev.path),
                                        tr(", profile %d") % dev.profile if dev.profile else "")

    def show_notes(self):
        """The program's notes (read only) and yours in the field."""
        found = [(p, t) for p, t in quirks.notes(self.ident)
                 if os.path.abspath(p).startswith(os.path.abspath(quirks.SHIPPED))]
        if found:
            paras = [" ".join(x.split()) for _, t in found for x in re.split(r"\n\s*\n", t) if x.strip()]
            self.program_notes.setHtml(tr("<p><i>Came with the program:</i></p>") + "".join(
                "<p>%s</p>" % html.escape(x) for x in paras))
        else:
            self.program_notes.setHtml(tr("<p><i>None came with the program.</i></p>"))
        own = devicedata.read_raw(devicedata.own_path(self.ident)) or {}
        self.notes_edit.setPlainText(str(own.get("notes") or ""))

    def save_quirk(self):
        """Save as device file...: the slave's pins and settings (quirks.save), into the
        local device file unless another place is chosen; returns the path or None."""
        s = self.win.session.slave(self.position)
        if not s or not quirks.identity(s):
            return None
        start = os.path.join(quirks.user_dir(), quirks.file_name(s))
        q = quirks.of(s)
        if q and not q["path"].startswith(quirks.SHIPPED):
            start = q["path"]
        path, _ = QFileDialog.getSaveFileName(self, tr("Save as device file - %s") % TITLE, start,
                                              tr("Device files (*.yaml)"))
        if not path:
            return None
        try:
            quirks.save(s, path)
        except (OSError, quirks.QuirkError) as e:
            QMessageBox.warning(self, TITLE, tr("Could not save the device file: %s") % e)
            return None
        where = "" if os.path.dirname(os.path.abspath(path)) == os.path.abspath(
            quirks.user_dir()) else (tr(" It is read only from %s; move it there to use it.")
                                     % quirks.user_dir())
        self.win.status(tr("Device file saved: %s.%s") % (path, where))
        self.show_facts()
        return path

    def save_notes(self):
        text = self.notes_edit.toPlainText().strip()
        try:
            path = devicedata.remember(self.ident, self.name, ("notes",), text or None, None)
        except devicedata.Error as e:
            QMessageBox.warning(self, TITLE, str(e))
            return None
        self.win.status(tr("Notes on %s: %s") % (self.name, tr("kept in %s") % path if text else tr("none")))
        self.show_facts()
        sp = getattr(self.win, "slave_page", None)
        if sp is not None and sp.position is not None and hasattr(sp, "show_device_notes"):
            sp.show_device_notes(self.win.session.slave(sp.position))
        return path

    def show_facts(self):
        own = devicedata.read_raw(devicedata.own_path(self.ident)) or {}
        now = devicedata.current_raw(self.ident)
        res = measured.results(self.ident)
        unknown = devicedata.unknowns(self.slave, now, res) if self.unknown_box.isChecked() else []
        e = self.entry() if self.whole_button.isChecked() else None
        other = ((tr("Shared file #%s by %s") % (e.get("discussion"), e.get("author") or "?")
                  if e.get("discussion") is not None else tr("The file from %s") % e["ref"]), e["raw"]) \
            if e is not None and not e["problems"] else None
        bar = self.page.verticalScrollBar().value()
        self.page.setHtml(page_html(self.name, self.ident, self.revision, self.esi_line(), now, own,
                                    unknown, measured.describe(res), other))
        self.page.verticalScrollBar().setValue(bar)
        self.share_button.setToolTip(
            tr("Post the local notes and settings for this device (not the pin names or scales) so that "
            "others can use them; needs a GitHub account") if devicedata.facts(devicedata.strip(own))
            else tr("Nothing local to share yet: write notes first (press to see how)"))

    def unknown_toggled(self, on):
        try:
            data = settings.load()
            data[UNKNOWNS_SETTING] = bool(on)
            settings.save(data)
        except (OSError, ValueError, AttributeError):
            pass
        self.show_facts()

    def link(self, url):
        """card:<id> brings the card into view; forget:<fact> takes one of yours away."""
        text = url.toString()
        what, _, rest = text.partition(":")
        if what == "card":
            show_card(self.win, self.position, rest)
        elif what == "forget":
            self.forget(tuple(rest.split(" ")))

    def forget(self, path):
        own = devicedata.read_raw(devicedata.own_path(self.ident)) or {}
        if devicedata.get(own, path) is None:
            return
        devicedata.remember(self.ident, self.name, path, None, None)
        self.win.status(tr("Forgotten: %s") % devicedata.label(path))
        self.show_facts()
        self.go(self.at)

    def share(self, confirm=True):
        own = devicedata.read_raw(devicedata.own_path(self.ident))
        if not own or not [f for f in devicedata.facts(devicedata.strip(own))]:
            QMessageBox.information(self, TITLE, tr(NOTHING_TO_SHARE) % self.name)
            return None
        s = devicedata.strip(own)
        problems = devicedata.check(s)
        title, body, url = devicedata.share(own)
        if problems:
            QMessageBox.warning(self, TITLE, tr("Not shared: the check refuses it:\n\n%s")
                                % "\n".join("- " + p for p in problems))
            return None
        long_ = len(url) > URL_MAX
        if confirm and QMessageBox.question(
                self, TITLE, ntr("Share %d fact about %s?\n\nThe browser opens a new post in %s with "
                "it (pin names and scales are left out). Send it from there; it needs a GitHub "
                "account. It is checked automatically and shared under CC0: anyone may use it.%s",
                "Share %d facts about %s?\n\nThe browser opens a new post in %s with "
                "them (pin names and scales are left out). Send it from there; it needs a GitHub "
                "account. It is checked automatically and shared under CC0: anyone may use it.%s",
                len(devicedata.facts(s)))
                % (len(devicedata.facts(s)), self.name, devicedata.REPO, tr("\n\nThe post is long: it is copied, paste it into the post.")
                   if long_ else ""), QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return None
        if long_:
            QApplication.clipboard().setText(body)
            url = "https://github.com/%s/discussions/new?%s" % (devicedata.REPO, urllib.parse.urlencode(
                {"category": devicedata.CATEGORY, "title": title}, quote_via=urllib.parse.quote))
        open_url(url)
        self.win.status(tr("Opened the post in the browser: send it from there"))
        return url

    # -- shared

    def fetch(self):
        self.win.status(tr("Fetching shared device data..."))
        QApplication.processEvents()
        try:
            n = devicedata.fetch()
        except devicedata.Error as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        self.win.status(tr("Fetched %d files of shared device data") % n)
        self.show_files()

    def show_files(self):
        f = devicedata.fetched()
        self.fetched.setText(tr("Fetched %s.") % f["time"].replace("T", " ") if f else tr("Not fetched yet."))
        self.files = self.imports + devicedata.shared_for(self.ident)
        self.file_box.blockSignals(True)
        self.file_box.clear()
        for e in self.files:
            refused = tr(" (REFUSED by the check)") if e["problems"] else ""
            if e.get("discussion") is None:
                self.file_box.addItem(tr("From %s%s") % (e["ref"], refused))
            else:
                self.file_box.addItem(devicedata.describe(e) + refused)
        self.file_box.blockSignals(False)
        self.file_box.setVisible(bool(self.files))
        if not self.files:
            self.file_info.setText(tr("Nothing shared for this device%s.") % ("" if f else tr(" yet: fetch first")))
        self.file_chosen()

    def entry(self):
        i = self.file_box.currentIndex()
        return self.files[i] if 0 <= i < len(self.files) else None

    def take_in(self, text, ref):
        """A device file from elsewhere: checked, put first among the files, chosen."""
        try:
            raw = devicedata.from_text(text)
        except devicedata.Error as e:
            QMessageBox.warning(self, TITLE, tr("Not read: %s") % e)
            return None
        e = devicedata.imported(raw, self.ident, ref)
        self.imports = [x for x in self.imports if x["ref"] != ref] + [e]
        self.show_files()
        self.file_box.setCurrentIndex(self.files.index(e))
        self.file_chosen()
        return e

    def open_file(self, path=None):
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, tr("Open a device file - %s") % TITLE, os.path.expanduser("~"),
                                                  tr("Device files (*.yaml *.yml *.txt);;All files (*)"))
        if not path:
            return None
        try:
            with open(path, errors="replace") as f:
                text = f.read(256 * 1024 + 1)
        except OSError as e:
            QMessageBox.warning(self, TITLE, tr("Could not read %s: %s") % (path, e))
            return None
        return self.take_in(text, os.path.basename(path))

    def paste(self, text=None):
        if text is None:
            text, ok = QInputDialog.getMultiLineText(
                self, tr("Paste a device file - %s") % TITLE, tr("The device file, or a post with one in a ```yaml block:"),
                QApplication.clipboard().text())
            if not ok:
                return None
        return self.take_in(text, tr("pasted text, %s") % devicedata.today())

    def file_chosen(self, *_):
        e = self.entry()
        self.rows, self.at = [], 0
        online = e is not None and bool(e.get("url"))
        self.thread_button.setVisible(online)
        self.report_button.setVisible(online)
        self.whole_button.setVisible(e is not None and not e["problems"])
        if self.whole_button.isChecked():
            self.show_facts()
        if e is not None:
            if e["problems"]:
                self.file_info.setText(tr("The check here refuses this file, so none of it can be used:\n%s")
                                       % "\n".join("- " + p for p in e["problems"]))
            else:
                self.rows = [r for r in devicedata.compare(self.ident, e["raw"]) if not r["same"]]
                same = len(devicedata.facts(e["raw"])) - len(self.rows)
                words = [r.get("words") for r in e.get("reports") or [] if r.get("words")]
                differ = (ntr("%d fact differs from what is in use, %d are the same.",
                              "%d facts differ from what is in use, %d are the same.", len(self.rows))
                          % (len(self.rows), same) if same else
                          ntr("%d fact differs from what is in use.", "%d facts differ from what is in use.",
                              len(self.rows)) % len(self.rows))
                self.file_info.setText("%s%s%s" % (
                    tr("The sender wrote: \"%s\"\n") % e["words"][:300] if e.get("words") else "",
                    differ,
                    (tr(" Latest report: \"%s\"") % words[-1][:200]) if words else ""))
        self.go(0)

    def go(self, at):
        self.at = max(0, min(at, len(self.rows)))
        have = self.at < len(self.rows)
        r = self.rows[self.at] if have else None
        for b in (self.use_button, self.skip_button):
            b.setEnabled(have)
        self.back_button.setEnabled(self.at > 0)
        setting = have and r["path"][0] == "settings"
        self.try_button.setVisible(setting)
        self.undo_button.setVisible(setting)
        self.undo_button.setEnabled(bool(setting and self.trial(r["path"])))
        if not self.rows:
            self.step.setText("")
            return
        if not have:
            self.step.setText(tr("<i>That was the last of them.</i>%s") % (
                tr(" Tell how it went with <b>Report...</b>.") if self.used else ""))
            return
        src = devicedata.source_text(r["source"]) if r["source"] else tr("no source given")
        why = {"conflict": tr("Both are said to hold for every one of these devices: one is wrong, or "
                           "the firmware or revision differs. Look at both sources."),
               "context": tr("From another machine: both can be right, each in its own. Its source "
                          "says where it worked; worth trying on a machine like that one."),
               "new": tr("Nothing is in use for it now.")}.get(r.get("differs"), "")
        self.step.setText(
            tr("<b>%d of %d: %s</b> <span style='color:#6b7280'>(%s)</span><br>In use: <tt>%s</tt><br>"
            "Shared: <tt>%s</tt> &nbsp;(%s)<br><i>%s</i>") % (
                self.at + 1, len(self.rows), r["label"], _html(tr(devicedata.SORTS.get(r.get("sort"), ""))),
                _html(devicedata.text(r["now"])), _html(devicedata.text(r["shared"])), _html(src),
                _html(why)))

    def use(self):
        r = self.rows[self.at] if self.at < len(self.rows) else None
        if r is None:
            return
        try:
            devicedata.take(self.ident, self.name, self.entry(), r["path"])
        except devicedata.Error as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        self.used.append(devicedata.key(r["path"]))
        self.win.status(tr("In the local device file now: %s") % (
            tr("the shared notes, under the local ones") if r["path"] == ("notes",) else r["label"]))
        if r["path"] == ("notes",):
            self.show_notes()
        self.show_facts()
        r["now"], r["same"] = r["shared"], True
        self.go(self.at + 1)

    # -- trying a shared setting

    def candidate(self, path):
        st = devicedata.get(self.entry()["raw"], path)
        index, _, sub = path[1].partition(":")
        typ = str(st.get("type", "UDINT"))
        return tuning.Candidate(int(index, 16), int(sub or "0", 16), st.get("name") or path[1], "other",
                                testmode.TOOL_TYPES.get(typ.upper(), typ.lower())), st["value"]

    def trial(self, path):
        index, _, sub = path[1].partition(":")
        return next((e for e in tuning.pending() if e["position"] == self.position
                     and e["index"] == int(index, 16) and e["subindex"] == int(sub or "0", 16)), None)

    def try_it(self):
        r = self.rows[self.at] if self.at < len(self.rows) else None
        if r is None or r["path"][0] != "settings":
            return
        why = testmode.sdo_write_refused(self.slave, *[int(x, 16) for x in r["path"][1].split(":")])
        if why:
            QMessageBox.warning(self, TITLE, tr("Not tried: %s") % why)
            return
        c, value = self.candidate(r["path"])
        d = self.win.session.dictionary(self.position) if hasattr(self.win.session, "dictionary") else None
        if d is not None and d.entries and (c.index, c.subindex) not in d.entries:
            QMessageBox.warning(self, TITLE, tr("Not tried: %s is not in this drive's dictionary (another "
                                   "revision or firmware?)") % r["path"][1])
            return
        pos = self.position

        def read(i, sub, t):
            try:
                return tool.upload(pos, i, sub, t)
            except (tool.ToolError, OSError):
                return None
        try:
            e = tuning.try_value(self.slave, c, value, read,
                                 lambda i, sub, v, t: tool.download(pos, i, sub, v, t))
        except tuning.TrialError as x:
            QMessageBox.warning(self, TITLE, str(x))
            return
        self.win.status(tr("%s = %s in the drive's RAM now (its own %s is kept): try it, then Use it or Undo")
                        % (r["path"][1], e["value"], e["original"]))
        self.go(self.at)

    def undo(self):
        r = self.rows[self.at] if self.at < len(self.rows) else None
        e = self.trial(r["path"]) if r else None
        if e is None:
            return
        try:
            tuning.undo(e, lambda i, sub, v, t: tool.download(e["position"], i, sub, v, t))
        except tool.ToolError as x:
            QMessageBox.warning(self, TITLE, tr("Could not put it back: %s") % x)
            return
        self.win.status(tr("%s back to the drive's own %s") % (r["path"][1], e["original"]))
        self.go(self.at)

    def report(self, dlg=None):
        e = self.entry()
        if e is None or not e.get("url"):
            return None
        dlg = dlg or ReportDialog(self, e, self.used, self.revision)
        if dlg.exec_() != QDialog.Accepted:
            return None
        text = dlg.text()
        QApplication.clipboard().setText(text)
        open_url(e["url"])
        self.win.status(tr("The report is copied: paste it as a comment in the thread"))
        return text


def _html(text):
    return html.escape(str(text))
