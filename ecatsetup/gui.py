"""EtherCAT Setup's window (PyQt5): a header with the configuration and who
drives the bus, and the tabs Start, Bus, LinuxCNC, Computer and Help.

    ecatsetup --gui [ethercat.yaml] [--ini machine.ini] [--esi DIR]

- Start: the next step from where things stand, and the tasks.
- Bus: the slaves on the left (the master first); the chosen one on the
  right in three modes:
  - Configure: where its configuration comes from, mode and sync, process
    data and pins, settings (the master: network card, DC); all editable,
    checked while editing, saved into the INI file's [ETHERCAT];
  - Run: the workbench's controls for the slave (while the workbench runs,
    testmode.py: ecat in halrun): outputs, SDOs, moving, homing, switches,
    response; its pins read only while LinuxCNC is watched; for the master
    what runs, the synchronisation and every slave's state (the Live page);
  - Diagnose: examining the slave (its way to OP, what it says, cables, its
    messages, long-term); for the master the guide, the event log and the
    symptoms.
- LinuxCNC: watching a LinuxCNC that runs, the joints, pins and HAL lines,
  and writing them into the configuration.
- Computer: the real-time check (TimingPage).

The work is done by session.Session, diagnose and testmode; this file only
shows it. Reading the bus runs in a thread, so the window stays responsive.
"""

import copy
import html
import math
import os
import re
import sys
import time

from PyQt5.QtCore import QEvent, QLocale, QPointF, QSize, QThread, QTimer, Qt, pyqtSignal
from PyQt5.QtGui import (QBrush, QColor, QFont, QFontDatabase, QKeySequence, QPainter, QPalette, QPen,
                         QPolygonF)
from PyQt5.QtWidgets import (QLayout, 
    QAbstractItemView, QAction, QActionGroup, QApplication, QBoxLayout, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QInputDialog,
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QScrollArea,
    QProxyStyle, QSizePolicy, QSpinBox, QStackedWidget, QStyle, QStyledItemDelegate, QTabBar, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget, QCompleter, QShortcut, QButtonGroup, QRadioButton)

from . import i18n
from .i18n import T_, N_, casual_keeps, ntr, tr
from . import (busowner, config, kernelcheck, dcinfo, externaltune, helpdocs, diagnose, drivetest, esi, events, explain, fromlcec, guidance, halcheck, halpins, iniconfig, pdoedit, pdoreq,
               homing,
               integrate, kernelmaster, lcnc_env, lcncstart, livehal, masterkind, masterlog, masterstart, measured,
               netif, pindocs, propose, quirks, response, sdowatch, settings, switches, symptoms, tasks, testmode, tool, tryconfig,
               tuning,
               update, wiring)
from .session import Session, fmmus_short, servo_period, _row_text as session_row_text, \
    velocity_problems as session_velocity_problems

TITLE = "EtherCAT Setup"
RED, AMBER, GREEN, GREY = QColor("#b42318"), QColor("#9a5b00"), QColor("#1a7f37"), QColor("#6b7280")
# the Sync row's choices besides the slave's DC modes
DC_FREE, DC_OWN = "free", "own"
CLOCK_FIELD = {"64": N_("DC, 64 bit"), "32": N_("DC, 32 bit"), "delay": N_("delay measurement only (no SYNC0)"),
               "none": N_("no DC")}
_SLAVE_REF = re.compile(r"^(?:slave|SubDevice) (\d+)\b")
MASTER_ITEM = -1

# The window's colours by role; STYLE_TEMPLATE names them. The header bar is
# dark in both modes. RED, AMBER, GREEN and GREY (table text, messages) follow
# the mode too: apply_theme() changes those QColor objects in place.
THEMES = {
    "light": dict(
        bg="#eef1f4", surface="white", line="#d8dee4", border="#dde2e8", rule="#e5e7eb",
        text1="#111827", text2="#4b5563", text3="#6b7280", boxtext="#374151",
        boxborder="#d0d6de", btnborder="#cdd3db", hover="#f3f5f8", disabled="#a0a7b2",
        accent="#1f6feb", accentdis="#8fb2ee", selbg="#e7efff", selborder="#9dbcf5",
        head="#161b22", headtext="#e6edf3", headsub="#9aa4b2", headinfo="#c9d1d9", logo="#79a8ff",
        redtext="#b42318", redbg="#fde2df", redborder="#f1a7a0", redcard="#fff7f6",
        ambertext="#8a5300", amberbg="#fdecc8", amberborder="#f2c46d", ambercard="#fff8e8",
        greentext="#1a7f37", greenbg="#dcf5e3", onbg="#e6f6ea", ontext="#14532d",
        holdpress="#b7e4c3", bluebg="#dbe8ff", bluetext="#1f4fbf", greybg="#eceff3",
        greycard="#f6f7f9",
        red="#b42318", amber="#9a5b00", green="#1a7f37", grey="#6b7280"),
    "dark": dict(
        bg="#0d1117", surface="#161b22", line="#30363d", border="#30363d", rule="#30363d",
        text1="#e6edf3", text2="#9da7b3", text3="#8b949e", boxtext="#c9d1d9",
        boxborder="#3d444d", btnborder="#3d444d", hover="#21262d", disabled="#6e7681",
        accent="#1f6feb", accentdis="#1f3a64", selbg="#1c2d4a", selborder="#388bfd",
        head="#010409", headtext="#e6edf3", headsub="#9aa4b2", headinfo="#c9d1d9", logo="#79a8ff",
        redtext="#ff7b72", redbg="#3d1a1a", redborder="#8e2f2a", redcard="#25171a",
        ambertext="#e3b341", amberbg="#3a2a0c", amberborder="#9e6a03", ambercard="#251f12",
        greentext="#3fb950", greenbg="#12301c", onbg="#12301c", ontext="#7ee2a8",
        holdpress="#1b4d2c", bluebg="#1c2d4a", bluetext="#79a8ff", greybg="#21262d",
        greycard="#1b2028",
        red="#ff7b72", amber="#e3b341", green="#3fb950", grey="#8b949e"),
}
THEME_NAMES = {"light": N_("Light"), "dark": N_("Dark")}

STYLE_TEMPLATE = """
QWidget {{ font-size: 13px; }}
QMainWindow, QWidget#page {{ background: {bg}; }}
QScrollArea {{ background: {bg}; border: none; }}
QFrame#header {{ background: {head}; }}
QFrame#applyBar {{ background: {surface}; border-top: 1px solid {border}; }}
QFrame#modes {{ border-bottom: 1px solid {line}; }}
QPushButton#mode {{ background: transparent; border: none; border-bottom: 2px solid transparent;
              border-radius: 0px; padding: 8px 16px; color: {text2}; font-weight: 600; }}
QPushButton#mode:checked {{ border-bottom: 2px solid {accent}; color: {text1}; }}
QPushButton#mode:hover {{ color: {text1}; }}
QLabel#appTitle {{ font-size: 16px; font-weight: 600; color: {headtext}; }}
QLabel#appSub {{ color: {headsub}; }}
QLabel#headerInfo {{ color: {headinfo}; }}
QLabel#logo {{ border: 2px solid {logo}; border-radius: 6px; font-weight: 700; padding: 0px 4px;
              color: {logo}; }}
QFrame#nav {{ background: {surface}; border-bottom: 1px solid {line}; }}
QFrame#nav QTabBar::tab {{ background: {surface}; padding: 10px 16px; border: none;
              border-bottom: 2px solid transparent; color: {text2}; }}
QFrame#nav QTabBar::tab:selected {{ border-bottom: 2px solid {accent}; color: {text1}; }}
QFrame#nav QTabBar::tab:disabled {{ padding: 0px; margin: 12px 6px; min-width: 1px; max-width: 1px;
              border: none; background: {line}; }}
QFrame#card {{ background: {surface}; border: 1px solid {border}; border-radius: 10px; }}
QFrame#summaryBox {{ background: {greycard}; border: 1px solid {border}; border-radius: 8px; }}
QFrame#card[tone="red"] {{ border: 1px solid {redborder}; background: {redcard}; }}
QFrame#card[tone="amber"] {{ border: 1px solid {amberborder}; background: {ambercard}; }}
QFrame#card[tone="grey"] {{ background: {greycard}; }}
QFrame#card[tone="now"] {{ border: 2px solid {accent}; }}
QLabel#cardTitle {{ color: {text2}; font-weight: 600; font-size: 11px; letter-spacing: 1px; }}
QLabel#hint {{ color: {text3}; }}
QLabel#axisBadge {{ background: {bluebg}; color: {bluetext}; font-weight: 700; font-size: 16px;
                   border-radius: 6px; }}
QLabel#jointName {{ font-weight: 600; }}
QLabel#problemText {{ color: {redtext}; }}
QLabel#bigTitle {{ font-size: 19px; font-weight: 600; color: {text1}; }}
QLabel#fieldName {{ color: {text3}; font-size: 11px; letter-spacing: 1px; }}
QLabel#value {{ font-family: monospace; font-size: 18px; }}
QLabel[pill="green"] {{ background: {greenbg}; color: {greentext}; }}
QLabel[pill="blue"] {{ background: {bluebg}; color: {bluetext}; }}
QLabel[pill="red"] {{ background: {redbg}; color: {redtext}; }}
QLabel[pill="amber"] {{ background: {amberbg}; color: {ambertext}; }}
QLabel[pill="grey"] {{ background: {greybg}; color: {text2}; }}
QLabel[pill="green"], QLabel[pill="blue"], QLabel[pill="red"], QLabel[pill="amber"],
QLabel[pill="grey"] {{ border-radius: 9px; padding: 2px 9px; font-weight: 600; font-size: 11px; }}
QLabel[box] {{ border: 1px solid {boxborder}; border-radius: 6px; padding: 6px 10px; color: {boxtext};
              background: {surface}; }}
QLabel[bitcell] {{ border: 1px solid {boxborder}; border-radius: 4px; color: {text3};
              background: {surface}; font-size: 10px; }}
QLabel[bitcell="on"] {{ border: 1px solid {selborder}; background: {selbg}; color: {text1};
              font-weight: 600; }}
QLabel[bitcell="inv"] {{ border: 1px solid {amberborder}; background: {amberbg}; color: {ambertext};
              font-weight: 600; }}
QLabel[bitcell="bad"] {{ border: 1px solid {redborder}; background: {redbg}; color: {redtext};
              font-weight: 600; }}
QLabel[box="on"] {{ border: 1px solid {greentext}; background: {onbg}; color: {ontext}; font-weight: 600; }}
QLabel[box="fault"] {{ border: 1px solid {redborder}; color: {redtext}; }}
QLabel[box="fault-on"] {{ border: 1px solid {redtext}; background: {redbg}; color: {redtext};
              font-weight: 600; }}
QLineEdit {{ border: 1px solid {boxborder}; border-radius: 4px; padding: 2px 4px; }}
QLineEdit:focus {{ border: 1px solid {accent}; }}
QLineEdit:disabled {{ color: {disabled}; }}
QAbstractSpinBox QLineEdit, QComboBox QLineEdit, QAbstractItemView QLineEdit {{ border: none; padding: 0px; }}
QPushButton {{ background: {surface}; border: 1px solid {btnborder}; border-radius: 6px; padding: 5px 12px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:disabled {{ color: {disabled}; }}
QPushButton#primary {{ background: {accent}; color: white; border: 1px solid {accent}; font-weight: 600;
              padding: 7px 16px; }}
QPushButton#primary:disabled {{ background: {accentdis}; border-color: {accentdis}; }}
QPushButton#savedirty {{ background: #d29922; color: #1b1f24; border: 1px solid #d29922;
              font-weight: 700; padding: 7px 16px; }}
QPushButton#savedirty:disabled {{ background: #6e5a2a; border-color: #6e5a2a; color: #c9d1d9; }}
QPushButton#saveclean {{ background: transparent; color: #8b949e; border: 1px solid #30363d;
              padding: 7px 16px; }}
QPushButton#danger {{ background: #b42318; color: white; border: 2px solid white; font-weight: 700;
              padding: 6px 18px; }}
QPushButton#big {{ padding: 14px; font-size: 15px; font-weight: 600; }}
QToolButton#helpButton {{ color: {text2}; font-weight: 700; padding: 0 5px; border: 1px solid transparent;
    border-radius: 9px; }}
QToolButton#helpButton:hover {{ color: {accent}; border-color: {accent}; }}
QPushButton#link {{ color: {accent}; border: none; background: transparent; text-align: left; padding: 2px 6px; }}
QPushButton#link:hover {{ text-decoration: underline; }}
QPushButton#home-ok {{ color: white; background: #1a7f37; border: 2px solid #14532d;
              border-radius: 6px; font-weight: 700; }}
QPushButton#home-failed {{ color: white; background: #b42318; border: 2px solid #7a1710;
              border-radius: 6px; font-weight: 700; }}
QPushButton#hold {{ padding: 16px; font-size: 15px; font-weight: 600; color: {ontext};
              background: {onbg}; border: 2px solid {greentext}; border-radius: 8px; }}
QPushButton#hold:pressed {{ background: {holdpress}; }}
QPushButton#hold:disabled {{ color: {disabled}; background: {hover}; border-color: {boxborder}; }}
QToolButton#menu {{ color: #e6edf3; background: #161b22; border: 1px solid #3a434e;
              border-radius: 6px; padding: 6px 12px; }}
QToolButton#menu::menu-indicator {{ image: none; width: 0px; }}
QToolButton#menu:checked {{ color: #ffffff; background: #1f6feb; border-color: #1f6feb; }}
QPushButton#step {{ color: #e6edf3; background: #1c2d44; border: 1px solid #1f6feb;
              border-radius: 6px; padding: 6px 12px; font-weight: 600; }}
QPushButton#step:hover {{ background: #1f3a5f; }}
QFrame#guide {{ background: {selbg}; border-bottom: 1px solid {selborder}; }}
QListWidget#slaves {{ border: none; background: transparent; outline: none; }}
QListWidget#slaves::item {{ border-radius: 8px; margin: 2px 0px; border: 1px solid transparent; }}
QListWidget#slaves::item:selected {{ background: {selbg}; border: 1px solid {selborder}; }}
QListWidget#messages {{ border: none; background: transparent; }}
QTableWidget {{ border: none; gridline-color: {greybg}; background: {surface}; }}
QHeaderView::section {{ background: {surface}; border: none; border-bottom: 1px solid {border};
              padding: 4px; color: {text2}; font-weight: 600; }}
QPlainTextEdit#code {{ background: {head}; color: {headtext}; border-radius: 8px; padding: 6px; }}
QFrame#rule {{ color: {rule}; }}
QLabel#warnText {{ color: {ambertext}; }}
QFrame#stateColumn {{ border: 1px solid {border}; border-radius: 8px; background: {surface}; }}
"""


def style(theme="light"):
    return STYLE_TEMPLATE.format(**THEMES[theme])


STYLE = style()
_default_style = None   # (style name, palette) of the application before any mode
_current = {"theme": "light"}


def master_back_wanted():
    """settings.yaml `master-after-workbench` (default on): start the idle
    master again when the workbench stops."""
    try:
        return settings.load().get("master-after-workbench", True) is not False
    except Exception:
        return True


def set_master_back(on):
    try:
        data = settings.load()
        data["master-after-workbench"] = bool(on)
        settings.save(data)
    except OSError:
        pass


def theme_setting():
    """The mode saved in settings.yaml (`theme:`), light if none."""
    t = settings.load().get("theme")
    return t if t in THEMES else "light"


def apply_theme(theme):
    """The application's palette and the shared text colours for a mode. The
    window's style sheet is set by MainWindow.set_theme."""
    global _default_style
    from PyQt5.QtWidgets import QStyleFactory  # noqa: F401 (only here)
    app = QApplication.instance()
    c = THEMES[theme]
    _current["theme"] = theme
    for colour, key in ((RED, "red"), (AMBER, "amber"), (GREEN, "green"), (GREY, "grey")):
        colour.setNamedColor(c[key])
    if _default_style is None:
        _default_style = (app.style().objectName(), QPalette(app.palette()))
    want = _default_style[0] if theme == "light" else "fusion"
    proxied = isinstance(app.style(), IndicatorStyle)
    if app.style().objectName().lower() != want.lower() or proxied != (theme == "dark"):
        base = QStyleFactory.create(want) or QStyleFactory.create(app.style().objectName())
        app.setStyle(IndicatorStyle(base) if theme == "dark" else base)
    if theme == "light":
        app.setPalette(_default_style[1])     # as the window was before any mode
        return
    # a dark palette for what the style sheet does not cover (fields, combos,
    # menus, dialogs); Fusion honours a palette fully
    pal = QPalette()
    roles = {QPalette.Window: c["bg"], QPalette.WindowText: c["text1"],
             QPalette.Base: "#0d1117", QPalette.AlternateBase: c["surface"],
             QPalette.Text: c["text1"], QPalette.Button: c["surface"],
             QPalette.ButtonText: c["text1"], QPalette.BrightText: "#ffffff",
             QPalette.ToolTipBase: c["surface"], QPalette.ToolTipText: c["text1"],
             QPalette.Highlight: c["accent"], QPalette.HighlightedText: "#ffffff",
             QPalette.Link: c["bluetext"], QPalette.LinkVisited: c["bluetext"],
             QPalette.PlaceholderText: c["text3"], QPalette.Light: c["boxborder"],
             QPalette.Midlight: c["border"], QPalette.Mid: c["border"],
             QPalette.Dark: "#010409", QPalette.Shadow: "#000000"}
    for role, value in roles.items():
        pal.setColor(role, QColor(value))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(c["disabled"]))
    app.setPalette(pal)


class IndicatorStyle(QProxyStyle):
    """Fusion with check boxes and radio buttons that show on a dark
    surface: Fusion fills them with the base colour (near black) and draws
    their edge darker than the window, so on the dark cards they were black
    on dark grey. Light mode keeps the platform's own."""

    def __init__(self, base):
        super().__init__(base)
        self.setObjectName(base.objectName())

    def drawPrimitive(self, element, option, painter, widget=None):
        if element not in (QStyle.PE_IndicatorCheckBox, QStyle.PE_IndicatorRadioButton,
                           QStyle.PE_IndicatorItemViewItemCheck):
            return super().drawPrimitive(element, option, painter, widget)
        c = THEMES["dark"]
        on = bool(option.state & QStyle.State_On)
        partly = bool(option.state & QStyle.State_NoChange)
        enabled = bool(option.state & QStyle.State_Enabled)
        r = option.rect.adjusted(1, 1, -1, -1)
        side = min(r.width(), r.height())
        r.setSize(QSize(side, side))
        r.moveCenter(option.rect.center())
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        edge = QColor(c["text3"] if enabled else c["boxborder"])
        fill = QColor(c["accent"] if (on or partly) and enabled else
                      c["accentdis"] if (on or partly) else c["hover"])
        tick = QColor("#ffffff")
        if on or partly:
            edge = fill
        elif option.state & QStyle.State_MouseOver and enabled:
            edge = QColor(c["text2"])
        if widget is not None and widget.property("onSelectedRow"):
            # on a selected (blue) table row: white, so that it neither vanishes nor looks ticked
            edge = QColor("#ffffff")
            fill = QColor("#ffffff") if on or partly else QColor(0, 0, 0, 0)
            tick = QColor(c["accent"])
        painter.setPen(QPen(edge, 1.5))
        painter.setBrush(fill)
        if element == QStyle.PE_IndicatorRadioButton:
            painter.drawEllipse(r)
            if on:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#ffffff"))
                d = side * 0.36
                painter.drawEllipse(r.center(), d / 2 + 0.5, d / 2 + 0.5)
        else:
            painter.drawRoundedRect(r, 3, 3)
            painter.setPen(QPen(tick, max(1.6, side / 8.0), Qt.SolidLine, Qt.RoundCap,
                                Qt.RoundJoin))
            x, y, w = r.x(), r.y(), float(side)
            if partly:
                painter.drawLine(QPointF(x + w * 0.25, y + w * 0.5), QPointF(x + w * 0.75, y + w * 0.5))
            elif on:
                painter.drawPolyline(QPolygonF([QPointF(x + w * 0.24, y + w * 0.52),
                                                QPointF(x + w * 0.43, y + w * 0.70),
                                                QPointF(x + w * 0.77, y + w * 0.31)]))
        painter.restore()


_MONO = []


def mono():
    """The fixed-width font (looked up once: it is asked for in every table cell)."""
    if not _MONO:
        _MONO.append(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    return QFont(_MONO[0])


def slave_of(message):
    """The slave position a message is about, or None."""
    m = _SLAVE_REF.match(message)
    return int(m.group(1)) if m else None


def note_summary(notes):
    """Notes about slaves as one line for the bus list: each note is shown in full
    on its slave's page, where it belongs. Notes about no slave stay as they are."""
    slaves = sorted({p for p in map(slave_of, notes) if p is not None})
    rest = ["Note: " + n for n in notes if slave_of(n) is None]
    if not slaves:
        return rest
    # the notes are the proposal's: shown on each slave's page, card About the proposal
    head = ntr("About the proposal: on the page of slave %s", "About the proposal: on the page of slaves %s",
               len(slaves)) % ", ".join(map(str, slaves))
    return [head] + rest


def parse_int(text):
    """A number as typed: decimal or 0x hex. Raises ValueError."""
    return int(text.strip(), 0)


# size in bits of the CoE types, for showing a value in hex
TYPE_BITS = {"BOOL": 1, "BIT1": 1, "SINT": 8, "USINT": 8, "BYTE": 8, "INT": 16, "UINT": 16,
             "WORD": 16, "DINT": 32, "UDINT": 32, "DWORD": 32, "LINT": 64, "ULINT": 64,
             "LWORD": 64}


def show_value(v, ttype=None, hexa=False):
    """A setting's value as text: decimal, or (hexa) 0x hex for an integer, as wide as its
    type (a negative one as its two's complement). Anything else as it is."""
    if v is None:
        return ""
    if not hexa or isinstance(v, bool) or not isinstance(v, int):
        return v
    bits = TYPE_BITS.get(str(ttype or "").upper())
    if v < 0:
        if not bits:
            return v
        v += 1 << bits
    return "0x%0*X" % ((bits + 3) // 4 if bits and bits > 1 else 0, v)


def period_text(ns):
    if not ns:
        return "?"
    return tr("%g ms") % (ns / 1e6) if ns >= 100000 else "%d µs" % (ns // 1000)


def state_kind(state, owner=None):
    """A slave state's colour. PREOP is where the idle master leaves every slave:
    grey (waiting, nothing wrong) while only it runs; amber once something should
    have taken the slave further (the workbench, LinuxCNC)."""
    state = (state or "").split("+")[0].strip()
    if state == "PREOP" and owner in (None, busowner.NONE, busowner.MASTER):
        return "grey"
    return {"OP": "green", "SAFEOP": "amber", "PREOP": "amber", "INIT": "red"}.get(state, "grey")


def waits_in_preop(r, owner):
    """An examined slave that only waits in PREOP for the workbench or LinuxCNC:
    the idle master leaves it there, nothing is wrong."""
    return (r.state == 2 and not r.error and not r.last_code
            and owner in (busowner.NONE, busowner.MASTER))


def report_bad(r, owner):
    """An examined slave that needs attention: an error, a state it should not
    be in, error counters that grew, a drive's own findings."""
    return bool(r.error or (r.state != 8 and not waits_in_preop(r, owner))
                or any(p.grew for p in r.ports)
                or (r.cia402 and diagnose.cia402_findings(r.cia402)[0]))


def bus_answer(win, meaning=""):
    """The Diagnose page's Bus health, first on the page:
    (pill kind, the answer, what it rests on (HTML), [(button text, go target)]).
    meaning: what the event log means (explain.py, HTML), when it says something."""
    s = win.session
    owner = win.owner
    if not s.bus:
        if owner == busowner.NONE:
            return ("grey", tr("Not known yet."), tr("No master runs, so the bus cannot be read."),
                    [(tr("Start the master..."), "master")])
        return ("grey", tr("Not known yet."), tr("The bus has not been read."), [(tr("Read the bus"), "scan")])
    out = []
    for p in win.positions():
        sl = s.slave(p)
        name = tr("Slave %d (%s)") % (p, win.device(p))
        if sl is not None and p not in s.bus:
            out.append(tr("%s is in the file but not on the bus.") % name)
            continue
        r = win.reports.get(p)
        if r is not None and report_bad(r, owner):
            out.append(tr("%s needs attention: choose it in the list for what was found.") % name)
            continue
        live = win.live_states.get(p)
        if live and live[1] not in ("green", "grey"):
            out.append(tr("%s is %s.") % (name, live[0]))
    n = len(s.bus)
    if out:
        return ("red", tr("Problems found."), tr("<br>").join(out[:4]) + (tr("<br>... and %d more.") % (len(out) - 4)
                                                      if len(out) > 4 else ""),
                [(tr("Examine all"), "examine")])
    if meaning:
        return ("amber", tr("Working; the event log has something to say."), meaning, [])
    where = (tr("in OP") if owner in (busowner.WORKBENCH, busowner.LINUXCNC, busowner.WATCHING)
             else tr("waiting in PREOP for LinuxCNC or the workbench, as they should"))
    if not win.reports:
        return ("green", tr("Looks fine."),
                tr("All %d slaves answer, %s. <i>Examine all</i> also reads their error counters "
                "(cables, connectors).") % (n, where), [(tr("Examine all"), "examine")])
    return ("green", tr("Working."), tr("All %d slaves answer, %s, and nothing was found when they were "
                             "examined.") % (n, where), [])


PROFILE_TEXT = {"cia402": N_("CiA 402 drive"), "mdp": N_("Modular device"), "generic": N_("Generic")}

def slave_attention(win, pos):
    """What needs doing about a slave that its page does not show elsewhere: on
    the bus but not in the file, in the file but not on the bus, a CSP drive
    not connected to a joint. Returns ([sentence], (button text,
    MainWindow.go target) or None); nothing when all is in order."""
    from . import integrate
    s = win.session
    sl = s.slave(pos)
    if sl is None:
        return ([tr("On the bus, but not in the file.")], (tr("Update the file from the bus"), "update"))
    lines, button = [], None
    if s.bus and s.bus.get(pos) is None:
        lines.append(tr("Not on the bus that was read: the cable, its power, or another bus."))
    if not sl.get("unused") and sl.get("profile") == "cia402" \
            and (sl.get("cia402") or {}).get("mode") == "csp":
        joints = {j.get("slave") for j in integrate.joints(s.cfg)}
        loose = [x for x in config.axes(sl) if x not in joints]
        if loose:
            lines.append(tr("%s: not connected to a joint yet.") % ", ".join(loose))
            button = (tr("Connect it to a joint"), "hal")
    return lines, button


# -- small building blocks

def restyle(w):
    w.style().unpolish(w)
    w.style().polish(w)


def pill(text="", kind="grey"):
    lab = QLabel(text)
    lab.setProperty("pill", kind)
    lab.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    # an empty pill is hidden; one with text is left alone: setVisible(True) on a
    # label that has no parent yet shows it as a small window of its own, until it
    # is put into a layout
    if not text:
        lab.hide()
    return lab


class OwnerPill(QLabel):
    """The header's bus-owner label: who drives the bus, and a click opens
    what can be switched from here (MainWindow.owner_menu)."""

    def __init__(self, on_click):
        super().__init__("")
        self.on_click = on_click
        self.setProperty("pill", "grey")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.setCursor(Qt.PointingHandCursor)
        self.hide()

    def mousePressEvent(self, e):
        self.on_click(self.mapToGlobal(self.rect().bottomLeft()))


def set_pill(lab, text, kind):
    lab.setText(text)
    lab.setVisible(bool(text))
    if lab.property("pill") != kind:
        lab.setProperty("pill", kind)
        restyle(lab)


def use_point():
    """Numbers with . as the decimal point and no thousands separator in every
    widget, whatever the system's language: the values go into HAL and YAML files,
    which take only that."""
    c = QLocale.c()
    c.setNumberOptions(QLocale.OmitGroupSeparator | QLocale.RejectGroupSeparator)
    QLocale.setDefault(c)


def hal_connection_item(pin, uses, sigs):
    """The Connected to cell of a slave pin that the user's HAL files connect: the
    signal and its other pins, grey and read-only, the lines in the tooltip."""
    parts = []
    for sig in dict.fromkeys(u.signal for u in uses):
        others = sorted(dict.fromkeys(p for p in sigs.get(sig, []) if p != pin))
        parts.append("%s: %s" % (sig, " ".join(others)) if others else sig)
    it = item("  ".join(parts), font=mono(), colour=GREY)
    it.setToolTip(tr("Connected in the machine's HAL files:\n") + "\n".join(
        "  %s:%d net %s" % (u.file, u.line, u.signal) for u in uses) +
        tr("\nChange it there (or on the From lcec card); a connection here would put the pin "
        "on a second net."))
    return it


def pdo_set_in_use(slave, proposal):
    """The name of the ESI's predefined PDO assignment the slave's process data is, or
    None (the default, the slave's own or an edited one)."""
    if not slave or not proposal or not proposal.pdo_set_pdos:
        return None
    pd = slave.get("process-data") or {}
    have = []
    for pdo in (pd.get("outputs") or []) + (pd.get("inputs") or []):
        try:
            have.append((int(pdo.get("sm")), int(str(pdo.get("pdo")), 16)))
        except (TypeError, ValueError):
            return None
    have.sort()
    return next((n for n, pdos in proposal.pdo_set_pdos.items() if pdos == have), None)


# The Process data card's line for a slave without its ESI file (the user, 2026-11-22: the
# file is not required, but helps a lot; without it the PDO boxes looked empty).
NO_ESI_PDO_TEXT = (N_("No ESI file for this device. It works without one; the vendor's XML file adds the "
                   "PDO sets to choose from, the DC modes and the names and units of settings "
                   "(Choose ESI files...)."))


class InCell(QWidget):
    """A table cell's widget in a transparent frame with a margin, so that a selected
    row's colour shows around it (the user, 2026-12-17: the row turned blue but not its
    list and Invert box); a list in a selected row takes that colour too
    (set_selected, see put_in_cell). The widget itself is .inner."""

    STYLE = "QWidget#inCell { background: transparent; }"
    SELECTED = (STYLE + " QComboBox { background: palette(highlight); color: palette(highlighted-text);"
                " border: 1px solid palette(highlighted-text); border-radius: 3px; padding: 1px 6px; }")

    def set_selected(self, on):
        if getattr(self, "_selected", False) != on:
            self._selected = on
            self.setStyleSheet(self.SELECTED if on else self.STYLE)
            if isinstance(self.inner, QCheckBox):
                # the dark theme's IndicatorStyle draws it white on the row; the light
                # theme's style draws it with the palette: the row's colours
                self.inner.setProperty("onSelectedRow", on)
                pal = QPalette(self.inner.palette())
                if on:
                    pal.setColor(QPalette.Base, self.palette().color(QPalette.Highlight))
                    pal.setColor(QPalette.Text, self.palette().color(QPalette.HighlightedText))
                    pal.setColor(QPalette.WindowText, self.palette().color(QPalette.HighlightedText))
                    self.inner.setPalette(pal)
                else:
                    self.inner.setPalette(QPalette())
                self.inner.update()

    def __init__(self, inner, margins=(3, 2, 3, 2)):
        super().__init__()
        self.inner = inner
        self.setObjectName("inCell")
        self.setStyleSheet(self.STYLE)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(*margins)
        lay.addWidget(inner)


def put_in_cell(t, r, c, widget, margins=(3, 2, 3, 2)):
    """widget in t's cell (r, c), the selected row's colour around it: an empty item
    under it (a cell without one is not drawn selected) and an InCell frame."""
    if t.item(r, c) is None:
        t.setItem(r, c, QTableWidgetItem(""))
    t.setCellWidget(r, c, InCell(widget, margins))
    if not t.property("inCellWatched"):
        t.setProperty("inCellWatched", True)
        t.itemSelectionChanged.connect(lambda t=t: mark_selected_cells(t))


def mark_selected_cells(t):
    """The InCell frames of t's selected rows shown selected, the others not."""
    rows = {i.row() for i in t.selectionModel().selectedRows()}
    for r in range(t.rowCount()):
        for c in range(t.columnCount()):
            w = t.cellWidget(r, c)
            if isinstance(w, InCell):
                w.set_selected(r in rows)


def cell_widget(t, r, c):
    """The widget put in a cell, inside its InCell frame or not; None without one."""
    w = t.cellWidget(r, c)
    return w.inner if isinstance(w, InCell) else w


class QuietCombo(QComboBox):
    """A combo box the mouse wheel does not change: scrolling a page over it must not
    pick a value (it once connected pins by itself); the wheel scrolls the page."""

    def __init__(self, *args):
        super().__init__(*args)
        self.setFocusPolicy(Qt.StrongFocus)
        # as narrow as 16 characters when the window is: a long choice (an ESI
        # PDO name, a homing method) must not widen the page; the list opens wide
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(16)
        self.view().setMinimumWidth(1)
        self.view().setTextElideMode(Qt.ElideNone)

    def showPopup(self):
        self.view().setMinimumWidth(max(self.width(), self.view().sizeHintForColumn(0) + 24))
        super().showPopup()

    def wheelEvent(self, ev):
        ev.ignore()

    # keys that step through the choices with the list closed: they scroll the page
    # instead (arrow up once paged through the homing methods, 2026-11-27); open the
    # list (click, Space, Alt+Down, F4) to choose with them
    STEP_KEYS = (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End)

    def keyPressEvent(self, ev):
        if ev.key() in self.STEP_KEYS and not ev.modifiers() & Qt.AltModifier and not self.isEditable():
            ev.ignore()
            return
        super().keyPressEvent(ev)


class CpuBox(QuietCombo):
    """A CPU, or none (-1), as a choice: value() and setValue() as a spin box.
    fill() lists the computer's CPUs with a note for some of them; a value
    from a file that is not among them is kept and shown as such."""

    valueChanged = pyqtSignal(int)

    def __init__(self, none_text):
        super().__init__()
        self.none_text = none_text
        self.currentIndexChanged.connect(lambda _i: self.valueChanged.emit(self.value()))

    def fill(self, cpus, notes=None):
        keep = self.value()
        self.blockSignals(True)
        self.clear()
        self.addItem(self.none_text, -1)
        for c in cpus:
            self.addItem(tr("CPU %d%s") % (c, (notes or {}).get(c, "")), c)
        self.blockSignals(False)
        self.setValue(keep)

    def value(self):
        v = self.currentData()
        return -1 if v is None else int(v)

    def setValue(self, v):
        i = self.findData(int(v))
        if i < 0:
            self.addItem(tr("CPU %d (not on this computer)") % v, int(v))
            i = self.count() - 1
        self.setCurrentIndex(i)


class Label(QLabel):
    """A QLabel that tells its CompactForm when its text changes, so that a
    hint row without text takes no room."""

    text_changed = None

    def setText(self, text):
        super().setText(text)
        if self.text_changed is not None:
            self.text_changed()


class CompactForm(QFormLayout):
    """A QFormLayout whose hidden rows, and hint rows (no name) without
    text, take no room: Qt5's QFormLayout keeps a hidden row's spacing and an
    empty label's line. Rows are taken out of the layout and put back in
    their place; a field's own show()/hide() says whether its row is wanted."""

    def __init__(self, *args):
        super().__init__(*args)
        self._rows = []
        self._busy = False
        self._queued = False

    def addRow(self, *args):
        if len(args) == 1:
            name, field = None, args[0]
            super().addRow(field)
        else:
            name, field = args
            if isinstance(name, str):
                name = QLabel(name)
            super().addRow(name, field)
            name.installEventFilter(self)
        row = {"name": name, "field": field, "want": True, "in": True}
        if isinstance(field, QWidget):
            row["want"] = not self.hidden(field)
            field.installEventFilter(self)
            if isinstance(field, Label):
                field.text_changed = self._later
        else:
            # a layout: its row is wanted while one of its widgets is
            row["widgets"] = [w for w in (field.itemAt(i).widget() for i in range(field.count())) if w is not None]
            for w in row["widgets"]:
                w.installEventFilter(self)
        self._rows.append(row)
        self._later()

    def eventFilter(self, obj, event):
        if not self._busy and event.type() in (QEvent.ShowToParent, QEvent.HideToParent):
            shown = event.type() == QEvent.ShowToParent
            for r in self._rows:
                if r["field"] is obj:
                    r["want"] = shown
                elif r["name"] is obj and not r["in"]:
                    # a name shown while its row is out of the layout: kept for the row's return
                    r["name_hidden"] = not shown
                    if shown:
                        self._busy = True
                        obj.hide()
                        self._busy = False
            self._later()
        return False

    @staticmethod
    def hidden(widget):
        """Hidden on purpose (hide()): a widget without a parent that was never
        shown counts as hidden in Qt, and a form gets its rows before it is
        put into its card."""
        return widget.isHidden() and widget.testAttribute(Qt.WA_WState_ExplicitShowHide)

    def _later(self):
        if not self._queued:
            self._queued = True
            QTimer.singleShot(0, self.compact)

    def labelForField(self, field):
        for r in self._rows:
            if r["field"] is field:
                return r["name"]
        return super().labelForField(field)

    @staticmethod
    def _empty_hint(r):
        f = r["field"]
        return (isinstance(f, QLabel) and not f.text()
                and (r["name"] is None or (isinstance(r["name"], QLabel) and not r["name"].text())))

    def compact(self):
        """Put the rows that are wanted, and only those, into the layout."""
        self._queued = False
        try:
            self.count()
        except RuntimeError:            # the window is gone
            return
        self._busy = True
        try:
            pos = 0
            for r in self._rows:
                f, name = r["field"], r["name"]
                if "widgets" in r:
                    show = not r["widgets"] or any(not self.hidden(w) for w in r["widgets"])
                else:
                    show = r["want"] and not self._empty_hint(r)
                if show and not r["in"]:
                    if name is None:
                        self.insertRow(pos, f)
                    else:
                        self.insertRow(pos, name, f)
                        name.setVisible(not r.get("name_hidden"))
                    if isinstance(f, QWidget):
                        f.show()
                    r["in"] = True
                elif not show and r["in"]:
                    row = (self.getWidgetPosition(f) if isinstance(f, QWidget) else self.getLayoutPosition(f))[0]
                    if row >= 0:
                        self.takeRow(row)
                    if name is not None:
                        r["name_hidden"] = name.isHidden()
                        name.hide()
                    if isinstance(f, QWidget):
                        f.hide()
                    r["in"] = False
                if r["in"]:
                    pos += 1
        finally:
            self._busy = False


def label(text="", name=None, wrap=False):
    lab = Label(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


class CardHint(QLabel):
    """A card's line under its title: one sentence. A longer text shows its
    first sentence; the whole text is the tooltip (and the card's ? leads to
    the help)."""

    LIMIT = 110

    def __init__(self, text=""):
        super().__init__()
        self.setObjectName("hint")
        self.setWordWrap(True)
        self.full = ""
        self.setText(text)

    def setText(self, text):
        self.full = text or ""
        short = self.full
        if len(short) > self.LIMIT and "<" not in short:
            cut = short.find(". ", 0, self.LIMIT + 40)
            if 0 < cut < len(short) - 2:
                short = short[:cut + 1] + " …"
            elif cut < 0:
                # no sentence ends soon: up to the last word that fits
                cut = short.rfind(" ", 0, self.LIMIT)
                short = short[:cut].rstrip(",:;") + " …"
        super().setText(short)
        self.setToolTip(self.full if short != self.full else "")

    def text(self):
        return self.full


class Card(QFrame):
    """A white card with an uppercase title and an optional hint (one
    sentence: see CardHint)."""

    def __init__(self, title=None, hint=None, tone=None, topic=None):
        super().__init__()
        self.setObjectName("card")
        self.name = title or ""
        if tone:
            self.setProperty("tone", tone)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(16, 14, 16, 14)
        self.lay.setSpacing(8)
        self.head = QHBoxLayout()
        self.title = label(tr(title).upper() if title else "", "cardTitle")
        self.head.addWidget(self.title)
        self.hint = CardHint(tr(hint or ""))
        self.head.addWidget(self.hint, 1)
        self.help_button = None
        topic = topic or title
        if topic in helpdocs.TOPICS:
            self.help_button = QToolButton()
            self.help_button.setText("?")
            self.help_button.setObjectName("helpButton")
            self.help_button.setToolTip(tr("Help on this card (F1 for the page)"))
            self.help_button.setAutoRaise(True)
            self.help_button.clicked.connect(lambda _=False, t=topic: self.ask_help(t))
            self.head.addWidget(self.help_button, 0, Qt.AlignTop)
        if title or hint:
            self.lay.addLayout(self.head)

    def add_head(self, w, stretch=0):
        """w in the title row, before the ? (which stays at the far right)."""
        at = self.head.count() - (1 if self.help_button else 0)
        if isinstance(w, QWidget):
            self.head.insertWidget(at, w, stretch)
        else:
            self.head.insertLayout(at, w, stretch)

    def ask_help(self, topic):
        w = self.window()
        if hasattr(w, "show_help"):
            w.show_help(topic)

    def set_tone(self, tone):
        if (self.property("tone") or "") != (tone or ""):
            self.setProperty("tone", tone or "")
            restyle(self)

    def add(self, w, stretch=0):
        if isinstance(w, QWidget):
            self.lay.addWidget(w, stretch)
        else:
            self.lay.addLayout(w, stretch)
        return w


def expert_setting():
    """Whether the window shows the advanced view (`expert:` in settings.yaml).
    A new user starts in the simple view; ECATSETUP_EXPERT=1 is the default
    for the tests and the documentation's screenshots, which show every card."""
    v = settings.load().get("expert")
    if isinstance(v, bool):
        return v
    return os.environ.get("ECATSETUP_EXPERT") == "1"


EXPERT_TIP = (N_("The advanced view shows everything: process data, DC and sync, settings (SDOs), "
              "init commands, the status word, the SDO card, the event log, every pin. The "
              "simple view shows what a new machine needs; nothing in the file changes."))


# an object number in brackets, "(0x6060:00)", "(SDO 0x6098:00)", "(0x6060 mapped)"
_OBJECT_IN_BRACKETS = re.compile(r"\s*\([^()]*\b0x[0-9A-Fa-f]{4}(?::[0-9A-Fa-f]{1,2})?\b[^()]*\)")


def view_text(win, text):
    """A text as the view shows it: whole in the advanced view; in the simple view
    without object numbers in brackets, which say nothing to a new user (the user,
    2026-12-02: "CSP, set once at start (0x6060:00)")."""
    if getattr(win, "expert", True) or not text:
        return text
    return _OBJECT_IN_BRACKETS.sub("", text)


def set_view_text(win, widget, text):
    """widget's text through view_text, and again whenever the view changes
    (MainWindow.set_expert)."""
    widget.setProperty("view_source", text)
    widget.setText(view_text(win, text))
    if widget not in getattr(win, "view_widgets", []):
        win.view_widgets = getattr(win, "view_widgets", []) + [widget]


class ExpertBox(QWidget):
    """A widget that only the advanced view shows. The box is shown when the
    view is expert and the widget wants to be (its page shows and hides it by
    the data, as before): an empty box would leave a gap in the page."""

    def __init__(self, win, w, flagged=None):
        super().__init__()
        self.win = win
        self.inner = w
        # whether the card holds an error or a warning now: the simple view says so
        # (ExpertNote), since the user cannot see it there
        self.flagged = flagged or (lambda: (w.property("tone") or "") in ("red", "amber"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        w.installEventFilter(self)
        win.expert_boxes.append(self)
        self.follow()

    def eventFilter(self, obj, ev):
        if obj is self.inner and ev.type() in (QEvent.ShowToParent, QEvent.HideToParent):
            self.follow()
        return False

    def follow(self):
        on = bool(self.win.expert) and not self.inner.isHidden()
        # shown before it is in a layout, the box would be a window of its own for a moment
        # (empty windows flashing while the window is made again): without a parent it is
        # only hidden, and shown with its parent unless hidden
        if on and self.parentWidget() is None:
            self.setAttribute(Qt.WA_WState_ExplicitShowHide, False)
            self.setAttribute(Qt.WA_WState_Hidden, False)
            return
        self.setVisible(on)


def expert_only(win, w, flagged=None):
    """w in an ExpertBox (to add to a layout in w's place)."""
    return ExpertBox(win, w, flagged)


class ExpertNote(Card):
    """In the simple view: a card of the advanced view on this page has an error
    or a warning (ExpertBox.flagged). Says which, and leads there: the expert
    view on, the card in view. `fixes`: [(button text, slot, shown())] that put
    it right from here without the advanced view."""

    def __init__(self, win, page, fixes=()):
        super().__init__(tr("To put right in the advanced view"), tone="amber")
        self.win, self.page = win, page
        self.text = self.add(label("", wrap=True))
        row = QHBoxLayout()
        self.fixes = []
        for text, slot, shown in fixes:
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
            self.fixes.append((b, shown))
        self.go = QPushButton(tr("Show it in the advanced view"))
        self.go.setObjectName("primary")
        self.go.clicked.connect(self.show_it)
        row.addWidget(self.go)
        row.addStretch(1)
        self.add(row)
        self.first = None
        self.hide()

    def flagged(self):
        return [b for b in self.win.expert_boxes
                if self.page.isAncestorOf(b) and not b.inner.isHidden() and b.flagged()]

    def update_note(self):
        found = [] if self.win.expert else self.flagged()
        self.setVisible(bool(found))
        if not found:
            return
        self.first = found[0].inner
        names = [tr(getattr(b.inner, "name", "")) or tr("a card") for b in found]
        self.text.setText(ntr("%s has an error or a warning. It shows only in the advanced view, where it is "
                              "put right.",
                              "%s have an error or a warning. They show only in the advanced view, where they "
                              "are put right.", len(names)) % ", ".join(names))
        for b, shown in self.fixes:
            b.setVisible(bool(shown()))

    def show_it(self):
        w = self.first
        self.win.set_expert(True)
        if w is not None:
            from .devicedataview import reveal
            QApplication.processEvents()
            reveal(w)
            QTimer.singleShot(50, lambda: reveal(w))


def fit_table(t, minimum=1):
    """Make a table as tall as its rows, so the page scrolls instead."""
    t.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    h = t.horizontalHeader().sizeHint().height() + 4
    for r in range(t.rowCount()):
        h += t.rowHeight(r)
    if t.rowCount() < minimum:
        h += 30 * (minimum - t.rowCount())
    if t.horizontalScrollBarPolicy() != Qt.ScrollBarAlwaysOff:
        h += t.horizontalScrollBar().sizeHint().height()     # room for it, when it may come
    t.setFixedHeight(h)


def cell_font(name):
    """A cell's font by name: None, "mono", "bold" or "mono bold"."""
    if not name:
        return None
    f = mono() if "mono" in name else QFont()
    if "bold" in name:
        f.setBold(True)
    return f


def put_rows(t, rows, minimum=1):
    """Fill a read-only table from rows of cells (text, colour, font), unless
    it already shows them; fitted to its rows (fit_table). Tables a timer
    refreshes use it: in a resize-to-contents table inside a page's scroll
    area each setItem laid the whole page out again (4 ms each), which held
    the window up every 2 s and made scrolling slow. True if refilled."""
    if rows == getattr(t, "shown_rows", None):
        return False
    t.shown_rows = rows
    head = t.horizontalHeader()
    modes = [head.sectionResizeMode(c) for c in range(t.columnCount())]
    for c in range(t.columnCount()):
        head.setSectionResizeMode(c, QHeaderView.Interactive)
    t.setUpdatesEnabled(False)
    try:
        t.setRowCount(len(rows))
        for r, cells in enumerate(rows):
            for c, (text, colour, font) in enumerate(cells):
                t.setItem(r, c, item(text, colour=colour, font=cell_font(font)))
    finally:
        for c, m in enumerate(modes):
            head.setSectionResizeMode(c, m)
        t.setUpdatesEnabled(True)
    fit_table(t, minimum=minimum)
    return True


def fit_columns(t, stretch=None, wide=(), maxw=150, maxwide=280):
    """Size a table's columns to their text but no wider than maxw (maxwide for `wide`
    ones), still draggable, so that a row with long text does not push the right-hand
    columns out of reach. Long text is cut and shown whole in a tooltip or by editing."""
    h = t.horizontalHeader()
    for c in range(t.columnCount()):
        h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
    t.resizeColumnsToContents()
    for c in range(t.columnCount()):
        if c == stretch:
            h.setSectionResizeMode(c, QHeaderView.Stretch)
            continue
        w = min(t.columnWidth(c), maxwide if c in wide else maxw)
        h.setSectionResizeMode(c, QHeaderView.Interactive)
        t.setColumnWidth(c, w)
    t.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)


def table(columns, stretch=None):
    t = QTableWidget(0, len(columns))
    t.setHorizontalHeaderLabels(columns)
    t.verticalHeader().hide()
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    if stretch is not None:
        t.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
    else:
        t.horizontalHeader().setStretchLastSection(True)
    t.setShowGrid(False)
    return t


class filling:
    """with filling(t): a table filled without its columns sized to their contents
    for every cell (ResizeToContents measured the whole column at each setItem: the
    LinuxCNC page's pin table took 7 s for 230 rows, 2026-12-17); sized once at the end."""

    def __init__(self, t):
        self.t = t

    def __enter__(self):
        h = self.t.horizontalHeader()
        self.modes = [h.sectionResizeMode(c) for c in range(h.count())]
        for c in range(h.count()):
            if self.modes[c] == QHeaderView.ResizeToContents:
                h.setSectionResizeMode(c, QHeaderView.Fixed)
        self.t.setUpdatesEnabled(False)
        return self.t

    def __exit__(self, *_):
        h = self.t.horizontalHeader()
        for c, mode in enumerate(self.modes):
            h.setSectionResizeMode(c, mode)
        self.t.setUpdatesEnabled(True)
        return False


def set_primary(button, on):
    """A button blue (the next step: pressing it puts right what is wrong) or not."""
    if (button.objectName() == "primary") != bool(on):
        button.setObjectName("primary" if on else "")
        restyle(button)


def rtcheck_running_linuxcnc():
    from . import rtcheck
    return rtcheck.running_linuxcnc()


def html_escape(text):
    from html import escape
    return escape(str(text))


def rtperiod_head():
    from . import rtperiod
    return tuple(tr(h) for h in rtperiod.TABLE_HEAD)


def item(text, editable=False, tip=None, colour=None, font=None):
    it = QTableWidgetItem("" if text is None else str(text))
    if not editable:
        it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    if tip:
        it.setToolTip(tip)
    if colour is not None:
        it.setForeground(QBrush(colour))
    if font is not None:
        it.setFont(font)
    return it


def note_tip(slave, obj, tip=None):
    """A tooltip with what the device's notes say of an object ("0x2010:00", or
    (index, subindex)) after the tooltip it has; tip alone when they say nothing."""
    try:
        index, sub = config.parse_obj(obj) if isinstance(obj, str) else obj
    except (ValueError, TypeError):
        return tip
    said = quirks.object_tip(slave, index, sub) if slave else ""
    return "\n\n".join(x for x in (tip, said) if x) or None


def scroll(widget):
    """A page in a scroll area. Its content shrinks to the window's width as far as it can;
    what cannot (a page wider than a small window) scrolls sideways rather than being cut."""
    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QFrame.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    widget.setObjectName("page")
    sa.setWidget(widget)
    return sa


def page_layout(w):
    lay = QVBoxLayout(w)
    lay.setContentsMargins(24, 20, 24, 20)
    lay.setSpacing(16)
    return lay


class Worker(QThread):
    """Runs fn(progress) in a thread."""
    progress = pyqtSignal(str)
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self.detail = None  # the error alone, without the kind's words
        self.kind = None    # what failed: "master", "workbench" or None (the text is translated)

    def run(self):
        try:
            self.done.emit(self.fn(self.progress.emit))
        except tool.ToolError as e:
            self.kind = "master"
            self.failed.emit(tr("Cannot reach a master: %s\nStart one with: sudo ethercat-uspace start") % e)
        except testmode.TestError as e:
            self.kind, self.detail = "workbench", str(e)
            self.failed.emit(tr("Workbench: %s") % e)
        except Exception as e:  # shown to the user rather than lost in a thread
            self.failed.emit("%s: %s" % (type(e).__name__, e))


# -- the header

class Header(QFrame):
    def mark_dirty(self, dirty, new=False, machine=None):
        """The Save button shows whether there is something to save. A new
        configuration (the bus's proposal, no file yet) is not a change the user
        made: Save as..., not the alarm colour; writing into LinuxCNC saves it.
        machine: (its folder's name, whether anything is left to write) when a
        machine's INI file is chosen: the button is Write then (the configuration
        is in the INI file, 2026-12-14: no Save beside Write)."""
        if machine is not None:
            name, left = machine
            self.save.setText((tr("Write to %s \u25cf") % name) if left else tr("Written"))
            self.save.setToolTip(
                tr("Changes not written into the machine's configuration yet: press to write "
                "them (its INI file and EtherCAT Setup's HAL files; every old file kept as .bak)") if left
                else tr("Everything is written into the machine's configuration"))
            dirty = left
        elif new:
            self.save.setText(tr("Save as..."))
            self.save.setToolTip(tr("The configuration proposed from the bus is not in a file yet. "
                                 "Writing it into LinuxCNC (LinuxCNC tab) puts it into the "
                                 "machine's INI file; without a machine, save it as an INI "
                                 "file of the bus alone here."))
            dirty = False
        else:
            self.save.setText(tr("Save changes \u25cf") if dirty else tr("Saved"))
            self.save.setToolTip(tr("There are changes not written to the file yet: press to write "
                                 "the configuration (the old file is kept as .bak)") if dirty else
                                 tr("Everything is written to the file"))
        name = "savedirty" if dirty else "saveclean"
        if self.save.objectName() != name:
            self.save.setObjectName(name)
            self.save.style().unpolish(self.save)
            self.save.style().polish(self.save)

    def __init__(self, win):
        super().__init__()
        self.setObjectName("header")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 10, 20, 10)
        lay.setSpacing(12)
        lay.addWidget(label("•-•", "logo"))
        lay.addWidget(label(TITLE, "appTitle"))
        lay.addWidget(label(tr("for LinuxCNC"), "appSub"))
        lay.addSpacing(16)
        # where things stand on the way to a running machine; a click opens the guide
        self.step = QPushButton()
        self.step.setObjectName("step")
        self.step.clicked.connect(lambda: win.open_guide())
        lay.addWidget(self.step)
        self.info = label("", "headerInfo")
        self.info.setFont(mono())
        # may be cut in a narrow window rather than widen it (the full text is the tooltip)
        self.info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.info.setMinimumWidth(60)
        lay.addWidget(self.info, 1)
        lay.addStretch(0)       # the space when the line is hidden (the simple view)
        self.status = OwnerPill(win.owner_menu)
        lay.addWidget(self.status)
        self.expert = QToolButton()
        self.expert.setText(tr("Advanced"))
        self.expert.setCheckable(True)
        self.expert.setChecked(win.expert)
        self.expert.setObjectName("menu")
        self.expert.setToolTip(tr(EXPERT_TIP))
        self.expert.toggled.connect(win.set_expert)
        self.menu_button = QToolButton()
        self.menu_button.setObjectName("menu")
        self.menu_button.setText(tr("File ▾"))
        self.menu_button.setPopupMode(QToolButton.InstantPopup)
        lay.addWidget(self.menu_button)
        lay.addWidget(self.expert)
        # the language list: a menu of the languages, its button the current one's short text
        self.language = QToolButton()
        self.language.setObjectName("menu")
        self.language.setPopupMode(QToolButton.InstantPopup)
        self.language.setToolTip(tr("The window's language"))
        menu = QMenu(self.language)
        group = QActionGroup(self.language)
        self.language_actions = {}
        for key, short, name in i18n.LANGUAGES:
            a = QAction(("%s   %s" % (short, name)) if name else short, self.language, checkable=True)
            a.triggered.connect(lambda _=False, k=key: win.set_language(k))
            group.addAction(a)
            menu.addAction(a)
            self.language_actions[key] = a
        self.language.setMenu(menu)
        self.show_language(i18n.current())
        lay.addWidget(self.language)
        self.save = QPushButton(tr("Save"))
        self.save.setObjectName("saveclean")
        self.save.setToolTip(tr("Write the configuration; the old file is kept as .bak"))
        self.save.clicked.connect(win.save)
        lay.addWidget(self.save)
        self.stop = QPushButton("STOP")
        self.stop.setObjectName("danger")
        self.stop.setToolTip(tr("Stop the workbench: outputs back to 0, halrun ends. When watching "
                             "LinuxCNC: stop watching; LinuxCNC is not touched"))
        self.stop.clicked.connect(win.stop_test)
        lay.addWidget(self.stop)

    def show_language(self, lang):
        """The language list's button and tick for lang."""
        short = {k: sh for k, sh, _ in i18n.LANGUAGES}.get(lang, "EN")
        self.language.setText(short + " ▾")
        for key, a in self.language_actions.items():
            a.setChecked(key == lang)


# -- the Bus page

class SlaveRow(QWidget):
    """One slave in the bus list: position, device, name and kind, state."""

    def __init__(self, pos_text, title, subtitle, state, kind, problem=None, stacked=False):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        pos = label(pos_text)
        pos.setFont(mono())
        pos.setFixedWidth(22)
        lay.addWidget(pos)
        text = QVBoxLayout()
        text.setSpacing(0)
        t = label(title, wrap=True)
        t.setStyleSheet("font-weight: 600; font-size: 14px;")
        text.addWidget(t)
        sub = label(subtitle, "hint")
        sub.setWordWrap(True)
        text.addWidget(sub)
        lay.addLayout(text, 1)
        # the pills on the right, or under the text in a narrow list (stacked)
        col = QHBoxLayout() if stacked else QVBoxLayout()
        col.setSpacing(2 if not stacked else 4)
        align = Qt.AlignLeft if stacked else Qt.AlignRight
        if state:
            col.addWidget(pill(state, kind), 0, align)
        if problem:
            col.addWidget(pill(problem[0], problem[1]), 0, align)
        if stacked:
            col.addStretch(1)
            text.addLayout(col)
        else:
            lay.addLayout(col)


def two_lines(text):
    """text broken at the space that makes its two lines most even (one line without one)."""
    spaces = [i for i, c in enumerate(text) if c == " "]
    if not spaces:
        return text
    i = min(spaces, key=lambda i: abs(len(text) - 1 - 2 * i))
    return text[:i] + "\n" + text[i + 1:]


class BusList(Card):
    def __init__(self, win):
        super().__init__(tr("Bus"))
        self.win = win
        self.setFixedWidth(300)
        self.rescan = QPushButton(tr("Read the bus"))
        self.rescan.setToolTip(tr("Read the slaves on the bus: SII, CoE dictionary, ESI files. "
                               "Nothing is written to them."))
        self.rescan.clicked.connect(win.read_bus)
        # the card is 300 px: the button keeps its text, the title gives way
        # (Fixed: its size hint as the style gives it when shown, margins included; a minimum
        # taken here, before the style sheet, cut the margins off on the screen, 2026-12-17)
        self.rescan.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.add_head(self.rescan)
        # in the title row's corner, in Read the bus's place: on two lines, so that it fits
        # the 300 px card in every language (the user, 2026-12-17)
        self.start_master = QPushButton(two_lines(tr("Start the master...")))
        self.start_master.setToolTip(tr("Run sudo ethercat-uspace start, after the command "
                                     "is shown and confirmed"))
        self.start_master.clicked.connect(lambda: win.offer_master_start(force=True))
        self.start_master.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.add_head(self.start_master)
        self.list = QListWidget()
        self.list.setObjectName("slaves")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.currentItemChanged.connect(self.changed)
        self.add(self.list, 1)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setObjectName("rule")
        self.add(line)
        self.summary = self.add(label("", wrap=True))
        self.messages = QListWidget()
        self.messages.setObjectName("messages")
        self.messages.setWordWrap(True)
        self.messages.setMaximumHeight(170)
        self.messages.itemClicked.connect(win.message_activated)
        self.messages.itemActivated.connect(win.message_activated)
        self.add(self.messages)
        buttons = QVBoxLayout()
        self.update_button = QPushButton(tr("Update the file from the bus"))
        self.update_button.setToolTip(tr("Bring the file up to date with the bus: slaves keep their "
                                      "entries, new ones get proposals, missing ones are left out"))
        self.update_button.clicked.connect(win.update_from_bus)
        buttons.addWidget(self.update_button)
        self.esi = QPushButton(tr("+ Add ESI files..."))
        self.esi.clicked.connect(win.add_esi)
        buttons.addWidget(self.esi)
        self.add(buttons)
        self.line = line
        self.compact = False

    def set_compact(self, on):
        """Off the Bus tab: the slaves only, without the file's messages and
        buttons, and without the states read at the last scan while a run has
        the bus (the page shows the live ones)."""
        self.compact = on
        self.setFixedWidth(280 if on else 300)
        for w in (self.line, self.summary, self.update_button, self.esi):
            w.setVisible(not on)
        self.messages.setVisible(not on and self.messages.count() > 0)
        self.fill()

    def changed(self, it, _prev=None):
        if it is not None:
            self.win.select(it.data(Qt.UserRole), source=self)

    def fill(self):
        win, s = self.win, self.win.session
        m = (s.cfg or {}).get("master") or {}
        # the interface is on the Master row: in the title too it left Read the bus no room
        # in the 300 px card (2026-12-17)
        self.title.setText(tr("Bus").upper())
        self.list.blockSignals(True)
        self.list.clear()
        rows = []
        if s.cfg is not None or s.bus:
            n = len(win.messages_by_slave.get(None, []))
            rows.append((MASTER_ITEM, SlaveRow(
                "", tr("Master"), " · ".join(x for x in (
                    *((tr("kernel master"),) if masterkind.is_kernel() else (m.get("interface"), m.get("transport"))),
                    tr("cycle %s") % period_text(s.period or 1000000)) if x),
                "", "grey", (ntr("%d error", "%d errors", n) % n, "red") if n else None)))
        file_slaves = {x.get("position"): x for x in (s.cfg or {}).get("slaves") or []}
        for pos in sorted(set(file_slaves) | set(s.bus)):
            f, b = file_slaves.get(pos), s.bus.get(pos)
            device = (f or {}).get("device") or (b.proposal.name if b else "")
            sub = " · ".join(x for x in ((f or {}).get("name"),
                                         tr(PROFILE_TEXT.get((f or {}).get("profile")) or "")) if x)
            state = b.info.get("state", "?") if b else ""
            kind = state_kind(state, win.owner)
            if win.test is not None:
                # the scan's state is old while a run has the bus: the run's own
                state, kind = win.live_states.get(pos, ("", "grey"))
            rows.append((pos, SlaveRow(str(pos), device, sub or tr("not in the file"), state,
                                       kind, win.file_problem(pos), stacked=self.compact)))
        width = self.width() - 40      # the card's margins and the item's border
        for key, w in rows:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, key)
            w.setFixedWidth(width)
            # wrapped labels: the height depends on the width, which sizeHint() ignores
            for child in [w] + w.findChildren(QWidget):     # fonts come from the style sheet
                child.ensurePolished()
            w.layout().activate()
            height = w.layout().totalHeightForWidth(width)
            w.setFixedHeight(height)
            it.setSizeHint(QSize(width, height))
            self.list.addItem(it)
            self.list.setItemWidget(it, w)
        self.list.blockSignals(False)
        QTimer.singleShot(0, self.fit_rows)     # again when the rows are laid out and styled
        self.select(win.current)
        self.summary.setText(win.bus_summary())
        self.update_button.setEnabled(bool(s.bus) and not win.busy)
        self.rescan.setEnabled(not win.busy)
        # without a master Start the master... instead of Read the bus (it could not read
        # anything; side by side neither was readable, 2026-12-17)
        no_master = bool(s.bus_error) and not s.bus and win.test is None
        self.start_master.setVisible(no_master)
        self.rescan.setVisible(not no_master)
        self.start_master.setEnabled(not win.busy)

    def fit_rows(self):
        """Give each row the height its wrapped text needs at its real width."""
        for i in range(self.list.count()):
            it = self.list.item(i)
            w = self.list.itemWidget(it)
            if w is not None:
                h = w.layout().totalHeightForWidth(w.width())
                if h > 0 and h != it.sizeHint().height():
                    it.setSizeHint(QSize(w.width(), h))
                    w.setFixedHeight(h)

    def select(self, key):
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == key:
                self.list.setCurrentRow(i)
                break
        self.list.blockSignals(False)


class MasterView(QWidget):
    """The master's settings: interface, transport, distributed clocks."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.loading = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)
        lay.addWidget(label(tr("Master"), "bigTitle"))
        card = Card(N_("Master"), tr("The network card and how frames are sent."))
        form = CompactForm()
        self.form = form
        # which master: only when both are installed (masterkind.choosable)
        self.variant = QuietCombo()
        self.variant.addItem(tr("Userspace master (linuxcnc-ethercat-uspace)"), "uspace")
        self.variant.addItem(tr("IgH kernel master"), "kernel")
        self.variant.setToolTip(tr("The master ecat uses with this configuration."))
        self.variant.currentIndexChanged.connect(self.variant_edited)
        form.addRow(tr("EtherCAT master"), self.variant)
        # the kernel master's card and driver, from its own configuration
        self.kernel_info = label("", "hint", wrap=True)
        self.kernel_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        form.addRow(tr("Network card"), self.kernel_info)
        self.interface = QuietCombo()
        self.interface.setEditable(True)
        self.interface.addItems(netif.interfaces())
        self.interface.editTextChanged.connect(self.edited)
        form.addRow(tr("Network interface"), self.interface)
        self.transport = QuietCombo()
        self.transport.addItems(sorted(config.TRANSPORTS))
        self.transport.currentTextChanged.connect(self.edited)
        form.addRow(tr("Transport"), self.transport)
        self.xdp_hint = label("", "hint", wrap=True)
        form.addRow("", self.xdp_hint)
        ini = QHBoxLayout()
        # typed in without an INI file (trying slaves without a machine
        # configuration); the INI file's SERVO_PERIOD when there is one
        self.period = QSpinBox()
        self.period.setRange(50, 100000)
        self.period.setSingleStep(250)
        self.period.setSuffix(tr(" us"))
        self.period.setValue(1000)
        self.period.setToolTip(tr("The servo thread's period for the workbench and the checks, "
                               "without an INI file. With one, its SERVO_PERIOD is used."))
        self.period.valueChanged.connect(self.period_edited)
        ini.addWidget(self.period)
        self.ini_label = label(wrap=True)
        ini.addWidget(self.ini_label, 1)
        choose = QPushButton(tr("INI file..."))
        choose.clicked.connect(win.choose_ini)
        ini.addWidget(choose)
        form.addRow(tr("Servo period"), ini)
        self.irq_cpu = CpuBox(tr("Not pinned"))
        self.irq_cpu.setToolTip(tr("Pin the network card's interrupts to this CPU when the master "
                                "starts: the servo thread's, the one isolated for real time "
                                "(isolcpus). Needs the privilege rtapi_app has. master: irq-cpu"))
        self.irq_cpu.valueChanged.connect(self.edited)
        form.addRow(tr("Network card's interrupts"), self.irq_cpu)
        self.cpu = CpuBox(tr("Not bound (recommended)"))
        self.cpu.setToolTip(tr("The CPU for the master's own threads. They do no work in the servo "
                            "cycle: leave them not bound, off the real-time CPU. master: cpu"))
        self.cpu.valueChanged.connect(self.edited)
        form.addRow(tr("Master's own threads"), self.cpu)
        # the text and the button on rows of their own: side by side the text
        # did not wrap and pushed the button out of the window
        self.cpu_hint = label("", "hint", wrap=True)
        form.addRow("", self.cpu_hint)
        # the card's interrupt without a thread of its own (r8169 on PREEMPT_RT)
        self.rx_hint = label("", "warnText", wrap=True)
        self.rx_hint.hide()
        form.addRow("", self.rx_hint)
        use = QHBoxLayout()
        self.cpu_use = QPushButton(tr("Use the recommendation"))
        self.cpu_use.clicked.connect(self.use_cpu_advice)
        use.addWidget(self.cpu_use)
        use.addStretch(1)
        form.addRow("", use)
        self.fill_cpus()
        card.add(form)
        lay.addWidget(card)

        self.dc = Card(N_("Distributed clocks"), tr("Keep the slaves' clocks in step with the servo thread."))
        # the name on the left and the box in the column of the other rows' fields
        self.dc_on = QCheckBox()
        self.dc_on.toggled.connect(self.edited)
        dform = CompactForm()
        dform.addRow(tr("Use distributed clocks"), self.dc_on)
        self.ref_cycles = QSpinBox()
        self.ref_cycles.setRange(0, 1000000)
        self.ref_cycles.valueChanged.connect(self.edited)
        self.clock = QuietCombo()
        self.clock.addItem(tr(self.CLOCK_SLAVES), False)
        self.clock.addItem(tr(self.CLOCK_THREAD), True)
        self.clock.currentIndexChanged.connect(self.edited)
        dform.addRow(tr("Who sets the time"), self.clock)
        self.clock_hint = label("", "hint", wrap=True)
        dform.addRow("", self.clock_hint)
        self.ref_cycles_label = QLabel(tr("Reference clock sync every (cycles)"))
        dform.addRow(self.ref_cycles_label, self.ref_cycles)
        shift = QHBoxLayout()
        self.shift_auto = QCheckBox("auto")
        self.shift_auto.setToolTip(tr("SYNC0 where the turn-around from output to status is the same "
                                   "in every cycle (two cycles)"))
        tip = (tr("Time from the start of the servo period to SYNC0, for all DC slaves "
               "(lcec's globalShiftTime)"))
        self.shift_auto.toggled.connect(self.edited)
        shift.addWidget(self.shift_auto)
        self.shift = QSpinBox()
        self.shift.setRange(-10000000, 10000000)
        self.shift.setSuffix(tr(" ns"))
        self.shift.valueChanged.connect(self.edited)
        shift.addWidget(self.shift, 1)
        shift_label = QLabel(tr("Global shift time"))
        shift_label.setToolTip(tip)
        self.shift.setToolTip(tip)
        dform.addRow(shift_label, shift)
        # two frames a cycle (ecat_inframe.h): the answer a cycle sooner
        self.turnaround = QuietCombo()
        self.turnaround.addItem(tr("2 cycles: one frame a cycle"), 2)
        self.turnaround.addItem(tr("1 cycle: two frames a cycle (trial)"), 1)
        self.turnaround.setToolTip(tr("Cycles from an output to the slaves' answer. master.dc: turnaround-cycles"))
        self.turnaround.currentIndexChanged.connect(self.edited)
        self.turnaround_label = QLabel(tr("Turn-around"))
        dform.addRow(self.turnaround_label, self.turnaround)
        # with 1 cycle, the slaves whose chip has too few FMMUs for the input frame
        self.fmmu_warn = label("", None, wrap=True)
        self.fmmu_warn.setStyleSheet("color: %s" % RED.name())
        self.fmmu_warn.setVisible(False)
        dform.addRow("", self.fmmu_warn)
        self.dc.add(dform)
        lay.addWidget(self.dc)
        lay.addStretch(1)

    CLOCK_SLAVES = N_("The slaves follow the servo thread (PC clock is the master)")
    CLOCK_THREAD = N_("The servo thread follows the slaves (reference clock is the master)")

    @property
    def follows(self):
        return bool(self.clock.currentData())

    def _show_clock(self):
        if self.follows:
            text = (tr("The servo period is adjusted a little every cycle to keep its phase to SYNC0 "
                    "(servo-thread-follows-ref-clock: true). Needed for the automatic SYNC0 shift."))
        else:
            text = (tr("The servo period stays as it is; the first DC slave's clock is steered to the "
                    "PC clock and the other slaves follow it (servo-thread-follows-ref-clock: false). "
                    "No automatic SYNC0 shift: set it by hand. Measured with ECT60 drives: the slaves' "
                    "clock drifted ~20 us/s against the thread, so SYNC0 wandered through the whole "
                    "period and the turn-around alternated between 2 and 3 cycles. Prefer the other "
                    "choice when drives count on 2."))
        self.clock_hint.setText(text)

    def _show_xdp(self):
        iface = self.interface.currentText().strip()
        if not iface:
            text = ""
        else:
            native = netif.xdp_native(iface) if iface in netif.interfaces() else None
            drv = netif.driver(iface) if native is not None else None
            name = "%s (%s)" % (iface, drv) if drv else iface
            text = (tr("%s can do xdp-native") % name if native else
                    tr("%s cannot do xdp-native: use raw or xdp-skb") % name if native is False else
                    tr("Not known whether %s can do xdp-native") % iface)
        self.xdp_hint.setText(text)
        self.xdp_hint.setVisible(bool(text))

    def _enable_dc(self):
        on = self.dc_on.isChecked()
        self.clock.setEnabled(on)
        self.ref_cycles.setEnabled(on and not self.follows)
        self.ref_cycles_label.setEnabled(on and not self.follows)
        self.shift_auto.setEnabled(on and self.follows)
        self.shift.setEnabled(on and not (self.follows and self.shift_auto.isChecked()))
        auto = on and self.follows and self.shift_auto.isChecked()
        self.turnaround.setEnabled(auto)
        self.turnaround_label.setEnabled(auto)
        self._show_clock()
        self._show_fmmus()

    def _show_fmmus(self, *_):
        s = self.win.session
        one = self.turnaround.isEnabled() and self.turnaround.currentData() == 1
        short = fmmus_short(s.cfg, s.bus, 1) if one else []
        self.fmmu_warn.setText("\n".join(
            tr("slave %d%s: %d FMMUs, %d needed with 1 cycle: it will not reach OP") % (
                pos, " (%s)" % name if name else "", have, need) for pos, name, have, need in short))
        self.fmmu_warn.setVisible(bool(short))

    def set_row(self, field, visible):
        """Show or hide a row of the card's form (CompactForm: its name with it)."""
        field.setVisible(visible)

    def kernel_text(self):
        """The kernel master's card and driver, from its configuration and
        the loaded modules: "MASTER0_DEVICE <mac>, <driver>"."""
        path, device = kernelmaster.main_device()
        if path is None:
            return tr("/etc/ethercat.conf cannot be read")
        drivers = kernelmaster.loaded_drivers()
        return "MASTER0_DEVICE %s, %s" % (device or tr("not set"),
                                          ", ".join(drivers) if drivers else tr("no driver loaded"))

    def _show_variant(self):
        """The choice of master, and the rows that belong to the one in use."""
        s = self.win.session
        both = masterkind.choosable()
        kernel = masterkind.is_kernel()
        self.set_row(self.variant, both)
        self.variant.setCurrentIndex(1 if kernel else 0)
        self.kernel_info.setText(self.kernel_text() if kernel else "")
        self.set_row(self.kernel_info, kernel)
        for w in (self.interface, self.transport, self.irq_cpu, self.cpu):
            self.set_row(w, not kernel)
        for w in (self.xdp_hint, self.cpu_hint, self.rx_hint, self.cpu_use):
            if kernel:
                self.set_row(w, False)

    def variant_edited(self, *_):
        if self.loading or self.win.session.cfg is None:
            return
        m = self.win.session.cfg.setdefault("master", {})
        m["variant"] = self.variant.currentData()
        self.win.changed()
        self.win.refresh(keep_page=True)
        self.show_config()      # the rows of the master now in use

    def show_config(self):
        self.loading = True
        s = self.win.session
        m = (s.cfg or {}).get("master") or {}
        self.interface.setEditText(m.get("interface") or "")
        self.transport.setCurrentText(m.get("transport", "raw"))
        self.period.setValue((s.period or 1000000) // 1000)
        self.period.setEnabled(not s.period_from_ini)
        self.ini_label.setText(
            tr("from %s") % s.ini_path if s.period_from_ini else
            tr("typed in: no INI file chosen") if not s.ini_path else
            tr("typed in: no SERVO_PERIOD in %s") % s.ini_path)
        self.irq_cpu.setValue(int(m.get("irq-cpu", -1)))
        self.cpu.setValue(int(m.get("cpu", -1)))
        self.show_cpu_advice()
        dc = m.get("dc")
        self.dc_on.setChecked(dc is not None)
        dc = dc or {}
        self.ref_cycles.setValue(int(dc.get("ref-clock-sync-cycles") or 0))
        self.clock.setCurrentIndex(1 if dc.get("servo-thread-follows-ref-clock") else 0)
        shift = dc.get("sync0-shift-ns")
        self.shift_auto.setChecked(shift == "auto")
        self.shift.setValue(shift if isinstance(shift, int) else 0)
        self.turnaround.setCurrentIndex(1 if dc.get("turnaround-cycles") == 1 else 0)
        self._enable_dc()
        self._show_xdp()
        self._show_variant()
        self.setEnabled(s.cfg is not None)
        self.loading = False

    @staticmethod
    def isolated_cpus(sys="/sys"):
        try:
            with open(os.path.join(sys, "devices", "system", "cpu", "isolated")) as f:
                return _cpu_set(f.read())
        except (OSError, ValueError):
            return set()

    @staticmethod
    def all_cpus(sys="/sys"):
        try:
            with open(os.path.join(sys, "devices", "system", "cpu", "possible")) as f:
                return sorted(_cpu_set(f.read()))
        except (OSError, ValueError):
            return list(range(os.cpu_count() or 1))

    @staticmethod
    def cpu_advice(isolated):
        """The recommended (irq-cpu, cpu): the interrupts on the isolated CPU
        (the servo thread's), the master's threads not bound; no pinning
        without an isolated CPU."""
        return (min(isolated) if isolated else -1, -1)

    @classmethod
    def cpu_text(cls, sys="/sys"):
        """The recommendation for the two CPU fields, from the isolated CPUs."""
        isolated = cls.isolated_cpus(sys)
        if not isolated:
            return (tr("Recommended: not pinned, not bound. No CPU is isolated for real time on "
                    "this computer (isolcpus=); with one, the interrupts belong there (the "
                    "Computer tab helps isolate one)."))
        irq = cls.cpu_advice(isolated)[0]
        return (tr("Recommended: the interrupts on CPU %d, isolated for real time (isolcpus=%s), "
                "where the servo thread runs, so that a frame's arrival does not wait behind "
                "the GUI (lost cycles at 250 us and shorter were seen without it); the master's "
                "own threads not bound: they do no work in the servo cycle.")
                % (irq, _cpu_text(isolated)))

    def fill_cpus(self, sys="/sys"):
        isolated = self.isolated_cpus(sys)
        cpus = self.all_cpus(sys)
        self.irq_cpu.fill(cpus, {c: tr(" (isolated for real time: recommended)") for c in isolated})
        self.cpu.fill(cpus, {c: tr(" (isolated: keep it for the servo thread)") for c in isolated})

    @classmethod
    def rx_text(cls, interface, proc="/proc", sys="/sys"):
        """A warning when the card's interrupt has no thread of its own and
        NAPI is not threaded (rtcheck.rx_handling), else ""."""
        from . import rtcheck
        if not interface:
            return ""
        roots = rtcheck.Roots(proc, sys)
        rx = rtcheck.rx_handling(roots, interface)
        if rx["threaded"] is not False or rx["napi"]:
            return ""
        drv = roots.link(sys, "class", "net", interface, "device", "driver")
        what = "%s (%s)" % (interface, drv) if drv else interface
        text = (tr("%s handles its interrupt without a thread of its own: the frames are received at "
                "normal priority, behind the desktop, and some come back too late (measured on a "
                "Realtek card at 500 us: about 50 bad cycles a second). ") % what)
        isolated = cls.isolated_cpus(sys)
        if isolated:
            return text + (tr("Pin the interrupts on CPU %d, the isolated one (above): then none were lost.")
                           % min(isolated))
        return text + (tr("Isolate a CPU for the servo thread (the Computer tab) and pin the interrupts there; "
                       "the Computer tab also tells the other ways."))

    def show_cpu_advice(self, sys="/sys", proc="/proc"):
        self.cpu_hint.setText(self.cpu_text(sys))
        rx = self.rx_text(self.interface.currentText().strip(), proc, sys)
        self.rx_hint.setText(rx)
        pinned = self.irq_cpu.value() in self.isolated_cpus(sys)
        self.rx_hint.setHidden(not rx or pinned)
        advice = self.cpu_advice(self.isolated_cpus(sys))
        self.cpu_use.setVisible((self.irq_cpu.value(), self.cpu.value()) != advice)

    def use_cpu_advice(self):
        irq, cpu = self.cpu_advice(self.isolated_cpus())
        self.irq_cpu.setValue(irq)
        self.cpu.setValue(cpu)

    def period_edited(self, value):
        s = self.win.session
        if self.loading or s.period_from_ini:
            return
        s.period = value * 1000
        self.win.refresh(keep_page=True)

    def edited(self, *_):
        if self.loading or self.win.session.cfg is None:
            return
        m = self.win.session.cfg.setdefault("master", {})
        iface = self.interface.currentText().strip()
        if iface:
            m["interface"] = iface
        else:
            m.pop("interface", None)
        m["transport"] = self.transport.currentText()
        for key, box in (("irq-cpu", self.irq_cpu), ("cpu", self.cpu)):
            if box.value() >= 0:
                m[key] = box.value()
            else:
                m.pop(key, None)
        self.show_cpu_advice()
        if self.dc_on.isChecked():
            dc = m.setdefault("dc", {})
            if dc.get("servo-thread-follows-ref-clock", True) and not self.follows and \
                    not 1 <= self.ref_cycles.value() <= config.REF_SYNC_MAX:
                # the slaves follow the servo thread from now: they need the
                # reference clock synchronised often (config.dc_warnings)
                self.loading = True
                self.ref_cycles.setValue(config.REF_SYNC_MAX)
                self.loading = False
            if self.ref_cycles.value():
                dc["ref-clock-sync-cycles"] = self.ref_cycles.value()
            else:
                dc.pop("ref-clock-sync-cycles", None)
            dc["servo-thread-follows-ref-clock"] = self.follows
            dc["sync0-shift-ns"] = ("auto" if self.shift_auto.isChecked() and self.follows
                                    else self.shift.value())
            if dc["sync0-shift-ns"] == "auto" and self.turnaround.currentData() == 1:
                dc["turnaround-cycles"] = 1
            else:
                dc.pop("turnaround-cycles", None)
        else:
            m.pop("dc", None)
        self._enable_dc()
        self._show_xdp()
        self._show_variant()
        self.win.changed()


def write_summary(yaml_name, plan):
    """What the question before writing lists: each file with what is done
    to it, then the plan's notes (a .tcl file turned into .hal, ...)."""
    # in the INI file's [ETHERCAT] (branch ini-config): the INI file's line says so
    lines = [] if iniconfig.is_ini(yaml_name) else [tr("%s: the bus") % yaml_name]
    lines += ["%s: %s" % (c.name, c.what) if c.what else c.name for c in plan.changes]
    if plan.notes:
        lines += [""] + ["- " + n for n in plan.notes]
    return "\n".join(lines)


def source_rows(p, b):
    """[(ok, text)] saying where a slave's proposal came from: ok True,
    False (something is missing or guessed) or None (nothing known)."""
    if not p:
        return [(None, tr("Not read from the bus: Read the bus to see the slave's own data"))]
    rows = [(True, tr("Slave's own EEPROM (SII): identity, PDOs, sync managers"))]
    has_coe = b is not None and b.coe is not None and bool(b.coe)
    rows.append((has_coe, tr("CoE dictionary read from the slave: settings with their names and "
                 "types") if has_coe else tr("No CoE dictionary: names come from the SII")))
    if p.esi_path:
        if p.esi_exact:
            rows.append((True, tr("ESI file %s, for this revision") % os.path.basename(p.esi_path)))
        else:
            rows.append((False, tr("ESI file %s is for revision 0x%08X, the slave is 0x%08X: "
                         "check what it gave") % (os.path.basename(p.esi_path),
                                                 p.esi_revision or 0, p.revision or 0)))
    else:
        rows.append((False, tr("No ESI file: predefined PDO sets, DC modes, and the units and "
                     "value names of settings come from one (Choose ESI files...)")))
    rows.append((True, tr("Process data: %s") % (p.pdo_source or "-")))
    rows.append((bool(p.dc_source) or None, tr("DC: %s") % (p.dc_source or tr("not used"))))
    if p.profile:
        rows.append((True, tr("Profile %s from %s") % (tr(propose.PROFILE_NAMES.get(p.profile, p.profile)),
                                                   p.profile_source or "?")))
    q = quirks.of((p.vendor_id, p.product_code))
    if q:
        rows.append((True, tr("Device file %s") % os.path.basename(q["path"])))
    return rows



def source_mark(key, p, b, rows):
    """(ok, text) of one of the top card's source marks: "SII", "CoE" or "ESI"."""
    if not p:
        return None, rows[0][1]
    return {"SII": rows[0], "CoE": rows[1], "ESI": rows[2]}[key]


class SettingPicker(QDialog):
    """Choose settings from a slave's object dictionary: the objects that can
    be written in PREOP, filterable, with what is known about them."""

    MANUFACTURER = range(0x2000, 0x6000)
    COLUMNS = ["Object", N_("Name"), N_("Type"), N_("Bits"), N_("Access"), "Range / default"]
    # objects that are process data mapping and assignment, not settings
    NOT_SETTINGS = (range(0x1600, 0x1800), range(0x1A00, 0x1C80))

    def __init__(self, parent, slave, dictionary, have=()):
        super().__init__(parent)
        self.setWindowTitle(tr("Add settings - %s") % TITLE)
        self.resize(820, 560)
        self.slave, self.dictionary, self.have = slave, dictionary, set(have)
        lay = QVBoxLayout(self)
        lay.addWidget(label(tr("Objects of the slave's dictionary (%s). Bold: manufacturer-specific "
                            "(0x2000-0x5FFF). Commands, which do something when written, cannot "
                            "be settings.") % dictionary.source, "hint", wrap=True))
        top = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Filter by object or name"))
        self.filter.textChanged.connect(self.refill)
        self.only_writable = QCheckBox(tr("Writable in PREOP only"))
        self.only_writable.setChecked(True)
        self.only_writable.toggled.connect(self.refill)
        top.addWidget(self.filter, 1)
        top.addWidget(self.only_writable)
        lay.addLayout(top)
        self.table = table([tr(c) for c in self.COLUMNS], 1)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.table.itemDoubleClicked.connect(lambda *_: self.accept())
        lay.addWidget(self.table, 1)
        self.detail = label("", "hint", wrap=True)
        lay.addWidget(self.detail)
        self.read_now = QCheckBox(tr("Take each value from the slave as it is now"))
        self.read_now.setChecked(True)
        self.read_now.setToolTip(tr("Otherwise the ESI file's default, or 0"))
        lay.addWidget(self.read_now)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText(tr("Add"))
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.rows = []
        self.refill()

    def candidates(self):
        """The entries that may be offered, with why one cannot be chosen."""
        out = []
        text = self.filter.text().strip().lower()
        for (index, sub), e in sorted(self.dictionary.entries.items()):
            if any(index in r for r in self.NOT_SETTINGS) or e.name.startswith(("SubIndex", "Max SubIndex")):
                continue
            if (index, sub) in self.have:
                continue
            if self.only_writable.isChecked() and not e.writable_preop:
                continue
            name = self.dictionary.name(index, sub)
            if text and text not in ("0x%04x:%02x %s" % (index, sub, name)).lower():
                continue
            out.append((e, name, guidance.command_reason(self.slave, index, e)))
        return out

    def refill(self, *_):
        t = self.table
        t.setRowCount(0)
        self.rows = []
        for e, name, cmd in self.candidates():
            r = t.rowCount()
            t.insertRow(r)
            self.rows.append(e)
            grey = GREY if cmd else None
            tip = cmd[1] if cmd else None
            cells = ["0x%04X:%02X" % (e.index, e.subindex), name, e.data_type, e.bitlen, e.access,
                     guidance.describe_range(e)]
            for c, v in enumerate(cells):
                it = item(v, colour=grey, tip=tip,
                          font=mono() if c == 0 else None)
                if c == 0 and e.index in self.MANUFACTURER:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                t.setItem(r, c, it)
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.show_detail()

    def show_detail(self):
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        if not rows:
            self.detail.setText(tr("%d objects. Select the ones to add; double-click adds one.") %
                                len(self.rows))
            return
        e = self.rows[rows[0]]
        cmd = guidance.command_reason(self.slave, e.index, e)
        self.detail.setText("%s%s" % (guidance.describe(e), "\n" + cmd[1] if cmd else ""))

    def chosen(self):
        """The selected entries (a command among them is the user's choice: its warning shows)."""
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self.rows[r] for r in rows]

def split_text(split):
    """A bit field's pins for its table cell: "16 neg-limit · 17 pos-limit"."""
    return " · ".join("%d %s" % (i, p) for i, p in enumerate(split or []) if p)


def bitfield_problems(names, taken=()):
    """{bit: why} for names that cannot be pins: not a HAL name, the same name on two
    bits, or a name another pin of the slave has (taken)."""
    out, seen = {}, {}
    for bit, name in sorted(names.items()):
        if not name:
            continue
        if not config._NAME.match(name):
            out[bit] = tr("not a pin name (letters, digits, - and _)")
        elif name in seen:
            out[bit] = tr("bit %d has this name too") % seen[name]
            out.setdefault(seen[name], tr("bit %d has this name too") % bit)
        elif name in taken:
            out[bit] = tr("another pin of the slave has this name")
        seen.setdefault(name, bit)
    return out


def bitfield_result(names, inverted, n):
    """(split, invert) for an entry from {bit: name} and the inverted bits: split
    lists bit 0 first, None for a bit without a pin, nothing after the last pin."""
    split = [names.get(i) or None for i in range(n)]
    while split and split[-1] is None:
        split.pop()
    invert = [names[i] for i in sorted(inverted) if names.get(i)]
    return split, invert


class BitCell(QLabel):
    """One bit in the dialog's overview of the word; a click goes to its field."""

    def __init__(self, bit, on_click):
        super().__init__(str(bit))
        self.bit, self.on_click = bit, on_click
        self.setAlignment(Qt.AlignCenter)
        self.setFixedSize(24, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("bitcell", "off")

    def mousePressEvent(self, e):
        self.on_click(self.bit)


class InitCmdDialog(QDialog):
    """Add InitCmd...: when (PS, IP), the object, its type and value. The object completes
    from the slave's dictionary, which also gives its type."""

    TYPES = ["BOOL", "SINT", "INT", "DINT", "USINT", "UINT", "UDINT", "REAL", "LINT", "ULINT", "LREAL", "data"]

    def __init__(self, parent, lines, dictionary):
        super().__init__(parent)
        self.setWindowTitle(tr("Add InitCmd - %s") % TITLE)
        self.dictionary = dictionary
        form = QFormLayout(self)
        self.at = QComboBox()
        for at, text in (("PS", tr("PS: PREOP to SAFEOP")), ("IP", tr("IP: INIT to PREOP")),
                         ("IP,PS", tr("IP and PS"))):
            self.at.addItem(text, at)
        form.addRow(tr("At"), self.at)
        self.obj = QLineEdit()
        self.obj.setPlaceholderText("0x2000:01")
        self.obj.setFont(mono())
        comp = QCompleter(lines, self.obj)
        comp.setCaseSensitivity(Qt.CaseInsensitive)
        comp.setFilterMode(Qt.MatchContains)
        self.obj.setCompleter(comp)
        self.obj.textChanged.connect(self.object_typed)
        form.addRow(tr("Object"), self.obj)
        self.name = label("", "hint")
        form.addRow("", self.name)
        self.type = QComboBox()
        self.type.addItems(self.TYPES)
        self.type.setCurrentText("UINT")
        self.type.setToolTip(tr("data: hex bytes, such as 01 00"))
        form.addRow(tr("Type"), self.type)
        self.value = QLineEdit()
        self.value.setPlaceholderText("0")
        form.addRow(tr("Value"), self.value)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(tr("Add"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def object_typed(self, text):
        """A dictionary object: its name, and its type chosen."""
        try:
            index, sub = config.parse_obj(text.strip().split()[0] if text.strip() else "")
        except ValueError:
            self.name.setText("")
            return
        entry = self.dictionary.entries.get((index, sub)) if self.dictionary is not None else None
        self.name.setText(self.dictionary.name(index, sub) if entry else "")
        t = propose.COE_TYPES.get(entry.data_type) if entry else None
        if t in self.TYPES:
            self.type.setCurrentText(t)

    def values(self):
        """(at, object, type, value) as typed."""
        return (self.at.currentData(), self.obj.text().strip().split()[0] if self.obj.text().strip() else "",
                self.type.currentText(), self.value.text().strip())


class BitFieldDialog(QDialog):
    """Naming the bit pins of an entry: a field per bit, an overview of the whole
    word on top. Only the bits that get a name become pins."""

    def __init__(self, parent, title, n, split=(), invert=(), prefix="", word=None,
                 taken=(), suggest="bit"):
        super().__init__(parent)
        self.setWindowTitle(tr("Bit pins - %s") % TITLE)
        self.n, self.taken, self.suggest = n, set(taken), suggest
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(label(title, "bigTitle", wrap=True))
        lay.addWidget(label(tr("Type a name for each bit that should be a pin; a bit left empty "
                            "gets none. The pins are %s<name>.") % prefix
                            + (tr(" The whole word stays as %s%s.") % (prefix, word) if word else ""),
                            "hint", wrap=True))
        # the whole word, the highest bit first, a gap between the bytes
        over = QHBoxLayout()
        over.setSpacing(2)
        self.cells = {}
        for bit in range(n - 1, -1, -1):
            c = BitCell(bit, self.go_to)
            self.cells[bit] = c
            over.addWidget(c)
            if bit and bit % 8 == 0:
                over.addSpacing(10)
        over.addStretch(1)
        lay.addLayout(over)
        self.summary = label("", "hint", wrap=True)
        lay.addWidget(self.summary)
        # a field per bit: 0-15 on the left, 16-31 on the right
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        self.fields, self.inverts = {}, {}
        half = 16 if n > 16 else n
        for bit in range(n):
            col, row = (0, bit) if bit < half else (4, bit - half)
            num = label(tr("bit %d") % bit)
            num.setFont(mono())
            num.setMinimumWidth(48)
            f = QLineEdit()
            f.setPlaceholderText(tr("no pin"))
            f.setFont(mono())
            f.setMinimumWidth(170)
            f.textChanged.connect(self.changed)
            inv = QCheckBox("invert")
            inv.setToolTip(tr("Invert this pin: a normally closed switch then reads 0 when it is "
                           "open"))
            inv.toggled.connect(self.changed)
            grid.addWidget(num, row, col)
            grid.addWidget(f, row, col + 1)
            grid.addWidget(inv, row, col + 2)
            self.fields[bit], self.inverts[bit] = f, inv
        if n > 16:
            grid.setColumnMinimumWidth(3, 24)
        lay.addLayout(grid)
        self.problem = label("", "problemText", wrap=True)
        lay.addWidget(self.problem)
        buttons = QHBoxLayout()
        every = QPushButton(tr("Name every bit"))
        every.setToolTip(tr("Give every bit without a name one: %s-0, %s-1 ...") % (suggest, suggest))
        every.clicked.connect(self.name_every)
        buttons.addWidget(every)
        clear = QPushButton(tr("Clear all"))
        clear.clicked.connect(self.clear_all)
        buttons.addWidget(clear)
        buttons.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.ok = QPushButton(tr("Use these pins"))
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        buttons.addWidget(self.ok)
        lay.addLayout(buttons)
        inverted = set(invert or ())
        for bit, name in enumerate(split or ()):
            if bit < n and name:
                self.fields[bit].setText(name)
                self.inverts[bit].setChecked(name in inverted)
        self.changed()
        first = next((b for b in range(n) if not self.fields[b].text()), 0)
        self.fields[first].setFocus()

    def names(self):
        return {b: f.text().strip() for b, f in self.fields.items() if f.text().strip()}

    def result(self):
        """(split, invert) as the entry takes them."""
        return bitfield_result(self.names(), {b for b, c in self.inverts.items() if c.isChecked()},
                               self.n)

    def changed(self, *_):
        names = self.names()
        bad = bitfield_problems(names, self.taken)
        for bit, c in self.cells.items():
            name = names.get(bit)
            state = "bad" if bit in bad else "inv" if name and self.inverts[bit].isChecked() \
                else "on" if name else "off"
            if c.property("bitcell") != state:
                c.setProperty("bitcell", state)
                restyle(c)
            c.setToolTip(tr("bit %d: %s%s") % (bit, name or tr("no pin"),
                                           tr(" (inverted)") if state == "inv" else ""))
            self.inverts[bit].setEnabled(bool(name))
        mask = sum(1 << b for b in names)
        self.summary.setText(tr("%d of %d bits have a pin%s; mask 0x%0*X") % (
            len(names), self.n, tr(": bits ") + ", ".join(map(str, sorted(names))) if names else "",
            max(2, (self.n + 3) // 4), mask))
        self.problem.setText("\n".join("bit %d: %s" % (b, why) for b, why in sorted(bad.items())))
        self.problem.setVisible(bool(bad))
        self.ok.setEnabled(not bad)

    def go_to(self, bit):
        self.fields[bit].setFocus()
        self.fields[bit].selectAll()

    def name_every(self):
        for bit, f in self.fields.items():
            if not f.text().strip():
                f.setText("%s-%d" % (self.suggest, bit))

    def clear_all(self):
        for f in self.fields.values():
            f.clear()
        for c in self.inverts.values():
            c.setChecked(False)


class ObjectDelegate(QStyledItemDelegate):
    """Settings' Object cell: completes from the dictionary."""

    def __init__(self, parent, entries):
        super().__init__(parent)
        self.entries = entries      # a function giving ["0x8010:01  Maximal current", ...]

    def createEditor(self, parent, option, index):
        e = QLineEdit(parent)
        c = QCompleter(self.entries(), e)
        c.setCaseSensitivity(Qt.CaseInsensitive)
        c.setFilterMode(Qt.MatchContains)
        e.setCompleter(c)
        return e


class SlaveView(QWidget):
    """One slave on the Bus page."""

    PD_COLUMNS = ["PDO", N_("Object"), N_("Name"), N_("Type"), N_("Use"), N_("HAL pin"), N_("HAL type"),
                  N_("Scale"), N_("Offset"), N_("Bit pins"), "Invert"]
    USE, PIN, HALTYPE, SCALE, OFFSET, SPLIT, INVERT = 4, 5, 6, 7, 8, 9, 10
    SET_COLUMNS = ["Object", N_("Name"), N_("Type"), N_("Value"), N_("Now"), N_("HAL parameter"), N_("HAL value")]

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.position = None
        self.loading = False
        self.pd_rows = []
        self.present = {}       # (position, object) -> the slave's present value, as text
        self.home_support = (None, None)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(16)

        # the slave
        head = Card()
        row = QHBoxLayout()
        self.title = label("", "bigTitle")
        self.title.setWordWrap(True)        # a long device name wraps in a narrow window
        row.addWidget(self.title, 1)
        self.state = pill()
        row.addWidget(self.state)
        self.profile = pill("", "blue")
        row.addWidget(self.profile)
        self.where = label("", "hint")
        row.addWidget(self.where)
        row.addStretch(1)
        head.add(row)
        # the buttons on a row of their own: beside a long name they made the page wider
        # than the window
        row = QHBoxLayout()
        # the notes on the device type: read once, then out of the way (the card is shown
        # while the button is down, for every slave, until it is pressed again)
        self.notes_button = QPushButton(tr("Device notes"))
        self.notes_button.setCheckable(True)
        self.notes_button.setToolTip(tr("Show or hide the notes on this device type"))
        self.notes_button.toggled.connect(self.notes_toggled)
        row.addWidget(self.notes_button)
        # where the data comes from, as marks (the user, 2026-12-17: no card of its own);
        # each mark's tooltip says what the source gave, the row's all of source_rows
        self.source_marks = {}
        for key in ("SII", "CoE", "ESI"):
            m = pill()
            m.setAlignment(Qt.AlignCenter)
            row.addWidget(m)
            self.source_marks[key] = m
        self.esi_button = QPushButton(tr("Choose ESI files..."))
        self.esi_button.clicked.connect(win.add_esi)
        row.addWidget(self.esi_button)
        row.addStretch(1)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        self.fields = {}
        for c, name in enumerate((N_("Vendor"), N_("Product"), N_("Revision"), N_("Clock"))):
            head_label = label(tr(name).upper(), "fieldName")
            v = label()
            v.setFont(mono())
            v.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.fields[name] = v
            if name == "Clock":
                grid.addWidget(head_label, 0, c)
                grid.addWidget(v, 1, c)
            else:
                # the device's numbers: the advanced view's (the title names it)
                grid.addWidget(expert_only(win, head_label), 0, c)
                grid.addWidget(expert_only(win, v), 1, c)
        grid.addWidget(label(tr("NAME (PIN PREFIX)"), "fieldName"), 0, 4)
        self.name = QLineEdit()
        self.name.setToolTip(tr("The start of the slave's HAL pin names: <name>.<pin>"))
        self.name.textEdited.connect(self.general_edited)
        grid.addWidget(self.name, 1, 4)
        grid.setColumnStretch(4, 1)
        head.add(grid)
        head.add(row)
        self.bus_ident = head.add(label("", "hint", wrap=True))
        # what needs doing that the page shows nowhere else (slave_attention); hidden
        # when all is in order
        arow = QHBoxLayout()
        self.attention_text = label("", wrap=True)
        arow.addWidget(self.attention_text, 1)
        self.attention_button = QPushButton()
        self.attention_button.clicked.connect(lambda: win.go(self.attention_button.property("target")))
        arow.addWidget(self.attention_button, 0, Qt.AlignTop)
        self.attention = QWidget()
        self.attention.setLayout(arow)
        arow.setContentsMargins(0, 0, 0, 0)
        head.add(self.attention)
        lay.addWidget(head)

        # what the simple view hides and needs putting right (a mode set that lacks objects)
        self.expert_note = ExpertNote(win, self, [
            (casual_keeps("Add needed", "Add what is missing"), lambda: self.add_pd_missing(),
             lambda: bool(getattr(self, "pd_adds", None)))])
        lay.addWidget(self.expert_note)

        # what is worth knowing about the device type, as text (device files' notes: the
        # program's and the user's); sentences naming an object show where it is shown too
        self.device_notes = Card(N_("Notes on this device"))
        self.device_notes_text = self.device_notes.add(label("", wrap=True))
        self.device_notes_text.setTextFormat(Qt.RichText)
        self.device_notes_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row = QHBoxLayout()
        self.device_notes_hint = label(
            tr("A sentence that names an object (0x2010) shows as its tooltip on the Settings and "
            "Process data cards, in the workbench's watch list and on From lcec."), "hint", wrap=True)
        row.addWidget(self.device_notes_hint, 1)
        self.device_notes_edit = QPushButton(tr("Notes..."))
        self.device_notes_edit.setToolTip(tr("Notes on this device type, kept locally (Device data)"))
        self.device_notes_edit.clicked.connect(lambda: self.device_data())
        row.addWidget(self.device_notes_edit, 0, Qt.AlignTop)
        hide = QPushButton(tr("Hide"))
        hide.setToolTip(tr("Hide the notes; the Notes button at the top shows them again"))
        hide.clicked.connect(lambda: self.notes_button.setChecked(False))
        row.addWidget(hide, 0, Qt.AlignTop)
        self.device_notes.add(row)
        self.device_notes.hide()
        lay.addWidget(self.device_notes)

        # a drive's way to OP and its first move (bringup.py): what is known, missing, or
        # shows only when tried, each row leading to the card where it is filled
        self.bringup_card = Card(N_("Bring-up"))
        grow = QHBoxLayout()
        grow.addWidget(label(tr("Goal:")))
        self.bringup_goal = QuietCombo()
        from . import bringup as _bringup
        for g in _bringup.GOALS:
            self.bringup_goal.addItem(tr(g), g)
        self.bringup_goal.setToolTip(tr("The goal: first OP and moving, then homing by the drive "
                                     "and its switches"))
        self.bringup_goal.activated.connect(lambda _i: self.show_bringup())
        grow.addWidget(self.bringup_goal)
        self.bringup_summary = label("", "hint", wrap=True)
        grow.addWidget(self.bringup_summary, 1)
        self.bringup_card.add(grow)
        self.bringup_rows = []
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        for i in range(14):
            mark = pill()
            mark.setFixedWidth(26)
            mark.setAlignment(Qt.AlignCenter)
            what = label("")
            what.setMinimumWidth(150)
            text = label("", wrap=True)
            go = QPushButton()
            go.setObjectName("link")    # it moves to a card, it changes nothing
            go.setFlat(True)
            go.clicked.connect(lambda _=False, n=i: self.bringup_go(n))
            grid.addWidget(mark, i, 0, Qt.AlignTop)
            grid.addWidget(what, i, 1, Qt.AlignTop)
            grid.addWidget(text, i, 2)
            grid.addWidget(go, i, 3, Qt.AlignTop)
            self.bringup_rows.append((mark, what, text, go))
        grid.setColumnStretch(2, 1)
        self.bringup_card.add(grid)
        self.bringup_found = []
        lay.addWidget(self.bringup_card)

        self.problems = Card(N_("Problems"), tone="red")
        self.problem_text = self.problems.add(label(wrap=True))
        lay.addWidget(self.problems)

        op = self.op_card = Card(N_("Operation and synchronization"))
        self.cia402 = QWidget()
        cform = QFormLayout(self.cia402)
        cform.setContentsMargins(0, 0, 0, 0)
        self.mode = QuietCombo()
        for m, text in self.MODE_TEXTS.items():
            self.mode.addItem(tr(text), m)
        self.mode.activated.connect(self.general_edited)
        cform.addRow(tr("Mode of operation"), self.mode)
        # modes the drive may switch to while it runs (opmode-cmd), and homing by the
        # drive's own method; both are cia402.modes in the file
        # two by two: a mark such as "(own PDO mapping)" makes one row too wide for the page
        modes = QGridLayout()
        modes.setContentsMargins(0, 0, 0, 0)
        self.other_modes = {}
        for i, m in enumerate(("csp", "csv", "pv", "pp")):
            cb = QCheckBox(m.upper())
            cb.setToolTip(tr("Lets the drive switch between the mode above and %s while it runs, "
                          "with the pin opmode-cmd. The mode above is the one it starts in.")
                          % m.upper())
            cb.toggled.connect(self.general_edited)
            self.other_modes[m] = cb
            modes.addWidget(cb, i // 2, i % 2)
        modes.setColumnStretch(2, 1)
        cform.addRow(tr("Can also switch to"), modes)
        self.opmode_hint = label("", "hint", wrap=True)
        cform.addRow("", self.opmode_hint)
        hm = QCheckBox(tr("Homing by the drive's own method"))
        hm.setToolTip(tr("Adds the homing card below. Homing is not an opmode-cmd value: it has its "
                      "own pins."))
        hm.toggled.connect(self.general_edited)
        self.other_modes["hm"] = hm
        self.OTHER_MODE_TIPS = {m: cb.toolTip() for m, cb in self.other_modes.items()}
        cform.addRow(tr("Homing"), hm)
        self.zero_at_start = QCheckBox(tr("Position counts from 0 at start"))
        self.zero_at_start.setToolTip(
            tr("For a drive that keeps its position from an earlier run. The position the drive "
            "reports when the bus reaches OP is taken as 0 (pin pos-zero); nothing is written to "
            "the drive. Homing by the drive clears it. Instead of an SDO such as the ECT60's "
            "0x2010 (Zero Position)."))
        self.zero_at_start.toggled.connect(self.general_edited)
        cform.addRow(tr("Start position"), self.zero_at_start)
        cform.setRowWrapPolicy(QFormLayout.WrapLongRows)
        cform.setHorizontalSpacing(self.OP_GAP)
        self.cform = cform
        prof = QHBoxLayout()
        prof.setSpacing(self.OP_GAP)
        # one column of names for the card's rows, without colons, as the drive's rows
        # (align_op_labels; the user, 2026-12-02)
        self.op_labels = [label(tr("Profile"))]
        prof.addWidget(self.op_labels[0])
        self.profile_box = QuietCombo()
        self.profile_box.setToolTip(tr(self.PROFILE_TIP))
        self.profile_box.activated.connect(self.profile_chosen)
        prof.addWidget(self.profile_box, 1)
        op.add(prof)
        self.profile_hint = op.add(label("", "hint", wrap=True))
        op.add(self.cia402)
        again = QHBoxLayout()
        self.pdo_set = QuietCombo()
        self.pdo_set.setToolTip(tr("The ESI file's predefined PDO assignments. Choosing one "
                                "proposes the slave again with it (asks first)."))
        # long ESI names must not push the button off a small screen
        self.pdo_set.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pdo_set.setMinimumContentsLength(16)
        self.pdo_set.activated.connect(self.pdo_set_chosen)
        again.addWidget(expert_only(win, self.pdo_set), 1)
        op.add(again)
        # the name on the left and the box in the column of the other rows' fields
        self.used = QCheckBox()
        self.used.setToolTip(tr("Untick for a slave that is only on the bus: ecat checks that it is the slave "
                             "the file says (at start), and then leaves it alone (no configuration, no pins, "
                             "it stays in PREOP). What the entry holds is kept for when this is ticked again. "
                             "A slave with a network address (EoE) is used."))
        self.used.toggled.connect(self.general_edited)
        used_row = QHBoxLayout()
        used_row.setSpacing(self.OP_GAP)
        used_label = label(tr("Used by LinuxCNC"))
        self.op_labels.append(used_label)
        used_label.setToolTip(self.used.toolTip())
        used_row.addWidget(used_label)
        used_row.addWidget(self.used)
        used_row.addStretch(1)
        op.add(used_row)
        # configure-pdos is chosen in the Process data card's PDO boxes: the slave's own
        # mapping (way A, not advised) is their last choice, with why and a question
        # starting a slave over is rare: the button is on About the proposal (Details)
        self.again = QPushButton(tr("Propose again from the bus..."))
        self.again.setToolTip(tr("Read the slave and replace its whole entry (process data, pins, DC, "
                              "settings, init-cmds) with a new proposal for the chosen profile and "
                              "mode. The name and the pin names of objects still mapped are kept; asks "
                              "first. To change only the PDOs, use the "
                              "PDO boxes on the Process data card."))
        self.again.clicked.connect(self.propose_again)
        # DC and sync: the advanced view's (the proposal's values serve a new user)
        self.sync_box = QWidget()
        sync_lay = QVBoxLayout(self.sync_box)
        sync_lay.setContentsMargins(0, 0, 0, 0)
        sync_lay.setSpacing(8)
        sync = QHBoxLayout()
        sync.setSpacing(self.OP_GAP)
        self.op_labels.append(label(tr("Synchronization")))
        sync.addWidget(self.op_labels[-1])
        self.dc_mode = QuietCombo()
        self.dc_mode_tip = (
            tr("Free run, one of the slave's DC modes (from its ESI file or SII, with the "
            "AssignActivate it needs), or DC mode with user settings: any AssignActivate, typed "
            "in the field. A choice the slave does not describe gets a warning, nothing is "
            "forbidden."))
        self.dc_mode.setToolTip(self.dc_mode_tip)
        self.dc_mode.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.dc_mode.setMinimumContentsLength(16)       # long ESI names: see pdo_set
        self.dc_mode.activated.connect(self.dc_mode_chosen)
        sync.addWidget(self.dc_mode, 1)
        self.assign = QLineEdit()
        self.assign.setMaximumWidth(90)
        self.assign.setMinimumWidth(70)
        self.assign.setPlaceholderText("0x0300")
        self.assign.setToolTip(
            tr("AssignActivate: which sync signals the slave uses, in hex, such as 0x0300 (SYNC0). "
            "Typed here only with \"DC mode with user settings\"; a mode sets it."))
        self.assign.textEdited.connect(self.general_edited)
        sync.addWidget(self.assign)
        self.sync0_cycles = QSpinBox()
        self.sync0_cycles.setRange(1, 1000)
        self.sync0_cycles.setPrefix(tr("cycle "))
        self.sync0_cycles.setSuffix(" x")
        self.sync0_cycles.valueChanged.connect(self.general_edited)
        sync.addWidget(self.sync0_cycles)
        self.sync0_shift = QSpinBox()
        self.sync0_shift.setRange(-10000000, 10000000)
        self.sync0_shift.setPrefix(tr("shift "))
        self.sync0_shift.setSuffix(tr(" ns"))
        self.sync0_shift.valueChanged.connect(self.general_edited)
        sync.addWidget(self.sync0_shift)
        sync_lay.addLayout(sync)
        # SYNC1, for DC modes that use it (AssignActivate bit 0x0400)
        sync1 = QHBoxLayout()
        sync1.setSpacing(self.OP_GAP)
        self.sync1_label = label(tr("SYNC1"))
        self.op_labels.append(self.sync1_label)
        sync1.addWidget(self.sync1_label)
        self.sync1_cycles = QSpinBox()
        self.sync1_cycles.setRange(0, 65535)
        self.sync1_cycles.setPrefix(tr("every "))
        self.sync1_cycles.setSuffix(tr(" SYNC0"))
        self.sync1_cycles.setToolTip(tr("SYNC1 every n SYNC0 cycles (0: none); from the DC mode in the ESI file"))
        self.sync1_cycles.valueChanged.connect(self.general_edited)
        sync1.addWidget(self.sync1_cycles)
        self.sync1_shift = QSpinBox()
        self.sync1_shift.setRange(0, 10000000)
        self.sync1_shift.setPrefix(tr("shift "))
        self.sync1_shift.setSuffix(tr(" ns"))
        self.sync1_shift.setToolTip(tr("SYNC1 after SYNC0, in ns (less than the SYNC0 cycle)"))
        self.sync1_shift.valueChanged.connect(self.general_edited)
        sync1.addWidget(self.sync1_shift)
        sync1.addStretch(1)
        self.sync1_row = QWidget()
        self.sync1_row.setLayout(sync1)
        sync1.setContentsMargins(0, 0, 0, 0)
        sync_lay.addWidget(self.sync1_row)
        self.dc_hint = label("", "hint", wrap=True)
        sync_lay.addWidget(self.dc_hint)
        self.dc_hint.hide()         # its text is the DC mode list's tooltip
        self.dc_cycle = label("", "hint", wrap=True)
        sync_lay.addWidget(self.dc_cycle)
        op.add(expert_only(win, self.sync_box))
        self.dc_warn = op.add(label("", wrap=True))
        self.dc_warn.setObjectName("warnText")
        op.lay.addStretch(1)
        lay.addWidget(op)

        # homing (CiA 402 hm)
        self.homing_card = Card(N_("Homing by the drive"))
        set_view_text(win, self.homing_card.hint,
                      tr("The drive's own homing (0x6098), used by the workbench's Home button "
                      "and by LinuxCNC when the joint homes through the drive. The "
                      "choice is written to Settings."))
        hform = CompactForm()
        hform.setContentsMargins(0, 0, 0, 0)
        self.home_axis = QuietCombo()
        self.home_axis.activated.connect(lambda *_: self.show_homing(
            self.win.session.slave(self.position)))
        hform.addRow(tr("Axis"), self.home_axis)
        self.home_method = QuietCombo()
        self.home_method.activated.connect(self.homing_edited)
        hform.addRow(tr("Method"), self.home_method)
        self.home_again = QCheckBox(tr("Enable the drive again after homing"))
        self.home_again.setToolTip(
            tr("Some drives ignore their target after homing (by some methods) until they are "
            "enabled again, and go on pressing where homing ended: then the profile takes the "
            "drive down to \"Switched on\" and up again before it follows. Set from the drive's "
            "device file when a method is chosen; the Move card's homing test tells whether a "
            "drive needs it."))
        self.home_again.toggled.connect(self.homing_edited)
        hform.addRow("", self.home_again)
        self.home_way = QuietCombo()
        self.home_way.addItem(tr("LinuxCNC's index-enable (standard)"), "index")
        self.home_way.addItem(tr("The homing module cia402_homecomp (test)"), "homecomp")
        self.home_way.setToolTip(
            tr("How LinuxCNC starts the drive's homing for this joint. index-enable works with "
            "every LinuxCNC: motion waits for the drive as for an index pulse. cia402_homecomp "
            "is a homing module from linuxcnc-ethercat ([EMCMOT]HOMEMOD), not released yet: "
            "offered only when LinuxCNC has it. Apply writes the nets and the INI line."))
        self.home_way.activated.connect(self.home_way_edited)
        hform.addRow(tr("Started by"), self.home_way)
        self.home_text = label("", "hint", wrap=True)
        self.home_fields = {}
        for key, _i, _s, _t, text in homing.PARAMS:
            box = QSpinBox()
            box.setRange(-2000000000, 2000000000)
            box.setToolTip(tr(text))
            box.valueChanged.connect(self.homing_edited)
            self.home_fields[key] = box
            hform.addRow(text[0].upper() + text[1:], box)
        self.home_hform = hform
        self.homing_card.add(self.home_text)
        self.homing_card.add(hform)
        # a side of a gantry (a negative HOME_SEQUENCE shared with other joints)
        self.home_gantry_text = label("", "warnText", wrap=True)
        self.homing_card.add(self.home_gantry_text)
        # a method that needs switches: how a drive is told which input is which
        self.home_switch_text = label("", "hint", wrap=True)
        self.homing_card.add(self.home_switch_text)
        self.home_ini_title = QCheckBox(tr("Show the lines for LinuxCNC (INI and HAL)"))
        self.home_ini_title.setToolTip(tr("The [JOINT_n] lines for a joint that homes through the drive, "
                                       "and the HAL lines: the index-enable net Apply writes, and the "
                                       "guards home-max-travel and home-timeout-ms, to copy into "
                                       "the machine's files: Apply writes only the index-enable net"))
        self.home_ini_title.toggled.connect(self.home_ini_toggled)
        self.homing_card.add(self.home_ini_title)
        self.home_ini = QPlainTextEdit()
        self.home_ini.setReadOnly(True)
        self.home_ini.setFont(mono())
        self.home_ini.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.homing_card.add(self.home_ini)
        self.home_copy = QPushButton(tr("Copy the INI lines"))
        self.home_copy.clicked.connect(lambda: QApplication.clipboard().setText(
            self.home_ini.toPlainText()))
        self.homing_card.add(self.home_copy)
        self.home_hal = QPlainTextEdit()
        self.home_hal.setReadOnly(True)
        self.home_hal.setFont(mono())
        self.home_hal.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.homing_card.add(self.home_hal)
        self.home_hal_copy = QPushButton(tr("Copy the HAL lines"))
        self.home_hal_copy.clicked.connect(lambda: QApplication.clipboard().setText(
            self.home_hal.toPlainText()))
        self.homing_card.add(self.home_hal_copy)
        lay.addWidget(self.homing_card)

        # serial channels (EL6001, EL6021, ...)
        self.serial_card = Card(N_("Serial ports"),
                                tr("Each channel of the terminal is a serial port on the computer "
                                "(a program such as mb2hal opens it). The program's baud rate is "
                                "used; parity and data bits are the frame's here."))
        self.serial_grid = QGridLayout()
        self.serial_grid.setContentsMargins(0, 0, 0, 0)
        self.serial_card.add(self.serial_grid)
        self.serial_hint = self.serial_card.add(label("", "hint", wrap=True))
        self.serial_lines_title = label(tr("For mb2hal's INI file (a transaction on this port):"), "hint")
        self.serial_card.add(self.serial_lines_title)
        self.serial_lines = QPlainTextEdit()
        self.serial_lines.setReadOnly(True)
        self.serial_lines.setFont(mono())
        self.serial_lines.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.serial_card.add(self.serial_lines)
        self.serial_copy = QPushButton(tr("Copy the mb2hal lines"))
        self.serial_copy.clicked.connect(lambda: QApplication.clipboard().setText(
            self.serial_lines.toPlainText()))
        self.serial_card.add(self.serial_copy)
        self.serial_widgets = []
        lay.addWidget(self.serial_card)

        # Ethernet over EtherCAT
        self.eoe_card = Card(N_("Network (EoE)"),
                             tr("The slave speaks Ethernet over EtherCAT. With an address here the "
                             "computer reaches it (ping, its web page) while LinuxCNC or a test "
                             "runs."))
        self.eoe_on = QCheckBox(tr("Give the slave an IP address"))
        self.eoe_on.toggled.connect(self.eoe_toggled)
        self.eoe_card.add(self.eoe_on)
        self.eoe_form = CompactForm()
        self.eoe_form.setContentsMargins(0, 0, 0, 0)
        self.eoe_fields = {}
        for key, text, example, tip in self.EOE_FIELDS:
            text, tip = tr(text), tr(tip)
            box = QLineEdit()
            box.setFont(mono())
            box.setPlaceholderText(example)
            box.setToolTip(tip)
            box.setMaximumWidth(280)
            box.editingFinished.connect(lambda key=key: self.eoe_edited(key))
            self.eoe_fields[key] = box
            if key == "mask":       # a row only where the file has a mask (show_eoe)
                self.eoe_mask_label = label(text)
                self.eoe_mask_label.hide()
                box.hide()
            else:
                self.eoe_form.addRow(text, box)
        self.eoe_card.add(self.eoe_form)
        self.eoe_hint = self.eoe_card.add(label("", "hint", wrap=True))
        self.eoe_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.eoe_errors = self.eoe_card.add(label("", "problemText", wrap=True))
        self.eoe_warn = self.eoe_card.add(label("", "warnText", wrap=True))
        self.eoe_kept = {}      # position -> the block as it was when switched off
        lay.addWidget(self.eoe_card)

        # process data
        pd = self.pd_card = Card(N_("Process data"), tr("Pins are named <name>.<pin>. Clear a pin to map the entry "
                                  "without one; entries the profile handles have no pins."))
        # the PDO of each direction, chosen from every PDO the device has; each says what it
        # gives, what does not suit is marked, not hidden (pdoreq.assignment_rows)
        self.pa = QWidget()
        pa_form = QFormLayout(self.pa)
        pa_form.setContentsMargins(0, 0, 0, 0)
        self.pa_boxes = {}
        for direction, text in (("rx", tr("Output PDO")), ("tx", tr("Input PDO"))):
            box = QuietCombo()
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            box.setMinimumContentsLength(30)
            box.setToolTip(tr("The device's %s PDOs, each with what it gives for the profile and its "
                           "modes. Choosing one takes it at once (pins of objects that stay keep "
                           "their names); an open PDO is filled with what the profile needs.")
                           % (tr("output (RxPDO)") if direction == "rx" else tr("input (TxPDO)")))
            box.activated.connect(lambda _i, d=direction: self.pa_chosen(d))
            self.pa_boxes[direction] = box
            pa_form.addRow(text, box)
        pd.add(self.pa)
        # without the device's ESI file there are no PDOs to choose from: say so, where one looks
        self.pa_no_esi = QWidget()
        row = QHBoxLayout(self.pa_no_esi)
        row.setContentsMargins(0, 0, 0, 0)
        self.pa_no_esi_text = label(tr(NO_ESI_PDO_TEXT), "warnText", wrap=True)
        row.addWidget(self.pa_no_esi_text, 1)
        add = QPushButton(tr("Choose ESI files..."))
        add.clicked.connect(lambda: self.win.add_esi())
        row.addWidget(add, 0, Qt.AlignTop)
        self.pa_no_esi.hide()
        pd.add(self.pa_no_esi)
        self.pa_rows = []
        self.pd = table([tr(c) for c in self.PD_COLUMNS], self.PIN)
        self.pd_more = QCheckBox(tr("All columns"))
        self.pd_more.setToolTip(tr("Scale, Offset, Bit pins and Invert are shown when an entry uses "
                                "them; tick this to see them all, to set one"))
        self.pd_more.toggled.connect(self.pd_more_toggled)
        pd.add_head(self.pd_more)
        self.pd.itemChanged.connect(self.pd_edited)
        self.pd.cellDoubleClicked.connect(self.pd_double_clicked)
        pd.add(self.pd)
        self.pd_errors = pd.add(label("", "problemText", wrap=True))
        self.pd_warn = pd.add(label("", "warnText", wrap=True))
        self.pd_notes = pd.add(label("", "hint", wrap=True))
        self.pd_ways = QWidget()
        self.pd_ways_lay = QVBoxLayout(self.pd_ways)
        self.pd_ways_lay.setContentsMargins(0, 0, 0, 0)
        pd.add(self.pd_ways)
        self.pd_ways.hide()
        pd_buttons = QHBoxLayout()
        self.pd_add_object = QPushButton(tr("Add object..."))
        self.pd_add_object.setToolTip(tr("Map one more object in an open PDO (one the ESI file lets be mapped)"))
        self.pd_add_object.clicked.connect(self.add_pd_object)
        self.pd_remove = QPushButton(tr("Remove entry"))
        self.pd_remove.setToolTip(tr("Take the selected entry out of its PDO (not from a fixed PDO)"))
        self.pd_remove.clicked.connect(self.remove_pd_entry)
        self.pd_add_pdo = QPushButton(tr("Add PDO..."))
        self.pd_add_pdo.setToolTip(tr("Assign another of the device's PDOs, with its entries"))
        self.pd_add_pdo.clicked.connect(self.add_pd_pdo)
        self.pd_add_missing = QPushButton(casual_keeps("Add needed", "Add what is missing"))
        self.pd_add_missing.setToolTip(tr("Map the objects the mode set needs and the file lacks"))
        self.pd_add_missing.clicked.connect(self.add_pd_missing)
        for b in (self.pd_add_object, self.pd_remove, self.pd_add_pdo, self.pd_add_missing):
            pd_buttons.addWidget(b)
        pd_buttons.addStretch(1)
        pd.add(pd_buttons)
        self.pd_adds = []       # what the status line says is missing: [(index, "rx"/"tx")]
        lay.addWidget(expert_only(win, pd, lambda: not self.pd_errors.isHidden()
                                  or not self.pd_warn.isHidden()))

        # settings
        # one sentence, so that the card's line is not cut (" …"); how to add one is in the
        # Add button's and the Object column's tooltips
        st = self.settings_card = Card(N_("Settings"), tr("SDOs written at every start."))
        self.st = table([tr(c) for c in self.SET_COLUMNS], 1)
        self.st.horizontalHeaderItem(0).setToolTip(tr("Type an object such as 0x2000:01 (it completes); "
                                                      "name and type come from the dictionary."))
        self.st.itemChanged.connect(self.st_edited)
        self.st.setItemDelegateForColumn(0, ObjectDelegate(self.st, self.dictionary_lines))
        st.add(self.st)
        # an empty table says nothing: a line instead, until there is a setting
        self.st_empty = st.add(label(tr("No settings: the slave starts with the values it has. "
                                     "Most slaves need none."), "hint", wrap=True))
        self.st_problems = st.add(label(wrap=True))
        buttons = QHBoxLayout()
        add = QPushButton(tr("Add setting..."))
        add.setToolTip(tr("Choose from the objects the slave's dictionary (or its ESI file) lists"))
        add.clicked.connect(self.choose_settings)
        remove = QPushButton(tr("Remove setting"))
        remove.clicked.connect(self.remove_setting)
        self.read_now_button = QPushButton(tr("Read present values"))
        self.read_now_button.setToolTip(tr("Read each setting's object from the slave, to compare"))
        self.read_now_button.clicked.connect(self.read_present_values)
        self.hex_box = QCheckBox(tr("Values in hex"))
        self.hex_box.setToolTip(tr("Show the values (and what the slave has now) as 0x hex. A value "
                                "can be typed in either form: 255 or 0xFF"))
        self.hex_box.setChecked(self.win.hex_values)
        self.hex_box.toggled.connect(self.win.set_hex_values)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addWidget(self.read_now_button)
        self.init_button = QPushButton(casual_keeps("Add needed", "Add what the device needs"))
        self.init_button.setToolTip(tr("Add the settings the device's ESI file writes at start (its InitCmds) "
                                    "and, for a drive whose 0x6060 is not in the process data, its mode"))
        self.init_button.clicked.connect(self.add_device_needs)
        # two rows, so that the card is not what makes the page wider than the window
        buttons.addWidget(self.hex_box)
        buttons.addStretch(1)
        st.add(buttons)
        buttons = QHBoxLayout()
        buttons.addWidget(self.init_button)
        self.remember_setting_button = QPushButton(tr("Remember for the device type..."))
        self.remember_setting_button.setToolTip(
            tr("Keep the chosen setting in the local device file for this device type, with where it "
            "comes from, so the next one gets it and it can be shared (Device data...)"))
        self.remember_setting_button.clicked.connect(self.remember_setting)
        buttons.addWidget(self.remember_setting_button)
        buttons.addStretch(1)
        st.add(buttons)
        lay.addWidget(expert_only(win, st, lambda: not self.st_problems.isHidden()))

        # what the device's ESI file writes at start (init-cmds), apart from the user's settings
        ic = Card(N_("InitCmds"), tr("From the ESI file and user-added."))
        ic.setToolTip(tr("Ticked rows are written before the settings whenever the master configures "
                         "the slave. Tick a row that is not in the file to add it; untick one to leave it "
                         "out (it stays in the file, so that Update does not bring it back). The mode "
                         "follows the drive's mode; the cycle time is the servo period."))
        self.ic = table(["Use", tr("At"), tr("Object"), tr("Value"), tr("From"), "Status"], 5)
        self.ic.itemChanged.connect(self.init_cmd_toggled)
        ic.add(self.ic)
        row = QHBoxLayout()
        self.ic_add = QPushButton(tr("Add InitCmd..."))
        self.ic_add.setToolTip(tr("A user-added SDO written at a state change (PS or IP), before the "
                                  "settings, as the ESI file's InitCmds are. For an SDO at every start the "
                                  "Settings card is enough."))
        self.ic_add.clicked.connect(self.add_init_cmd)
        row.addWidget(self.ic_add)
        row.addStretch(1)
        ic.add(row)
        self.ic_card = ic
        lay.addWidget(ic)

        self.notes = Card(N_("About the proposal"))
        self.notes_text = self.notes.add(label(wrap=True))
        over = QHBoxLayout()
        over.addWidget(self.again)
        over.addStretch(1)
        self.notes.add(over)
        # what an expert looks at, at the end of the page: shown in the advanced view (no fold
        # of its own: one switch, the advanced view, shows more; the user, 2026-12-17)
        self.details = QWidget()
        dl = QVBoxLayout(self.details)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(16)
        for card in (ic, self.notes):
            dl.addWidget(card)
        lay.addWidget(expert_only(win, self.details))
        lay.addStretch(1)

    def device_data(self):
        from . import devicedataview
        if devicedataview.device(self.win, self.position) is None:
            self.win.status(tr("This slave has no vendor and product"))
            return None
        old = getattr(self.win, "device_dialog", None)
        if old is not None:
            # one at a time: the same slave's comes to the front, another's is replaced
            if old.isVisible() and old.position == self.position:
                old.raise_()
                old.activateWindow()
                return old
            old.close()
            old.deleteLater()
        dlg = self.win.device_dialog = devicedataview.DeviceDataDialog(self.win, self.position)
        dlg.show()
        return dlg

    def remember_setting(self):
        """The chosen setting, remembered for the device type (with its source)."""
        from . import devicedataview
        s = self.win.session.slave(self.position)
        rows = self.st.selectionModel().selectedRows() if self.st.selectionModel() else []
        sts = (s or {}).get("settings") or []
        if not rows or rows[0].row() >= len(sts):
            self.win.status(tr("Choose a setting first"))
            return None
        st = sts[rows[0].row()]
        value = {k: st[k] for k in ("type", "value", "name") if k in st}
        return devicedataview.remember(self.win, self, self.position, ("settings", config.obj(
            *config.parse_obj(st["object"]))), value, tr("Setting %s %s") % (st["object"], st.get("name", "")))

    # -- showing

    def show_slave(self, position):
        self.position = position
        self.loading = True
        try:
            self._show()
        finally:
            self.loading = False

    def _show(self):
        win, pos = self.win, self.position
        s = win.session.slave(pos)
        b = win.session.bus.get(pos)
        p = b.proposal if b else None
        self.title.setText(tr("Slave %d · %s") % (pos, (s or {}).get("device") or (p.name if p else "")))
        state = b.info.get("state", "?") if b else ""
        set_pill(self.state, state, state_kind(state, win.owner))
        set_pill(self.profile, (tr("Profile: %s") % tr(PROFILE_TEXT.get(s.get("profile"), s.get("profile"))))
                 if s else "", "blue")
        self.show_profile(s, p, b)
        self.where.setText("" if s and b else tr("not read from the bus") if s else
                           tr("not in the file: add it with Update the file from the bus"))
        self.name.setEnabled(s is not None)
        self.show_problems()

        ident = (s or {}).get("identity") or {}
        info = b.info if b else {}

        def hx(v):
            return "0x%08X" % v if isinstance(v, int) else (v or "-")
        self.fields["Vendor"].setText(hx(ident.get("vendor") or info.get("vendor_id")))
        self.fields["Product"].setText(hx(ident.get("product") or info.get("product_code")))
        self.fields["Revision"].setText(hx(ident.get("revision") or info.get("revision")))
        self.fields["Clock"].setText(tr(CLOCK_FIELD.get(info.get("dc_clock"), "DC" if info.get("dc") else
                                                        tr("no DC"))) if b else "-")
        bus_ident = ""
        try:
            want = (int(str(ident.get("vendor")), 16), int(str(ident.get("product")), 16),
                    int(str(ident.get("revision", "0")), 16))
        except ValueError:
            want = None
        if s and b and want != (info["vendor_id"], info["product_code"], info["revision"]):
            bus_ident = tr("On the bus: vendor 0x%08X, product 0x%08X, revision 0x%08X") % (
                info["vendor_id"] or 0, info["product_code"] or 0, info["revision"] or 0)
        self.bus_ident.setText(bus_ident)
        self.bus_ident.setVisible(bool(bus_ident))
        self.name.setText((s or {}).get("name", ""))

        # sources
        rows = source_rows(p, b)
        every = "\n".join(("✓ " if ok else "! " if ok is False else "– ") + t for ok, t in rows)
        for key, mark in self.source_marks.items():
            ok, t = source_mark(key, p, b, rows)
            set_pill(mark, ("✓ " if ok else "! " if ok is False else "– ") + key,
                     "green" if ok else "amber" if ok is False else "grey")
            mark.setToolTip(t + "\n\n" + every)
        self.esi_button.setVisible(bool(p) and not p.esi_path)

        editable = (self.cia402, self.pdo_set, self.used, self.dc_mode, self.pd, self.st,
                    self.pd_add_object, self.pd_remove, self.pd_add_pdo, self.pd_add_missing)
        for w in editable:
            w.setEnabled(s is not None)
        if s is None:
            self.again.setEnabled(False)
            for w in (self.assign, self.sync0_cycles, self.sync0_shift):
                w.setEnabled(False)
            self.dc_hint.setText("")
            self.dc_warn.hide()
            self.pd.setRowCount(0)
            self.st.setRowCount(0)
            self.notes.hide()
            self.homing_card.hide()
            self.serial_card.hide()
            self.eoe_card.hide()
            return

        is402 = s.get("profile") == "cia402"
        self.cia402.setVisible(is402)
        if is402:
            c = s.get("cia402") or {}
            i = self.mode.findData(c.get("mode"))
            self.mode.setCurrentIndex(max(i, 0))
            for m, cb in self.other_modes.items():
                cb.setChecked(m in (c.get("modes") or []))
            self.show_mode_choices(s)
            self.show_opmode_hint(c)
            self.zero_at_start.setChecked(bool(c.get("zero-at-start")))

        self.used.setChecked(s.get("unused") is not True)
        self.align_op_labels()
        self.pdo_set.clear()
        self.pdo_set.addItem(tr("PDO assignment: the ESI file's default") if p and p.pdo_sets
                             else tr("PDO assignment: the slave's own"), None)
        for name in (p.pdo_sets if p else []):
            self.pdo_set.addItem(tr("PDO assignment: ") + name, name)
        self.pdo_set.setCurrentIndex(max(self.pdo_set.findData(pdo_set_in_use(s, p)), 0))
        self.pdo_set.setVisible(bool(p and p.pdo_sets))
        self.again.setEnabled(b is not None and not win.busy)

        self.show_dc(s)
        self.show_device_notes(s)
        notes = list(p.notes) if p else []
        self.notes.setVisible(bool(notes))
        self.notes_text.setText("\n".join(notes))

        self.show_process_data(s)
        self.show_settings(s)
        self.show_homing(s)
        self.show_serial(s)
        self.show_eoe(s)

    def notes_toggled(self, on):
        self.device_notes.setVisible(on and not self.notes_button.isHidden())

    def show_device_notes(self, s):
        found = quirks.notes(s)
        # the button with notes, and for a drive without (to start them); the card while it is down
        self.notes_button.setVisible(bool(found) or (s or {}).get("profile") == "cia402")
        self.notes_button.setText(tr("Device notes") if found else tr("Device notes (none yet)"))
        self.notes_toggled(self.notes_button.isChecked())
        if not found:
            self.device_notes_text.setText(tr("<i>No notes on this device yet.</i>"))
            return
        parts = []
        for path, text in found:
            mine = not os.path.abspath(path).startswith(os.path.abspath(quirks.SHIPPED))
            head = (tr("Local (%s)") % html.escape(path)) if mine else tr("Came with the program")
            paras = "".join("<p>%s</p>" % html.escape(" ".join(x.split()))
                            for x in re.split(r"\n\s*\n", text) if x.strip())
            parts.append("<p><i>%s</i></p>%s" % (head, paras) if len(found) > 1 or mine else paras)
        self.device_notes_text.setText("".join(parts))

    # -- Ethernet over EtherCAT

    # key, label, example (shown in the empty field), tooltip
    EOE_FIELDS = (
        ("ip", N_("The slave's address"), "192.168.10.2/24",
         N_("The slave's IPv4 address with the prefix length (/24 is the mask 255.255.255.0)")),
        ("mask", N_("Subnet mask"), "255.255.255.0",
         N_("Instead of the prefix length in the slave's address: not both")),
        ("host-ip", N_("The computer's address"), "192.168.10.1",
         N_("This computer's own address in the slave's subnet. The master gives it to the "
         "slave's network device and brings the device up. Empty: the device is left down, "
         "left to configure by hand")),
        ("gateway", N_("Gateway"), "none", N_("An IPv4 address, sent to the slave")),
        ("dns", N_("DNS server"), "none", N_("An IPv4 address, sent to the slave")),
        ("hostname", N_("Host name"), "none", N_("At most 31 characters, sent to the slave")),
        ("mac", N_("MAC address"), N_("the slave's own"), N_("Such as 02:00:00:00:10:21")),
    )

    def show_eoe(self, s):
        b = self.win.session.bus.get(self.position)
        eoe = s.get("eoe")
        self.eoe_card.setVisible(eoe is not None or bool(b and getattr(b.proposal, "has_eoe", False)))
        if self.eoe_card.isHidden():
            return
        on = isinstance(eoe, dict)
        was, self.loading = self.loading, True
        self.eoe_on.setChecked(on)
        self.loading = was
        for key, box in self.eoe_fields.items():
            box.setText(str(eoe[key]) if on and key in eoe else "")
            box.setEnabled(on)
        # the mask is another way to write the prefix length: shown where the file has it
        mask = self.eoe_fields["mask"]
        show_mask = on and "mask" in eoe
        if show_mask != (self.eoe_form.indexOf(mask) >= 0):
            if show_mask:
                self.eoe_form.insertRow(1, self.eoe_mask_label, mask)
            else:
                self.eoe_form.takeRow(mask)     # a hidden row would leave a gap
            mask.setVisible(show_mask)
            self.eoe_mask_label.setVisible(show_mask)
        self.show_eoe_messages(s)

    def show_eoe_messages(self, s):
        eoe = s.get("eoe")
        errors, warnings, hint = [], [], ""
        if eoe is not None:
            errors = config.eoe_errors(eoe)
            cfg = self.win.session.cfg
            who = tr("slave %s (%s): ") % (s.get("position"), s.get("name"))
            networks = config.host_networks() if isinstance(eoe, dict) and "host-ip" in eoe else ()
            warnings = [t[len(who):] for t in config.eoe_warnings(cfg, networks) if t.startswith(who)]
            b = self.win.session.bus.get(self.position)
            if b is not None and not getattr(b.proposal, "has_eoe", True):
                warnings.append(tr("the slave's SII does not list the EoE mailbox protocol: the master "
                                "cannot set its IP address"))
        net = config.eoe_network(eoe) if isinstance(eoe, dict) and not errors else None
        if net is not None:
            device = config.eoe_device(s)
            lines = config.eoe_system_lines(s) if masterkind.is_kernel() else None
            if lines:
                hint = tr("%s gets its address from /etc/network/interfaces:") % device + "\n\n" + lines
            elif "host-ip" in eoe:
                hint = (tr("The computer reaches the slave through its own network device %s, which the "
                        "master sets up while LinuxCNC or a test runs. Try it then: ping %s, or "
                        "http://%s/ in a browser. Only this computer reaches the slave.")
                        % (device, net.ip, net.ip))
            else:
                hint = (tr("The slave gets its address, but the computer's network device %s is left "
                        "down: give the computer's address to reach the slave from here.") % device)
        self.eoe_hint.setText(hint)
        self.eoe_hint.setVisible(bool(hint))
        self.eoe_errors.setText("\n".join("Error: " + t for t in errors))
        self.eoe_errors.setVisible(bool(errors))
        self.eoe_warn.setText("\n".join("Warning: " + t for t in warnings))
        self.eoe_warn.setVisible(bool(warnings))

    def eoe_toggled(self, on):
        s = self.win.session.slave(self.position)
        if self.loading or s is None:
            return
        if on:
            s["eoe"] = self.eoe_kept.pop(self.position, None) or config.eoe_suggestion(
                self.win.session.cfg, s, config.host_networks())
        else:
            if isinstance(s.get("eoe"), dict):
                self.eoe_kept[self.position] = s["eoe"]
            s.pop("eoe", None)
        self.show_eoe(s)
        self.win.changed()

    def eoe_edited(self, key):
        s = self.win.session.slave(self.position)
        eoe = (s or {}).get("eoe")
        if self.loading or not isinstance(eoe, dict):
            return
        text = self.eoe_fields[key].text().strip()
        if text == str(eoe.get(key, "")):
            return
        if text:
            eoe[key] = text
        else:
            eoe.pop(key, None)
        self.show_eoe(s)
        self.win.changed()

    # -- serial channels

    SERIAL_COLUMNS = (N_("Channel"), N_("Port"), N_("Baud rate"), N_("Frame"), N_("Send continuous"), N_("RS485 (half duplex)"))

    def show_serial(self, s):
        chans = s.get("serial") or []
        self.serial_card.setVisible(bool(chans))
        while self.serial_grid.count():
            w = self.serial_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.serial_widgets = []
        if not chans:
            return
        for c, text in enumerate(self.SERIAL_COLUMNS):
            self.serial_grid.addWidget(label(tr(text), "hint"), 0, c)
        for k, ch in enumerate(chans):
            row = k + 1
            w = {}
            name = label("%s  (0x%s/0x%s)" % (ch.get("name"), str(ch.get("output-pdo", ""))[2:],
                                               str(ch.get("input-pdo", ""))[2:]))
            self.serial_grid.addWidget(name, row, 0)
            w["port"] = QLineEdit(str(ch.get("port", "")))
            w["port"].setFont(mono())
            w["port"].setToolTip(tr("The port's path: a program opens it like /dev/ttyUSB0. It is a link "
                                 "that the ecat component makes when it is loaded"))
            w["port"].editingFinished.connect(lambda k=k: self.serial_edited(k, "port"))
            self.serial_grid.addWidget(w["port"], row, 1)
            w["baud"] = QuietCombo()
            for b in sorted(config.SERIAL_BAUDS):
                w["baud"].addItem(str(b), b)
            w["baud"].setCurrentIndex(max(w["baud"].findData(ch.get("baud", 9600)), 0))
            w["baud"].setToolTip(tr("At start, until a program sets its own on the port. 300-1200 only on "
                                 "the EL6002/EL6022; 12000 and 14400 on the EL6001/EL6021 from "
                                 "firmware 07"))
            w["baud"].activated.connect(lambda *_, k=k: self.serial_edited(k, "baud"))
            self.serial_grid.addWidget(w["baud"], row, 2)
            w["frame"] = QuietCombo()
            for f in config.SERIAL_FRAMES:
                w["frame"].addItem(f, f)
            w["frame"].setCurrentIndex(max(w["frame"].findData(str(ch.get("frame", "8N1"))), 0))
            w["frame"].setToolTip(tr("Data bits, parity, stop bits: the device's. A program on the port "
                                  "cannot change parity and data bits (a pty does not pass them on); "
                                  "its stop bits are used"))
            w["frame"].activated.connect(lambda *_, k=k: self.serial_edited(k, "frame"))
            self.serial_grid.addWidget(w["frame"], row, 3)
            w["continuous"] = QCheckBox()
            w["continuous"].setChecked(bool(ch.get("send-continuous")))
            w["continuous"].setToolTip(tr("The terminal sends what the program wrote as a whole, without "
                                       "a pause (0x8000:04). For Modbus RTU above 38400 baud"))
            w["continuous"].toggled.connect(lambda *_, k=k: self.serial_edited(k, "continuous"))
            self.serial_grid.addWidget(w["continuous"], row, 4)
            index = self._serial_index(ch, k)
            w["half"] = QCheckBox()
            have_half = bool(self.win.session.object_name(self.position, index, 0x06))
            w["half"].setEnabled(have_half)
            w["half"].setChecked(any(self._is_obj(st, index, 0x06) and st.get("value") for st in
                                     s.get("settings") or []))
            w["half"].setToolTip(tr("0x%04X:06 \"Enable half duplex\" as a setting: for a two-wire RS485 "
                                 "bus") % index if have_half else
                                 tr("This terminal has no half duplex (or its dictionary is not read)"))
            w["half"].toggled.connect(lambda *_, k=k: self.serial_edited(k, "half"))
            self.serial_grid.addWidget(w["half"], row, 5)
            self.serial_widgets.append(w)
        self.show_serial_lines(s)

    @staticmethod
    def _serial_index(ch, k):
        try:
            return int(str(ch.get("settings-index", "0x%04X" % (0x8000 + 0x10 * k))), 16)
        except ValueError:
            return 0x8000 + 0x10 * k

    @staticmethod
    def _is_obj(st, index, sub):
        try:
            return config.parse_obj(st.get("object")) == (index, sub)
        except ValueError:
            return False

    def show_serial_lines(self, s):
        out = []
        chans = s.get("serial") or []
        for ch in chans:
            f = str(ch.get("frame", "8N1"))
            out.append(tr("%sLINK_TYPE=serial\nSERIAL_PORT=%s\nSERIAL_BAUD=%s\nSERIAL_BITS=%s\n"
                       "SERIAL_PARITY=%s\nSERIAL_STOP=%s")
                       % ("# %s.%s\n" % (s.get("name"), ch.get("name")) if len(chans) > 1 else "",
                          ch.get("port", ""), ch.get("baud", 9600), f[0],
                          {"N": "none", "E": "even", "O": "odd"}.get(f[1:2], "none"), f[2:3]))
        text = "\n\n".join(out)
        self.serial_lines.setPlainText(text)
        # as high as the lines: the block spacing is a little more than the font's
        self.serial_lines.setFixedHeight(int(self.serial_lines.fontMetrics().lineSpacing() * 1.25
                                             * (text.count("\n") + 1)) + 16)
        self.serial_hint.setText(tr("Several transactions on one port: give these in the first; the next "
                                 "ones take them over. The HAL check warns when mb2hal's frame "
                                 "differs from the one here."))

    def serial_edited(self, k, what):
        s = self.win.session.slave(self.position)
        chans = (s or {}).get("serial") or []
        if self.loading or k >= len(chans) or k >= len(self.serial_widgets):
            return
        ch, w = chans[k], self.serial_widgets[k]
        if what == "port":
            ch["port"] = w["port"].text().strip()
        elif what == "baud":
            ch["baud"] = w["baud"].currentData()
        elif what == "frame":
            ch["frame"] = w["frame"].currentData()
        elif what == "continuous":
            if w["continuous"].isChecked():
                ch["send-continuous"] = True
            else:
                ch.pop("send-continuous", None)
        elif what == "half":
            index = self._serial_index(ch, k)
            sts = [st for st in s.get("settings") or [] if not self._is_obj(st, index, 0x06)]
            if w["half"].isChecked():
                sts.append({"object": config.obj(index, 0x06), "type": "BOOL", "value": 1})
            s["settings"] = sts
            self.show_settings(s)
        self.show_serial_lines(s)
        self.win.changed()

    # -- distributed clocks

    def show_dc(self, s):
        """The Sync row: free run, the slave's DC modes, or DC mode with user settings
        (any AssignActivate); what the slave says about DC under it."""
        d = self.win.session.dc_info(self.position)
        dc = s.get("dc")
        self.dc_mode.clear()
        self.dc_mode.addItem(tr("Free run (no DC)"), DC_FREE)
        for m in (d.dc_modes() if d else []):
            self.dc_mode.addItem(tr("DC mode %s · %s") % (m.label(), m.source), m)
        self.dc_mode.addItem(tr("DC mode with user settings"), DC_OWN)
        self.dc_mode.setItemData(self.dc_mode.count() - 1,
                                 tr("Any AssignActivate, typed in the field"), Qt.ToolTipRole)
        if dc is None:
            i = 0
        else:
            assign = dcinfo.parse_assign(dc.get("assign-activate", ""))
            i = next((k for k in range(1, self.dc_mode.count() - 1)
                      if self.dc_mode.itemData(k).assign == assign), self.dc_mode.count() - 1)
        self.dc_mode.setCurrentIndex(i)
        dc = dc or {}
        self.assign.setText(str(dc.get("assign-activate", "")))
        self.sync0_cycles.setValue(int(dc.get("sync0-cycles") or 1))
        self.sync0_shift.setValue(int(dc.get("sync0-shift-ns") or 0))
        self.sync1_cycles.setValue(int(dc.get("sync1-cycles") or 0))
        self.sync1_shift.setValue(int(dc.get("sync1-shift-ns") or 0))
        self.enable_dc_fields()
        self.dc_hint.setText(tr("Distributed clocks, as the slave describes them: ") +
                             "; ".join(d.lines()) if d else
                             tr("Read the bus to see which DC modes the slave has."))
        # where the DC modes come from: for the one who asks, as the mode list's tooltip
        self.dc_mode.setToolTip(self.dc_mode_tip + "\n\n" + self.dc_hint.text())
        self.show_dc_warnings(s)

    def enable_dc_fields(self):
        choice = self.dc_mode.currentData()
        on = self.dc_mode.isEnabled()
        self.assign.setEnabled(on and choice == DC_OWN)
        for w in (self.sync0_cycles, self.sync0_shift, self.sync1_cycles, self.sync1_shift):
            w.setEnabled(on and choice != DC_FREE)
        # the SYNC1 fields where SYNC1 is on (AssignActivate 0x0400) or the file has a cycle
        assign = dcinfo.parse_assign(self.assign.text()) or 0
        self.sync1_row.setVisible(choice != DC_FREE and bool(assign & 0x0400 or self.sync1_cycles.value()))

    def dc_cycle_text(self, s):
        """The SYNC0 cycle this slave gets (the servo period times its factor), and what was
        measured on this kind of device at servo periods that were tried ("" for none)."""
        period = self.win.session.period
        shown = period or 1000000          # as the title bar: 1 ms until an INI file or a typed period
        how = "" if period else tr(" (the default: no INI file chosen, none typed on the Master page)")
        dc = s.get("dc")
        out = []
        if dc is not None and dcinfo.parse_assign(dc.get("assign-activate", "")):
            n = int(dc.get("sync0-cycles") or 1)
            out.append(tr("SYNC0 every %s: the servo period %s%s times cycle %d.")
                       % (_us_text(shown * n), _us_text(shown), how, n))
        else:
            out.append(tr("Servo period %s%s; this slave runs without SYNC0.") % (_us_text(shown), how))
        m = measured.line(s, period) if period else ""
        if m:
            out.append(m + ".")
        return "\n".join(out)

    def show_dc_warnings(self, s):
        self.dc_cycle.setText(self.dc_cycle_text(s))
        found = dcinfo.problems(s, self.win.session.dc_info(self.position), self.win.session.period)
        if s.get("dc"):
            found = found + measured.problems(s, self.win.session.period)
        self.dc_warn.setText("\n".join((tr("Warning: ") if lv == "warning" else tr("Note: ")) + t
                                        for lv, t in found))
        self.dc_warn.setVisible(bool(found))

    def dc_mode_chosen(self, *_):
        if self.loading:
            return
        m = self.dc_mode.currentData()
        if isinstance(m, dcinfo.Mode):
            self.assign.setText("0x%04X" % m.assign)
            self.loading = True
            self.sync0_cycles.setValue(max(int(m.sync0_factor or 1), 1))
            on = bool(m.assign & 0x0400)      # SYNC1 is on: the mode's cycle, else none
            self.sync1_cycles.setValue(int(m.sync1_cycles or 0) if on else 0)
            self.sync1_shift.setValue(int(m.sync1_shift or 0) if on else 0)
            self.loading = False
        elif m == DC_OWN and not self.assign.text().strip():
            self.assign.setFocus()
        self.general_edited()

    OPMODE_NUMBER = {"pp": 1, "pv": 3, "csp": 8, "csv": 9}

    def show_opmode_hint(self, c):
        """What opmode-cmd takes, for the modes chosen (the same numbers as the profile)."""
        others = [m for m in (c.get("modes") or []) if m in self.OPMODE_NUMBER]
        # an empty row would leave a gap in the card
        self.opmode_hint.setVisible(bool(others))
        if not others:
            self.opmode_hint.setText("")
            return
        nums = [tr("0 = %s (the mode above)") % (c.get("mode") or "").upper()]
        nums += ["%d = %s" % (self.OPMODE_NUMBER[m], m.upper()) for m in others]
        self.opmode_hint.setText(tr("The drive gets the pin opmode-cmd: %s. Try it at the machine "
                                 "first: it is not yet tried on a drive.") % ", ".join(nums))

    HOME_DEFAULTS = {"fast": 3000, "slow": 1000, "accel": 5000, "offset": 0}

    def home_axis_number(self):
        return max(self.home_axis.currentIndex(), 0)

    def show_homing(self, s):
        c = (s or {}).get("cia402") or {}
        shown = bool(s) and s.get("profile") == "cia402" and ("hm" in (c.get("modes") or [])
                                                           or bool(s.get("homing")))
        self.homing_card.setVisible(shown)
        if not shown:
            return
        names = config.axes(s)
        if self.home_axis.count() != len(names):
            self.home_axis.clear()
            self.home_axis.addItems(names)
        self.home_axis.setVisible(len(names) > 1)
        self.home_hform.labelForField(self.home_axis).setVisible(len(names) > 1)
        axis = self.home_axis_number()
        b = self.win.session.bus.get(self.position)
        coe = b.coe.entries if b and b.coe else {}
        base = 0x60E3 + axis * config.AXIS_OFFSET
        read = (lambda i, sub, t: tool.upload(self.position, i, sub, t)) if (base, 0) in coe \
            else (lambda i, sub, t: None)
        try:
            nums, where = homing.supported(s, axis, read)
        except tool.ToolError:
            nums, where = None, None
        chosen = homing.choice(s, axis)
        self.loading = True
        self.home_method.clear()
        self.home_method.addItem(tr("Not set here (the drive's own 0x6098, or a setting on the Settings card)"), None)
        for m, ok in homing.choices(s, axis, read):
            text = "%d  %s" % (m.number, tr(m.text))
            # the drive's own list (0x60E3) is its description: a rule
            if ok is False:
                text += tr("  (the drive does not support it)")
            self.home_method.addItem(text, m.number)
            if ok is False:
                self.home_method.model().item(self.home_method.count() - 1).setEnabled(False)
        i = self.home_method.findData(chosen["method"]) if chosen else 0
        self.home_method.setCurrentIndex(max(i, 0))
        for key, box in self.home_fields.items():
            box.setValue(int((chosen or {}).get(key, self.HOME_DEFAULTS[key]) or 0))
        self.home_again.setChecked(bool(chosen) and bool(chosen.get("enable-again")))
        self.home_again.setVisible(bool(chosen))
        self.show_home_way(s, chosen)
        self.loading = False
        self.home_support = (nums, where)
        self.show_homing_text(s, chosen, nums, where)
        if self.bringup_goal.currentData() != self.bringup_goal.itemData(0):
            self.show_bringup()

    def show_homing_text(self, s, chosen, nums, where):
        parts = []
        if chosen:
            m = homing.method(chosen["method"], s)
            parts.append(tr(m.text) + ".")
            parts.append((tr("The axis does not move.") if not m.moves else
                          tr("The axis MOVES. ") + (tr("Needs: %s.") % ", ".join(tr(x) for x in m.needs) if m.needs else "")))
            used = homing.parameters(chosen["method"], s)
        else:
            used = []
        parts.append(tr("Supported methods: %s.") % (
            tr("%s (from the %s)") % (", ".join(map(str, nums)), where)
            if nums else tr("not known for this drive, every method of the standard is offered")))
        self.home_text.setText(" ".join(parts))
        names = config.axes(s)
        drive = names[self.home_axis_number()] if self.home_axis_number() < len(names) else s.get("name")
        gantry = homing.gantry_text(self.win.session.cfg, drive, self.win.session.ini_path) if chosen else ""
        self.home_gantry_text.setText(gantry)
        self.home_gantry_text.setVisible(bool(gantry))
        need = switches.needed(s, self.home_axis_number())
        self.home_switch_text.setText(switches.guide(need) if need else "")
        self.home_switch_text.setVisible(bool(need))
        lines = homing.ini_help(self.win.session.cfg, s, self.home_axis_number())
        hal = homing.hal_help(self.win.session.cfg, s, self.home_axis_number(),
                              self.win.session.ini_path)
        self.home_hal.setPlainText("\n".join(t for t, _ in hal) if hal else "")
        self.home_hal.setFixedHeight(self.home_hal.fontMetrics().lineSpacing()
                                     * (len(hal or ()) + 2) + 16)
        self.home_ini.setPlainText("\n".join(t for t, _ in lines) if lines else "")
        self.home_ini.setFixedHeight(self.home_ini.fontMetrics().lineSpacing()
                                     * (len(lines or ()) + 2) + 16)
        self.home_ini_title.setVisible(bool(lines))
        self.home_ini_toggled()
        # which object each field writes, and how (a setting, or mapped in the PDOs)
        axis = self.home_axis_number()
        mapped = set()
        for d in (s.get("process-data") or {}).values():
            for pdo in d or []:
                for e in pdo.get("entries") or []:
                    try:
                        mapped.add(config.parse_obj(e.get("object")))
                    except ValueError:
                        pass

        def where(index, sub):
            index += axis * config.AXIS_OFFSET
            return "%s 0x%04X:%02X" % ("PDO" if (index, sub) in mapped else "SDO", index, sub)
        self.home_hform.labelForField(self.home_method).setText(
            view_text(self.win, tr("Method (%s)") % where(0x6098, 0)))
        for key, i, sub, _t, text in homing.PARAMS:
            text = tr(text)
            box = self.home_fields[key]
            self.home_hform.labelForField(box).setText(
                view_text(self.win, "%s%s (%s)" % (text[0].upper(), text[1:], where(i, sub))))
            self.home_hform.labelForField(box).setVisible(key in used)
            box.setVisible(key in used)

    def home_ini_toggled(self, *_):
        shown = not self.home_ini_title.isHidden() and self.home_ini_title.isChecked()
        for w in (self.home_ini, self.home_copy, self.home_hal, self.home_hal_copy):
            w.setVisible(shown)

    def homing_follows_hm(self, s, had, has):
        """Homing by the drive's own method ticked off: the homing choice and
        the settings it wrote go too (they are written to the drive at every
        start, and some, such as the ECT60's 0x2022 for torque homing, are
        not meant for other use), kept to come back if it is ticked again in
        this window."""
        n = max(len(config.axes(s)), 1)
        stash = getattr(self, "homing_stash", None)
        if stash is None:
            stash = self.homing_stash = {}
        if had and not has:
            chosen = [homing.choice(s, a) for a in range(n)]
            if any(chosen):
                stash[self.position] = chosen
                for a in range(n):
                    homing.apply(s, a, None)
                self.show_settings(s)
                self.win.status(tr("Homing by the drive is off: the homing choice (method %s) and its "
                                "settings are taken out; they come back if it is ticked again")
                                % ", ".join(str(ch["method"]) for ch in chosen if ch))
        elif has and not had and stash.get(self.position) and not any(
                homing.choice(s, a) for a in range(n)):
            for a, ch in enumerate(stash.pop(self.position)):
                if ch and a < n:
                    homing.apply(s, a, ch)
            self.show_settings(s)
            self.win.status(tr("Homing by the drive is on again, with the choice it had"))

    def home_joint(self, s):
        """The joint number the homing card's axis is connected to, or None."""
        names = config.axes(s)
        axis = self.home_axis_number()
        drive = names[axis] if axis < len(names) else (s or {}).get("name")
        return next((j.get("joint") for j in integrate.joints(self.win.session.cfg)
                     if j.get("slave") == drive), None)

    OP_GAP = 8      # between a row's name and its field, in the Operation and synchronization card

    def align_op_labels(self):
        """The names of the Operation and synchronization card's rows (Profile, the drive's rows, Used
        by LinuxCNC, Sync) as one column, so that their fields and boxes line up."""
        labels = list(self.op_labels)
        for i in range(self.cform.rowCount()):
            item = self.cform.itemAt(i, QFormLayout.LabelRole)
            if item is not None and item.widget() is not None:
                labels.append(item.widget())
        for w in labels:
            w.setMinimumWidth(0)
        width = max(w.sizeHint().width() for w in labels)
        for w in labels:
            w.setMinimumWidth(width)

    def show_home_way(self, s, chosen):
        """The "Started by" row, whenever a method is chosen: a choice for a joint
        when LinuxCNC has cia402_homecomp (or the joint already uses it); else
        cia402_homecomp stays in the list, greyed, with the reason as its tooltip
        (the user, 2026-12-02: a hidden row could not be found)."""
        joint = self.home_joint(s)
        way = integrate.joint_homing(self.win.session.cfg, joint) if joint is not None else "index"
        if joint is None:
            why = (tr("cia402_homecomp is chosen per joint: give this drive a joint first "
                   "(LinuxCNC tab, Joints card)."))
        elif way != "homecomp" and not lcnc_env.has_module(integrate.HOMECOMP):
            why = (tr("This LinuxCNC has no cia402_homecomp (%s not found): it comes with "
                   "linuxcnc-ethercat's homing module, not with LinuxCNC itself.")
                   % os.path.join(lcnc_env.module_dir(), integrate.HOMECOMP + ".so"))
        else:
            why = ""
        shown = bool(chosen)
        self.home_way.setCurrentIndex(max(self.home_way.findData(way), 0))
        i = self.home_way.findData("homecomp")
        self.home_way.model().item(i).setEnabled(not why)
        self.home_way.setItemData(i, why or None, Qt.ToolTipRole)
        self.home_way.setVisible(shown)
        self.home_hform.labelForField(self.home_way).setVisible(shown)

    def home_way_edited(self, *_):
        if self.loading:
            return
        s = self.win.session.slave(self.position)
        joint = self.home_joint(s)
        if s is None or joint is None:
            return
        integrate.set_joint_homing(self.win.session.cfg, joint, self.home_way.currentData())
        self.show_homing_text(s, homing.choice(s, self.home_axis_number()), *self.home_support)
        self.win.changed()

    def homing_edited(self, *_):
        if self.loading:
            return
        s = self.win.session.slave(self.position)
        if s is None:
            return
        axis = self.home_axis_number()
        number = self.home_method.currentData()
        before = homing.choice(s, axis)
        if number != (before or {}).get("method"):
            # another method: the box starts off (the drive's manual and notes say whether
            # it needs enabling again after it)
            self.loading = True
            self.home_again.setChecked(False)
            self.loading = False
        self.home_again.setVisible(number is not None)
        chosen = None
        if number is not None:
            chosen = {"method": number}
            for key in homing.parameters(number, s):
                chosen[key] = self.home_fields[key].value()
            chosen["enable-again"] = self.home_again.isChecked()
        homing.apply(s, axis, chosen)
        self.show_settings(s)
        # the "Started by" row follows the method at once (it is there only with one)
        self.show_home_way(s, chosen)
        self.show_homing_text(s, chosen, *self.home_support)
        self.win.changed()

    def show_process_data(self, s):
        self.loading = True
        self.pd.setRowCount(0)
        self.pd_rows = []
        b = self.win.session.bus.get(self.position)
        self.pd_names = {(e.index, e.subindex): e.name for c in (b.proposal.pdos if b else [])
                         for e in c.entries}
        pd = s.get("process-data") or {}
        for direction in ("outputs", "inputs"):
            for pi, pdo in enumerate(pd.get(direction) or []):
                for ei, e in enumerate(pdo.get("entries") or []):
                    self._pd_row(s, direction, pdo, pi, e, ei)
        self.fit_pd_columns()
        self.loading = False
        self.show_pd_status(s)

    PROFILE_TIP = (N_("How ecat runs the slave. CiA 402: a drive, with the profile's enable, fault "
                   "handling and modes. Modular device: I/O terminals, with encoder and serial "
                   "channels. Generic: every entry a pin. Changing it proposes the slave's PDOs again "
                   "for the profile (asks first; name and settings are kept)."))

    def show_profile(self, s, p, b):
        """The profile choice: the one recognised (CoE 0x1000 or the ESI file), the one in
        the file, and generic, which is always there."""
        self.profile_box.blockSignals(True)
        self.profile_box.clear()
        if s is None:
            self.profile_box.setEnabled(False)
            self.profile_hint.setText("")
            self.profile_box.blockSignals(False)
            return
        dev = self.win.session.esi_device(self.position)
        recognised = {402: "cia402", 5001: "mdp"}.get(getattr(p, "recognised", None)) or \
            {402: "cia402", 5001: "mdp"}.get(getattr(dev, "profile", None))
        names = [n for n in ("cia402", "mdp", "generic")
                 if n == "generic" or n == recognised or n == s.get("profile")]
        for n in names:
            self.profile_box.addItem(tr(PROFILE_TEXT[n]) + (tr("  (recognised)") if n == recognised else ""), n)
        self.profile_box.setCurrentIndex(max(self.profile_box.findData(s.get("profile")), 0))
        self.profile_box.setEnabled(b is not None and not self.win.busy)
        self.profile_box.setToolTip(tr(self.PROFILE_TIP) if b is not None else
                                    tr("Read the bus to change the profile: the slave's PDOs are proposed again"))
        hint = ""
        if recognised:
            # the object only in the advanced view
            where = (tr("the slave's 0x1000") if self.win.expert else tr("the slave")) \
                if p is not None and p.profile_source == "CoE 0x1000" else tr("its ESI file")
            hint = tr("recognised as %s from %s") % (tr(PROFILE_TEXT[recognised]), where)
            if s.get("profile") != recognised:
                hint += tr("; %s chosen") % tr(PROFILE_TEXT.get(s.get("profile"), s.get("profile")))
        self.profile_hint.setText(hint)
        self.profile_hint.setVisible(bool(self.profile_hint.text()))
        self.profile_box.blockSignals(False)

    def profile_chosen(self, _index):
        s = self.win.session.slave(self.position)
        new = self.profile_box.currentData()
        if s is None or new == s.get("profile"):
            return
        if not self.win.change_profile(self.position, new):
            # cancelled: the box back to the profile in use
            self.profile_box.setCurrentIndex(max(self.profile_box.findData(s.get("profile")), 0))

    # the abbreviation first: CSP, CSV, PV and PP are what a reader recognises
    MODE_TEXTS = {"csp": N_("CSP - Cyclic synchronous position"),
                  "csv": N_("CSV - Cyclic synchronous velocity"),
                  "pv": N_("PV - Profile velocity, a spindle or conveyor"),
                  "pp": N_("PP - Profile position, positioning that is not a joint")}

    def mode_judgement(self, s):
        """{mode: (selectable, mark, why)} for the drive: whether it reports the mode in 0x6502
        (the slave's, else its ESI file's) and whether the device's PDOs can give it (each mode
        on its own, from the ESI file). Empty where nothing is known."""
        b = self.win.session.bus.get(self.position)
        p = b.proposal if b else None
        dev = self.win.session.esi_device(self.position)
        supported = None
        if p and p.drive_modes:
            supported = sum(1 << bit for bit, n in propose.CIA402_MODE_BITS.items() if n in p.drive_modes)
        elif dev is not None and dev.drive_modes is not None:
            supported = dev.drive_modes
        bits = {n.lower(): bit for bit, n in propose.CIA402_MODE_BITS.items()}
        out = {}
        for m in list(self.MODE_TEXTS) + ["hm"]:
            if supported is not None and not supported & (1 << bits[m]):
                out[m] = (False, tr("not reported by the drive"),
                          tr("The drive does not report %s in 0x6502 (supported drive modes)") % m.upper())
        c = s.get("cia402") or {}
        if dev is not None:
            _whole, each = pdoreq.cia402_verdicts(dev, c.get("mode") or "csp", [],
                                                  len(c.get("axes") or [1]), supported)
            for m, v in each.items():
                if m in out:
                    continue
                if v.status == pdoreq.IMPOSSIBLE:
                    out[m] = (True, tr("the PDOs cannot give it"), "; ".join(v.problems))
                elif v.status == pdoreq.BUILD:
                    out[m] = (True, tr("own PDO mapping"), tr("The device's ready PDOs lack what %s needs: "
                              "the open PDOs are filled with it") % m.upper())
        return out

    def show_mode_choices(self, s):
        """The marks in the mode box and the other modes' boxes: what the drive reports and
        what the device's PDOs can give, in the choices themselves."""
        c = s.get("cia402") or {}
        marks = self.mode_judgement(s)
        model = self.mode.model()
        for n in range(self.mode.count()):
            m = self.mode.itemData(n)
            ok, mark, why = marks.get(m, (True, "", ""))
            self.mode.setItemText(n, tr(self.MODE_TEXTS[m]) + (" (%s)" % mark if mark else ""))
            self.mode.setItemData(n, why or None, Qt.ToolTipRole)
            model.item(n).setEnabled(ok or m == c.get("mode"))
        for m, cb in self.other_modes.items():
            ok, mark, why = marks.get(m, (True, "", ""))
            base = tr("Homing by the drive's own method") if m == "hm" else m.upper()
            cb.setText(base + (" (%s)" % mark if mark else ""))
            cb.setToolTip(why or self.OTHER_MODE_TIPS.get(m, ""))
            cb.setEnabled(m != c.get("mode") and (ok or cb.isChecked()))

    def show_assignment(self, s):
        """The PDO choice per direction: every PDO of the device, the file's chosen."""
        dev = self.win.session.esi_device(self.position)
        own = self.win.session.own_mapping(self.position)
        own_row = pdoreq.own_row(s, dev, own)
        shown = (dev is not None and bool(dev.pdos)) or own_row is not None
        self.pa.setVisible(shown)
        self.pa_no_esi.setVisible(dev is None)
        self.pa_rows = pdoreq.assignment_rows(s, dev) if shown else []
        bus = self.win.session.bus.get(self.position) is not None
        mine = s.get("configure-pdos", True) is False     # way A: the slave's own mapping
        for direction, box in self.pa_boxes.items():
            rows = [r for r in self.pa_rows if r.direction == direction]
            in_file = [r for r in rows if r.in_file] if not mine else []
            box.blockSignals(True)
            box.clear()
            if mine:
                # chosen: shown first, as what the file has
                if own_row is not None:
                    self._add_own(box, own_row)
                else:
                    box.addItem(tr("Not advised: the slave's own (not written; read the bus to see what it has)"),
                                None)
                    box.setItemData(0, QBrush(GREY), Qt.ForegroundRole)
            if not mine and len(in_file) != 1:
                # several PDOs of the direction in the file (or none): kept as they are
                box.addItem(" + ".join("0x%04X" % r.index for r in in_file) + tr(" (as in the file)")
                            if in_file else "none", None)
            for r in rows:
                box.addItem("0x%04X  %s: %s" % (r.index, r.name, r.text), r.index)
                n = box.count() - 1
                box.setItemData(n, QBrush({"ok": GREEN, "warning": AMBER}.get(r.level, GREY)),
                                Qt.ForegroundRole)
                box.setItemData(n, "%s%s%s" % (
                    r.text, tr("\nIn the ESI file's default assignment") if r.default else "",
                    tr("\nCannot be used with ") + ", ".join("0x%04X" % i for i in r.excludes)
                    if r.excludes else ""), Qt.ToolTipRole)
            if own_row is not None and not mine:
                self._add_own(box, own_row)        # last: not advised
            if mine:
                current = 0
                level = "discouraged"
            else:
                current = max(box.findData(in_file[0].index) if len(in_file) == 1 else
                              box.findData(None), 0)
                level = next((r.level for r in rows if len(in_file) == 1 and r is in_file[0]), "info")
            box.setCurrentIndex(current)
            pal = box.palette()
            pal.setColor(QPalette.ButtonText, {"ok": GREEN, "warning": AMBER, "discouraged": GREY}.get(level, GREY)
                         if level != "info" else self.palette().color(QPalette.ButtonText))
            box.setPalette(pal)
            box.setEnabled(bus and not self.win.busy and box.count() > 1)
            box.blockSignals(False)

    @staticmethod
    def _add_own(box, own_row):
        """The slave's own mapping as a choice of a PDO box: last, grey, "Not advised", with why."""
        _level, text = own_row
        box.addItem(text[0].upper() + text[1:], "own")
        n = box.count() - 1
        box.setItemData(n, QBrush(GREY), Qt.ForegroundRole)
        box.setItemData(n, tr("Take the PDOs the slave has now and write none (configure-pdos: false). ")
                        + text + "\n\n" + tr(pdoreq.OWN_ADVICE), Qt.ToolTipRole)

    def pa_chosen(self, direction):
        """A PDO chosen for one direction: taken at once, the other direction as it is."""
        box = self.pa_boxes[direction]
        index = box.currentData()
        s = self.win.session.slave(self.position)
        if index is None:
            return
        if index == "own":
            if s is not None and s.get("configure-pdos", True) is not False:
                ask = QMessageBox.question(
                    self, tr("The slave's own PDO mapping"),
                    tr(pdoreq.OWN_ADVICE) + tr("\n\nUse the slave's own mapping anyway?"),
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ask == QMessageBox.Yes:
                    self.win.use_own_pdos(self.position)
                else:
                    self.show_assignment(s)     # the box back to what the file has
            return
        keep = [r.index for r in self.pa_rows if r.in_file and r.direction != direction]
        if s is not None and s.get("configure-pdos", True) is False:
            # from the slave's own to a PDO of the device: the other direction's default
            keep = [r.index for r in self.pa_rows if r.direction != direction and r.default]
        if [r.index for r in self.pa_rows if r.in_file and r.direction == direction] == [index]:
            return
        self.win.assign_pdos(self.position, sorted(keep + [index]))

    def show_ways(self, s):
        """The ways to get what the profile and its choices need, the recommended first."""
        while self.pd_ways_lay.count():
            it = self.pd_ways_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                while it.layout().count():
                    w = it.layout().takeAt(0).widget()
                    if w:
                        w.deleteLater()
        dev = self.win.session.esi_device(self.position)
        ways = pdoreq.ways_for(s, dev) if s.get("configure-pdos", True) is not False else []
        ready = [w for w in ways if w.kind == pdoreq.READY][:3]
        build = [w for w in ways if w.kind == pdoreq.BUILD][:1]
        ways = ready + build
        self.pd_ways.setVisible(bool(ways))
        if not ways:
            return
        self.pd_ways_lay.addWidget(label(tr("Ways to get this (choose one: the PDOs are proposed again "
                                         "with it, the rest of the slave's entry stays):"), "hint", wrap=True))
        bus = self.win.session.bus.get(self.position) is not None
        for n, w in enumerate(ways):
            row = QHBoxLayout()
            text = "%s%s: %s" % (tr("Recommended: ") if n == 0 else "", w.title, w.why)
            row.addWidget(label(text, wrap=True), 1)
            use = QPushButton(tr("Use this"))
            use.setEnabled(bus and not self.win.busy)
            use.setToolTip(tr("Reads the slave and takes this PDO mapping") if bus else
                           tr("Read the bus first: the slave is read for this"))
            use.clicked.connect(lambda _c=False, way=w: self.win.apply_way(self.position, way.title, way.set_name))
            row.addWidget(use)
            self.pd_ways_lay.addLayout(row)

    def show_pd_status(self, s):
        """The lines under the PDOs: what the mode set lacks, and what the ESI file says
        about the PDOs in the file."""
        errors, warns, notes = [], [], []
        self.pd_adds = []
        if s.get("profile") == "cia402":
            c = s.get("cia402") or {}
            have = set()
            for d in (s.get("process-data") or {}).values():
                for p in d or []:
                    for e in p.get("entries") or []:
                        try:
                            have.add(config.parse_obj(e.get("object")))
                        except ValueError:
                            pass        # config.check names it
            for st in pdoreq.cia402_status(c.get("mode"), [m for m in c.get("modes") or []
                                                           if m != c.get("mode")],
                                           len(c.get("axes") or [1]), have,
                                           mode_settings=pdoreq.mode_settings(s),
                                           esi_mode=pdoreq.initcmd_mode(
                                               self.win.session.esi_device(self.position))):
                (errors if st.level == "error" else warns if st.level == "warn" else notes).append(st.text)
                self.pd_adds += st.add if st.level == "error" or any(d == "setting" for _i, d in st.add) else []
        for level, text in self.win.session.pdo_problems(self.position):
            text = text.split("): ", 1)[-1]     # without "slave N (name): "
            if text in errors + warns + notes:
                continue
            {"error": errors, "warning": warns}.get(level, notes).append(text)
        for box, lines in ((self.pd_errors, errors), (self.pd_warn, warns), (self.pd_notes, notes)):
            box.setText("\n".join(lines))
            box.setVisible(bool(lines))
        self.pd_add_missing.setVisible(bool(self.pd_adds))
        # what it adds is what the mode set needs and the PDOs lack (an error): blue
        set_primary(self.pd_add_missing, bool(self.pd_adds))
        self.expert_note.update_note()
        self.show_ways(s)
        self.show_assignment(s)
        self.show_init_button(s)
        self.show_init_cmds(s)

    def _pd_edit(self, action):
        """Run an edit of the slave's process data; show the reason when it is refused."""
        s = self.win.session.slave(self.position)
        if s is None:
            return
        try:
            done = action(s, self.win.session.esi_device(self.position),
                          self.win.session.dictionary(self.position))
        except pdoedit.EditError as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        if done is None:
            return
        if self.win.session.esi_device(self.position) is None:
            done += tr(" (no ESI file: whether the device takes this mapping is not known)")
        self.win.changed()
        self.show_process_data(s)
        self.win.status(done)

    def add_pd_object(self):
        def action(s, dev, d):
            found = pdoedit.candidates(s, dev, d)
            if not found:
                text, ok = QInputDialog.getText(self, TITLE, tr("Object to map (such as 0x60F4):"))
                if not ok or not text.strip():
                    return None
                try:
                    index = int(text.strip(), 16)
                except ValueError:
                    raise pdoedit.EditError(tr("%s is not an object number") % text)
                direction = None
            else:
                names = ["0x%04X  %s  (%s)" % (i, n or "?", {"rx": "output", "tx": "input"}.get(w, "output or input"))
                         for i, _sub, n, w in found]
                text, ok = QInputDialog.getItem(self, TITLE, tr("Object to map:"), names, 0, False)
                if not ok:
                    return None
                index, _sub, _n, way = found[names.index(text)]
                direction = None
                if way == "rt":
                    kind, ok = QInputDialog.getItem(self, TITLE, tr("As:"), ["output (RX)", "input (TX)"], 0, False)
                    if not ok:
                        return None
                    direction = "rx" if kind.startswith("output") else "tx"
            e = pdoedit.add_object(s, dev, d, index, 0, direction)
            return tr("Mapped %s") % e["object"]
        self._pd_edit(action)

    def remove_pd_entry(self):
        row = self.pd.currentRow()
        if row < 0 or row >= len(self.pd_rows):
            self.win.status(tr("Select the entry to remove"))
            return

        def action(s, dev, _d):
            direction, pi, ei = self.pd_rows[row]
            gone = pdoedit.remove_entry(s, dev, direction, pi, ei)
            return tr("Removed %s") % gone.get("object")
        self._pd_edit(action)

    def add_pd_pdo(self):
        def action(s, dev, _d):
            found = pdoedit.addable_pdos(s, dev)
            if not found:
                raise pdoedit.EditError(tr("no other PDO can be added: the device's ESI file lists none "
                                        "that is free of the PDOs in use, or it is not known"))
            names = ["0x%04X  %s  (%s, %d entries)" % (p.index, p.name, "output" if p.direction == "rx"
                                                       else "input", len(p.entries)) for p in found]
            text, ok = QInputDialog.getItem(self, TITLE, tr("PDO to add:"), names, 0, False)
            if not ok:
                return None
            pdoedit.add_pdo(s, dev, found[names.index(text)].index)
            return tr("Added PDO 0x%04X") % found[names.index(text)].index
        self._pd_edit(action)

    def add_pd_missing(self):
        adds = list(self.pd_adds)

        def action(s, dev, d):
            added, failed = pdoedit.add_missing(s, dev, d, adds)
            if failed:
                QMessageBox.warning(self, TITLE, tr("Could not add all:\n\n") + "\n\n".join(failed))
            return tr("Added %s") % (", ".join(e["object"] for e in added) or "nothing")
        self._pd_edit(action)

    def fit_pd_columns(self):
        """The columns that few entries use are shown where one does (or when asked
        for): a narrow window shows the rest of the row."""
        for c in (self.SCALE, self.OFFSET, self.SPLIT, self.INVERT):
            used = any(self.pd.item(r, c) is not None and self.pd.item(r, c).text()
                       for r in range(self.pd.rowCount()))
            self.pd.setColumnHidden(c, not (used or self.pd_more.isChecked()))
        fit_columns(self.pd, stretch=self.PIN, wide=(self.SPLIT,))
        fit_table(self.pd)

    def pd_more_toggled(self, _on):
        s = self.win.session.slave(self.position)
        if s is not None and not self.loading:
            self.show_process_data(s)

    @staticmethod
    def _use(e):
        return e.get("use") or ("split" if "split" in e else "pin" if "pin" in e else "-")

    def _pd_row(self, s, direction, pdo, pi, e, ei):
        r = self.pd.rowCount()
        self.pd.insertRow(r)
        self.pd_rows.append((direction, pi, ei))
        try:
            index, sub = config.parse_obj(e.get("object"))
            name = self.win.session.object_name(self.position, index, sub) or \
                self.pd_names.get((index, sub), "")
        except ValueError:
            name = ""
        use = self._use(e)
        fixed = use in ("profile", "gap")
        cells = ["%s %s" % ("out" if direction == "outputs" else "in", pdo.get("pdo")),
                 e.get("object"), name, "%s %s" % (e.get("type", ""), e.get("bits")), use]
        for c, v in enumerate(cells):
            tip = str(v) if v and c == 2 else None
            if c in (1, 2):
                tip = note_tip(s, e.get("object"), tip)
            self.pd.setItem(r, c, item(v, colour=GREY if v in ("profile", "gap") else None,
                                       font=mono() if c in (0, 1) else None, tip=tip))
        pin_text = e.get("pin", "")
        if use == "profile":
            ser = next((c.get("name") for c in s.get("serial") or []
                        if str(pdo.get("pdo")).upper() in (str(c.get("output-pdo")).upper(),
                                                           str(c.get("input-pdo")).upper())), None)
            pin_text = tr("handled by the %s") % (tr("CiA 402 profile") if s.get("profile") == "cia402"
                                              else tr("serial channel %s") % ser if ser
                                              else tr("encoder function"))
        pin_ok, split_ok = self._editable(direction, e)
        self.pd.setItem(r, self.PIN, item(pin_text, editable=not fixed and pin_ok,
                                          colour=GREY if fixed else None,
                                          font=None if fixed else mono(),
                                          tip=(tr("A pin for the whole entry, beside its bit pins "
                                               "(an input may have both)") if direction == "inputs"
                                               else tr("A bit field has no pin name: its bit pins are "
                                               "named in the Bit pins column (double-click here "
                                               "to go there)")) if "split" in e else None))
        self.pd.setItem(r, self.SCALE, item(e.get("scale", ""), editable=not fixed))
        self.pd.setItem(r, self.OFFSET, item(e.get("offset", ""), editable=not fixed))
        self.pd.setItem(r, self.SPLIT, item(split_text(e.get("split")), editable=False,
                                            font=mono(),
                                            tip=(tr("Double-click to name the bit pins")
                                                 if not fixed and split_ok else None)))
        self.pd.setItem(r, self.INVERT, item(self._invert_text(e),
                                             editable=not fixed and "split" not in e,
                                             tip=tr("A normally closed switch reads 1 when it is "
                                                 "open: invert the pin so that it reads 0 then. "
                                                 "A bit pin: yes. A bit field: the names of "
                                                 "the bit pins to invert, comma separated")))
        if fixed:
            self.pd.setItem(r, self.HALTYPE, item(""))
            return
        box = QuietCombo()
        box.addItems([""] + sorted(config.HAL_TYPES) + [tr(self.BIT_FIELD)])
        box.setCurrentText(self._type_text(e))
        box.setEnabled(self._type_enabled(e))
        box.currentTextChanged.connect(lambda t, row=r: self.hal_type_edited(row, t))
        self.pd.setCellWidget(r, self.HALTYPE, box)

    BIT_FIELD = N_("bit field")      # in the type list: one bit pin per bit (`split`)

    @staticmethod
    def _type_text(e):
        if "split" in e and "pin" not in e:
            return tr(SlaveView.BIT_FIELD)
        return e.get("hal-type", "")

    @staticmethod
    def _editable(direction, e):
        """(pin, bit pins) editable: an entry has one pin or a pin per bit; an input
        may have both, its word (uint or sint) and its bits (a drive's digital inputs)."""
        word = direction == "inputs" and e.get("hal-type", "uint") in ("uint", "sint")
        return ("split" not in e or direction == "inputs",
                "pin" not in e or word)

    @staticmethod
    def _type_enabled(e):
        # a bit field needs more than one bit
        return "pin" in e or "split" in e

    def _entry(self, row):
        direction, pi, ei = self.pd_rows[row]
        s = self.win.session.slave(self.position)
        return s["process-data"][direction][pi]["entries"][ei]

    def add_device_needs(self):
        added = self.win.session.add_device_needs(self.position)
        s = self.win.session.slave(self.position)
        if s is None or not added:
            return
        self.show_settings(s)
        self.win.changed()
        self.win.status(tr("Added %s") % ", ".join(st["object"] for st in added))

    IC_COLOURS = {"needed": "AMBER", "offered": "AMBER", "not-needed": "GREY", "skipped": "GREY", "off": "GREY"}

    def show_init_cmds(self, s):
        """The InitCmds card: every command of the ESI file and every row of the file, each
        with its state (Session.init_cmd_view); shown whenever there is one."""
        self.ic_view = self.win.session.init_cmd_view(self.position)
        # always there (the advanced view): an InitCmd of one's own can be added to any slave
        self.ic.setVisible(bool(self.ic_view))
        self.ic.blockSignals(True)
        self.ic.setRowCount(0)
        for v in self.ic_view:
            r = v["row"]
            n = self.ic.rowCount()
            self.ic.insertRow(n)
            use = QTableWidgetItem("")
            if v["state"] != "skipped":       # what ecat can write can be ticked, needed or not
                use.setFlags((use.flags() | Qt.ItemIsUserCheckable) & ~Qt.ItemIsEditable)
                use.setCheckState(Qt.Checked if v["state"] == "in-file" else Qt.Unchecked)
            else:
                use.setFlags(use.flags() & ~Qt.ItemIsEditable & ~Qt.ItemIsUserCheckable)
                use.setToolTip(tr("ecat does not write this command: ") + v["text"])
            self.ic.setItem(n, 0, use)
            f = r.get("from")
            # numbers, as written: the drive's mode (0x6060) and the servo period in ns
            mode = (s.get("cia402") or {}).get("mode") or ""
            period = self.win.session.period or 1000000
            if i18n.current() == "en-plain":       # EN casual says it in words
                value = {"profile": tr("the mode (%s)") % mode.upper(),
                         "cycle-time": tr("the servo period, ns")}.get(f)
            else:
                value = {"profile": str(pdoreq.MODE_NUMBERS.get(mode, "")), "cycle-time": str(period)}.get(f)
            value = value or str(r.get("value", r.get("data", "")))
            if r.get("complete"):
                value += tr(" (complete access)")
            colour = {"AMBER": AMBER, "GREY": GREY}.get(self.IC_COLOURS.get(v["state"]))
            for col, text in ((1, r.get("at", "")), (2, r.get("object", "")), (3, value),
                              (4, {"profile": tr("the profile"), "cycle-time": tr("the cycle time")}.get(
                                  f, tr("added") if v.get("added") else "the ESI file")),
                              (5, v["text"])):
                self.ic.setItem(n, col, item(text, font=mono() if col == 2 else None,
                                             tip=r.get("name") if col == 2 else (v["text"] if col == 5 else None),
                                             colour=colour if col == 5 or v["state"] in ("skipped", "not-needed")
                                             else None))
        fit_table(self.ic)
        self.ic.blockSignals(False)

    def add_init_cmd(self):
        s = self.win.session.slave(self.position)
        if s is None:
            return
        dlg = InitCmdDialog(self, self.dictionary_lines(), self.win.session.dictionary(self.position))
        while dlg.exec_() == QDialog.Accepted:
            try:
                self.win.session.add_init_cmd(self.position, *dlg.values())
            except ValueError as e:
                QMessageBox.warning(self, TITLE, str(e))
                continue
            self.win.changed()
            self.show_settings(s)
            return

    def init_cmd_toggled(self, it):
        s = self.win.session.slave(self.position)
        if s is None or it.column() != 0 or it.row() >= len(getattr(self, "ic_view", [])):
            return
        v = self.ic_view[it.row()]
        on = it.checkState() == Qt.Checked
        if v["file_index"] is not None:
            r = s["init-cmds"][v["file_index"]]
            if on:
                r.pop("disabled", None)
            else:
                r["disabled"] = True
        elif on and v["state"] in ("needed", "offered", "not-needed"):
            s.setdefault("init-cmds", []).append(dict(v["row"]))
        else:
            return
        self.win.changed()
        self.show_init_cmds(s)
        self.show_pd_status(s)

    def show_init_button(self, s):
        """*Add what the device needs*: shown while the file lacks a row the device needs
        (it changes with the modes and the PDOs)."""
        missing = [session_row_text(r) for r in self.win.session.missing_init_cmds(self.position)] + [
            tr("%s %d ms") % (tr("SDO answer timeout") if k == "sdo" else tr("state timeout ") + k, v)
            for k, v in sorted(self.win.session.missing_state_timeouts(self.position).items())]
        d = self.win.session.dictionary(self.position)
        if d is not None and d.objects and self.win.session.bus.get(self.position) is not None:
            missing += [tr("0x%04X:%02X (%s, the drive's present value)") % (i, sub, tr("max velocity") if i & 0xFF == 0x7F
                                                                         else tr("software position limit"))
                        for _, i, sub, _ in config.travel_limits_missing(s) +
                        config.velocity_limits_missing(s, lambda i, sub_: i in d.objects)]
        self.init_button.setVisible(bool(missing))
        # blue when it puts right an error: the drive's mode neither set nor seen, or the
        # limits PP and PV need; only offered rows (the ESI file's, timeouts): not
        limits = d is not None and d.objects and self.win.session.bus.get(self.position) is not None and bool(
            config.travel_limits_missing(s) + config.velocity_limits_missing(s, lambda i, sub_: i in d.objects))
        needed = any(v["state"] == "needed" for v in self.win.session.init_cmd_view(self.position))
        set_primary(self.init_button, bool(missing) and (limits or needed))
        self.init_button.setToolTip(tr("Adds what the device's ESI file writes at start (init-cmds), its "
                                    "timeouts and, for PP and PV, its limits: %s")
                                    % ", ".join(missing) if missing else "")

    def show_settings(self, s):
        self.show_init_cmds(s)
        self.show_init_button(s)
        self.loading = True
        self.st.setRowCount(0)
        for st in s.get("settings") or []:
            r = self.st.rowCount()
            self.st.insertRow(r)
            value = show_value(st.get("value", ""), st.get("type"), self.win.hex_values)
            if "value" not in st and "data" in st:
                value = tr("data %s") % st["data"]
            tip = note_tip(s, st.get("object"))
            own = (tr("Empty: the slave keeps its own value; the HAL parameter starts with it (read when "
                   "LinuxCNC starts)") if config.setting_param(st) else
                   tr("Empty is allowed with a HAL parameter only (the slave's own value)"))
            for c, v in enumerate((st.get("object"), st.get("name", ""), st.get("type", ""), value)):
                self.st.setItem(r, c, item(v, editable=True, font=mono() if c == 0 else None,
                                           tip=tip if c in (0, 1) else own if c == 3 else None))
            now = self.present.get((self.position, st.get("object")), "")
            try:
                now = str(show_value(int(now, 0), st.get("type"), self.win.hex_values))
            except ValueError:
                pass
            self.st.setItem(r, 4, item(now, font=mono(), colour=GREY))
            param = config.setting_param(st)
            self.st.setItem(r, 5, item(param or "", editable=True, font=mono(), tip=self.param_tip(s, st)))
            self.st.setItem(r, 6, item(str(st.get("hal-value", "") if param else ""), editable=True, font=mono(),
                                       tip=self.hal_value_tip(s)))
        fit_columns(self.st, stretch=1)
        fit_table(self.st, minimum=1)
        self.st.setVisible(self.st.rowCount() > 0)
        self.st_empty.setVisible(self.st.rowCount() == 0)
        self.show_setting_problems(s)
        self.loading = False

    def param_tip(self, s, st):
        name = config.setting_param(st)
        if name is None:
            return (tr("Give a name to make this setting a HAL parameter (%s.<name>): its value is then "
                    "set in HAL, such as from the INI file (HAL value), written at start, and a "
                    "change while LinuxCNC runs written too (not more often than every 5 s). "
                    "Type true for sdo-<index>-<sub>.") % s.get("name"))
        return (tr("The HAL parameter %s.%s: starts with Value (empty: the slave's own), is written to "
                "the slave at start when it differs from the slave's own, "
                "after the HAL files have set it; a change while LinuxCNC runs (halcmd setp) is "
                "written too, not more often than every 5 s. The window's tests use Value.")
                % (s.get("name"), name))

    def hal_value_tip(self, s):
        joints = [j.get("joint") for j in integrate.joints(self.win.session.cfg) if j.get("slave") == s.get("name")]
        where = "[JOINT_%s]KEY" % joints[0] if joints else "[SECTION]KEY"
        return (tr("What ecatsetup-load.hal sets the HAL parameter to: %s of the INI file (the key goes "
                "there by hand), or a number. Empty: the parameter is set in the machine's own HAL "
                "files.") % where)

    def dictionary_lines(self):
        """"0x8010:01  Maximal current" for each writable object of the dictionary."""
        d = self.win.session.dictionary(self.position)
        return ["0x%04X:%02X  %s" % (i, sub, d.name(i, sub)) for (i, sub), e in sorted(d.entries.items())
                if e.writable_preop and not e.name.startswith(("SubIndex", "Max SubIndex"))]

    def show_setting_problems(self, s):
        """Colour the rows that have a problem and list the problems under the table."""
        found = guidance.check_slave(s, self.win.session.dictionary(self.position))
        lines = []
        for row, probs in found.items():
            level = "error" if any(lv == "error" for lv, _ in probs) else "warning"
            tip = "\n".join(t for _, t in probs)
            obj = self.st.item(row, 0)
            tip = note_tip(s, obj.text() if obj is not None else None, tip)
            for c in range(self.st.columnCount()):
                it = self.st.item(row, c)
                if it is not None:
                    it.setForeground(QBrush(RED if level == "error" else AMBER))
                    it.setToolTip(tip)
            lines.extend("%s: %s" % (s["settings"][row].get("object"), t) for _, t in probs)
        lines += session_velocity_problems(s, self.win.session.dictionary(self.position))
        self.st_problems.setText("\n".join(lines))
        self.st_problems.setVisible(bool(lines))
        self.expert_note.update_note()

    # -- editing

    def general_edited(self, *_):
        if self.loading:
            return
        s = self.win.session.slave(self.position)
        if s is None:
            return
        old = s.get("name")
        s["name"] = self.name.text().strip()
        if old != s["name"]:
            renamed = integrate.rename_slave(self.win.session.cfg, old, s["name"])
            self.offer_rename_in_hal(renamed)
        if s.get("profile") == "cia402":
            c = s.setdefault("cia402", {})
            c["mode"] = self.mode.currentData()
            config.sync_mode_setting(s)
            if c["mode"] != "csp":
                # a joint needs CSP: the joint goes, so that the old connection does not
                # stop the new mode (the user, 2026-12-17)
                gone = integrate.drop_joints_of(self.win.session.cfg, s)
                if gone:
                    self.win.status(ntr("joint %s is not connected to %s any more: a joint needs CSP",
                                        "joints %s are not connected to %s any more: a joint needs CSP",
                                        len(gone)) % (", ".join(str(n) for n in gone), s.get("name")))
            had_hm = "hm" in (c.get("modes") or [])
            others = [m for m, cb in self.other_modes.items() if cb.isChecked() and m != c["mode"]]
            self.show_mode_choices(s)
            self.show_opmode_hint({"mode": c["mode"], "modes": others})
            if others:
                c["modes"] = others
            else:
                c.pop("modes", None)
            self.homing_follows_hm(s, had_hm, "hm" in others)
            if self.zero_at_start.isChecked():
                c["zero-at-start"] = True
            else:
                c.pop("zero-at-start", None)
        if self.used.isChecked():
            s.pop("unused", None)
        else:
            s["unused"] = True
        choice = self.dc_mode.currentData()
        if choice != DC_FREE:
            dc = s.setdefault("dc", {})
            dc["assign-activate"] = self.assign.text().strip()
            dc["sync0-cycles"] = self.sync0_cycles.value()
            dc["sync0-shift-ns"] = self.sync0_shift.value()
            if self.sync1_cycles.value() and (dcinfo.parse_assign(dc["assign-activate"]) or 0) & 0x0400:
                dc["sync1-cycles"] = self.sync1_cycles.value()
                dc["sync1-shift-ns"] = self.sync1_shift.value()
            else:
                dc.pop("sync1-cycles", None)
                dc.pop("sync1-shift-ns", None)
        else:
            s.pop("dc", None)
        self.enable_dc_fields()
        self.show_dc_warnings(s)
        self.show_homing(s)
        # the mode set decides what the PDOs must give: the lines under the table, the ways
        # and the PDO boxes are judged again
        self.show_pd_status(s)
        self.win.changed()

    @staticmethod
    def _invert_text(e):
        inv = e.get("invert")
        if isinstance(inv, list):
            return ", ".join(inv)
        return "yes" if inv else ""

    def pd_edited(self, it):
        if self.loading:
            return
        row, col = it.row(), it.column()
        e = self._entry(row)
        text = it.text().strip()
        if col == self.PIN:
            if text:
                e["pin"] = text
                e.setdefault("hal-type", propose.HAL_TYPES.get(e.get("type"), "sint"))
            else:
                e.pop("pin", None)
                e.pop("hal-type", None)
        elif col in (self.SCALE, self.OFFSET):
            key = "scale" if col == self.SCALE else "offset"
            if not text:
                e.pop(key, None)
            else:
                try:
                    e[key] = float(text)
                except ValueError:
                    self.win.status(tr("%s must be a number") % key)
                    return
        elif col == self.SPLIT:
            pins = [p.strip() or None for p in text.split(",")] if text else []
            while pins and pins[-1] is None:
                pins.pop()
            if pins:
                e["split"] = pins
            else:
                e.pop("split", None)
            self._keep_inverted_names(e)
            self.loading = True
            it.setText(split_text(e.get("split")))
            self.pd.item(row, self.INVERT).setText(self._invert_text(e))
            self.loading = False
        elif col == self.INVERT:
            if "pin" in e and "split" not in e:
                if text.lower() in ("yes", "y", "true", "1") and e.get("hal-type") == "bool":
                    e["invert"] = True
                else:
                    if text and e.get("hal-type") != "bool":
                        self.win.status(tr("Only bit pins can be inverted"))
                    e.pop("invert", None)
            elif "split" in e:
                names = [n.strip() for n in text.split(",") if n.strip()]
                bad = [n for n in names if n not in e["split"]]
                if bad:
                    self.win.status(tr("Not a bit pin of this entry: %s") % ", ".join(bad))
                names = [n for n in names if n in e["split"]]
                if names:
                    e["invert"] = names
                else:
                    e.pop("invert", None)
            else:
                e.pop("invert", None)
            self.loading = True
            it.setText(self._invert_text(e))
            self.loading = False
        else:
            return
        self._refresh_row(row, e)
        self.win.changed()

    @staticmethod
    def _keep_inverted_names(e):
        """After the bit pins changed: invert only names that are still there."""
        if isinstance(e.get("invert"), list):
            keep = [n for n in e["invert"] if n in (e.get("split") or [])]
            if keep:
                e["invert"] = keep
            else:
                e.pop("invert", None)

    def pd_double_clicked(self, row, col):
        """The bit pins (and a bit field's pin and invert cells) open the dialog."""
        if row >= len(self.pd_rows):
            return
        e = self._entry(row)
        if e.get("use") in ("profile", "gap"):
            return
        if col in (self.SPLIT, self.INVERT) and "split" in e or \
                col == self.SPLIT and self._editable(self.pd_rows[row][0], e)[1] or \
                col == self.PIN and "split" in e and "pin" not in e:
            self.edit_bits(row)

    def edit_bits(self, row, suggest=None):
        """The bit pins dialog for a row; True if pins were taken."""
        e = self._entry(row)
        n = min(int(e.get("bits") or 0), 32)
        if n < 2:
            self.win.status(tr("A bit field needs an entry of more than one bit"))
            return False
        s = self.win.session.slave(self.position)
        taken = set()
        for d in (s.get("process-data") or {}).values():
            for pdo in d or []:
                for o in pdo.get("entries") or []:
                    if o is e:
                        continue
                    taken.add(o.get("pin"))
                    taken.update(o.get("split") or [])
        taken.discard(None)
        try:
            index, sub = config.parse_obj(e.get("object"))
            name = self.win.session.object_name(self.position, index, sub) or ""
        except ValueError:
            name = ""
        # an input's word pin stays beside its bit pins
        word = e.get("pin") if self.pd_rows[row][0] == "inputs" else None
        dlg = BitFieldDialog(self, tr("Bit pins of %s %s (%d bits)") % (e.get("object"), name, n), n,
                             e.get("split") or (), e.get("invert") if isinstance(e.get("invert"), list)
                             else (), "%s." % s.get("name"), word, taken,
                             suggest or (e.get("pin") or "bit"))
        if dlg.exec_() != QDialog.Accepted:
            return False
        split, invert = dlg.result()
        if split:
            e["split"] = split
        else:
            e.pop("split", None)
        if invert:
            e["invert"] = invert
        elif isinstance(e.get("invert"), list) or "split" in e:
            e.pop("invert", None)
        self.loading = True
        self.pd.item(row, self.SPLIT).setText(split_text(e.get("split")))
        self.pd.item(row, self.INVERT).setText(self._invert_text(e))
        self.loading = False
        self._refresh_row(row, e)
        self.fit_pd_columns()
        self.win.changed()
        return True

    def _refresh_row(self, row, e):
        self.loading = True
        self.pd.item(row, self.USE).setText(self._use(e))
        pin_item = self.pd.item(row, self.PIN)
        on = self._editable(self.pd_rows[row][0], e)[0]
        pin_item.setFlags(pin_item.flags() | Qt.ItemIsEditable if on else
                          pin_item.flags() & ~Qt.ItemIsEditable)
        # the bit pins are named in the dialog (double-click), never typed in the cell;
        # the invert cell is typed only for a single pin
        inv = self.pd.item(row, self.INVERT)
        if inv is not None:
            inv.setFlags(inv.flags() & ~Qt.ItemIsEditable if "split" in e else
                         inv.flags() | Qt.ItemIsEditable)
        box = self.pd.cellWidget(row, self.HALTYPE)
        if box:
            box.blockSignals(True)
            box.setCurrentText(self._type_text(e))
            box.setEnabled(self._type_enabled(e))
            box.blockSignals(False)
        self.loading = False

    def offer_rename_in_hal(self, renamed):
        """After a rename: offer to rename the pins in the user's HAL files too."""
        ini = self.win.session.ini_path
        if not ini or not os.path.exists(ini):
            return
        try:
            p = integrate.rename_in_hal(ini, renamed)
        except OSError:
            return
        if not p.changes:
            return
        files = "\n".join("%s: %s" % (c.name, c.what) for c in p.changes)
        if QMessageBox.question(
                self, TITLE, tr("The machine's HAL files use the old name:\n\n%s\n\nRename the pins there "
                "too? Each file is kept as .bak first; comments are left as they are.")
                % files, QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            self.win.status(tr("The machine's HAL files still use the old name: rename the pins there by "
                            "hand, or the HAL check (LinuxCNC tab) lists them"))
            return
        try:
            integrate.apply(p)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, TITLE, tr("Not renamed:\n%s") % e)
            return
        self.win.status(tr("Renamed in %s") % ", ".join(c.name for c in p.changes))

    def hal_type_edited(self, row, text):
        if self.loading:
            return
        e = self._entry(row)
        if "pin" not in e and "split" not in e:
            return
        if text == tr(self.BIT_FIELD):
            if "split" in e:
                # an input's word and bits: the bits only
                for k in ("pin", "hal-type", "scale", "offset"):
                    e.pop(k, None)
                self.loading = True
                self.pd.item(row, self.PIN).setText("")
                self.loading = False
                self._refresh_row(row, e)
                self.win.changed()
                return
            # the bit pins dialog: the names the user gives; cancel keeps the pin
            n = min(int(e.get("bits") or 0), 32)
            if n < 2:
                self.win.status(tr("A bit field needs an entry of more than one bit"))
                self._refresh_row(row, e)
                return
            saved = {k: e[k] for k in ("pin", "hal-type", "scale", "offset", "invert") if k in e}
            base = e.pop("pin")
            for k in ("hal-type", "scale", "offset", "invert"):
                e.pop(k, None)
            if not self.edit_bits(row, suggest=base) or "split" not in e:
                e.update(saved)         # cancelled, or no bit named: as it was
                e.pop("split", None)
                self._refresh_row(row, e)
                return
            self.loading = True
            self.pd.item(row, self.PIN).setText("")
            self.pd.item(row, self.SCALE).setText("")
            self.pd.item(row, self.OFFSET).setText("")
            self.loading = False
        elif "split" in e and "pin" not in e:
            # back to one pin for the whole entry
            first = (next((p for p in e["split"] if p), None) or "pin-0")
            base = first[:-2] if first.endswith("-0") else first
            e.pop("split")
            e.pop("invert", None)
            e["pin"] = base
            e["hal-type"] = text or propose.HAL_TYPES.get(e.get("type"), "sint")
            self.loading = True
            self.pd.item(row, self.SPLIT).setText("")
            self.pd.item(row, self.PIN).setText(base)
            self.loading = False
        else:
            e["hal-type"] = text
            if text != "bool":
                e.pop("invert", None)
        self.loading = True
        self.pd.item(row, self.INVERT).setText(self._invert_text(e))
        self.loading = False
        self._refresh_row(row, e)
        self.fit_pd_columns()
        self.win.changed()

    def st_edited(self, it):
        if self.loading:
            return
        s = self.win.session.slave(self.position)
        st = s["settings"][it.row()]
        text = it.text().strip()
        col = it.column()
        if col == 0:
            text = text.split()[0] if text else text     # a completion: "0x8010:01  Name"
            st["object"] = text
            try:
                index, sub = config.parse_obj(text)
            except ValueError:
                self.win.changed()
                return
            d = self.win.session.dictionary(self.position)
            entry = d.entries.get((index, sub))
            if entry:
                st["name"] = d.name(index, sub)
                st["type"] = propose.COE_TYPES.get(entry.data_type, st.get("type", ""))
                if "value" in st and st["value"] in (0, "") and entry.default is not None:
                    st["value"] = entry.default
            self.show_settings(s)
        elif col == 1:
            if text:
                st["name"] = text
            else:
                st.pop("name", None)
        elif col == 2:
            st["type"] = text.upper()
        elif col == 3:
            if text.startswith("data "):
                st.pop("value", None)
                st["data"] = text[5:].strip()
            else:
                st.pop("data", None)
                if not text.strip():
                    st.pop("value", None)   # with a HAL parameter: the slave's own value
                else:
                    try:
                        st["value"] = float(text) if st.get("type") in ("REAL", "LREAL") else parse_int(text)
                    except ValueError:
                        st["value"] = text
        elif col == 5:
            if not text:
                st.pop("param", None)
                st.pop("hal-value", None)
            elif text.lower() in ("true", "yes"):
                st["param"] = True
            else:
                st["param"] = text
            self.show_settings(s)
        elif col == 6:
            if text:
                st["hal-value"] = text
                if config.setting_param(st) is None:
                    st["param"] = True      # a HAL value needs a parameter: the default name
            else:
                st.pop("hal-value", None)
            self.show_settings(s)
        self.loading = True
        self.show_setting_problems(s)
        self.loading = False
        self.win.changed()

    def add_setting(self):
        s = self.win.session.slave(self.position)
        if s is None:
            return
        s.setdefault("settings", []).append({"object": "0x0000:00", "type": "UINT", "value": 0})
        self.show_settings(s)
        self.st.setCurrentCell(self.st.rowCount() - 1, 0)
        self.st.editItem(self.st.item(self.st.rowCount() - 1, 0))
        self.win.changed()

    def choose_settings(self):
        """Add settings chosen from the slave's dictionary."""
        s = self.win.session.slave(self.position)
        if s is None:
            return
        d = self.win.session.dictionary(self.position)
        if not d.entries:
            self.win.status(tr("No object dictionary (the slave was not read and no ESI file matches): "
                            "type the object"))
            self.add_setting()
            return
        have = set()
        for st in s.get("settings") or []:
            try:
                have.add(config.parse_obj(st.get("object")))
            except ValueError:
                pass
        dlg = SettingPicker(self, s, d, have)
        if dlg.exec_() != QDialog.Accepted:
            return
        self.add_entries(s, dlg.chosen(), dlg.read_now.isChecked())

    def add_entries(self, s, entries, from_slave=True):
        """Add dictionary entries as settings, valued as the slave has them now,
        else the ESI default, else 0."""
        d = self.win.session.dictionary(self.position)
        present = self.win.session.bus.get(self.position) is not None
        for e in entries:
            ctype = guidance.config_type(e) or "UDINT"
            value = None
            if from_slave and present and e.data_type != "string":
                try:
                    value = tool.upload(self.position, e.index, e.subindex, e.data_type)
                except (tool.ToolError, OSError):
                    value = None
            if value is None:
                value = e.default if e.default is not None else 0
            st = {"object": config.obj(e.index, e.subindex), "name": d.name(e.index, e.subindex),
                  "type": ctype, "value": float(value) if ctype in ("REAL", "LREAL") else value}
            s.setdefault("settings", []).append(st)
        self.show_settings(s)
        self.win.changed()

    def read_present_values(self):
        """Fill the Now column from the slave."""
        s = self.win.session.slave(self.position)
        if s is None:
            return
        for st in s.get("settings") or []:
            try:
                index, sub = config.parse_obj(st.get("object"))
            except ValueError:
                continue
            ttype = guidance.tool_type(st.get("type"))
            text = ""
            if ttype:
                try:
                    v = tool.upload(self.position, index, sub, ttype)
                except (tool.ToolError, OSError):
                    v = None
                text = "" if v is None else str(v)
            self.present[(self.position, st.get("object"))] = text or "?"
        self.show_settings(s)
        self.win.status(tr("Read the settings' present values from slave %s") % self.position)

    def remove_setting(self):
        s = self.win.session.slave(self.position)
        rows = sorted({i.row() for i in self.st.selectedIndexes()}, reverse=True)
        if s is None or not rows:
            return
        for r in rows:
            del s["settings"][r]
        self.show_settings(s)
        self.win.changed()

    def show_problems(self):
        """The check's messages for this slave and the card Bring-up: again after
        every edit (MainWindow.changed), so that what was put right goes away."""
        problems = self.win.messages_by_slave.get(self.position, [])
        self.problems.setVisible(bool(problems))
        self.problem_text.setText("\n".join(problems))
        self.show_summary()
        self.expert_note.update_note()
        self.show_bringup()

    def show_summary(self):
        lines, button = slave_attention(self.win, self.position)
        self.attention.setVisible(bool(lines))
        self.attention_text.setText(" ".join(lines))
        self.attention_button.setVisible(button is not None)
        if button:
            self.attention_button.setText(button[0])
            self.attention_button.setProperty("target", button[1])

    def show_bringup(self):
        """The card Bring-up (a CiA 402 drive only), from the file, the bus, the
        device files and what the workbench saw in this session."""
        from . import bringup
        win, pos = self.win, self.position
        s = win.session.slave(pos) if isinstance(pos, int) else None
        b = win.session.bus.get(pos) if isinstance(pos, int) else None
        found = []
        if s is not None and s.get("profile") == "cia402":
            def mine():
                return [("error", e) for e in config.check(win.session.cfg)
                        if e.startswith((tr("slave %s:") % pos, tr("slave %s ") % pos))] \
                    + win.session.pdo_problems(pos)
            problems = mine()
            with i18n.english():
                english = mine()
            if len(english) == len(problems):       # bring-up sorts them by their English words
                problems = [p + (e[1],) for p, e in zip(problems, english)]
            period = win.session.period
            if self.bringup_goal.currentData() == bringup.HOMING:
                found = bringup.homing_rows(s, win.bringup_seen.get(pos), self.home_support)
            else:
                found = bringup.rows(s, b.proposal if b else None, problems, win.bringup_seen.get(pos),
                                     period / 1000.0 if period else None, win.session.dictionary(pos))
        self.bringup_found = found
        self.bringup_card.setVisible(bool(found))
        if not found:
            return
        self.bringup_summary.setText(bringup.summary(found))
        from .devicedataview import CARD_NAMES
        kinds = {bringup.OK: "green", bringup.MISSING: "amber", bringup.TRY: "grey", bringup.BAD: "red"}
        for i, (mark, what, text, go) in enumerate(self.bringup_rows):
            r = found[i] if i < len(found) else None
            for w in (mark, what, text, go):
                w.setVisible(r is not None)
            if r is None:
                continue
            set_pill(mark, bringup.MARKS[r.state], kinds[r.state])
            what.setText("<b>%s</b>" % r.what)
            text.setText(r.plain if r.plain and not self.win.expert else view_text(self.win, r.text))
            go.setVisible(bool(r.card))
            go.setText("%s →" % CARD_NAMES.get(r.card, r.card or ""))

    def bringup_go(self, n):
        from . import devicedataview
        if n < len(self.bringup_found) and self.bringup_found[n].card:
            devicedataview.show_card(self.win, self.position, self.bringup_found[n].card)

    def pdo_set_chosen(self, _index):
        session = self.win.session
        b = session.bus.get(self.position)
        if self.pdo_set.currentData() != pdo_set_in_use(session.slave(self.position),
                                                        b.proposal if b else None):
            self.propose_again()

    def propose_again(self):
        self.win.propose_again(self.position, self.mode.currentData()
                               if self.cia402.isVisible() else None, self.pdo_set.currentData())


def live_states(cfg, every):
    """{position: (state text, pill kind)} of each slave from all pins of a run
    (every: {pin: value}): OP, a lower state, offline; a drive in OP by its
    CiA 402 state."""
    out = {}
    for sl in (cfg or {}).get("slaves") or []:
        n = sl.get("name")
        if not n or sl.get("unused"):
            continue

        def v(pin):
            return every.get(halpins.named("%s.%s" % (n, pin)))
        if v("slave-online") is None:
            continue
        if v("slave-online") != "TRUE":
            out[sl.get("position")] = ("offline", "red")
            continue
        if v("slave-state-op") != "TRUE":
            out[sl.get("position")] = (next((x.upper() for x in ("safeop", "preop", "init")
                                             if v("slave-state-" + x) == "TRUE"), "?"), "amber")
            continue
        text, kind = tr("OP"), "green"
        if sl.get("profile") == "cia402":
            try:
                st = int(v("cia-state") or "-1")
            except ValueError:
                st = -1
            if st in (6, 7):
                text, kind = tr("Fault"), "red"
            elif st == 4:
                text = tr("Enabled")
        out[sl.get("position")] = (text, kind)
    return out


class FlowRow(QWidget):
    """Cards side by side where the window is wide enough, else one under
    the other: a page never scrolls sideways for a row of cards."""

    def __init__(self, spacing=16):
        super().__init__()
        self.box = QBoxLayout(QBoxLayout.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(spacing)
        self.box.setSizeConstraint(QLayout.SetNoConstraint)

    def addWidget(self, w, stretch=0):
        self.box.addWidget(w, stretch)

    def _widths(self):
        ws = [self.box.itemAt(i).widget() for i in range(self.box.count())]
        return [w.minimumSizeHint().width() for w in ws if w is not None and not w.isHidden()]

    def minimumSizeHint(self):
        ws = self._widths()
        size = self.box.minimumSize()
        return QSize(max(ws) if ws else 0, size.height())

    def resizeEvent(self, e):
        ws = self._widths()
        need = sum(ws) + self.box.spacing() * max(0, len(ws) - 1)
        way = QBoxLayout.LeftToRight if e.size().width() >= need else QBoxLayout.TopToBottom
        if self.box.direction() != way:
            self.box.setDirection(way)
            self.updateGeometry()
        super().resizeEvent(e)


def page_header():
    """A page's top: what it shows on the left (title, pills), the page's own
    actions on the right; in a narrow window the actions go under the title.
    Returns (the widget, the left row, the right row)."""
    head = FlowRow(8)
    left, right = QWidget(), QWidget()
    lrow, rrow = QHBoxLayout(left), QHBoxLayout(right)
    for r in (lrow, rrow):
        r.setContentsMargins(0, 0, 0, 0)
        r.setSpacing(8)
    head.addWidget(left, 1)
    head.addWidget(right)
    return head, lrow, rrow


class TableFilter(QWidget):
    """A filter in a card's head for a long table: rows without the typed
    text are hidden, and with `needs` (a function of the row) a box shows
    only the rows that still need something. apply() after every refill."""

    def __init__(self, card, tab, needs=None, needs_text="", folded=None):
        super().__init__()
        # folded: a function of the row, True for a row hidden until a filter text is typed
        self.tab, self.needs, self.folded = tab, needs, folded
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.only = None
        if needs is not None:
            self.only = QCheckBox(needs_text)
            self.only.toggled.connect(self.apply)
            lay.addWidget(self.only)
        self.text = QLineEdit()
        self.text.setPlaceholderText(tr("Filter"))
        self.text.setClearButtonEnabled(True)
        self.text.setFixedWidth(160)
        self.text.textChanged.connect(self.apply)
        lay.addWidget(self.text)
        card.add_head(self)

    def row_text(self, r):
        out = []
        for c in range(self.tab.columnCount()):
            it = self.tab.item(r, c)
            if it is not None:
                out.append(it.text())
            w = self.tab.cellWidget(r, c)
            if isinstance(w, QComboBox):
                out.append(w.currentText())
            elif isinstance(w, QLineEdit):
                out.append(w.text())
        return " ".join(out).lower()

    def apply(self, *_):
        want = self.text.text().strip().lower()
        only = self.only is not None and self.only.isChecked()
        for r in range(self.tab.rowCount()):
            hide = (want and want not in self.row_text(r)) or (only and not self.needs(r)) or \
                (not want and self.folded is not None and self.folded(r))
            self.tab.setRowHidden(r, bool(hide))
        fit_table(self.tab)


def add_side(page):
    """A slot on the left of a page (whose layout holds its scroll area) for
    the shared slave list: page.side."""
    outer = page.layout()
    content = outer.itemAt(0).widget()
    outer.removeWidget(content)
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(0)
    page.side = QVBoxLayout()
    page.side.setContentsMargins(24, 20, 0, 20)
    row.addLayout(page.side)
    row.addWidget(content, 1)
    outer.addLayout(row)


class CurrentStack(QStackedWidget):
    """A stack as wide as the page it shows: QStackedWidget asks every page,
    so a hidden wide one (the master's) made a narrow window scroll sideways."""

    def __init__(self):
        super().__init__()
        self.currentChanged.connect(lambda _: self.updateGeometry())

    def minimumSizeHint(self):
        w = self.currentWidget()
        return w.minimumSizeHint() if w is not None else super().minimumSizeHint()

    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()


MODES = (("configure", N_("Configure")), ("run", N_("Run")), ("diagnose", N_("Diagnose")))


class BusPage(QWidget):
    """The bus: the slaves on the left (the master first), and on the right
    the chosen one in three modes: Configure (its part of the configuration),
    Run (the workbench's controls, or LinuxCNC's pins while it is watched;
    for the master the synchronisation and every slave's state) and
    Diagnose (examining the slave; for the master the event log, the
    symptoms and the report)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("page")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 20, 0, 0)
        lay.setSpacing(0)
        self.list = BusList(win)
        self.side = QVBoxLayout()
        self.side.setContentsMargins(0, 0, 0, 20)
        self.side.addWidget(self.list)
        lay.addLayout(self.side)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        # the three modes, as a row of tabs over the chosen slave
        bar = QFrame()
        bar.setObjectName("modes")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(24, 0, 24, 0)
        bl.setSpacing(0)
        self.mode = "configure"
        self.mode_buttons = {}
        for key, text in MODES:
            b = QPushButton(tr(text))
            b.setObjectName("mode")
            b.setCheckable(True)
            b.setChecked(key == self.mode)
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            bl.addWidget(b)
            self.mode_buttons[key] = b
        bl.addStretch(1)
        right.addWidget(bar)
        self.stack = CurrentStack()
        self.empty = label(tr("Read the bus or open a configuration file (File > Open)."))
        self.empty.setAlignment(Qt.AlignCenter)
        self.master = MasterView(win)
        self.slave = SlaveView(win)
        for w in (self.empty, self.master, self.slave):
            self.stack.addWidget(w)
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(24, 16, 24, 20)
        cl.addWidget(self.stack)
        self.scroll = scroll(content)
        # Configure in its scroll area; Run and Diagnose are pages of their own
        # (the workbench, Live, Diagnose), added by MainWindow
        self.modes = QStackedWidget()
        self.modes.addWidget(self.scroll)
        right.addWidget(self.modes, 1)
        lay.addLayout(right, 1)

    def set_mode(self, mode):
        self.mode = mode
        for k, b in self.mode_buttons.items():
            b.setChecked(k == mode)
        self.win.show_current()
        if mode == "diagnose":
            self.win.open_news()

    def mark_mode(self, mode, text):
        """A mark on a mode's button (Diagnose: news in the event log)."""
        name = tr(dict(MODES)[mode])
        self.mode_buttons[mode].setText("%s %s" % (name, text) if text else name)

    def page_for(self, key, owner):
        """The page the right side shows for the chosen key and mode."""
        if key is None:
            return self.scroll
        win = self.win
        if self.mode == "configure":
            return self.scroll
        if self.mode == "diagnose":
            return win.trouble_page
        if key == MASTER_ITEM:
            return win.live_page
        # a slave's Run: LinuxCNC's pins while it is watched, else the workbench
        return win.live_page if owner == busowner.WATCHING else win.test_page


# -- the Live page

class LivePage(QWidget):
    """What runs and what the bus does now, read only: the idle master, the
    workbench or a LinuxCNC being watched; the Synchronisation card, every
    slave's state, and the chosen slave's pins."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        lay = page_layout(content)
        self.scroller = scroll(content)
        outer.addWidget(self.scroller)

        # what runs: where the live values below come from
        self.source = Card(N_("What runs"))
        self.source_text = self.source.add(label(wrap=True))
        srow = QHBoxLayout()
        self.source_watch = QPushButton(tr("Watch LinuxCNC"))
        self.source_watch.setToolTip(tr("Show the EtherCAT pins in a running LinuxCNC, live. EtherCAT "
                                        "inputs that LinuxCNC does not connect can be set; nothing "
                                        "moves from here."))
        self.source_watch.clicked.connect(lambda: win.start_watch())
        srow.addWidget(self.source_watch)
        self.source_bench = QPushButton(tr("Workbench"))
        self.source_bench.setToolTip(tr("Start the workbench there: the bus in OP without LinuxCNC; "
                                     "its values show here too."))
        self.source_bench.clicked.connect(lambda: win.show_tab(win.test_page))
        srow.addWidget(self.source_bench)
        self.source_stop = QPushButton(tr("Stop watching"))
        self.source_stop.clicked.connect(lambda: win.stop_test())
        srow.addWidget(self.source_stop)
        srow.addStretch(1)
        self.source.lay.addLayout(srow)
        lay.addWidget(self.source)

        self.sync = SyncCard(win)
        self.sync.hide()
        lay.addWidget(self.sync)

        self.pins_card = Card(N_("Pins (the chosen slave)"), tr("Live, every 200 ms (while LinuxCNC is "
                              "watched, the EtherCAT inputs it does not connect can be set; they go "
                              "back to 0 when the watching stops): "
                              "from the workbench or from LinuxCNC being watched."))
        self.pins_drive = self.pins_card.add(label(wrap=True))
        self.pins_drive.setTextFormat(Qt.RichText)
        self.pins = PinTable(win, readonly=True)
        self.pins_card.add(self.pins)
        self.pins_card.hide()
        lay.addWidget(self.pins_card)
        self.pins_for = None

        # every slave of the file, one row each (every 2 s, from all pins)
        self.overview = Card(N_("Slaves"), tr("Each slave's state, from the component's pins. "
                                       "Click one to choose it (its Run shows its pins)."))
        self.overview_table = table(["Slave", tr("Name"), tr("State"), "Drive"], 3)
        self.overview_table.cellClicked.connect(self.row_chosen)
        # four short columns: no scroll bar, and no room left for one under the last row
        self.overview_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.overview.add(self.overview_table)
        self.overview.hide()
        lay.insertWidget(lay.indexOf(self.pins_card), self.overview)

        row = QHBoxLayout()
        self.slave = QuietCombo()
        self.slave.activated.connect(lambda i: win.select(self.slave.itemData(i), source=self))
        self.slave.hide()       # the slave list on the left chooses (MainWindow.place_slave_list)
        row.addStretch(1)
        self.pins_card.add_head(row)
        lay.addStretch(1)

    def fill_slaves(self):
        win = self.win
        self.slave.blockSignals(True)
        self.slave.clear()
        for pos in win.positions():
            self.slave.addItem(tr("Slave %d · %s") % (pos, win.device(pos)), pos)
        self.slave.setCurrentIndex(self.slave.findData(win.current))
        self.slave.blockSignals(False)

    def row_chosen(self, row, _column):
        """A row of the Slaves card clicked: that slave's pins, brought into view."""
        it = self.overview_table.item(row, 0)
        try:
            pos = int(it.text()) if it is not None else None
        except ValueError:
            return
        if pos is None:
            return
        self.win.select(pos, source=self)      # its Run shows its pins

    def scroll_to_pins(self):
        """The Pins card's top at the top of the page (as far as it goes)."""
        try:
            bar = self.scroller.verticalScrollBar()
            bar.setValue(min(bar.maximum(), max(0, self.pins_card.y() - 12)))
        except RuntimeError:
            pass    # the window closed meanwhile

    def show_slave(self):
        self.fill_slaves()
        self.show_source()
        self.update_pins()
        self.apply_scope()

    scope = "bus"

    def set_scope(self, scope):
        """"bus" (the master chosen): what runs, the synchronisation, every
        slave's state; "slave": the chosen slave's pins (LinuxCNC watched)."""
        self.scope = scope
        self.apply_scope()

    def apply_scope(self):
        if self.scope == "bus":
            self.pins_card.hide()
            self.source.show()
        else:
            for w in (self.source, self.sync, self.overview):
                w.hide()

    def update_overview(self, every):
        """Every slave's state from all pins (every: {pin: value}) of a run."""
        cfg = self.win.session.cfg or {}
        rows = []
        for sl in cfg.get("slaves") or []:
            n = sl.get("name")
            if not n or sl.get("unused"):
                continue
            def v(pin):
                return every.get(halpins.named("%s.%s" % (n, pin)))
            if v("slave-online") is None:
                continue
            if v("slave-state-op") == "TRUE":
                state, colour = tr("OP"), GREEN
            elif v("slave-online") != "TRUE":
                state, colour = "offline", RED
            else:
                state = next((x.upper() for x in ("safeop", "preop", "init")
                              if v("slave-state-" + x) == "TRUE"), "?")
                colour = AMBER
            drive = ""
            if sl.get("profile") == "cia402":
                try:
                    st = int(v("cia-state") or "-1")
                except ValueError:
                    st = -1
                drive = tr(DRIVE_STATES[st]) if 0 <= st < len(DRIVE_STATES) else \
                    tr("Fault") if st in (6, 7) else ""
            rows.append(((str(sl.get("position")), None, "mono"), (n, None, None),
                         (state, colour, None),
                         (drive, RED if drive == tr("Fault") else None, None)))
        put_rows(self.overview_table, rows)
        # the chosen slave's row marked
        cur = str(self.win.current)
        for r, cells in enumerate(rows):
            if cells[0][0] == cur:
                if self.overview_table.currentRow() != r:
                    self.overview_table.selectRow(r)
                break
        else:
            self.overview_table.clearSelection()
        self.overview.setVisible(bool(rows))

    def show_source(self):
        """The What runs card: the idle master, the workbench or LinuxCNC watched."""
        win, run = self.win, self.win.test
        running = run is not None and run.running
        watching = running and run.watching
        win.update_owner(refresh=False)
        title, _ = busowner.LABELS[win.owner]
        text = tr("<b>%s</b> &nbsp; %s") % (tr(title), tr(busowner.EXPLAIN[win.owner]))
        if not running:
            text += tr(" Live values need the bus in OP: watch LinuxCNC, or start the workbench.")
        self.source_text.setTextFormat(Qt.RichText)
        self.source_text.setText(text)
        self.source_watch.setVisible(not running)
        self.source_watch.setEnabled(win.session.cfg is not None and not win.busy)
        self.source_bench.setVisible(not running or not watching)
        self.source_stop.setVisible(running)
        self.source_stop.setText(tr("Stop watching") if watching else tr("Stop the workbench"))
        if not running:
            self.sync.hide()
            self.overview.hide()

    def update_pins(self):
        """The chosen slave's pins, live (timer), while a test or a watch runs."""
        win, run = self.win, self.win.test
        pos = win.current
        s = win.session.slave(pos) if isinstance(pos, int) and pos >= 0 else None
        if run is None or not run.running or s is None or not s.get("name"):
            self.pins_card.hide()
            self.pins_for = None
            return
        prefix = "%s." % s["name"]
        try:
            pins = run.pins(prefix)
            for a in config.axes(s):
                if a + "." != prefix:
                    pins.update(run.pins(a + "."))
        except testmode.TestError:
            return
        # a pin connected or disconnected in LinuxCNC's HAL gets or loses its setter
        key = (pos, frozenset((n, p.signal) for n, p in pins.items()))
        if key != self.pins_for:
            d = win.session.dictionary(pos)
            self.pins.readonly = not run.watching       # the workbench sets on its own page
            self.pins.fill(pins, prefix, run, halpins.sources(win.session.cfg),
                           (lambda i, sub: d.name(i, sub)) if d else None)
            self.pins_for = key
        else:
            self.pins.update_values(pins)
        line = ""
        if s.get("profile") == "cia402":
            def v(n):
                p = pins.get(halpins.named(prefix + n))
                return p.value if p else None
            try:
                st = int(v("cia-state") or "-1")
            except ValueError:
                st = -1
            state = tr(DRIVE_STATES[st]) if 0 <= st < len(DRIVE_STATES) else \
                tr("Fault") if st in (6, 7) else "?"
            try:
                sw = "0x%04X" % int(v("statusword") or "0", 0)
            except ValueError:
                sw = "?"
            try:
                code = int(v("error-code") or "0", 0)
            except ValueError:
                code = 0
            line = tr("<b>CiA 402:</b> %s &nbsp; status word %s%s") % (
                state, sw, tr(" &nbsp; error %s") % diagnose.error_text(code, s) if code else "")
        self.pins_drive.setText(line)
        self.pins_drive.setVisible(bool(line))
        self.pins_card.show()


# -- the Diagnose page (class TroubleshootPage)

STEPS = [(1, "INIT", N_("Slave answers; identity read.")),
         (2, "PREOP", N_("Mailbox works; SDOs can be read and written.")),
         (4, "SAFEOP", N_("Inputs run; outputs are held safe.")),
         (8, N_("OP"), N_("Cyclic data in both directions."))]


def step_status(report, value):
    """(tag, pill kind, text or None) of one state, for a diagnose.Report."""
    order = [v for v, _, _ in STEPS]
    if report.state in order and value <= report.state:
        return tr("✓ reached"), "green", None
    nxt = next((v for v in order if v > report.state), None)
    if value == nxt and (report.error or report.last_code):
        c = report.code if report.error else report.last_code
        return tr("✕ refused"), "red", "0x%04X %s" % (c, tr(diagnose.AL_CODES.get(c, (tr("unknown code"),))[0]))
    return tr("not reached"), "grey", None


class StepCard(Card):
    def __init__(self):
        super().__init__()
        self.tag = pill()
        self.lay.addWidget(self.tag)
        self.name = label()
        self.name.setStyleSheet("font-size: 16px; font-weight: 600;")
        self.lay.addWidget(self.name)
        self.text = label("", "hint", wrap=True)
        self.lay.addWidget(self.text)
        self.lay.addStretch(1)

    def show_step(self, name, desc, status):
        tag, kind, extra = status
        set_pill(self.tag, tag, kind)
        self.name.setText(name)
        self.text.setText(extra or desc)
        self.set_tone({"red": "red", "grey": "grey"}.get(kind))


def free_master_line(status, stats, free_texts):
    """What the event log says about a idle master (ec_master) that runs:
    status (MasterLog.status()), its frame counts (tool.frame_stats()) and
    its messages. ec_master runs without real-time priority by default, so
    late datagrams there say little about LinuxCNC's timing."""
    if not status:
        return ""
    parts = [status]
    if stats:
        parts.append(tr("it has lost %d of %d frames since it started%s") % (
            stats.get("lost", 0), stats["tx"],
            tr(", %d in the last second") % stats["loss_rate"] if stats.get("loss_rate") else ""))
    if any(t.source and ("UNMATCHED" in t.text or "TIMED OUT" in t.text) for t in free_texts):
        parts.append(tr("its late datagrams (unmatched, timed out) come from a master without real-time "
                     "priority: they say little about LinuxCNC's timing; the workbench is what tells"))
    return "; ".join(parts)


class Sparkline(QWidget):
    """A small curve of values over time (the long-term monitoring)."""

    def __init__(self):
        super().__init__()
        self.values = []
        self.limit = None
        self.setMinimumHeight(48)
        self.setMinimumWidth(240)

    def set_values(self, values, limit=None):
        self.values, self.limit = list(values), limit
        self.update()

    def paintEvent(self, _ev):
        if not self.values:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width() - 4, self.height() - 4
        top = max(max(self.values), self.limit or 0) or 1
        n = len(self.values)

        def at(i, v):
            return QPointF(2 + (w * i / (n - 1) if n > 1 else w / 2), 2 + h - h * v / top)
        if self.limit and self.limit <= top:
            p.setPen(QPen(AMBER, 1, Qt.DashLine))
            p.drawLine(at(0, self.limit), at(n - 1, self.limit) if n > 1 else at(0, self.limit))
        p.setPen(QPen(self.palette().color(QPalette.Highlight), 1.5))
        p.drawPolyline(QPolygonF([at(i, v) for i, v in enumerate(self.values)]))
        p.end()


class TroubleshootPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        lay = page_layout(content)
        self.scroller = scroll(content)
        outer.addWidget(self.scroller)

        head, row, actions = page_header()
        self.title = label("", "bigTitle")
        row.addWidget(self.title)
        self.state = pill()
        row.addWidget(self.state)
        row.addStretch(1)
        self.slave = QuietCombo()
        self.slave.activated.connect(lambda i: win.select(self.slave.itemData(i), source=self))
        self.slave.hide()       # the slave list on the left chooses
        row = actions
        self.again = QPushButton(tr("Examine again"))
        self.again.setToolTip(tr("Read the slave's state, its error counters (watched for 2 s), its "
                              "messages and, for a drive, the CiA 402 state. Only reads."))
        self.again.clicked.connect(lambda: win.examine([win.current]))
        row.addWidget(self.again)
        self.all = QPushButton(tr("Examine all"))
        self.all.clicked.connect(lambda: win.examine(None))
        row.addWidget(self.all)
        self.report = QPushButton(tr("Save report..."))
        self.report.setToolTip(tr("Write one file to attach when asking for help: versions, the "
                               "configuration, the INI lines, a diagnosis of the bus and the "
                               "event logs. Only reads; nothing is sent anywhere."))
        self.report.clicked.connect(win.save_report)
        row.addWidget(self.report)
        self.report.hide()      # the guide card below has it, as its first step
        self.capture = QPushButton(tr("Save capture..."))
        self.capture.setToolTip(
            tr("For a device the developer does not have: one file with every slave's identity, "
            "SII, object dictionary and values, PDOs and registers, the report, the ESI "
            "descriptions and, if tcpdump may run as root, a few seconds of frames. Takes about "
            "a minute; only reads. Run it while the workbench runs to have the frames of a bus in OP."))
        self.capture.clicked.connect(win.save_capture)
        row.addWidget(self.capture)
        lay.addWidget(head)

        # the answer first (bus_answer); what it rests on under it
        self.answer_card = Card(N_("Bus health"))
        arow = QHBoxLayout()
        self.answer_pill = pill()
        arow.addWidget(self.answer_pill, 0, Qt.AlignTop)
        self.answer = label("", wrap=True)
        self.answer.setTextFormat(Qt.RichText)
        arow.addWidget(self.answer, 1)
        self.answer_card.add(arow)
        brow = QHBoxLayout()
        self.answer_buttons = []
        for _ in range(2):
            ab = QPushButton()
            ab.clicked.connect(lambda _=False, b=ab: win.go(b.property("target")))
            brow.addWidget(ab)
            self.answer_buttons.append(ab)
        brow.addStretch(1)
        self.answer_card.add(brow)
        self.meaning_html = ""
        lay.addWidget(self.answer_card)
        self.expert_note = ExpertNote(win, self)
        lay.addWidget(self.expert_note)

        flow = Card(N_("When something goes wrong in a running machine"),
                    tr("A guide: what to do then, in this order. None of it changes anything on "
                    "the machine."))
        flow_text = flow.add(label(wrap=True))
        flow_text.setTextFormat(Qt.RichText)
        flow_text.setText(symptoms.flow_html())
        flow_row = QHBoxLayout()
        report2 = QPushButton(tr("Save report..."))
        report2.clicked.connect(win.save_report)
        flow_row.addWidget(report2)
        self.watch_button = QPushButton(tr("Watch LinuxCNC"))
        self.watch_button.clicked.connect(lambda: win.start_watch())
        flow_row.addWidget(self.watch_button)
        flow_row.addStretch(1)
        flow.lay.addLayout(flow_row)
        self.flow = flow        # placed last on the page (below)
        self.scope = "slave"

        self.waiting = Card(N_("Not examined yet"))
        set_view_text(win, self.waiting.add(label("", "hint", wrap=True)),
                      tr("Examining only reads: the slave's state (INIT, PREOP, SAFEOP, OP) "
                      "and AL status code, the error counters per port while they are "
                      "watched for 2 s, whether its own processor runs (PDI watchdog "
                      "and errors) and its synchronisation (0x1C32/0x1C33), the slave's "
                      "own diagnosis history, and for a CiA 402 drive its state and "
                      "error code. It starts by itself when a master answers; Examine again reads again."))
        lay.addWidget(self.waiting)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)
        steps = QHBoxLayout()
        steps.setSpacing(12)
        self.steps = [StepCard() for _ in STEPS]
        for c in self.steps:
            steps.addWidget(c, 1)
        body.addLayout(steps)
        self.step_note = label("", "hint", wrap=True)
        body.addWidget(self.step_note)

        two = QHBoxLayout()
        two.setSpacing(16)
        self.says = Card(N_("State and messages"))
        self.headline = self.says.add(label(wrap=True))
        self.headline.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.explain = self.says.add(label(wrap=True))
        self.drive_title = self.says.add(label(tr("CIA 402 DRIVE"), "cardTitle"))
        self.drive = self.says.add(label(wrap=True))
        self.says.lay.addStretch(1)
        two.addWidget(self.says, 3)
        self.cable = Card(N_("Cable and link"))
        self.ports = table(["Port", tr("Link"), tr("RX errors"), tr("PHY errors"), tr("Lost link")])
        self.cable.add(self.ports)
        self.cable_verdict = self.cable.add(label("", "hint", wrap=True))
        self.cable.lay.addStretch(1)
        two.addWidget(self.cable, 2)
        body.addLayout(two)
        self.cpu = Card(N_("PDI status"), tr("ESC to processor: watchdog, errors, cycle timing."))
        self.cpu_text = self.cpu.add(label(wrap=True))
        self.cpu_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        body.addWidget(expert_only(win, self.cpu))

        self.history = Card(N_("Slave diagnosis history"), tr("Newest first."))
        self.history_table = table(["Message"], 0)
        self.history.add(self.history_table)
        self.history_none = self.history.add(label("", "hint", wrap=True))
        body.addWidget(expert_only(win, self.history))
        self.master_says = Card(N_("Master messages"), tr("Newest first."))
        self.master_table = table(["Time", "Message"], 1)
        self.master_says.add(self.master_table)
        self.master_none = self.master_says.add(label("", "hint", wrap=True))
        body.addWidget(expert_only(win, self.master_says))
        lay.addWidget(self.body)

        # long-term monitoring: the chosen slave's history in the run shown in the event log
        self.longterm = Card(N_("Long-term counters"),
                             tr("Recorded while LinuxCNC or the workbench runs, updated every %d minutes.")
                             % (events.MON_PERIOD_S // 60))
        self.longterm_dc = self.longterm.add(label("", "hint", wrap=True))
        self.longterm_table = table([tr("Counter"), tr("Total"), tr("Additional info")], 0)
        self.longterm.add(self.longterm_table)
        self.longterm_curve = Sparkline()
        self.longterm.add(self.longterm_curve)
        self.longterm_counts = self.longterm.add(label("", "hint", wrap=True))
        lay.addWidget(expert_only(win, self.longterm))

        # the flight recorder: events of the bus while LinuxCNC ran
        self.events = Card(N_("Event log"), tr("What the ecat component recorded: link, states, "
                                        "working counter, drive faults, the stop guard, and the "
                                        "master's own messages. It is kept "
                                        "after LinuxCNC stops; the run before is kept too."))
        er = QHBoxLayout()
        self.events_run = QuietCombo()
        self.events_run.addItem(tr("This run (or the last)"), events.PATH)
        self.events_run.addItem(tr("The run before"), events.PATH + ".prev")
        self.events_run.currentIndexChanged.connect(lambda _i: self.show_events())
        er.addWidget(self.events_run)
        self.events_slave = QCheckBox(tr("Only this slave and the master"))
        self.events_slave.toggled.connect(lambda _on: self.show_events())
        er.addWidget(self.events_slave)
        er.addStretch(1)
        refresh = QPushButton(tr("Refresh"))
        refresh.clicked.connect(self.show_events)
        er.addWidget(refresh)
        self.events.lay.addLayout(er)
        # what the log means on this computer (explain.py), when a symptom shows
        self.meaning = QFrame()
        self.meaning.setObjectName("meaning")
        ml = QVBoxLayout(self.meaning)
        ml.setContentsMargins(0, 0, 0, 8)
        ml.addWidget(label(tr("WHAT THIS MEANS"), "cardTitle"))
        self.meaning_text = label("", wrap=True)
        self.meaning_text.setTextFormat(Qt.RichText)
        self.meaning_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ml.addWidget(self.meaning_text)
        mr = QHBoxLayout()
        self.meaning_timing = QPushButton(tr("Computer tab"))
        self.meaning_timing.setToolTip(tr("Measure how late the servo thread runs on this computer."))
        self.meaning_timing.clicked.connect(lambda: win.go("timing"))
        mr.addWidget(self.meaning_timing)
        self.meaning_examine = QPushButton(tr("Examine all"))
        self.meaning_examine.setToolTip(tr("Read every slave's port error counters (cable, connectors)."))
        self.meaning_examine.clicked.connect(lambda: win.examine(None))
        mr.addWidget(self.meaning_examine)
        mr.addStretch(1)
        ml.addLayout(mr)
        self.meaning.hide()
        self.meaning_key = None
        self.events.add(self.meaning)
        self.events_info = self.events.add(label("", "hint", wrap=True))
        self.events_table = table(["Time", "", "Event"], 2)
        self.events.add(self.events_table)
        lay.addWidget(expert_only(win, self.events))
        guide = Card(N_("Symptoms"), tr("What is seen in LinuxCNC, what it usually comes from, and "
                                 "where to look here."))
        self.guide_text = guide.add(label(wrap=True))
        self.guide_text.setTextFormat(Qt.RichText)
        self.guide_text.setText(symptoms.html())
        lay.addWidget(guide)
        self.guide = guide
        lay.addWidget(self.flow)    # what to do when something goes wrong: at the bottom
        lay.addStretch(1)
        self.events_timer = QTimer(self)
        self.events_timer.setInterval(2000)
        self.events_timer.timeout.connect(self.show_events)
        self.new_since = None   # the event log's rows after this time are new (bold)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.show_events()
        self.events_timer.start()

    def hideEvent(self, ev):
        self.events_timer.stop()
        super().hideEvent(ev)

    def show_events(self):
        """Fill the event log card, newest first: the recorder's run, and with
        the latest run the idle master's messages of this session too. Also
        refreshes the master's messages about the chosen slave."""
        path = self.events_run.currentData()
        # the idle master's messages and what a LinuxCNC started here said about EtherCAT
        free = sorted(self.win.master_log.texts() + self.win.lcnc_texts,
                      key=lambda t: t.time) if path == events.PATH else []
        free_status = free_master_line(
            self.win.master_log.status(), tool.frame_stats() if self.win.master_log.pid else None,
            free) if path == events.PATH else ""
        self.fill_master_says()
        try:
            log = events.read(path)
        except events.EventsError as e:
            if not free:
                self.events_info.setText("; ".join(x for x in (str(e), free_status) if x))
                put_rows(self.events_table, [])
                return
            # only the idle master's messages: ecat has not run
            log, info, recorded = events.Log(path, 0.0, 0, 0, "", 0, [], []), str(e), False
        else:
            recorded = True
            info = tr("ecat %s since %s, %s%s%s") % (
                "runs" if log.running else "ran", events.stamp(log.start), log.config or "?",
                tr("; %d older events were overwritten") % log.lost if log.lost > 0 else "",
                "" if log.texts is not None else tr("; this ecat is older and does not record the "
                "master's messages"))
        names = events.names_of(self.win.session.cfg)
        if recorded:
            self.show_meaning(log, names, path)
        self.show_longterm(log if recorded else None)
        shown = log.events
        said = events.folded(sorted((log.texts or []) + free, key=lambda x: x.time))
        pos = self.win.current if isinstance(self.win.current, int) else None
        if self.events_slave.isChecked() and pos is not None:
            shown = [e for e in shown if e.slave in (-1, pos)]
            said = [(x, n) for x, n in said if x.slave in (None, pos)]
        rows = list(reversed(events.merged(log, shown, said)[-200:]))
        t = self.events_table
        colours = {"info": None, "warn": AMBER, "error": RED}
        marks = {"info": "", "warn": "WARN", "error": "ERROR"}
        texts = events.annotate(log.events, names)
        began = events.stop_began(log.events)
        # errors and warnings that came while another tab was shown: in bold
        since = self.new_since if path == events.PATH else None
        lines, new = [], 0
        for kind, x in rows:
            if kind == "event":
                sev, msg = texts[x.index]
                when = x.time
            else:
                (sev, msg), when = events.text_shown(x[0], x[1], began), x[0].time
            fresh = since is not None and when > since and sev != "info"
            new += fresh
            lines.append((events.stamp(when), sev, msg, kind, tr(" bold") if fresh else ""))
        if new:
            info += tr("; %d new since last looked at, in bold") % new
        self.events_info.setText("; ".join(x for x in (info, free_status) if x))
        put_rows(t, [((when, None, "mono" + bold), (marks[sev], colours[sev], bold.strip()),
                      (msg, colours[sev] if kind == "event" else colours[sev] or GREY,
                       ("mono" if kind == "text" else "") + bold))
                     for when, sev, msg, kind, bold in lines])

    def show_new(self, since):
        """Opened for news (MainWindow.open_news): the latest run, the rows
        after `since` in bold, and the event log card at the page's top."""
        self.new_since = since
        self.events_run.setCurrentIndex(0)
        self.show_events()
        QTimer.singleShot(0, self.scroll_to_events)

    def scroll_to_events(self):
        """The event log card's top at the top of the page (after the layout)."""
        try:
            bar = self.scroller.verticalScrollBar()
            bar.setValue(min(bar.maximum(), max(0, self.events.y() - 12)))
        except RuntimeError:
            pass    # the window closed meanwhile

    @staticmethod
    def times(when, once, more):
        """The Additional info of a Long-term counters row: when [(time, ...)], once "... %s",
        more "... %s ... %s (%d times)" for the first, the last and how many; "" for none."""
        if not when:
            return ""
        if len(when) == 1:
            return once % events.stamp(when[0][0], ms=False)
        return more % (events.stamp(when[0][0], ms=False), events.stamp(when[-1][0], ms=False), len(when))

    def show_longterm(self, log):
        """The Long-term counters card: what the run monitors about the chosen slave and the
        master (events.history), a dash until a period ended, then the total."""
        pos = self.win.current if isinstance(self.win.current, int) else None
        hist = events.history(log) if log is not None else {}
        h, m = hist.get(pos) if pos is not None else None, hist.get(-1)
        rows, bad = [], False
        if h is not None and h.dc_watched:
            worst = max((v for _, v in h.dc), default=None)
            rows.append((tr("DC clock: largest difference to the reference clock"),
                         "\u2014" if worst is None else "%d ns" % worst,
                         # events.MON_DC_LIMIT_NS
                         self.times(h.dc_over, tr("over 1 \u00b5s at %s"),
                                    tr("over 1 \u00b5s at %s, last at %s (%d times)")),
                         bool(h.dc_over)))
            bad = bool(h.dc_over) or (worst or 0) > events.MON_DC_LIMIT_NS
        for who, hh in ((None, h), (tr("Master"), m)):
            for c in hh.counters if hh is not None else []:
                began = self.times(c.onsets, tr("grew at %s"), tr("grew at %s, last at %s (%d times)"))
                rows.append(("%s: %s" % (who, c.what) if who else c.what,
                             "\u2014" if c.total is None else ("+%d" % c.total if c.total else "0"), began,
                             bool(c.total)))
        t = self.longterm_table
        with filling(t):
            t.setRowCount(len(rows))
            for r, (what, total, began, grew) in enumerate(rows):
                for col, text in enumerate((what, total, began)):
                    it = QTableWidgetItem(text)
                    if grew:
                        it.setForeground(RED)
                    t.setItem(r, col, it)
        t.setVisible(bool(rows))
        fit_table(t)
        if pos is None:
            note = tr("Choose a slave.")
        elif h is None or not h.listed:
            note = (tr("Nothing recorded about this slave in this run. ecat records it while LinuxCNC or "
                    "the workbench runs (a run of an ecat older than this program has none).") if h is None else
                    tr("This run does not list what it monitors (an ecat older than this program): "
                       "only the counters that grew."))
        elif not h.measured_s:
            note = tr("Monitored since %s; the first totals after %d minutes, or at the stop.") % (
                events.stamp(log.start, ms=False), events.MON_PERIOD_S // 60)
        else:
            note = tr("Totals over %d min.") % round(h.measured_s / 60)
        self.longterm_dc.setText(note)
        if h is not None and len(h.dc) > 1:
            self.longterm_curve.set_values([v for _, v in h.dc], events.MON_DC_LIMIT_NS)
            self.longterm_curve.show()
            self.longterm_counts.setText(tr("DC clock: the largest difference in each %d min; the dashed "
                                         "line: %d ns.") % (events.MON_PERIOD_S // 60, events.MON_DC_LIMIT_NS))
            self.longterm_counts.show()
        else:
            self.longterm_curve.hide()
            self.longterm_counts.hide()
        self.longterm.set_tone("red" if bad or any(g for *_, g in rows) else None)
        self.expert_note.update_note()

    def show_meaning(self, log, names, path):
        """What the log means on this computer: judged again when the log or the
        examined slaves change, or after 30 s (the masters, the computer)."""
        win = self.win
        key = (path, log.start, log.total, log.texts_total, id(win.reports), len(win.reports),
               win.session.ini_path, int(time.time() // 30))
        if key == self.meaning_key:
            return
        self.meaning_key = key
        from . import report as report_mod, rtcheck
        ini = win.session.ini_path if win.session.ini_path and os.path.exists(win.session.ini_path) else None
        try:
            iface = ((win.session.cfg or {}).get("master") or {}).get("interface")
            ctx = explain.context(log, names, masters=report_mod.master_facts(interface=iface),
                                  inv=rtcheck.inventory(ini=ini),
                                  interface=((win.session.cfg or {}).get("master") or {}).get("interface"),
                                  reports=list(win.reports.values()))
            found = explain.findings(ctx)
        except Exception as x:      # a bad symptom file must not break the page
            self.meaning_text.setText(tr("The explanation could not be made: %s") % x)
            self.meaning.show()
            return
        self.meaning.setVisible(bool(found))
        self.meaning_html = ""
        if not found:
            self.show_answer()
            return
        self.meaning_text.setText(explain.html(found, {
            "likely": RED.name(), "possible": AMBER.name(), "ruled out": GREEN.name(),
            "not checked": GREY.name()}))
        self.meaning_html = self.meaning_text.text()
        self.show_answer()
        looks = {c["look"] for f in found for c in f.causes if c["state"] != "ruled out"}
        self.meaning_timing.setVisible("timing" in looks)
        self.meaning_examine.setVisible("examine" in looks)
        self.meaning_examine.setEnabled(not win.busy)

    def fill_slaves(self):
        win = self.win
        self.slave.blockSignals(True)
        self.slave.clear()
        for pos in win.positions():
            self.slave.addItem(tr("Slave %d · %s") % (pos, win.device(pos)), pos)
        self.slave.setCurrentIndex(self.slave.findData(win.current))
        self.slave.blockSignals(False)
        self.again.setEnabled(not win.busy and isinstance(win.current, int) and win.current >= 0)
        self.all.setEnabled(not win.busy)

    AUTO_EXAMINE = True     # the tests switch it off: examining waits 2 s
    auto_tried = set()

    def set_scope(self, scope):
        """"bus" (the master chosen): the guide, the event log, the symptoms;
        "slave": examining the chosen slave and its long-term history."""
        self.scope = scope
        self.apply_scope()

    def show_answer(self):
        kind, head, text, todo = bus_answer(self.win, self.meaning_html)
        set_pill(self.answer_pill, head, kind)
        self.answer.setText(text)
        for i, b in enumerate(self.answer_buttons):
            b.setVisible(i < len(todo))
            if i < len(todo):
                b.setText(todo[i][0])
                b.setProperty("target", todo[i][1])
                b.setEnabled(not self.win.busy)

    def apply_scope(self):
        bus = self.scope == "bus"
        self.expert_note.update_note()
        for w in (self.flow, self.events, self.guide, self.all, self.capture, self.answer_card):
            w.setVisible(bus)
        if bus:
            self.show_answer()
        self.events_slave.setChecked(False)     # the bus's log: every slave
        self.events_slave.hide()
        for w in (self.again, self.state, self.longterm):
            w.setVisible(not bus and not (w is self.state and not w.text()))
        if bus:
            self.waiting.hide()
            self.body.hide()
            self.title.setText(tr("The bus: event log and symptoms"))

    def show_slave(self):
        win = self.win
        self.fill_slaves()
        pos = win.current
        if self.scope == "bus":
            self.apply_scope()
            return
        self.apply_scope()
        r = win.reports.get(pos) if isinstance(pos, int) and pos >= 0 else None
        if r is None and isinstance(pos, int) and pos >= 0 and self.AUTO_EXAMINE \
                and pos not in self.auto_tried and not win.busy \
                and busowner.why_not("examine", win.owner) is None:
            # examining only reads: done once by itself the first time the slave is shown
            self.auto_tried.add(pos)
            QTimer.singleShot(0, lambda p=pos: win.examine([p]) if not win.busy else None)
        if r is None:
            self.title.setText(tr("Slave %d · %s") % (pos, win.device(pos))
                               if isinstance(pos, int) and pos >= 0 else tr("Choose a slave"))
            set_pill(self.state, "", "grey")
            self.waiting.show()
            self.body.hide()
            return
        self.waiting.hide()
        self.body.show()
        if r.state == 8 and not r.error:
            self.title.setText(tr("Slave %d · %s is in OP") % (pos, win.device(pos)))
            set_pill(self.state, "OP", "green")
        elif waits_in_preop(r, win.owner):
            self.title.setText(tr("Slave %d · %s waits in PREOP") % (pos, win.device(pos)))
            set_pill(self.state, tr("PREOP, as it should"), "grey")
        else:
            self.title.setText(tr("Slave %d · %s does not reach OP") % (pos, win.device(pos)))
            set_pill(self.state, tr("Stopped in %s%s") % (r.state_name, tr(" + ERROR") if r.error else ""),
                     "red" if r.error or r.last_code else "amber")
        for card, (value, step, desc) in zip(self.steps, STEPS):
            card.show_step(tr(step), tr(desc), step_status(r, value))
        self.step_note.setText("\n".join(x for x in (
            tr("The slave waits in PREOP: normal while only the idle master runs "
            "(ethercat-uspace start). LinuxCNC, or the workbench, takes it to OP.")
            if r.state == 2 and not r.error and not r.last_code else "",
            diagnose.mailbox_note(r) + "." if r.mailbox_pdos else "") if x))
        self.step_note.setVisible(bool(self.step_note.text()))

        # what it says
        code = r.code if r.error else r.last_code
        if code:
            text, hint = diagnose.al_hint(code, r.position)
            self.headline.setText(tr("AL status 0x%04X  %s") % (code, text))
            self.explain.setText((hint[:1].upper() + hint[1:] + "." if hint else "") + (
                "" if r.error else tr("\nKept by the master: the slave's own code was cleared when "
                "the master acknowledged the error.")))
            self.says.set_tone("red")
        elif r.flagged and r.state != 8:
            self.headline.setText(tr("The master stopped bringing the slave up"))
            self.explain.setText(tr("The slave reports no AL status code: either the master gave up "
                                 "configuring it (such as a DC setting the slave cannot take) or "
                                 "the slave refused and acknowledging the error cleared its code. "
                                 "The master's messages below say which."))
            self.says.set_tone("red")
        else:
            self.headline.setText(tr("No error reported (AL status 0x%04X)") % r.code)
            self.explain.setText("")
            self.says.set_tone(None)
        self.explain.setVisible(bool(self.explain.text()))
        lines = []
        if r.cia402 is not None:
            _, lines = diagnose.cia402_findings(r.cia402, r.identity)
        if r.error_register:
            lines.append(tr("Error register 0x1001: 0x%02X") % r.error_register)
        self.drive_title.setVisible(r.cia402 is not None)
        self.drive.setText("\n".join(line.strip() for line in lines))
        self.drive.setVisible(bool(lines))

        # cables
        self.ports.setRowCount(0)
        grew = []
        for p in r.ports:
            if not p.shown and p.number > 1:
                continue
            row = self.ports.rowCount()
            self.ports.insertRow(row)
            role = {0: tr(" (in)"), 1: tr(" (out)")}.get(p.number, "")
            self.ports.setItem(row, 0, item("%d%s" % (p.number, role), font=mono()))
            self.ports.setItem(row, 1, item("up" if p.link else "open",
                                            colour=GREEN if p.link else GREY))
            for c, k in ((2, "rx"), (3, "phy"), (4, "lost")):
                v = p.now[k]
                text = ("255+" if v == 255 else str(v)) if p.link or v else "–"
                bad = k in p.grew
                if bad:
                    text += "  (+%d)" % p.delta[k]
                self.ports.setItem(row, c, item(text, colour=RED if bad else None, font=mono()))
            if p.grew:
                grew.append(p.number)
        fit_table(self.ports)
        last = not any(p.link for p in r.ports[1:])
        if grew:
            self.cable_verdict.setText(
                tr("Errors grew on port %s while watched for %g s: the cable or connector at that "
                "port, or the device on its other end.") % (", ".join(map(str, grew)), r.seconds))
            self.cable.set_tone("red")
        else:
            full = sorted({"%d %s" % (p.number, k) for p in r.ports for k in p.saturated})
            self.cable_verdict.setText(
                tr("No errors grew in %g s; counts since power-on can be old.") % r.seconds +
                (tr(" Port 1 is open: this is the last slave.") if last else "") +
                ((tr(" The counts at their limit (255+: port %s) cannot show whether the fault is "
                  "still there: write to the counter's register (0x0300, 0x0310 for lost "
                  "links) or power the slave off, then look again.") % ", ".join(full))
                 if full else ""))
            self.cable.set_tone(None)

        self.show_processor(r)

        # history
        self.history_table.setRowCount(0)
        for line in reversed(r.history):
            row = self.history_table.rowCount()
            self.history_table.insertRow(row)
            self.history_table.setItem(row, 0, item(line, font=mono()))
        fit_table(self.history_table)
        self.history_table.setVisible(bool(r.history))
        self.history_none.setText("" if r.history else
                                  tr("The slave keeps no diagnosis history (0x10F3)."))
        self.history_none.setVisible(not r.history)

        self.fill_master_says()

    def show_processor(self, r):
        """The slave's processor (PDI, watchdogs) and its synchronisation."""
        p = r.processor
        n, findings = diagnose.processor_findings(p, r.state, r.seconds)
        facts, sync = [], []
        if p is not None and p.operational:
            facts.append(tr("PDI running"))
        if p is not None and p.pdi_ms:
            facts.append(tr("PDI watchdog %g ms, %s") % (p.pdi_ms, "reloaded" if p.watchdog_ok else "expired"))
        elif p is not None and p.pdi_ms == 0:
            facts.append(tr("PDI watchdog off: the chip cannot tell whether the processor runs"))
        for s in r.sync:
            k, lines = diagnose.sync_findings(s, r.state, r.seconds)
            n += k
            sync += lines
        lines = (["; ".join(facts) + "."] if facts else []) + findings + sync
        self.cpu.setVisible(bool(lines))
        self.cpu_text.setText("\n".join(x[3:] if x.startswith("-> ") else x for x in lines))
        self.cpu.set_tone("red" if n else None)
        self.expert_note.update_note()

    def fill_master_says(self):
        """The master's messages about the chosen slave: from the recorder (the
        latest run of ecat that has any) and from the idle master of this
        session, newest first."""
        pos = self.win.current
        if not isinstance(pos, int) or pos < 0:
            return
        path, said = events.slave_messages(pos)
        free = events.folded([t for t in self.win.master_log.texts() + self.win.lcnc_texts
                              if t.slave == pos])
        rows = sorted(said + free, key=lambda x: x[0].time, reverse=True)[:30]
        put_rows(self.master_table, [
            ((events.stamp(t.time), None, "mono"),
             (("%s: " % t.source if t.source else "") + t.text + (tr(" (%d times)") % n if n > 1 else ""),
              {"error": RED, "warn": AMBER}.get(t.severity), "mono"))
            for t, n in rows])
        self.master_table.setVisible(bool(rows))
        notes = []
        if said and path and path.endswith(".prev"):
            notes.append(tr("From the run before (%s).") % path)
        if not rows:
            notes.append(tr("No messages from the last two runs."))
        if self.win.master_log.note:
            notes.append(tr("The %s.") % self.win.master_log.note)
        self.master_none.setText(" ".join(notes))
        self.master_none.setVisible(bool(notes))


# -- the Workbench page (class TestPage)

DRIVE_STATES = [N_("Not ready"), N_("Switch on disabled"), N_("Ready to switch on"), N_("Switched on"),
                N_("Operation enabled")]
STATUS_BITS = [(0, N_("Ready to switch on")), (1, N_("Switched on")), (2, N_("Operation enabled")),
               (3, N_("Fault")), (4, N_("Voltage enabled")), (5, N_("Quick stop not active")),
               (6, N_("Switch on disabled")), (7, N_("Warning")), (9, N_("Remote")), (10, N_("Target reached"))]
LIVE_VALUES = [("pos-fb", N_("Position feedback")), ("drv-actual-position", N_("Position actual (0x6064)")),
               ("drv-actual-velocity", N_("Velocity actual (0x606C)")),
               ("actual-torque", N_("Torque actual (0x6077)")), ("error-code", N_("Error code (0x603F)")),
               ("fault-reason", N_("Fault reason (ecat)"))]


class PinTable(QTableWidget):
    """Pins of a running test, with a setter for those that may be set. The
    Object column (the pin's object in the process data, halpins.sources) is
    shown when the user asks for it (settings: pin-objects); the pin's
    tooltip has the object, its name and the PDO always."""

    COLUMNS = ["Pin", N_("Object"), N_("Type"), N_("Value"), "Set"]
    VALUE = 3

    def __init__(self, win, readonly=False):
        super().__init__(0, len(self.COLUMNS))
        self.win = win
        self.readonly = readonly        # Bus, Run's: values only, nothing set
        self.setHorizontalHeaderLabels([tr(c) for c in self.COLUMNS])
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.rows = {}
        self.show_objects(PinTable.objects_wanted())
        self.setColumnHidden(4, readonly)

    @staticmethod
    def objects_wanted():
        try:
            return bool(settings.load().get("pin-objects"))
        except Exception:   # a settings file that cannot be read: the default
            return False

    def show_objects(self, on):
        self.setColumnHidden(1, not on)

    def fill(self, pins, prefix, run, sources=None, names=None):
        """sources: {pin: halpins source}; names(index, subindex) -> the
        object's name (from the dictionary), for the tooltip."""
        self.setRowCount(0)
        self.rows = {}
        settable = False
        for name in sorted(pins):
            pin = pins[name]
            r = self.rowCount()
            self.insertRow(r)
            self.rows[name] = r
            short = name[len(prefix):] if name.startswith(prefix) else name   # an axis's pin
            src = (sources or {}).get(name)
            obj = halpins.source_text(src) if src else ""
            for c, v in enumerate((short, obj, pin.type, pin.value)):
                it = item(v, font=mono() if c in (1, self.VALUE) else None)
                if c == 1:
                    it.setForeground(QBrush(GREY))
                self.setItem(r, c, it)
            if src:
                index, sub, bit, pdo = src
                what = names(index, sub) if names else ""
                tip = "%s%s%s" % (obj, "  %s" % what if what else "",
                                  tr("\nin PDO 0x%04X") % pdo if pdo is not None else "")
                for c in (0, 1):
                    self.item(r, c).setToolTip(tip)
            if not self.readonly and run.writable(pin):
                self.setCellWidget(r, 4, self._setter(pin))
                settable = True
        # no Set column when nothing in it can be set (a drive's pins)
        self.setColumnHidden(4, self.readonly or not settable)
        fit_table(self)

    def _setter(self, pin):
        if pin.type == "bool":
            w = QCheckBox()
            w.setChecked(pin.value == "TRUE")
            w.toggled.connect(lambda on, p=pin: self.win.set_pin(p, on))
            return w
        w = QLineEdit(pin.value)
        w.setToolTip(tr("Type a value and press Enter"))
        w.returnPressed.connect(lambda p=pin, e=w: self.win.set_pin(p, e.text()))
        return w

    def update_values(self, pins):
        for name, r in self.rows.items():
            if name in pins:
                it = self.item(r, self.VALUE)
                if it.text() != pins[name].value:
                    it.setText(pins[name].value)


LANES = {"csp": [(N_("position"), "mm"), (N_("following error"), "mm"), (N_("velocity"), "mm/s")],
         "pp": [("position", "mm"), ("velocity", "mm/s")],
         "pv": [("position", "mm"), ("velocity", "mm/s")]}


def plot_values(mode, v, start):
    """{lane: value} of a drive's pins (v(name) -> text or None) for the
    plot: the position from where the test started, the following error
    (CSP: the command less the feedback) and the velocity."""
    try:
        fb = float(v("pos-fb"))
    except (TypeError, ValueError):
        return {}
    out = {"position": fb - start}
    if mode == "csp":
        try:
            out["following error"] = float(v("pos-cmd")) - fb
        except (TypeError, ValueError):
            pass
    try:
        out["velocity"] = float(v("velocity-fb"))
    except (TypeError, ValueError):
        pass
    return out


class Plot(QWidget):
    """The last seconds of a drive's position, following error and velocity,
    one strip each with its own scale."""

    SECONDS = 10.0
    @property
    def COLOURS(self):
        return {"position": THEMES[_current["theme"]]["bluetext"] if _current["theme"] == "dark"
                else "#2563eb", "following error": RED.name(), "velocity": GREEN.name()}

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(170)
        self.lanes = []
        self.samples = []      # (time, {lane: value})

    def reset(self, mode):
        self.lanes = LANES.get(mode, LANES["csp"])
        self.samples = []
        self.update()

    def add(self, values, now=None):
        now = time.monotonic() if now is None else now
        if values:
            self.samples = [x for x in self.samples if now - x[0] <= self.SECONDS] + [(now, values)]
            self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        n = max(len(self.lanes), 1)
        h, w = self.height() / n, self.width()
        p.setFont(mono())
        now = self.samples[-1][0] if self.samples else 0.0
        for i, (lane, unit) in enumerate(self.lanes):
            top = i * h
            pts = [(t, v[lane]) for t, v in self.samples if lane in v]
            p.setPen(QPen(QColor("#9ca3af"), 1))
            p.drawLine(0, int(top + h - 1), w, int(top + h - 1))
            if not pts:
                continue
            lo, hi = min(x[1] for x in pts), max(x[1] for x in pts)
            if hi - lo < 1e-9:
                lo, hi = lo - 0.5, hi + 0.5
            pad = (hi - lo) * 0.1
            lo, hi = lo - pad, hi + pad
            line = QPen(QColor(self.COLOURS.get(lane, "#000000")), 2)
            p.setPen(line)
            prev = None
            for t, val in pts:
                x = w - (now - t) / self.SECONDS * (w - 150) - 0
                y = top + 4 + (hi - val) / (hi - lo) * (h - 10)
                if prev:
                    p.drawLine(int(prev[0]), int(prev[1]), int(x), int(y))
                prev = (x, y)
            p.setPen(QPen(QColor(self.COLOURS.get(lane, "#000000"))))
            p.drawText(6, int(top + 14), "%s %+.3f %s" % (tr(lane), pts[-1][1], unit))
            p.drawText(6, int(top + h - 5), "%+.3f..%+.3f" % (lo + pad, hi - pad))
        p.end()


class RoundtripPlot(QWidget):
    """The frames' round trip of a Timing run (rtcheck roundtrip_stop()): per
    time (to the computer, on the wire) the share of frames per bin on a log
    scale, the cycle as a dashed line. A tooltip gives the bin under the
    mouse."""

    SERIES = (("computer", N_("Computer: send \u2192 answer received"), "#257de0", "#338ced"),
              ("wire", N_("Wire: NIC stamps (cables + slaves)"), "#f47230", "#e76624"))

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(280)
        self.setMouseTracking(True)
        self.rt = None
        self.caption = ""
        self.view = None        # (left, width, xmax, bin_us, {key: [counts]}, totals)

    def set_roundtrip(self, rt, caption=""):
        """\a caption: which run (its time, load and length), shown in the corner."""
        self.caption = caption
        self.rt = rt if rt and not rt.get("error") and (rt.get("computer") or rt.get("wire")) else None
        self.setVisible(self.rt is not None)
        self.update()

    def colour(self, i):
        return QColor(self.SERIES[i][3] if _current["theme"] == "dark" else self.SERIES[i][2])

    @staticmethod
    def nice(x):
        for e in range(0, 5):
            for m in (1, 2, 5):
                if m * 10 ** e >= x:
                    return m * 10 ** e
        return 100000

    def layout_view(self):
        from . import rtcheck
        rt = self.rt
        period = rt.get("period_us") or 0
        top_us = 0
        totals = {}
        for k, _, _, _ in self.SERIES:
            bins = rt.get(k) or []
            if bins:
                top_us = max(top_us, bins[-1][0] + 1)
            totals[k] = sum(c for _, c in bins) + (rt.get("over") or [0, 0])[0 if k == "computer" else 1]
        # the same scale for every run of a period, so that runs compare: two
        # cycles, unless frames came later (then up to the latest, 5 ms at most)
        span = max(period * 2, 200) if top_us <= max(period * 2, 200) else top_us
        step = self.nice(span / 8)
        xmax = min(5000, int(math.ceil(span / step) * step))
        bin_us = max(1, self.nice(xmax / 220))
        counts = {}
        for k, _, _, _ in self.SERIES:
            if rt.get(k) is None:
                continue
            c = [0] * (xmax // bin_us + 1)
            for us, n in rt[k]:
                c[min(len(c) - 1, us // bin_us)] += n
            counts[k] = c
        n = max([v for v in totals.values() if v] or [10])
        decades = max(3, min(8, int(math.ceil(math.log10(n)))))
        return xmax, bin_us, step, decades, counts, totals, rtcheck.roundtrip_summary(rt)

    def paintEvent(self, _event):
        if not self.rt:
            return
        xmax, bin_us, step, decades, counts, totals, sm = self.layout_view()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        text = self.palette().color(QPalette.WindowText)
        faint = QColor(text)
        faint.setAlpha(60)
        left, right, bottom = 64, 16, 40
        fm0 = self.fontMetrics()
        head = (fm0.height() + 2) if self.caption else 0     # the caption's line
        top = 46 + head
        w, h = self.width() - left - right, self.height() - top - bottom
        if w < 50 or h < 50:
            p.end()
            return

        def X(us):
            return left + us / xmax * w

        def Y(share):
            share = max(share, 10.0 ** -decades)
            return top + (-math.log10(share)) / decades * h
        # grid and axes
        p.setFont(self.font())
        fm = p.fontMetrics()
        for d in range(decades + 1):
            y = top + d / decades * h
            p.setPen(QPen(faint, 1))
            p.drawLine(int(left), int(y), int(left + w), int(y))
            p.setPen(QPen(text))
            lab = "1" if d == 0 else "10\u207b" + str(d).translate(SUPERSCRIPT)
            p.drawText(int(left - 6 - fm.width(lab)), int(y + fm.ascent() / 2 - 1), lab)
        us = 0
        while us <= xmax:
            x = X(us)
            p.setPen(QPen(faint, 1))
            p.drawLine(int(x), int(top + h), int(x), int(top + h + 4))
            p.setPen(QPen(text))
            lab = str(us)
            p.drawText(int(x - fm.width(lab) / 2), int(top + h + 4 + fm.ascent()), lab)
            us += step
        xl = tr("\u00b5s from send to answer back")
        p.drawText(int(left + w / 2 - fm.width(xl) / 2), int(self.height() - 4), xl)
        p.save()
        p.translate(14, top + h / 2)
        p.rotate(-90)
        p.drawText(int(-fm.width(tr("share of frames (log)")) / 2), 0, tr("share of frames (log)"))
        p.restore()
        # the cycle
        period = self.rt.get("period_us")
        if period and period <= xmax:
            pen = QPen(text, 1.2)
            pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.drawLine(int(X(period)), int(top), int(X(period)), int(top + h))
            lab = tr("one cycle (%s \u00b5s)") % rtcheck_number(period)
            p.drawText(int(X(period) + 4), int(top + fm.ascent()), lab)
        # the series, as stairs with gaps where a bin is empty
        for i, (k, name, _, _) in enumerate(self.SERIES):
            name = tr(name)
            c = counts.get(k)
            if not c or not totals.get(k):
                continue
            p.setPen(QPen(self.colour(i), 2))
            prev = None
            for b, n in enumerate(c):
                if not n:
                    prev = None
                    continue
                y = Y(n / totals[k])
                x0, x1 = X(b * bin_us), X(min(xmax, (b + 1) * bin_us))
                if prev is not None:
                    p.drawLine(int(x0), int(prev), int(x0), int(y))
                p.drawLine(int(x0), int(y), int(x1), int(y))
                prev = y
        # which run, on its own line above the legend
        if self.caption:
            p.setPen(QPen(text))
            p.drawText(int(left), int(8 + fm.ascent()), self.caption)
        # legend: one line per time with its figures (text in text colour)
        x = left
        for i, (k, name, _, _) in enumerate(self.SERIES):
            name = tr(name)
            st = sm.get(k)
            p.setPen(QPen(self.colour(i) if st else faint, 3))
            yy = 10 + head + i * (fm.height() + 2)
            p.drawLine(int(x), int(yy + fm.ascent() / 2), int(x + 18), int(yy + fm.ascent() / 2))
            p.setPen(QPen(text))
            if st is None:
                from . import rtcheck
                lab = "%s: %s" % (name, rtcheck.wire_missing(self.rt, short=True) if k == "wire" else tr("not available"))
            elif not st["frames"]:
                lab = tr("%s: no frames") % name
            else:
                lab = tr("%s: median %s \u00b5s, max %s%s") % (
                    name, st["median_us"], "%s \u00b5s" % st["max_us"] if st["max_us"] else tr("over 5000 \u00b5s"),
                    tr(", %d later than a cycle") % st["late"] if st.get("late") else "")
            p.drawText(int(x + 24), int(yy + fm.ascent()), lab)
        p.end()
        self.view = (left, w, xmax, bin_us, counts, totals)

    def mouseMoveEvent(self, event):
        from PyQt5.QtWidgets import QToolTip
        if not self.view:
            return
        left, w, xmax, bin_us, counts, totals = self.view
        us = (event.x() - left) / w * xmax if w else -1
        if us < 0 or us > xmax:
            QToolTip.hideText()
            return
        b = int(us // bin_us)
        lines = ["%d-%d \u00b5s" % (b * bin_us, (b + 1) * bin_us)]
        for k, name, _, _ in self.SERIES:
            name = tr(name)
            c = counts.get(k)
            if c is not None and b < len(c):
                lines.append(tr("%s: %d frames") % (name, c[b]))
        QToolTip.showText(event.globalPos(), "\n".join(lines), self)


def roundtrip_caption(run):
    """The run a round trip figure is of: when, the load, how long."""
    from . import rtcheck
    if run is None:
        return ""
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(run.started)) if run.started else ""
    secs = run.stats[0].seconds if run.stats else run.seconds
    return " \u00b7 ".join(x for x in (when, rtcheck.load_text(run.load), rtcheck.duration_text(secs)) if x)


SUPERSCRIPT = str.maketrans("0123456789", "\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079")


def rtcheck_number(x):
    from . import rtcheck
    return rtcheck.number_text(x)


class MoveCard(Card):
    """Moving one drive: limits written to it, hold-to-enable, and by its
    mode: jog (CSP), steps (PP) or run (PV); home if it has hm."""

    SETTINGS = [("scale", N_("Scale (counts per mm)"), 0.000001, 1e9, 6),
                ("max-velocity", N_("Max velocity (mm/s)"), 0.01, 100, 2),
                ("max-acceleration", N_("Max acceleration (mm/s²)"), 0.1, 5000, 1),
                ("travel", N_("Travel from start (± mm)"), 0.1, 500, 1),
                ("following-error", N_("Stop at following error (mm)"), 0.01, 100, 2)]

    def __init__(self, win):
        super().__init__(tr("Move"))
        self.win = win
        self.slave = None
        self.plot_for = None
        # before: the limits
        self.setup = QWidget()
        form = QFormLayout(self.setup)
        form.setContentsMargins(0, 0, 0, 0)
        self.fields = {}
        self.axis = QuietCombo()
        self.axis.setToolTip(tr("The drive has several axes: the one to move"))
        self.axis.currentIndexChanged.connect(lambda _i: self.slave and self.show_drive(self.slave))
        form.addRow(tr("Axis"), self.axis)
        self.axis_row = form
        for key, text, lo, hi, dec in self.SETTINGS:
            text = tr(text)
            box = QDoubleSpinBox()
            box.setRange(lo, hi)
            box.setDecimals(dec)
            box.setValue(drivetest.DEFAULTS[key])
            if key == "following-error":
                box.setToolTip(tr("A coarse check that the drive follows at all (CSP): the drive is "
                               "stopped when |pos-cmd - pos-fb| is larger, in the servo thread, as "
                               "LinuxCNC's FERROR does. Nothing is written to the drive; its own "
                               "window is left as it is. The exact FERROR comes from the Response "
                               "card."))
            form.addRow(text, box)
            self.fields[key] = box
        self.prepare = QPushButton(tr("Write limits to the drive"))
        self.prepare.setObjectName("primary")
        self.prepare.setToolTip(tr("Reads the drive's own values, writes the workbench's limits to it, and "
                                "sets velocity, acceleration and travel in HAL. The drive stays "
                                "disabled; its values are written back at the end."))
        self.prepare.clicked.connect(self.do_prepare)
        form.addRow(self.prepare)
        # the mode to move in: above both parts, so that it can be changed with the limits
        # written too (they are then written again for that mode)
        self.mode_row = QWidget()
        mr = QHBoxLayout(self.mode_row)
        mr.setContentsMargins(0, 0, 0, 0)
        mr.addWidget(label(tr("Mode")))
        self.mode = QuietCombo()
        self.mode.setToolTip(tr("The mode to move the drive in: its Mode of operation, or one it can also "
                             "switch to (opmode-cmd; the process data stay as they are). Switched "
                             "while the drive is disabled, and back at Done."))
        self.mode.currentIndexChanged.connect(self.mode_changed)
        mr.addWidget(self.mode)
        mr.addStretch(1)
        self.add(self.mode_row)
        self.add(self.setup)
        self.unsupported = self.add(label("", "hint", wrap=True))

        # then: moving
        self.moving = QWidget()
        ml = QVBoxLayout(self.moving)
        ml.setContentsMargins(0, 0, 0, 0)
        self.hold = QPushButton(tr("Hold to enable (no motion)"))
        self.hold.setObjectName("hold")
        self.hold.setToolTip(tr("Enables the drive while held, without moving it: to see that it "
                             "reaches \"Operation enabled\". Not needed for jogging."))
        self.hold.pressed.connect(lambda: self.enable(True))
        self.hold.released.connect(lambda: self.enable(False))
        ml.addWidget(self.hold)
        ml.addWidget(label(tr("Every button here enables the drive only while it is held; release "
                           "to stop. Use one at a time: the jog buttons enable the drive by "
                           "themselves."), "hint", wrap=True))
        self.jog_row = QWidget()
        jog = QHBoxLayout(self.jog_row)
        jog.setContentsMargins(0, 0, 0, 0)
        self.jog_minus = QPushButton(tr("– Jog"))
        self.jog_plus = QPushButton(tr("Jog +"))
        for b, sign in ((self.jog_minus, -1), (self.jog_plus, 1)):
            b.pressed.connect(lambda s=sign: self.jog(s))
            b.released.connect(lambda: self.enable(False))
            jog.addWidget(b)
        jog.addWidget(label(tr("Step"), "hint"))
        self.step = QuietCombo()
        for st in ("0.1", "1", "5"):
            self.step.addItem(tr("%s mm") % st, float(st))
        self.step.setCurrentIndex(1)
        jog.addWidget(self.step)
        ml.addWidget(self.jog_row)
        self.run_row = QWidget()
        rr = QHBoxLayout(self.run_row)
        rr.setContentsMargins(0, 0, 0, 0)
        self.run_minus = QPushButton(tr("– Run"))
        self.run_plus = QPushButton(tr("Run +"))
        for b, sign in ((self.run_minus, -1), (self.run_plus, 1)):
            b.setToolTip(tr("Hold alone: enables the drive and runs it at the max velocity; release "
                         "to stop (it ramps down with its own deceleration)"))
            b.pressed.connect(lambda s=sign: self.run_velocity(s))
            b.released.connect(lambda: self.enable(False))
            rr.addWidget(b)
        rr.addStretch(1)
        ml.addWidget(self.run_row)
        self.home_button = QPushButton(tr("Home (hold)"))
        self.home_button.setToolTip(tr("Hold alone: enables the drive and homes it by its own "
                                    "method (0x6098); releasing stops the homing"))
        self.home_button.pressed.connect(self.home)
        self.home_button.released.connect(lambda: self.enable(False))
        # what the homing does and the user's word come before the button:
        # the button is greyed until a homing that moves the axis is allowed
        self.home_info = label("", "hint", wrap=True)
        ml.addWidget(self.home_info)
        self.home_ok = QCheckBox(tr("The homing may move the axis"))
        self.home_ok.setToolTip(tr("The drive's homing method drives the axis to a switch or a stop. "
                                "Tick it only when the axis is free to move that way and the "
                                "emergency stop is within reach."))
        self.home_ok.toggled.connect(self.home_allowed)
        ml.addWidget(self.home_ok)
        ml.addWidget(self.home_button)
        row = QHBoxLayout()
        self.reset = QPushButton(tr("Reset fault"))
        self.reset.pressed.connect(lambda: self.fault_reset(True))
        self.reset.released.connect(lambda: self.fault_reset(False))
        row.addWidget(self.reset)
        self.done = QPushButton(tr("Done: put the drive's limits back"))
        self.done.clicked.connect(self.do_restore)
        row.addWidget(self.done)
        ml.addLayout(row)
        self.where = label("", "mono")
        self.where.setFont(mono())
        ml.addWidget(self.where)
        self.plot = Plot()
        ml.addWidget(self.plot)
        self.add(self.moving)
        self.lay.addStretch(1)

    def axis_name(self):
        """The pin prefix of the axis chosen (the slave's name for one axis)."""
        names = config.axes(self.slave)
        i = self.axis.currentIndex() if self.axis.count() == len(names) else 0
        return names[max(i, 0)] if names else None

    def test(self):
        return self.win.drive_tests.get(self.axis_name()) if self.slave else None

    def show_drive(self, slave):
        names = config.axes(slave)
        if slave is not self.slave or self.axis.count() != len(names):
            self.axis.blockSignals(True)
            self.axis.clear()
            self.axis.addItems(names)
            self.axis.blockSignals(False)
        self.axis.setVisible(len(names) > 1)
        self.axis_row.labelForField(self.axis).setVisible(len(names) > 1)
        self.slave = slave
        run = self.win.test
        ok = run is not None and not run.watching and drivetest.testable(slave)
        dt = self.test()
        modes = drivetest.move_modes(slave)
        if [self.mode.itemData(i) for i in range(self.mode.count())] != modes:
            self.mode.blockSignals(True)
            self.mode.clear()
            for i, m in enumerate(modes):
                self.mode.addItem(m.upper() if i else tr("%s (Mode of operation)") % m.upper(), m)
            self.mode.blockSignals(False)
        if dt is not None and dt.prepared and self.mode.currentData() != dt.mode:
            self.mode.blockSignals(True)
            self.mode.setCurrentIndex(max(self.mode.findData(dt.mode), 0))
            self.mode.blockSignals(False)
        self.mode_row.setVisible(ok and len(modes) > 1)
        mode = dt.mode if dt is not None and dt.prepared else self.mode.currentData()
        self.setup.setVisible(ok and (dt is None or not dt.prepared))
        self.moving.setVisible(dt is not None and dt.prepared)
        homes = dt is not None and dt.prepared and dt.homes
        self.home_info.setVisible(bool(homes))
        stays = homes and dt.homing_method in drivetest.HOMING_STAYS
        self.home_ok.setVisible(bool(homes) and not stays)
        if homes:
            self.home_info.setText(tr("Homing: ") + drivetest.homing_text(dt.homing_method))
            self.home_ok.blockSignals(True)
            self.home_ok.setChecked(dt.home_moves_ok)
            self.home_ok.blockSignals(False)
        self.home_gate(dt if homes else None)
        if dt is not None and dt.prepared and self.plot_for != (dt.name, dt.mode):
            self.plot_for = (dt.name, dt.mode)
            self.plot.reset(dt.mode)
        self.jog_row.setVisible(mode in ("csp", "pp"))
        self.run_row.setVisible(mode == "pv")
        self.home_button.setVisible(drivetest.can_home(slave))
        tip = (tr("Hold alone (not with Hold to enable): enables the drive and moves one step; "
               "hold until the step is done, release to stop"))
        if mode == "pp":
            tip += tr(". In PP the drive plans the step itself, from where it stands")
        for b in (self.jog_minus, self.jog_plus):
            b.setToolTip(tip)
        if run is not None and run.watching:
            self.unsupported.setText(tr("LinuxCNC is only watched: nothing here moves the drive."))
        elif not ok:
            self.unsupported.setText(tr("Only cia402 drives in CSP, PP or PV, or with hm in their "
                                     "modes, can be moved on the workbench."))
        else:
            self.unsupported.setText("")
            if dt is None:
                j = next((x for x in integrate.joints(self.win.session.cfg)
                          if x.get("slave") == self.axis_name() and x.get("scale")), None)
                if j is not None:
                    self.fields["scale"].setValue(float(j["scale"]))
                    self.fields["scale"].setToolTip(tr("The joint's scale ([JOINT_%d]SCALE)") % j["joint"])
                else:
                    scale = drivetest.hal_scale(os.path.dirname(os.path.abspath(
                        self.win.session.ini_path)) if self.win.session.ini_path else "",
                        self.axis_name())
                    if scale:
                        self.fields["scale"].setValue(scale)
                        self.fields["scale"].setToolTip(tr("From the configuration's HAL files"))
        self.unsupported.setVisible(bool(self.unsupported.text()))
        self.win.test_page.show_limits(dt)
        if getattr(self.win.test_page, "response", None) is not None:
            self.win.test_page.response.show_drive(slave)

    def settings(self):
        return {k: box.value() for k, box in self.fields.items()}

    def mode_changed(self, _i):
        """Another mode chosen. With the limits written: the drive's own values back, then
        the limits written again for that mode (the drive is disabled: every button here
        enables it only while held)."""
        if not self.slave:
            return
        dt = self.test()
        mode = self.mode.currentData()
        if dt is not None and dt.prepared and mode and mode != dt.mode:
            failed = dt.restore()
            del self.win.drive_tests[dt.name]
            if failed:
                QMessageBox.warning(self, TITLE, tr("Not all of the drive's values could be written back; "
                                    "they are kept in %s:\n%s") % (drivetest.RESTORE_FILE, "\n".join(failed)))
            else:
                again = drivetest.DriveTest(dt.run, dt.slave, dt.coe, dt.settings, axis=dt.axis,
                                            home_hold=dt.home_hold, mode=mode)
                try:
                    again.prepare()
                    self.win.drive_tests[again.name] = again
                except (testmode.TestError, tool.ToolError) as e:
                    QMessageBox.warning(self, TITLE, tr("The drive was not prepared:\n%s") % e)
        self.show_drive(self.slave)

    def do_prepare(self):
        run, s = self.win.test, self.slave
        if run is None or s is None:
            return
        if self.fields["scale"].value() == 1.0 and QMessageBox.question(
                self, TITLE, tr("The scale is 1 count per mm, so a 1 mm step is 1 count and nothing "
                "seems to move (the velocity is in counts too). Enter the drive's counts per "
                "mm in the Scale field first.\n\nContinue with a scale of 1?"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        b = self.win.session.bus.get(s["position"])
        axis = max(self.axis.currentIndex(), 0)
        names = config.axes(s)
        drive = names[axis] if axis < len(names) else s.get("name")
        joint = next((j.get("joint") for j in integrate.joints(self.win.session.cfg)
                      if j.get("slave") == drive), None)
        # a joint that homes through cia402_homecomp: the test homes as it would
        hold = joint is not None and integrate.joint_homing(self.win.session.cfg, joint) == "homecomp"
        dt = drivetest.DriveTest(run, s, b.coe if b else None, self.settings(),
                                 axis=axis, home_hold=hold, mode=self.mode.currentData())
        try:
            dt.prepare()
        except (testmode.TestError, tool.ToolError) as e:
            QMessageBox.warning(self, TITLE, tr("The drive was not prepared:\n%s") % e)
            return
        self.win.drive_tests[dt.name] = dt
        self.show_drive(s)

    def do_restore(self):
        dt = self.test()
        if dt is None:
            return
        failed = dt.restore()
        del self.win.drive_tests[dt.name]
        if failed:
            QMessageBox.warning(self, TITLE, tr("Not all of the drive's values could be written back; "
                                "they are kept in %s:\n%s") % (drivetest.RESTORE_FILE,
                                                             "\n".join(failed)))
        else:
            self.win.status(tr("The drive's own limits are back"))
        self.show_drive(self.slave)

    def enable(self, on):
        dt = self.test()
        if dt is None:
            return
        try:
            dt.enable(on)
        except testmode.TestError as e:
            self.win.status(str(e))

    def jog(self, sign):
        dt = self.test()
        if dt is None:
            return
        try:
            dt.enable(True)
            dt.jog(sign * self.step.currentData())
            self.win.tested_drives.add(dt.name)
        except testmode.TestError as e:
            self.win.status(str(e))

    def run_velocity(self, sign):
        dt = self.test()
        if dt is None:
            return
        try:
            dt.enable(True)
            dt.run_velocity(sign)
        except testmode.TestError as e:
            self.win.status(str(e))

    def home_allowed(self, on):
        dt = self.test()
        if dt is not None:
            dt.home_moves_ok = on
            self.home_gate(dt)

    def home_gate(self, dt):
        """The Home button is greyed while the homing would be refused (a
        method that moves the axis, the box not ticked), so that it is not
        pressed in vain: a press used to enable the drive first."""
        why = dt.home_refused() if dt is not None and dt.prepared and dt.homes else None
        self.home_button.setEnabled(why is None)
        self.home_button.setToolTip(
            tr("Tick \"The homing may move the axis\" above first: this method moves the axis")
            if why is not None else
            tr("Hold alone: enables the drive and homes it by its own method (0x6098); "
            "releasing stops the homing"))

    def home_finished(self, dt, result, follows=None):
        """A homing ended: the Home button says how it went, until the next
        one. follows: whether the drive followed its target afterwards (None:
        not checked)."""
        ok = result == "homed"
        from . import bringup
        pos = (getattr(dt, "slave", None) or {}).get("position")
        if isinstance(pos, int) and hasattr(self.win, "bringup_seen"):
            seen = self.win.bringup_seen.setdefault(pos, bringup.Seen())
            seen.homed = "homed" if ok else "error"
            seen.follows_after = follows if ok else None
            if self.win.slave_page.position == pos:
                self.win.slave_page.show_bringup()
        if ok and follows is False:
            if self.test() is dt:
                self.home_state("home-failed", tr("⚠ Homed, but the drive did not follow"))
            self.win.status(
                tr("%s: homed, but afterwards the drive did not follow its target (moved %g both "
                "ways): it may need enabling again after this homing method. Tick \"Enable the "
                "drive again after homing\" on its page (Homing by the drive), %s, and home "
                "again.") % (dt.name, drivetest.FOLLOW_STEP, self.win.keep_hint()))
            return
        if self.test() is dt:
            self.home_state("home-ok" if ok else "home-failed",
                            tr("✓ Homed: position is 0") if ok else tr("✕ Homing failed"))
        self.win.status((tr("%s: homing done%s") if ok else tr("%s: homing failed%s")) % (dt.name,
                        (tr("; the drive follows its target, the position is the homed one and "
                         "the drive is disabled") if follows else
                         tr("; the position is the homed one and the drive is disabled")) if ok else
                        tr(" (the drive reported an error)")))

    def home_state(self, name, text):
        self.home_button.setObjectName(name)
        self.home_button.setText(text)
        self.home_button.style().unpolish(self.home_button)
        self.home_button.style().polish(self.home_button)

    def home(self):
        dt = self.test()
        if dt is None:
            return
        self.home_state("", tr("Home (hold)"))
        try:
            dt.home()   # refused before the drive is enabled
            dt.enable(True)
        except testmode.TestError as e:
            self.win.status(str(e))

    def fault_reset(self, on):
        dt = self.test()
        if dt is not None:
            try:
                dt.fault_reset(on)
            except testmode.TestError as e:
                self.win.status(str(e))

    def update_values(self, v):
        dt = self.test()
        if dt is None or not dt.prepared:
            return
        self.plot.add(plot_values(dt.mode, v, dt.start))
        try:
            fb = float(v("pos-fb"))
        except (TypeError, ValueError):
            return
        if dt.mode == "pv":
            text = tr("position %+.3f mm from start, velocity %s mm/s") % (
                fb - dt.start, v("velocity-fb") or "?")
        else:
            text = tr("position %+.3f mm from start, target %+.3f mm") % (
                fb - dt.start, dt.target - dt.start)
            if dt.mode == "pp":
                text += tr(", done") if v("pp-done") == "TRUE" else ""
        if dt.homes:
            text += tr("\nhoming: %s") % (tr("in progress") if v("stat-homing") == "TRUE" else
                                       "error" if v("home-error") == "TRUE" else
                                       "homed" if v("stat-homed") == "TRUE" else tr("not homed"))
        self.where.setText(text)


class RecordingPlot(QWidget):
    """A response recording over its whole length: the command and the
    position, the following error (LinuxCNC's, and the drive's own when
    recorded), and the torque; the previous recording's following error in
    grey behind the new one."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(220)
        self.rec = self.prev = None

    def show_recording(self, rec, prev=None):
        self.rec, self.prev = rec, prev
        self.update()

    @staticmethod
    def lanes(rec):
        """[(title, unit, [(name, values, colour)])] of a recording."""
        d = rec.data
        err = [c - f for c, f in zip(d["cmd"], d["fb"])]
        start = d["cmd"][0] if d["cmd"] else 0.0
        blue = THEMES[_current["theme"]]["bluetext"] if _current["theme"] == "dark" else "#2563eb"
        out = [(N_("position"), "mm", [(N_("command"), [x - start for x in d["cmd"]], "#9ca3af"),
                                    (N_("position"), [x - start for x in d["fb"]], blue)]),
               (N_("following error"), "mm", [("LinuxCNC", err, RED.name())])]
        if "drive-error" in d:
            sc = float(rec.meta.get("scale") or 1.0) or 1.0
            out[1][2].append((N_("drive (0x60F4)"), [x / sc for x in d["drive-error"]], AMBER.name()))
        if "torque" in d:
            out.append((N_("torque"), "%", [("0x6077", [x / 10.0 for x in d["torque"]], GREEN.name())]))
        return out

    def paintEvent(self, _event):
        if self.rec is None or not len(self.rec):
            return
        p = QPainter(self)
        p.setFont(mono())
        lanes = self.lanes(self.rec)
        prev_err = None
        if self.prev is not None and len(self.prev):
            pd = self.prev.data
            prev_err = [c - f for c, f in zip(pd["cmd"], pd["fb"])]
        n = len(lanes)
        h, w = self.height() / n, self.width()
        period = (self.rec.meta.get("period-ns") or 1000000) / 1e9
        length = max(len(self.rec), len(prev_err or [])) or 1
        for i, (title, unit, series) in enumerate(lanes):
            top = i * h
            values = [v for _, vals, _ in series for v in vals]
            if title == "following error" and prev_err:
                values += prev_err
            lo, hi = min(values), max(values)
            if hi - lo < 1e-9:
                lo, hi = lo - 0.5, hi + 0.5
            pad = (hi - lo) * 0.08
            lo, hi = lo - pad, hi + pad
            p.setPen(QPen(QColor("#9ca3af"), 1))
            p.drawLine(0, int(top + h - 1), w, int(top + h - 1))
            if lo < 0 < hi:
                y0 = top + 4 + hi / (hi - lo) * (h - 10)
                p.setPen(QPen(QColor("#9ca3af"), 1, Qt.DotLine))
                p.drawLine(0, int(y0), w, int(y0))
            drawn = ([("previous", prev_err, "#9ca3af")] if title == "following error" and prev_err
                     else []) + series
            for _name, vals, colour in drawn:
                p.setPen(QPen(QColor(colour), 1.5))
                step = max(len(vals) // max(w, 1), 1)
                prev = None
                for k in range(0, len(vals), step):
                    x = k / length * w
                    y = top + 4 + (hi - vals[k]) / (hi - lo) * (h - 10)
                    if prev:
                        p.drawLine(int(prev[0]), int(prev[1]), int(x), int(y))
                    prev = (x, y)
            p.setPen(QPen(QColor(series[-1][2])))
            p.drawText(6, int(top + 14), "%s (%s): %s" % (tr(title), unit, ", ".join(
                tr(s[0]) for s in drawn)))
            p.drawText(6, int(top + h - 5), "%+.4f..%+.4f" % (lo + pad, hi - pad))
        p.setPen(QPen(QColor("#9ca3af")))
        p.drawText(int(w - 70), int(self.height() - 5), "%.2f s" % (length * period))
        p.end()


class SwitchCard(Card):
    """A drive's home and limit switches as it sees them, live during the workbench:
    the three bits of 0x60FD the standard gives them, or, when the slave names bits
    of 0x60FD as pins, those bits (a drive with its switches elsewhere). Nothing
    moves. Which input is which, and its polarity, is the maker's own: set under
    Settings, watched as pins or on the SDO card."""

    PER_ROW = 8

    def __init__(self, win):
        super().__init__(tr("Switches"), tr("The drive's home and limit switches as it sees them "
                         "(0x60FD, or its bit pins), live. Nothing moves."))
        self.win = win
        self.slave = None
        self.boxes = []
        self.lamps = {}         # 0x60FD bit -> its box
        holder = QWidget()
        self.grid = QGridLayout(holder)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setAlignment(Qt.AlignLeft)
        self.add(holder)
        self.hint = label("", "hint", wrap=True)
        self.add(self.hint)
        self.missing = label("", "hint", wrap=True)
        self.add(self.missing)
        mrow = QHBoxLayout()
        self.watch_button = QPushButton(tr("Watch 0x60FD on the SDO card"))
        self.watch_button.setToolTip(tr("Read the drive's digital inputs once a second by SDO, "
                                     "without changing its process data"))
        self.watch_button.clicked.connect(self.watch_by_sdo)
        mrow.addWidget(self.watch_button)
        mrow.addStretch(1)
        self.add(mrow)

    def watch_by_sdo(self):
        if self.slave is not None:
            self.win.test_page.watch_sdo(self.slave.get("position"), 0x60FD, 0)

    def _make_lamps(self, boxes):
        for box in self.lamps.values():
            self.grid.removeWidget(box)
            box.deleteLater()
        self.lamps = {}
        standard = {bit: text for _, bit, text in switches.FUNCTIONS}
        for n, b in enumerate(boxes):
            box = QLabel(b.text)
            box.setProperty("box", "off")
            box.setAlignment(Qt.AlignCenter)
            if b.kind:
                tip = tr("0x60FD bit %d: lit while the drive sees the %s") % (b.bit, switches.TEXT[b.kind])
            else:
                tip = tr("0x60FD bit %d, pin %s: lit while the drive sees that input on") % (b.bit, b.text)
                if b.bit in standard:
                    tip += tr(" (the standard's %s)") % standard[b.bit]
            box.setToolTip(tip)
            self.grid.addWidget(box, n // self.PER_ROW, n % self.PER_ROW)
            self.lamps[b.bit] = box

    def show_drive(self, slave):
        self.slave = slave
        self.boxes = switches.boxes(slave)
        self._make_lamps(self.boxes)
        has = bool(self.boxes)
        own = has and switches.entry(slave).get("split")
        self.hint.setVisible(has)
        self.missing.setVisible(not has)
        self.watch_button.setVisible(not has)
        self.missing.setText("" if has else
                             tr("0x60FD (Digital inputs) is not in the drive's process data, or has no "
                             "pin: add it on the drive's page (Process data), or watch it by SDO."))
        need = switches.needed(slave) if slave else []
        needs = (tr(" The homing method chosen needs the %s.") % tr(" and the ").join(switches.TEXT[k] for k in need)
                 if need else "")
        if own:
            self.hint.setText(
                tr("A box per bit of 0x60FD that has a pin (Process data), named after its pin: it "
                "changes colour (green) while the drive sees that input on.%s If a switch's box "
                "stays grey, the drive's settings decide which input it is (its manual, under "
                "digital inputs; set it under Settings).") % needs)
        else:
            self.hint.setText(
                tr("A box changes colour (green) while the drive sees that switch pressed: press the "
                "home switch and the Home switch box lights up, let go and it turns grey again.%s "
                "If it stays grey, the drive's settings decide which input is the home switch "
                "(its manual, under digital inputs; set it under Settings).") % needs)

    @staticmethod
    def _light(box, on):
        want = "on" if on else "off"
        if box.property("box") != want:
            box.setProperty("box", want)
            restyle(box)

    def update_values(self, v):
        if self.slave is None:
            return
        for bit, on in switches.read(self.boxes, v).items():
            self._light(self.lamps[bit], on)


class ResponseCard(Card):
    """Measuring a CSP drive's response (response.py): a test move recorded
    every servo cycle, and what the following error is made of. Changes
    nothing in the drive; the move runs only while the button is held."""

    FIELDS = [("distance", N_("Distance (mm, ±)"), -1000, 1000, 2),
              ("velocity", N_("Velocity (mm/s)"), 0.1, 5000, 1),
              ("acceleration", N_("Acceleration (mm/s²)"), 1, 100000, 0),
              ("repeats", N_("Back and forth (times)"), 1, 20, 0),
              ("dwell", N_("Dwell at each end (s)"), 0.1, 5, 1)]

    def __init__(self, win):
        super().__init__(tr("Response"), tr("A test move recorded every servo cycle: how far the drive "
                         "lags and why. Nothing in the drive is changed."))
        self.win = win
        self.measurement = None
        self.last = None        # the last Recording, for the next one's grey line
        self.for_drive = None
        top = QHBoxLayout()
        form = CompactForm()
        self.fields = {}
        for key, text, lo, hi, dec in self.FIELDS:
            text = tr(text)
            box = QDoubleSpinBox()
            box.setRange(lo, hi)
            box.setDecimals(dec)
            box.setValue(response.DEFAULTS[key])
            form.addRow(text, box)
            self.fields[key] = box
        top.addLayout(form)
        side = QVBoxLayout()
        self.objects = label("", "hint", wrap=True)
        side.addWidget(self.objects)
        self.add_button = QPushButton(tr("Add them to the process data"))
        self.add_button.setToolTip(tr("Adds the objects to the drive's first input PDO in the "
                                   "configuration; they are recorded once the workbench is started again"))
        self.add_button.clicked.connect(self.add_objects)
        side.addWidget(self.add_button)
        self.measure = QPushButton(tr("Measure (hold)"))
        self.measure.setObjectName("hold")
        self.measure.setToolTip(tr("Hold alone: enables the drive and moves it out by the distance and "
                                "back, at the velocity and acceleration above, recording every "
                                "cycle; releasing stops it"))
        self.measure.pressed.connect(self.start)
        self.measure.released.connect(self.release)
        side.addWidget(self.measure)
        self.progress = label("", "hint", wrap=True)
        side.addWidget(self.progress)
        side.addStretch(1)
        top.addLayout(side, 1)
        self.add(top)
        self.add(label(tr("The drive's limits on the Move card hold here too: raise its following "
                       "error and max torque for a fast move, or the drive stops it. The travel "
                       "limits the distance."), "hint", wrap=True))
        self.plot = RecordingPlot()
        self.add(self.plot)
        self.result = label("", "mono", wrap=True)
        self.result.setFont(mono())
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.add(self.result)
        self.saved = label("", "hint", wrap=True)
        self.saved.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.add(self.saved)
        # LinuxCNC's feedforward (0x60B1 / 0x60B2): tried in the test's HAL, kept in the file
        self.ff_box = QWidget()
        fl = QVBoxLayout(self.ff_box)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(label(tr("Feedforward from LinuxCNC"), "rule"))
        frow = QHBoxLayout()
        self.ff_fields = {}
        for key, text, tip in (
                ("velocity", tr("Velocity"), tr("ff-velocity-gain: the share of the command's velocity "
                 "written to 0x60B1 (1.0 for all of it)")),
                ("torque", tr("Torque per acceleration (% per mm/s²)"),
                 tr("ff-torque-per-accel: written to 0x60B2 times the command's acceleration; a "
                 "measurement with the torque (0x6077) recorded fills it in")),
                ("torque-max", tr("Limit (%)"), tr("ff-torque-max: the torque offset's limit, % of rated"))):
            frow.addWidget(QLabel(text))
            box = QLineEdit()
            box.setMaximumWidth(110)
            box.setToolTip(tip)
            frow.addWidget(box)
            self.ff_fields[key] = box
        frow.addStretch(1)
        fl.addLayout(frow)
        brow = QHBoxLayout()
        self.ff_try = QPushButton(tr("Try on the workbench"))
        self.ff_try.setToolTip(tr("Sets the drive's ff-* parameters in the workbench's HAL; measure again "
                               "to see the difference. The drive must be set to use 0x60B1 / 0x60B2 "
                               "(a vendor setting in its Settings)."))
        self.ff_try.clicked.connect(lambda: self.try_feedforward())   # not clicked's bool
        brow.addWidget(self.ff_try)
        self.ff_off = QPushButton(tr("Off"))
        self.ff_off.setToolTip(tr("Feedforward 0 on the workbench"))
        self.ff_off.clicked.connect(lambda: self.feedforward_off())
        brow.addWidget(self.ff_off)
        self.ff_keep = QPushButton(tr("Keep in the configuration"))
        self.ff_keep.setToolTip(tr("Writes the values as cia402.feedforward of the slave; Write "
                                   "(LinuxCNC tab) keeps it and sets the joint's velo-scale for it"))
        self.ff_keep.clicked.connect(lambda: self.keep_feedforward())
        brow.addWidget(self.ff_keep)
        brow.addStretch(1)
        fl.addLayout(brow)
        self.ff_now = label("", "hint", wrap=True)
        fl.addWidget(self.ff_now)
        self.ff_box.hide()
        self.add(self.ff_box)
        # the drive's settings that may explain the result (tuning.py)
        row = QHBoxLayout()
        self.look = QPushButton(tr("Look for settings in the drive"))
        self.look.setToolTip(tr("Reads the drive's settings whose names suggest a filter, a gain or "
                             "feedforward; what the measurement points at comes first, and what "
                             "the notes on the device say of one shows with it. Nothing is written."))
        self.look.clicked.connect(self.look_for_settings)
        row.addWidget(self.look)
        # a tuning program made for this drive (externaltune.py)
        self.external = QPushButton()
        self.external.clicked.connect(lambda: self.external_tune())
        row.addWidget(self.external)
        row.addStretch(1)
        self.add(row)
        # trying the chosen one: written in RAM, the drive's own value kept;
        # above the table, which can be taller than the window (it was under it, out of sight)
        self.try_row = QWidget()
        try_lay = QHBoxLayout(self.try_row)
        try_lay.setContentsMargins(0, 0, 0, 0)
        self.try_label = label("", "hint")
        try_lay.addWidget(self.try_label)
        self.try_value = QLineEdit()
        self.try_value.setMaximumWidth(140)
        self.try_value.returnPressed.connect(self.try_setting)
        try_lay.addWidget(self.try_value)
        self.try_button = QPushButton(tr("Try it (write to the drive's RAM)"))
        self.try_button.setToolTip(tr("Writes the value to the drive with the drive disabled; its own "
                                   "value is kept and put back by Undo, or when the workbench stops"))
        self.try_button.clicked.connect(self.try_setting)
        try_lay.addWidget(self.try_button)
        try_lay.addStretch(1)
        self.try_row.hide()
        self.add(self.try_row)
        self.trials_title = label(tr("Being tried in the drive (RAM). Measure again to see the "
                                  "difference; keep a value that helps, undo one that does not."),
                                  "hint", wrap=True)
        self.trials_title.hide()
        self.add(self.trials_title)
        self.trials_table = QTableWidget(0, 5)
        self.trials_table.setHorizontalHeaderLabels(["Object", tr("Name"), tr("Drive's own"), tr("Trying"), ""])
        self.trials_table.verticalHeader().hide()
        self.trials_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.trials_table.horizontalHeader().setStretchLastSection(True)
        self.trials_table.hide()
        self.add(self.trials_table)
        self.settings_table = QTableWidget(0, 4)
        self.settings_table.setHorizontalHeaderLabels(["Object", tr("Name"), tr("Now"), tr("Why look at it")])
        self.settings_table.verticalHeader().hide()
        self.settings_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.settings_table.horizontalHeader().setStretchLastSection(True)
        self.settings_table.setWordWrap(True)
        self.settings_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.settings_table.setSelectionMode(QTableWidget.SingleSelection)
        self.settings_table.itemSelectionChanged.connect(self.setting_chosen)
        self.settings_table.hide()
        self.add(self.settings_table)
        self.found = []         # the candidates shown in the settings table
        self.last_res = None    # the analysis of self.last
        self.settings_hint = label(tr("Try one at a time: write it in the SDO card on this page (the "
                                   "drive keeps it in RAM until it is switched off), then measure "
                                   "again; the last measurement stays grey in the plot. One that "
                                   "helps belongs in the slave's Settings, which ecat writes at "
                                   "every start."), "hint", wrap=True)
        self.settings_hint.hide()
        self.add(self.settings_hint)
        self.kinds = []         # what the last result points at, most first

    def drive(self):
        return self.win.test_page.move.test()

    def show_drive(self, slave):
        dt = self.drive()
        ok = dt is not None and dt.prepared and dt.mode == "csp" and not self.win.test.watching \
            if self.win.test is not None else False
        self.setVisible(bool(ok))
        if not ok:
            return
        if self.for_drive != dt.name:
            self.for_drive, self.last = dt.name, None
            self.plot.show_recording(None)
            self.result.setText("")
            self.saved.setText("")
            self.kinds = []
            self.last_res = None
            self.found = []
            self.settings_table.setRowCount(0)
            self.settings_table.hide()
            self.settings_hint.hide()
            self.try_row.hide()
        self.show_trials()
        have = response.measure_entries(slave, dt.axis)
        missing = response.missing_objects(slave, self.win.session.dictionary(slave["position"]),
                                           dt.axis)
        missing = [m for m in missing if m[1] not in have]
        text = tr("Recorded: pos-cmd, pos-fb%s.") % "".join(
            ", %s" % tr(response.MEASURE_OBJECTS[i - dt.axis * config.AXIS_OFFSET][1])
            for i, _e in (have[k] for k in sorted(have)))
        # the test runs the configuration as it was when it started
        running = {c.key for c in response.columns(self.win.test.cfg,
                                                   self.win.test.drives.index(dt.name), dt.name)}
        if set(have) - running:
            text += tr(" Added since the workbench started: stop it and start it again to record them.")
        if missing:
            text += tr(" Not in the process data: %s.") % ", ".join(w for _i, _c, w in missing)
        self.objects.setText(text)
        self.add_button.setVisible(bool(missing))
        self.show_feedforward(slave, dt)
        self.show_external(slave)

    # -- a tuning program made for the drive

    def show_external(self, slave):
        # only when the program is installed here: no button for one that is not
        tuner = externaltune.tuner_for(slave)
        program = externaltune.find_program(tuner) if tuner else None
        self.external.setVisible(program is not None)
        if program:
            self.external.setText(tr("Tune with %s...") % tuner.name)
            self.external.setToolTip(tr("%s is made for this drive: the workbench stops, it runs the bus "
                                     "in its own window with this drive as its axis, and the "
                                     "idle master comes back when it is closed") % tuner.name)

    def external_tune(self):
        dt = self.drive()
        if dt is None or (self.measurement is not None and self.measurement.active):
            return
        tuner = externaltune.tuner_for(dt.slave)
        program = externaltune.find_program(tuner) if tuner else None
        if program is None:
            return
        session = self.win.session
        ini = response.ini_values(session.ini_path, session.cfg, dt.name)
        machine = externaltune.setup(session.cfg, dt.slave, dt.settings, ini, session.period,
                                     dt.axis)
        a = machine["axes"][0]
        text = (tr("Tune %s with %s?\n\nThe workbench stops first (the drive's own limits are "
                "written back). Then %s starts in its own window and runs the bus, with this drive "
                "as axis %s: %g counts per mm, up to %g mm either way from where it stands, at "
                "most %g mm/s and %g mm/s². Tune there and close it; the idle master then starts "
                "again, and the workbench can measure the drive once more.\n\n%s keeps what it "
                "tunes in the drive (its EEPROM), not in this configuration.")
                % (dt.name, tuner.name, tuner.name, a["name"], a["counts_per_unit"],
                   a["travel_pos"], a["max_vel"], a["max_accel"], tuner.name))
        clash = externaltune.conflicts(dt.slave, tuner)
        if clash:
            text += (tr("\n\nThe configuration sets objects it tunes, at every start, over what it "
                     "stores: %s. Remove them from the slave's Settings to keep its tuning.")
                     % ", ".join(clash))
        if QMessageBox.question(self, TITLE, text, QMessageBox.Yes | QMessageBox.Cancel) \
                != QMessageBox.Yes:
            return
        handover = externaltune.Handover(tuner, program, machine)
        self.win.stop_test(then=lambda: self.win.start_external(handover))

    # -- LinuxCNC's feedforward

    def show_feedforward(self, slave, dt):
        """The feedforward row, for a drive with 0x60B1 or 0x60B2: the fields from
        the test's HAL when they are empty, and what the test runs with now."""
        can = response.feedforward_objects(slave)
        self.ff_box.setVisible(any(can.values()))
        if not any(can.values()):
            return
        self.ff_fields["velocity"].setEnabled(can["velocity"])
        for k in ("torque", "torque-max"):
            self.ff_fields[k].setEnabled(can["torque"])
        now = response.feedforward_now(dt.name)
        for key, box in self.ff_fields.items():
            if not box.text().strip():
                v = now.get(key, response.FF_TORQUE_MAX if key == "torque-max" else 0.0)
                box.setText("%g" % v)
        self.show_feedforward_now(dt, now)

    def show_feedforward_now(self, dt, now=None):
        now = response.feedforward_now(dt.name) if now is None else now
        if not now:
            self.ff_now.setText("")
            return
        ff = (self.win.session.slave(dt.position) or {}).get("cia402", {}).get("feedforward") or {}
        self.ff_now.setText(tr("On the workbench now: velocity %g, torque %g %% per mm/s², limit %g %%. "
                            "In the configuration: %s.") % (
                                now.get("velocity", 0.0), now.get("torque", 0.0),
                                now.get("torque-max", response.FF_TORQUE_MAX),
                                ", ".join("%s %g" % (k, v) for k, v in ff.items()) or "none"))

    def feedforward_values(self):
        """The fields as numbers, or None (a status message says which is wrong)."""
        out = {}
        for key, box in self.ff_fields.items():
            if not box.isEnabled():
                continue
            text = box.text().strip().replace(",", ".")
            try:
                v = float(text) if text else 0.0
            except ValueError:
                self.win.status(tr("Feedforward: %r is not a number") % box.text())
                return None
            if key == "velocity" and not 0.0 <= v <= 2.0:
                self.win.status(tr("Feedforward: the velocity share is 0 to 2 (1.0 for all of it)"))
                return None
            if key == "torque-max" and not 0.0 <= v <= 300.0:
                self.win.status(tr("Feedforward: the limit is 0 to 300 % of rated torque"))
                return None
            out[key] = v
        return out

    def try_feedforward(self, values=None):
        dt = self.drive()
        if dt is None or (self.measurement is not None and self.measurement.active):
            return
        values = self.feedforward_values() if values is None else values
        if values is None:
            return
        try:
            self.win.test.setp_many(response.feedforward_setp(dt.name, values))
        except testmode.TestError as e:
            self.win.status(tr("Feedforward not set: %s") % e)
            return
        self.win.status(tr("Feedforward on the workbench: %s; measure again to compare")
                        % ", ".join("%s %g" % kv for kv in values.items()))
        self.show_feedforward_now(dt)

    def feedforward_off(self):
        values = {k: 0.0 for k, box in self.ff_fields.items() if box.isEnabled() and k != "torque-max"}
        self.try_feedforward(values)

    def keep_feedforward(self):
        dt = self.drive()
        values = self.feedforward_values()
        if dt is None or values is None:
            return
        s = self.win.session.slave(dt.position)
        if s is None:
            return
        ff = response.keep_feedforward(s, values)
        self.win.changed()
        self.win.status(tr("cia402.feedforward of %s: %s; Write (LinuxCNC tab) keeps it and sets "
                        "the joint's velo-scale") % (s.get("name"), ", ".join(
                            "%s %g" % kv for kv in (ff or {}).items()) or "removed"))
        self.show_feedforward_now(dt)

    def spec(self):
        out = {k: box.value() for k, box in self.fields.items()}
        out["repeats"] = int(out["repeats"])
        return out

    def add_objects(self):
        dt = self.drive()
        if dt is None:
            return
        s = dt.slave
        d = self.win.session.dictionary(s["position"])
        missing = response.missing_objects(s, d, dt.axis)
        dev = self.win.session.esi_device(s["position"])
        fixed = [x.index for x in (dev.pdos if dev else []) if x.fixed]
        try:
            added = response.add_objects(s, [i for i, _c, _w in missing], d, fixed)
        except ValueError as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        self.win.changed()
        self.win.status(tr("Added %s to %s's inputs; stop and start the workbench to record them, "
                        "and %s") % (", ".join(e["object"] for e in added), s.get("name"), self.win.keep_hint()))
        self.show_drive(s)

    def look_for_settings(self):
        dt = self.drive()
        if dt is None or (self.measurement is not None and self.measurement.active):
            return
        s, pos = dt.slave, dt.slave["position"]
        d = self.win.session.dictionary(pos)
        kinds = self.kinds or list(response.KINDS)

        def read(index, sub, ttype):
            try:
                return tool.upload(pos, index, sub, ttype)
            except (tool.ToolError, OSError):
                return None

        def work(progress):
            progress(tr("Reading %s's settings...") % s.get("name"))
            return tuning.candidates(s, d, read, kinds)
        self.win.run(tr("Reading the drive's settings..."), work, self.show_settings)

    def show_settings(self, found):
        self.found = list(found)
        self.try_row.hide()
        t = self.settings_table
        t.setRowCount(0)
        for c in found:
            r = t.rowCount()
            t.insertRow(r)
            now = "?" if c.value is None else ("%d %s" % (c.value, c.unit)).strip()
            for col, text in enumerate((c.obj, c.name, now, c.why() or tr(response.KINDS.get(c.kind, "")))):
                item = QTableWidgetItem(text)
                if col == 3:
                    item.setToolTip(tr(response.KINDS.get(c.kind, c.kind)))
                if c.edge or (c.kind in self.kinds[:1] and c.from_quirk):
                    item.setForeground(AMBER)
                if not c.applies:
                    item.setForeground(GREY)
                t.setItem(r, col, item)
        t.resizeColumnsToContents()
        t.setColumnWidth(1, min(t.columnWidth(1), 280))
        t.resizeRowsToContents()
        t.setMinimumHeight(min(60 + 28 * len(found), 420))
        t.setVisible(bool(found))
        self.settings_hint.setVisible(bool(found))
        if not found:
            self.win.status(tr("No settings found that look like a filter, a gain or feedforward"))

    def chosen(self):
        rows = self.settings_table.selectionModel().selectedRows() if self.settings_table.selectionModel() else []
        return self.found[rows[0].row()] if rows and rows[0].row() < len(self.found) else None

    def setting_chosen(self):
        c = self.chosen()
        self.try_row.setVisible(c is not None)
        if c is not None:
            rng = "" if c.minimum is None and c.maximum is None else " (%s..%s)" % (
                "" if c.minimum is None else c.minimum, "" if c.maximum is None else c.maximum)
            self.try_label.setText(tr("New value for %s %s%s:") % (c.obj, c.name, rng))
            self.try_value.setText("" if c.value is None else str(c.value))

    def try_setting(self):
        dt, c = self.drive(), self.chosen()
        if dt is None or c is None or (self.measurement is not None and self.measurement.active):
            return
        pos = dt.slave["position"]
        try:
            e = tuning.try_value(dt.slave, c, self.try_value.text().strip(),
                                 lambda i, sub, t: self._read(pos, i, sub, t),
                                 lambda i, sub, v, t: tool.download(pos, i, sub, v, t))
        except tuning.TrialError as x:
            QMessageBox.warning(self, TITLE, str(x))
            return
        c.value = e["value"]
        self.win.status(tr("%s = %d in %s's RAM (its own %d is kept); measure again")
                        % (c.obj, e["value"], dt.slave.get("name"), e["original"]))
        self.show_settings(self.found)
        self.show_trials()

    @staticmethod
    def _read(pos, index, sub, ttype):
        try:
            return tool.upload(pos, index, sub, ttype)
        except (tool.ToolError, OSError):
            return None

    def show_trials(self):
        dt = self.drive()
        pos = dt.slave.get("position") if dt is not None else None
        entries = [e for e in tuning.pending() if e["position"] == pos]
        t = self.trials_table
        t.setRowCount(0)
        for e in entries:
            r = t.rowCount()
            t.insertRow(r)
            for col, text in enumerate((config.obj(e["index"], e["subindex"]), e.get("name", ""),
                                        str(e["original"]), str(e["value"]))):
                t.setItem(r, col, QTableWidgetItem(text))
            cell = QWidget()
            cl = QHBoxLayout(cell)
            cl.setContentsMargins(0, 0, 0, 0)
            keep = QPushButton(tr("Keep as setting"))
            keep.setToolTip(tr("Adds it to the slave's Settings in the configuration (written at "
                            "every start); Write (or Save without a machine) keeps it. ecat does not ask the drive "
                            "to store it in its EEPROM (some drives store every write themselves)."))
            keep.clicked.connect(lambda _c=False, x=e: self.keep_trial(x))
            back = QPushButton(tr("Undo"))
            back.setToolTip(tr("Writes the drive's own value back"))
            back.clicked.connect(lambda _c=False, x=e: self.undo_trial(x))
            cl.addWidget(keep)
            cl.addWidget(back)
            t.setCellWidget(r, 4, cell)
        t.resizeColumnsToContents()
        t.resizeRowsToContents()
        t.setMinimumHeight(min(40 + 34 * len(entries), 240))
        t.setVisible(bool(entries))
        self.trials_title.setVisible(bool(entries))

    def keep_trial(self, e):
        s = self.win.session.slave(e["position"])
        if s is None:
            return
        st = tuning.keep(e, s)
        self.win.changed()
        self.win.status(tr("%s = %s is now a setting of %s: %s")
                        % (st["object"], st["value"], s.get("name"), self.win.keep_hint()))
        self.show_trials()

    def undo_trial(self, e):
        if self.measurement is not None and self.measurement.active:
            return
        try:
            tuning.undo(e, lambda i, sub, v, t: tool.download(e["position"], i, sub, v, t))
        except (tool.ToolError, OSError) as x:
            QMessageBox.warning(self, TITLE, tr("Not written back (kept in %s): %s")
                                % (tuning.TRIALS_FILE, x))
            return
        self.win.status(tr("%s back to the drive's own %d") % (config.obj(e["index"], e["subindex"]),
                                                          e["original"]))
        for c in self.found:
            if (c.index, c.subindex) == (e["index"], e["subindex"]):
                c.value = e["original"]
        self.show_settings(self.found)
        self.show_trials()

    def start(self):
        dt = self.drive()
        if dt is None or (self.measurement is not None and self.measurement.active):
            return
        ini = response.ini_values(self.win.session.ini_path, self.win.session.cfg, dt.name)
        try:
            self.measurement = response.Measurement(dt, self.spec(), ini)
            self.measurement.start()
        except (testmode.TestError, OSError) as e:
            self.measurement = None
            self.win.status(str(e))
            return
        self.win.tested_drives.add(dt.name)
        self.progress.setText(tr("Moving: hold the button for about %.0f s, until it says done")
                              % self.measurement.duration())

    def release(self):
        m = self.measurement
        if m is not None and m.active:
            m.abort()

    def stop(self):
        """The test stops: no halsampler is left running."""
        m = self.measurement
        if m is not None and m.active:
            m.abort(tr("the workbench stopped"))
            m._finish()

    def tick(self):
        """From the window's 25 ms timer while a measurement runs."""
        m = self.measurement
        if m is None or not m.active:
            return
        try:
            state = m.step()
        except testmode.TestError as e:
            m.abort(str(e))
            state = m.state
        if state in ("moving", "dwell"):
            self.progress.setText(tr("Moving: %d of %d strokes; keep holding")
                                  % (m.step_no + 1, len(m.targets)))
        elif state == "draining":
            self.progress.setText(tr("Reading the samples..."))
        elif state in ("done", "failed"):
            self.finished(m)

    def finished(self, m):
        rec = m.recording
        if rec is None or not len(rec):
            self.progress.setText(tr("Nothing was recorded%s") % (": %s" % response.ended_text(m.ended) if m.ended else ""))
            return
        res = response.analyse(rec)
        self.kinds = [k for k, _t in res.findings if k in response.KINDS]
        self.progress.setText(tr("Done%s") % (tr(" (ended early: %s)") % response.ended_text(m.ended) if m.ended else
                                          tr(": the button may be released")))
        self.plot.show_recording(rec, self.last)
        lines = response.report(res, rec)
        if self.last is not None and self.last_res is not None:
            lines = response.compare(self.last, self.last_res, rec, res) + [""] + lines
        self.result.setText("\n".join(lines))
        # the torque per acceleration measured, for feedforward from LinuxCNC (not set yet)
        box = self.ff_fields["torque"]
        if res.torque_per_accel and box.isEnabled() and m.recording.meta.get("feedforward", {}).get(
                "torque", 0.0) == 0.0:
            box.setText("%.4g" % res.torque_per_accel)
            self.ff_now.setText(self.ff_now.text() + tr(" Torque per acceleration measured: %.4g "
                                "(in the field; Try on the workbench to use it).") % res.torque_per_accel)
        self.last_res = res
        self.saved.setText(tr("Samples: %s (ecatsetup --response FILE shows this again)") % m.path)
        self.last = rec


def _writer(position):
    """write(index, subindex, value text, type) for a slave, with the ethercat tool."""
    return lambda i, sub, v, t: tool.download(position, i, sub, v, t)


def _duration_text(seconds):
    s = int(seconds)
    return tr("%d min %d s") % (s // 60, s % 60) if s >= 60 else "%d s" % s


def _us_text(ns):
    """A time in ns as microseconds, or milliseconds from 1 ms."""
    if ns >= 1000000:
        return tr("%g ms") % (ns / 1e6)
    return tr("%g us") % (ns / 1000.0)


def _cpu_text(cpus):
    """{0, 1, 2, 3} -> "0-3", {3} -> "3"."""
    out, run = [], []
    for c in sorted(cpus) + [None]:
        if run and (c is None or c != run[-1] + 1):
            out.append("%d" % run[0] if len(run) == 1 else "%d-%d" % (run[0], run[-1]))
            run = []
        if c is not None:
            run.append(c)
    return ",".join(out)


def _cpu_set(text):
    """"0-2,5" -> {0, 1, 2, 5}."""
    out = set()
    for part in (text or "").strip().split(","):
        a, _, b = part.partition("-")
        if a.strip().isdigit():
            out |= set(range(int(a), int(b if b.strip().isdigit() else a) + 1))
    return out


def irq_row(interface, proc="/proc", sys="/sys"):
    """(ok, text) about where the network card's interrupts are handled
    against the CPUs that are isolated for real time, or None when they cannot
    be found. proc and sys are the roots to read (for the tests)."""
    if not interface:
        return None
    pat = re.compile(r"(^|\s)%s(-\S+)?\s*$" % re.escape(interface))
    cpus = set()
    try:
        with open(os.path.join(proc, "interrupts")) as f:
            irqs = [ln.split(":")[0].strip() for ln in f if pat.search(ln.rstrip()) and ln.split(":")[0].strip().isdigit()]
        for n in irqs:
            with open(os.path.join(proc, "irq", n, "smp_affinity_list")) as f:
                cpus |= _cpu_set(f.read())
    except OSError:
        return None
    if not cpus:
        return None
    try:
        with open(os.path.join(sys, "devices", "system", "cpu", "isolated")) as f:
            isolated = _cpu_set(f.read())
    except OSError:
        isolated = set()
    name = tr("NIC interrupts (%s)") % interface
    if isolated and cpus <= isolated:
        return True, tr("%s are on CPU %s, isolated for real time (the servo thread's)") % (name, _cpu_text(cpus))
    if isolated:
        return False, (tr("%s are on CPU %s, while CPU %s is the isolated one: a frame's arrival waits behind "
                       "the GUI and other work (master: irq-cpu: %d pins them there)")
                       % (name, _cpu_text(cpus), _cpu_text(isolated), min(isolated)))
    return None, tr("%s are on CPU %s; no CPU is isolated for real time (isolcpus=)") % (name, _cpu_text(cpus))


def room_for_two(period, offsets, margin, input_margin):
    """The room the automatic SYNC0 shift has for two cycles of turn-around, in ns:
    the period less both margins less the spread of the frames' send time (negative
    when it has to place SYNC0 for three)."""
    return period - margin - input_margin - (max(offsets) - min(offsets))


def dc_slaves(cfg):
    """(reference clock's name or None, [names of the other DC slaves]) as the
    component chooses (ecat_ref_clock_choice): the DC slaves of the file are
    those with dc: and an AssignActivate that is not 0; the reference clock is
    the one at the lowest position."""
    found = []
    for s in (cfg or {}).get("slaves") or []:
        dc = s.get("dc") or {}
        try:
            act = int(str(dc.get("assign-activate", 0)), 0)
        except ValueError:
            act = 0
        if dc and act and not s.get("unused") and s.get("position") is not None and s.get("name"):
            found.append((s["position"], s["name"]))
    found.sort()
    return (found[0][1] if found else None), [n for _, n in found[1:]]


def monitor_rows(cfg, pins, seen):
    """[(ok, text)] from the component's long-term monitoring pins while
    LinuxCNC or the test runs. pins: {name: value text} of all pins; seen:
    {slave: largest |difference| seen since watching began}, updated here."""
    rows = []
    ref, others = dc_slaves(cfg)
    diffs = []
    worst = 0
    for name in others:
        try:
            d = int(pins.get(name + ".dc-diff-ns"), 0)
            m = int(pins.get(name + ".dc-diff-max-ns"), 0)
        except (TypeError, ValueError):
            continue
        seen[name] = max(seen.get(name, 0), abs(d))
        worst = max(worst, m)
        diffs.append(tr("%s %+d ns") % (name, d))
    if diffs:
        rows.append((worst <= events.MON_DC_LIMIT_NS,
                     tr("DC clocks against the reference clock (%s): %s; at most %d ns since the bus "
                     "started, %d ns since watching began") % (ref, ", ".join(diffs), worst,
                                                               max(seen.values() or [0]))))
    times = []
    for s in (cfg or {}).get("slaves") or []:
        try:
            i = int(pins.get("%s.inputs-after-sync0-ns" % s.get("name")), 0)
            o = int(pins.get("%s.outputs-before-sync0-ns" % s.get("name")), 0)
        except (TypeError, ValueError):
            continue
        if i >= 0 or o >= 0:
            times.append(tr("%s %s / %s µs") % (s["name"], "%.1f" % (i / 1000.0) if i >= 0 else "–",
                                                 "%.1f" % (o / 1000.0) if o >= 0 else "–"))
    if times:
        rows.append((True, tr("Slaves around SYNC0, inputs ready after / outputs taken before: %s") % ", ".join(times)))
    errors = []
    for s in (cfg or {}).get("slaves") or []:
        try:
            n = int(pins.get("%s.error-count" % s.get("name")), 0)
        except (TypeError, ValueError):
            continue
        if n:
            errors.append("%s %d" % (s["name"], n))
    if errors:
        rows.append((False, tr("Error counters grew since the bus started: %s (Bus, the master, Diagnose: the event "
                     "log says which, and when)") % ", ".join(errors)))
    elif any(k.endswith(".error-count") for k in pins):
        rows.append((True, tr("No error counter of a slave grew since the bus started")))
    try:
        bad = int(pins.get("ecat.0.wc-bad-cycles"), 0)
    except (TypeError, ValueError):
        bad = None
    if bad:
        rows.append((False, tr("%d cycles in OP with the working counter not complete: frames lost or late") % bad))
    try:
        lost = int(pins.get("ecat.0.frames-lost"), 0)
    except (TypeError, ValueError):
        lost = None     # a master before 1.7 has no frame statistics
    if lost is not None and not masterkind.is_kernel():     # the kernel master does not count them (0)
        rows.append((lost == 0, tr("%d frames lost since the bus started (sent, never came back)") % lost))
    return rows


def turnaround_aim(cfg):
    """The turn-around chosen in the file: 1 (two frames a cycle) or 2."""
    dc = ((cfg or {}).get("master") or {}).get("dc") or {}
    return 1 if dc.get("turnaround-cycles") == 1 and dc.get("sync0-shift-ns") == "auto" else 2


def sync_rows(cfg, get, offsets, period, pll=(), irq=None):
    """[(ok, text)] about the bus's synchronisation while the test runs.
    get(name): an ecat.0 pin's value as text, or None; offsets: send-offset
    samples (ns); period: the servo period (ns); pll: pll-err samples (ns);
    irq: irq_row's result."""
    rows = []
    all_op = get("all-op") == "TRUE"
    rows.append((all_op, tr("All slaves in OP") if all_op else tr("Not all slaves in OP")))
    m = (cfg or {}).get("master") or {}
    dc_slaves = [s for s in (cfg or {}).get("slaves") or [] if s.get("dc")]
    if not dc_slaves:
        rows.append((None, tr("No slave uses distributed clocks: no SYNC0 to place")))
        return rows
    if get("dc-sync-failed") == "TRUE":
        rows.append((False, tr("The master's DC sync check timed out for a slave: its clock was "
                     "not within 10 us when SYNC0 started (Troubleshoot, Event log)")))
    else:
        rows.append((True, ntr("DC: %d slave, clocks in step", "DC: %d slaves, clocks in step", len(dc_slaves)) % len(dc_slaves)))
    follows = ((m.get("dc") or {}).get("servo-thread-follows-ref-clock") is True)
    if follows:
        phased = get("dc-phased") == "TRUE"
        rows.append((phased, tr("The servo thread follows the reference clock%s (%s)")
                     % ("" if phased else tr(": not locked yet"), pll_text(get, pll))))
    else:
        rows.append((True, tr("The slaves follow the servo thread (the servo period is not adjusted; "
                     "%s is only measured)") % pll_text(get, pll)))
    try:
        shift = int(get("shift-time") or 0)
    except ValueError:
        shift = 0
    try:
        turn = int(get("turnaround-cycles") or 0)
    except ValueError:
        turn = 0
    auto = (m.get("dc") or {}).get("sync0-shift-ns") == "auto"
    aim = turnaround_aim(cfg)
    if auto and turn == 0:
        rows.append((None, tr("SYNC0 shift: measuring the frame's timing (2 s after all OP)")))
    elif auto and aim == 1 and turn == 1:
        rows.append((True, tr("SYNC0 %d us after the start of the cycle%s") % (shift // 1000, tr(", turn-around 1 cycle"))))
    elif auto and aim == 1 and turn == 2:
        rows.append((False, tr("Turn-around 2 cycles, SYNC0 at %d us: SYNC0 does not fit between the write's "
                     "frame and the next read's input frame, not 1 as chosen") % (shift // 1000)))
    elif turn == 2 or not auto:
        rows.append((True if turn in (0, 2) else False,
                     tr("SYNC0 %d us after the start of the cycle%s") % (
                         shift // 1000, tr(", turn-around 2 cycles") if turn == 2 else "")))
    else:
        rows.append((False, tr("Turn-around %d cycles, SYNC0 at %d us: the frame's timing varies "
                     "too much for 2 (servo thread latency); drive profiles count on 2")
                     % (turn, shift // 1000)))
    if len(offsets) >= 5 and period:
        lo, hi = min(offsets), max(offsets)
        ok = hi - lo < period // 4
        rows.append((ok, tr("Frame sent %d..%d us into the cycle (%d samples)%s") % (
            lo // 1000, hi // 1000, len(offsets),
            "" if ok else tr(": it varies by more than a quarter cycle, check the latency"))))
        # the room the automatic shift has: what decided "three cycles" on the plasma cutter at 125 us
        try:
            margin = int(get("auto-shift-margin"))
            input_margin = int(get("auto-shift-input-margin"))
        except (TypeError, ValueError):
            margin = input_margin = min(50000, period // 6)
        room = room_for_two(period, offsets, margin, input_margin)
        rows.append((room >= period // 10, tr("Room for two cycles: %+d us (%g + %g us of margin, the frames' send time "
                     "spreads %g us)%s") % (room // 1000, margin / 1000, input_margin / 1000,
                                           (max(offsets) - min(offsets)) / 1000,
                                           "" if room >= period // 10 else
                                           tr(": with less than a tenth of the period left, a late frame puts SYNC0 in the three-cycle position"))))
    if irq is not None:
        rows.append(irq)
    # what was measured on the kinds of device that run with SYNC0 here
    seen = {}
    for s in dc_slaves:
        res = measured.results(s)
        v = measured.verdict(res, period)
        if v is not None:
            seen.setdefault((s.get("device") or s.get("name"), v), []).append(s.get("name"))
    for (dev, v), names in seen.items():
        rows.append(({"ok": True, "unknown": None, "bad": False}[v[0]],
                     tr("%s (%s), measured on the bus: %s") % (dev, ", ".join(n for n in names if n), v[1])))
    return rows


def pll_text(get, pll):
    """"pll-err 120 ns, -800..900 ns over the last 50 samples"."""
    now = get("pll-err") or "?"
    if len(pll) >= 5:
        return tr("pll-err %s ns, %d..%d ns over the last %d samples") % (now, min(pll), max(pll), len(pll))
    return tr("pll-err %s ns") % now


class SyncCard(Card):
    """The Synchronization card (Bus, Run): the ecat.0 pins of the workbench or
    of a LinuxCNC being watched, the long-term monitoring's rows (monitor),
    and Remember this period."""

    def __init__(self, win):
        super().__init__(tr("Synchronization"), tr("Distributed clocks, where SYNC0 falls in the "
                         "cycle and when the frame is sent; from the component's ecat.0 pins."))
        self.win = win
        self.sync_rows = []
        self.dc_seen = {}            # slave -> largest |DC difference| seen since watching began
        self.monitor = []            # monitor_rows of the last reading
        for _ in range(15):
            r = QHBoxLayout()
            mark = pill()
            mark.setFixedWidth(26)
            mark.setAlignment(Qt.AlignCenter)
            text = label(wrap=True)
            r.addWidget(mark)
            r.addWidget(text, 1)
            self.add(r)
            self.sync_rows.append((mark, text))
        self.offsets = []
        self.pll = []
        self.ok_since = None         # monotonic time since which the bus has run well (OP, two cycles)
        brow = QHBoxLayout()
        self.remember = QPushButton(tr("Remember this period for the drives..."))
        self.remember.setToolTip(
            tr("Keep what this run shows about the drives' SYNC0 cycle: after a minute or more with all "
            "slaves in OP and the turn-around at two cycles, that the servo period works; when a drive "
            "does not go to OP because it does not take the cycle (AL status 0x0030, 0x0035, 0x0036), "
            "that it refused it. Written to a local file, ~/.config/ecatsetup/measured/sync0.yaml, and "
            "shown on the slave's page; only the periods that were tried count."))
        self.remember.clicked.connect(self.remember_period)
        brow.addWidget(self.remember)
        self.remember_text = label("", "hint", wrap=True)
        brow.addWidget(self.remember_text, 1)
        self.add(brow)

    def reset(self):
        """Forget the run: at its stop."""
        self.hide()
        self.offsets = []
        self.dc_seen = {}
        self.monitor = []
        self.pll = []
        self.ok_since = None

    def show_sync(self, get, period):
        """Fill the synchronisation card from the ecat.0 pins (get)."""
        try:
            self.offsets = (self.offsets + [int(get("send-offset"))])[-50:]
        except (TypeError, ValueError):
            pass
        try:
            self.pll = (self.pll + [int(get("pll-err"))])[-50:]
        except (TypeError, ValueError):
            pass
        iface = ((self.win.session.cfg or {}).get("master") or {}).get("interface")
        rows = sync_rows(self.win.session.cfg, get, self.offsets, period, self.pll, irq_row(iface)) + self.monitor
        for (mark, text), row in zip(self.sync_rows, rows + [None] * len(self.sync_rows)):
            mark.setVisible(row is not None)
            text.setVisible(row is not None)
            if row is None:
                continue
            ok, t = row
            set_pill(mark, "✓" if ok else "!" if ok is False else "–",
                     "green" if ok else "red" if ok is False else "grey")
            text.setText(t)
        # how long the bus has run well: all slaves in OP, no DC failure, two cycles
        good = (get("all-op") == "TRUE" and get("dc-sync-failed") != "TRUE"
                and (get("turnaround-cycles") in (str(turnaround_aim(self.win.session.cfg)), "0", None) or
                     ((self.win.session.cfg or {}).get("master", {}).get("dc", {}).get("sync0-shift-ns") != "auto")))
        now = time.monotonic()
        if not good:
            self.ok_since = None
        elif self.ok_since is None:
            self.ok_since = now
        self.remember_text.setText(
            tr("Running well for %s at %s.") % (_duration_text(now - self.ok_since), _us_text(period)) if self.ok_since
            and period else tr("Not running well yet (all slaves in OP, two cycles).") if period else
            tr("The servo period is not known."))
        self.show()

    def remember_period(self):
        """Record what this run shows about the drives that use SYNC0 (measured.py)."""
        win = self.win
        cfg = win.session.cfg or {}
        period = win.session.period
        slaves = [s for s in cfg.get("slaves") or [] if s.get("dc") and not s.get("unused")
                  and quirks.identity(s) and s.get("position") is not None]
        if not period or not slaves:
            QMessageBox.information(self, TITLE, tr("There is no servo period, or no slave that uses SYNC0."))
            return
        states = {}
        for s in slaves:
            try:
                st, _, code = diagnose.al_status(s["position"])
            except Exception as e:                      # the master tool or a register read failed
                QMessageBox.warning(self, TITLE, tr("Could not read slave %s's state: %s") % (s["position"], e))
                return
            if st != 8 and not code:
                # the master acknowledged the slave's error, which cleared its own code: the master keeps it
                try:
                    code = int(tool.slave_info(s["position"]).get("al_status_code") or 0)
                except Exception:
                    code = 0
            states[s["position"]] = (st, code)
        # one entry per kind of device
        kinds = {}
        for s in slaves:
            kinds.setdefault(quirks.identity(s), []).append(s)
        notin = [s for s in slaves if states[s["position"]][0] != 8]
        if not notin:
            secs = time.monotonic() - self.ok_since if self.ok_since else 0
            if secs < 60:
                QMessageBox.information(self, TITLE, tr("The bus has run well for %s. Let it run for a minute or "
                                        "more first: a result is worth more after a while under the machine's usual load.")
                                        % _duration_text(secs))
                return
            names = ", ".join("%s (%s)" % (g[0].get("device") or g[0].get("name"), ", ".join(x["name"] for x in g))
                              for g in kinds.values())
            if QMessageBox.question(self, TITLE, tr("Keep that %s works at the servo period %s: all slaves in OP for %s?")
                                    % (names, _us_text(period), _duration_text(secs)),
                                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return
            note = tr("Synchronisation card: all slaves in OP for %s, turn-around %s") % (
                _duration_text(secs), tr("1 cycle") if turnaround_aim(self.win.session.cfg) == 1 else tr("2 cycles"))
            for g in kinds.values():
                path = measured.record(g[0], period, "ok", note=note)
        else:
            dc_codes = (0x0030, 0x0035, 0x0036, 0x0037)
            refused = [s for s in notin if states[s["position"]][1] in dc_codes]
            other = [s for s in notin if s not in refused]
            if not refused:
                QMessageBox.information(self, TITLE, tr("%s not in OP, with AL status %s: that is not a SYNC0 cycle "
                                        "problem, so nothing is kept.") % (
                                            ", ".join(s["name"] for s in notin),
                                            ", ".join("0x%04X" % states[s["position"]][1] for s in notin)))
                return
            names = ", ".join("%s (%s, AL 0x%04X)" % (s.get("device") or s.get("name"), s["name"], states[s["position"]][1])
                              for s in refused)
            if QMessageBox.question(self, TITLE, tr("Keep that %s refused the servo period %s?%s") % (
                    names, _us_text(period), (tr("\n\nNot kept: %s (another reason).") % ", ".join(s["name"] for s in other)) if other else ""),
                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return
            seen = set()
            for s in refused:
                if quirks.identity(s) in seen:
                    continue
                seen.add(quirks.identity(s))
                path = measured.record(s, period, "refused", al_status=states[s["position"]][1],
                                       note=tr("Synchronisation card: did not go to OP"))
        win.status(tr("Kept in %s") % path)
        if win.slave_page.position is not None:
            win.slave_page.show_slave(win.slave_page.position)        # its measured line


class TestPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.shown_for = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        lay = page_layout(content)
        outer.addWidget(scroll(content))

        self.banner = Card()
        self.banner_text = self.banner.add(label(wrap=True))
        lay.addWidget(self.banner)

        self.start_card = Card(N_("The workbench"))
        self.start_card.add(label(
            tr("Runs this configuration (as edited, saved or not) without LinuxCNC and takes the "
            "slaves to OP. Then set outputs, read inputs, and move a drive: only after limits are "
            "written to it, and only while a button is held. Outputs go back to 0 when it stops.\n\n"
            "Before starting: LinuxCNC stopped, and nothing wired to the outputs that can do harm."),
            wrap=True))
        self.start = QPushButton(tr("Start the workbench"))
        self.start.setObjectName("primary")
        self.start.clicked.connect(win.start_test)
        row = QHBoxLayout()
        row.addWidget(self.start)
        row.addStretch(1)
        row.addWidget(label(tr("A LinuxCNC that runs is watched from the LinuxCNC tab."), "hint", wrap=True), 1)
        to_live = QPushButton(tr("LinuxCNC"))
        to_live.clicked.connect(lambda: win.show_tab(win.hal_page))
        row.addWidget(to_live)
        self.start_card.add(row)
        self.starting = QWidget()
        sl = QVBoxLayout(self.starting)
        sl.setContentsMargins(0, 0, 0, 0)
        self.starting_text = label("", "mono", wrap=True)
        sl.addWidget(self.starting_text)
        bar = QProgressBar()
        bar.setRange(0, 0)          # busy: the number of steps is known, not how long each takes
        bar.setTextVisible(False)
        bar.setMaximumHeight(8)
        sl.addWidget(bar)
        self.starting.hide()
        self.start_card.add(self.starting)
        lay.addWidget(self.start_card)


        row = QHBoxLayout()
        self.title = label("", "bigTitle")
        row.addWidget(self.title)
        self.mode_pill = pill("", "blue")
        row.addWidget(self.mode_pill)
        self.state = pill()
        row.addWidget(self.state)
        row.addStretch(1)
        self.slave = QuietCombo()
        self.slave.activated.connect(lambda i: win.select(self.slave.itemData(i), source=self))
        self.slave.hide()       # the slave list on the left chooses
        lay.addLayout(row)

        # a drive
        self.drive = QWidget()
        dl = QVBoxLayout(self.drive)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(16)
        chain = Card(N_("Drive state (CiA 402)"))
        crow = QHBoxLayout()
        self.chain = []
        for i, name in enumerate(DRIVE_STATES):
            if i:
                crow.addWidget(label("→", "hint"))
            box = QLabel(name)
            box.setProperty("box", "off")
            box.setWordWrap(True)       # two lines in a narrow window, not a wider page
            box.setAlignment(Qt.AlignCenter)
            crow.addWidget(box)
            self.chain.append(box)
        crow.addStretch(1)
        self.fault_box = QLabel(tr("Fault"))
        self.fault_box.setProperty("box", "fault")
        crow.addWidget(self.fault_box)
        chain.add(crow)
        self.limits_banner = Card(tone="amber")
        self.limits_text = self.limits_banner.add(label(wrap=True))
        dl.addWidget(self.limits_banner)
        dl.addWidget(expert_only(win, chain))
        three = FlowRow()
        self.move = MoveCard(win)
        three.addWidget(self.move, 2)
        live = Card(N_("Live values"))
        grid = QGridLayout()
        grid.setSpacing(10)
        self.live = {}
        for i, (pin, text) in enumerate(LIVE_VALUES):
            text = tr(text)
            tile = Card()
            tile.lay.setContentsMargins(12, 10, 12, 10)
            tile.add(label(text, "hint"))
            v = tile.add(label("–", "value"))
            if pin == "error-code":
                # the code large, its meaning small and wrapped (a long text would
                # widen the page)
                self.error_meaning = tile.add(label("", "hint", wrap=True))
                self.error_meaning.hide()
            if pin == "fault-reason":
                self.reason_meaning = tile.add(label("", "hint", wrap=True))
                self.reason_meaning.hide()
            grid.addWidget(tile, i // 2, i % 2)
            self.live[pin] = (tile, v)
        live.add(grid)
        live.lay.addStretch(1)
        three.addWidget(live, 3)
        sw = Card(N_("Status word"))
        self.sw_value = label()
        self.sw_value.setFont(mono())
        sw.add_head(self.sw_value)
        self.bits = {}
        for bit, text in STATUS_BITS:
            text = tr(text)
            r = QHBoxLayout()
            chip = pill("0", "grey")
            chip.setFixedWidth(26)
            chip.setAlignment(Qt.AlignCenter)
            r.addWidget(chip)
            r.addWidget(label(text), 1)
            sw.add(r)
            self.bits[bit] = chip
        sw.lay.addStretch(1)
        three.addWidget(expert_only(win, sw), 2)
        dl.addWidget(three)
        self.switches = SwitchCard(win)
        dl.addWidget(self.switches)
        self.response = ResponseCard(win)
        self.response.hide()
        dl.addWidget(expert_only(win, self.response))
        lay.addWidget(self.drive)

        # an I/O slave
        self.io = il = FlowRow()
        self.outputs_card = Card(N_("Outputs (to the slave)"), tr("Set here; back to 0 when the "
                                                           "workbench stops."))
        self.outputs = PinTable(win)
        self.outputs_card.add(self.outputs)
        self.outputs_card.lay.addStretch(1)
        il.addWidget(self.outputs_card, 1)
        self.inputs_card = Card(N_("Inputs (from the slave)"), tr("Live."))
        self.inputs = PinTable(win)
        self.inputs_card.add(self.inputs)
        self.inputs_card.lay.addStretch(1)
        il.addWidget(self.inputs_card, 1)
        lay.addWidget(self.io)

        self.all_card = Card(N_("All pins"), tr("As the component shows them; a drive's pins are not "
                                         "set on the workbench."))
        self.all_pins = PinTable(win)
        self.all_card.add(self.all_pins)
        lay.addWidget(expert_only(win, self.all_card))
        # one choice for the three tables: the Object column, kept in settings
        self.objects_boxes = []
        for card in (self.outputs_card, self.inputs_card, self.all_card):
            box = QCheckBox(tr("Object numbers"))
            box.setToolTip(tr("Show the object each pin is in the process data (0x60FD:00, "
                           "0x6041:00 bit 2 ...); the pin's tooltip has it always"))
            box.setChecked(PinTable.objects_wanted())
            box.toggled.connect(self.objects_toggled)
            card.add_head(box)
            self.objects_boxes.append(box)

        # SDOs
        sdo = self.sdo_card = Card(N_("SDO (CoE object)"), tr("Read and write whenever a master runs: "
                                   "the workbench, or the idle master."))
        form = FlowRow(8)
        first, second = QWidget(), QWidget()
        f1, f2 = QHBoxLayout(first), QHBoxLayout(second)
        for f in (f1, f2):
            f.setContentsMargins(0, 0, 0, 0)
        form.addWidget(first)
        form.addWidget(second, 1)
        self.sdo_obj = QLineEdit()
        self.sdo_obj.setPlaceholderText("0x2000:01")
        self.sdo_obj.setMaximumWidth(110)
        self.sdo_obj.editingFinished.connect(self.sdo_object_typed)
        f1.addWidget(self.sdo_obj)
        self.sdo_type = QuietCombo()
        self.sdo_type.addItem(tr("type from the slave"), None)
        for t in sorted(testmode.TOOL_TYPES.values()) + ["string"]:
            self.sdo_type.addItem(t, t)
        f1.addWidget(self.sdo_type)
        read = QPushButton(tr("Read"))
        read.clicked.connect(self.sdo_read)
        f1.addWidget(read)
        watch = QPushButton(tr("Watch"))
        watch.setToolTip(tr("Read this object again about once a second, in a list below"))
        watch.clicked.connect(lambda _checked=False: self.watch_typed())
        f1.addWidget(watch)
        self.sdo_value = QLineEdit()
        self.sdo_value.setPlaceholderText("value")
        f2.addWidget(self.sdo_value, 1)
        write = QPushButton(tr("Write..."))
        write.clicked.connect(self.sdo_write)
        f2.addWidget(write)
        run_cmd = QPushButton(tr("Run command..."))
        run_cmd.setToolTip(tr("For an object that does something when written (zero position, "
                           "store parameters): once, on request, never at start"))
        run_cmd.clicked.connect(self.sdo_run_command)
        f2.addWidget(run_cmd)
        self.hex_box = QCheckBox(tr("Hex"))
        self.hex_box.setToolTip(tr("Show a value read as 0x hex instead of decimal. A value can "
                                "be written in either form: 255 or 0xFF"))
        self.hex_box.setChecked(self.win.hex_values)
        self.hex_box.toggled.connect(self.win.set_hex_values)
        f2.addWidget(self.hex_box)
        sdo.add(form)
        self.sdo_name = sdo.add(label("", "hint"))
        # watched objects, read again about once a second
        self.watch = sdowatch.Watch()
        self.watch_worker = None
        self.watch_hint = sdo.add(label(
            tr("Watch reads the object again about once a second, from whatever master runs "
            "(nothing is written): for what the process data does not carry, such as the "
            "drive's physical inputs. A value that changed is marked for a moment."), "hint", wrap=True))
        self.watch_table = QTableWidget(0, 6)
        self.watch_table.setHorizontalHeaderLabels(["Slave", tr("Object"), tr("Name"), tr("Value"), tr("Bits on"), ""])
        self.watch_table.verticalHeader().hide()
        self.watch_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.watch_table.setSelectionMode(QTableWidget.NoSelection)
        self.watch_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.watch_table.hide()
        sdo.add(self.watch_table)
        self.watch_timer = QTimer(self)
        self.watch_timer.setInterval(1000)
        self.watch_timer.timeout.connect(self.watch_round)
        lay.addWidget(expert_only(win, sdo))
        lay.addStretch(1)

    @property
    def position(self):
        return self.win.current

    def show_limits(self, dt):
        if dt is None or not dt.prepared:
            self.limits_banner.hide()
            return
        self.limits_banner.show()
        written = " &nbsp; ".join(lim.text for lim in dt.limits)
        self.limits_text.setText(
            tr("<b>Safety limits</b> &nbsp; ") +
            (tr("written to the drive: %s<br>") % written if written else tr("nothing written to the drive<br>")) +
            tr("heartbeat %d ms: the drive is disabled if this program stops answering. %s")
            % (testmode.WATCHDOG_MS, " ".join(n[:1].upper() + n[1:] + "." for n in dt.notes)))

    def _pin_sources(self):
        """(sources, names) for the pin tables: each pin's object, and the
        object's name from the slave's dictionary."""
        sources = halpins.sources(self.win.session.cfg)
        pos = self.position
        d = self.win.session.dictionary(pos) if isinstance(pos, int) and pos >= 0 else None
        return sources, ((lambda i, sub: d.name(i, sub)) if d else None)

    def objects_toggled(self, on):
        for box in self.objects_boxes:
            if box.isChecked() != on:
                box.blockSignals(True)
                box.setChecked(on)
                box.blockSignals(False)
        for t in (self.outputs, self.inputs, self.all_pins, self.win.live_page.pins):
            t.show_objects(on)
        try:
            data = settings.load()
            data["pin-objects"] = bool(on)
            settings.save(data)
        except Exception as e:    # not kept: still shown in this window
            self.win.status(tr("The choice is not kept: %s") % e)

    def _prefix(self):
        pos = self.position
        s = self.win.session.slave(pos) if isinstance(pos, int) and pos >= 0 else None
        return "%s." % s["name"] if s and s.get("name") else None

    def _axis_prefix(self):
        """The drive axis's pin prefix, when it is not the slave's name (a
        drive with several axes); else None."""
        s = self.win.session.slave(self.position) if isinstance(self.position, int) else None
        if not s or len(config.axes(s)) < 2 or self.move.slave is not s:
            return None
        return self.move.axis_name() + "."

    def _pins(self, run, prefix):
        pins = run.pins(prefix)
        axis = self._axis_prefix()
        if axis:
            pins.update(run.pins(axis))
        return pins

    def fill_slaves(self):
        win = self.win
        self.slave.blockSignals(True)
        self.slave.clear()
        for pos in win.positions():
            self.slave.addItem(tr("Slave %d · %s") % (pos, win.device(pos)), pos)
        self.slave.setCurrentIndex(self.slave.findData(win.current))
        self.slave.blockSignals(False)
        self.start.setEnabled(win.session.cfg is not None and not win.busy)

    def show_slave(self):
        """Lay the page out for the chosen slave and the test's state."""
        win, run = self.win, self.win.test
        self.fill_slaves()
        running = run is not None and run.running
        if not running:
            self.last_stops = {}    # a new test starts without the old one's stops
        self.banner.setVisible(running)
        self.start_card.setVisible(not running)
        # while watching, LinuxCNC's master owns the bus: SDOs go through it, pins ecat's
        # inputs LinuxCNC does not connect are set under Bus, Run; nothing moves from here
        watching = running and run.watching
        win.update_owner(refresh=False)
        why = busowner.why_not("sdo", win.owner)
        self.sdo_card.setEnabled(why is None)
        self.sdo_card.hint.setText(tr("Not now: %s.") % why if why else
                                   tr("Read and write while a master runs: the idle master, the "
                                   "workbench or LinuxCNC's."))
        if running and run.watching:
            self.banner_text.setText(
                tr("<b>LinuxCNC runs and owns the bus</b> &nbsp; Its live values are under Bus, Run, "
                "where the EtherCAT inputs it does not connect can be set; SDOs are read and "
                "written below. Nothing moves from here: move in AXIS. STOP (top right) ends "
                "the watching only, and puts the pins set here back to 0."))
        elif running:
            self.banner_text.setText(
                tr("<b>The workbench runs</b> &nbsp; ecat in halrun, servo %s. Outputs set here go "
                "back to 0 when it stops (STOP, top right). A drive moves only while a button is "
                "held, and stops if this program stops answering.<br>Log: %s")
                % (period_text(run.period), run.log_path))
        pos = self.position
        s = win.session.slave(pos) if isinstance(pos, int) and pos >= 0 else None
        if s is None:
            self.title.setText(tr("Slave %d is not in the file") % pos
                               if isinstance(pos, int) and pos >= 0 else tr("Choose a slave"))
            for w in (self.drive, self.io, self.all_card):
                w.hide()
            set_pill(self.mode_pill, "", "blue")
            set_pill(self.state, "", "grey")
            self.shown_for = None
            return
        self.title.setText(tr("Slave %d · %s · %s") % (pos, win.device(pos), s.get("name")))
        is402 = s.get("profile") == "cia402"
        set_pill(self.mode_pill, ((s.get("cia402") or {}).get("mode") or "").upper()
                 if is402 else "", "blue")
        doing = running and not watching      # watching LinuxCNC: shown under Bus, Run
        self.drive.setVisible(doing and is402)
        self.io.setVisible(doing and not is402)
        self.all_card.setVisible(doing and is402)
        if not doing:
            set_pill(self.state, "", "grey")
            self.shown_for = None
            return
        prefix = self._prefix()
        if is402:
            self.move.show_drive(s)     # first: it knows the axis
            self.switches.show_drive(s)
        try:
            pins = self._pins(run, prefix)
        except testmode.TestError as e:
            win.status(str(e))
            return
        if is402:
            self.all_pins.fill(pins, prefix, run, *self._pin_sources())
        else:
            src = self._pin_sources()
            self.outputs.fill({n: p for n, p in pins.items() if p.dir == "IN"}, prefix, run, *src)
            self.inputs.fill({n: p for n, p in pins.items() if p.dir != "IN"}, prefix, run, *src)
        self.shown_for = (pos, prefix, frozenset(pins))
        self.update_values(pins)

    def update_values(self, pins=None):
        """Refresh live values (timer)."""
        run, prefix = self.win.test, self._prefix()
        if run is None or prefix is None or self.shown_for is None:
            return
        if pins is None:
            try:
                pins = self._pins(run, prefix)
            except testmode.TestError:
                return
            if (self.position, prefix, frozenset(pins)) != self.shown_for:
                self.show_slave()
                return

        axis = self._axis_prefix()

        def v(name):
            p = (pins.get(axis + name) if axis else None) or pins.get(halpins.named(prefix + name))
            return p.value if p else None
        op = v("slave-state-op") == "TRUE"
        set_pill(self.state, "OP" if op else tr("not OP") if v("slave-online") == "TRUE" else
                 "offline", "green" if op else "red")
        if not self.drive.isHidden():
            try:
                st = int(v("cia-state") or "-1")
            except ValueError:
                st = -1
            if not run.watching:
                self.saw_for_bringup(run, self.position, op, st, v, self.move.test())
            for i, box in enumerate(self.chain):
                want = "on" if i == st else "off"
                if box.property("box") != want:
                    box.setProperty("box", want)
                    restyle(box)
            want = "fault-on" if st in (6, 7) else "fault"
            if self.fault_box.property("box") != want:
                self.fault_box.setProperty("box", want)
                restyle(self.fault_box)
            for pin, (tile, lab) in self.live.items():
                val = v(pin)
                tile.setVisible(val is not None)
                if val is not None:
                    if pin == "error-code":
                        val = self.show_error_code(self.fault_code(self.position, v))
                    elif pin == "fault-reason":
                        self.show_fault_reason(val)
                    lab.setText(val)
            try:
                sw = int(v("statusword") or "0", 0)
            except ValueError:
                sw = 0
            self.sw_value.setText("0x%04X" % sw)
            for bit, chip in self.bits.items():
                on = bool(sw >> bit & 1)
                set_pill(chip, "1" if on else "0",
                         ("red" if bit in (3, 7) else "green") if on else "grey")
            self.all_pins.update_values(pins)
            self.move.update_values(v)
            self.switches.update_values(v)
        else:
            self.outputs.update_values(pins)
            self.inputs.update_values(pins)

    def show_error_code(self, code):
        """The error code tile: the code, and under it, small, what it means. Gives the
        value line's text."""
        words = diagnose.error_text(code, self.win.session.slave(self.position))
        val = "0x%04X" % code if code else words
        meaning = words[len(val):].strip() if code else ""
        self.error_meaning.setText(meaning)
        self.error_meaning.setVisible(bool(meaning))
        return val

    def show_fault_reason(self, value):
        """Under the profile's fault-reason number, what it means (events.FAULT_REASONS).
        The reason goes back to 0 when enable drops (the jog button let go), so the last
        one is kept below as "Last stop" until another one comes or the test ends."""
        try:
            reason = int(value) if value else 0
        except ValueError:
            reason = 0
        last = self.__dict__.setdefault("last_stops", {})
        if reason:
            text = tr(events.FAULT_REASONS.get(reason, ""))
            dt = self.move.test()
            if reason == events.WHY_FOLLOWING_ERROR and dt is not None:
                text = (tr("following error above %g mm, the Move card's Stop at following "
                        "error: jog slower, or raise that value and Prepare again")
                        % abs(dt.settings["following-error"]))
            last[self.position] = (reason, text, time.strftime("%H:%M:%S"))
        elif self.position in last:
            was, words, when = last[self.position]
            text = tr("Last stop %s: %d, %s") % (when, was, words)
        else:
            text = ""
        self.reason_meaning.setText(text)
        self.reason_meaning.setVisible(bool(text))

    def fault_code(self, position, v):
        """The drive's error code (0x603F): the pin when the PDOs have it, otherwise read
        once by SDO when the drive reports a fault (the ECT60 does not map 0x603F), kept
        until the fault bit goes."""
        codes = self.__dict__.setdefault("fault_codes", {})
        try:
            code = int(v("error-code") or "0", 0)
        except ValueError:
            code = 0
        if v("stat-fault") != "TRUE":
            codes.pop(position, None)
            return code
        if code:
            return code
        if position not in codes:
            codes[position] = tool.upload(position, 0x603F, 0, "uint16") or 0
        return codes[position]

    def saw_for_bringup(self, run, position, op, st, v, dt=None):
        """Tell the slave page's card Bring-up what the workbench sees of a drive.
        v(pin) gives a pin's value without the slave's prefix; dt: its drive test."""
        from . import bringup

        def number(name):
            try:
                return int(v(name), 0)
            except (TypeError, ValueError):
                return None
        moved = None
        if dt is not None and dt.prepared and dt.start is not None:
            try:
                moved = float(v("pos-fb")) - dt.start
            except (TypeError, ValueError):
                moved = None
        seen = self.win.bringup_seen.setdefault(position, bringup.Seen())
        before = seen.key()
        seen.saw(getattr(run, "log_path", None) or id(run), op, st, self.fault_code(position, v),
                 number("drv-actual-position"), enable_asked=v("enable") == "TRUE", moved=moved)
        if seen.key() != before and self.win.slave_page.position == position:
            self.win.slave_page.show_bringup()

    def saw_every_drive(self, run, every):
        """What the workbench sees of every CiA 402 drive (not only the one shown), from
        all pins: every = {pin name: value}."""
        for s in (self.win.session.cfg or {}).get("slaves") or []:
            if s.get("profile") != "cia402" or s.get("unused") or not s.get("name"):
                continue
            prefix = s["name"] + "."

            def v(n, prefix=prefix):
                return every.get(halpins.named(prefix + n))
            if v("cia-state") is None:
                continue
            try:
                st = int(v("cia-state"))
            except ValueError:
                st = -1
            self.saw_for_bringup(run, s["position"], v("slave-state-op") == "TRUE", st, v,
                                 self.win.drive_tests.get(s["name"]))

    # SDOs

    def _sdo_target(self):
        try:
            index, sub = config.parse_obj(self.sdo_obj.text().strip())
        except ValueError:
            self.win.status(tr("Type an object as 0xIIII:SS, such as 0x2000:01"))
            return None
        return index, sub

    def sdo_object_typed(self):
        t = self._sdo_target()
        pos = self.position
        if t and isinstance(pos, int) and pos >= 0:
            b = self.win.session.bus.get(pos)
            entry = b.coe.entries.get(t) if b and b.coe else None
            self.sdo_name.setText("%s (%s, %s)" % (
                self.win.session.object_name(pos, *t), entry.data_type, entry.access)
                if entry else tr("Not in the dictionary read from the slave: choose a type"))

    def sdo_read(self):
        t = self._sdo_target()
        pos = self.position
        if not t or not isinstance(pos, int) or pos < 0:
            return
        try:
            text = tool.upload_text(pos, t[0], t[1], self.sdo_type.currentData())
        except tool.ToolError as e:
            self.win.status(str(e).splitlines()[-1])
            return
        if self.sdo_type.currentData() != "string" and len(text.split()) == 2:
            # "0x0010 16": hex and decimal
            text = text.split()[0 if self.win.hex_values else -1]
        self.sdo_value.setText(text)
        self.win.status("0x%04X:%02X = %s" % (t[0], t[1], text))

    # watched SDOs (sdowatch.py)

    def watch_typed(self):
        t = self._sdo_target()
        pos = self.position
        if t and isinstance(pos, int) and pos >= 0:
            self.watch_sdo(pos, t[0], t[1], self.sdo_type.currentData())

    def watch_sdo(self, position, index, sub, dtype=None):
        """Add an object to the watched ones and show it at once."""
        if not self.watch.add(position, index, sub, dtype,
                              self.win.session.object_name(position, index, sub) or ""):
            self.win.status(tr("At most %d objects are watched: remove one first") % sdowatch.MAX)
            return
        self.show_watch()
        self.watch_round()
        if not self.watch_timer.isActive():
            self.watch_timer.start()
        self.win.status(tr("Watching 0x%04X:%02X of slave %d") % (index, sub, position))

    def unwatch(self, key):
        self.watch.remove(key)
        if not self.watch.entries:
            self.watch_timer.stop()
        self.show_watch()

    def watch_round(self):
        """One round of reads in a thread; none while the last is still out, or
        while the page is not shown (no SDO traffic for nothing)."""
        if not self.watch.entries:
            self.watch_timer.stop()
            return
        if self.watch_worker is not None or not self.isVisible():
            return
        self.watch_worker = Worker(lambda _p: self.watch.read_all(), self)
        self.watch_worker.done.connect(self.watch_read)
        self.watch_worker.failed.connect(lambda _m: self.watch_read([]))
        self.watch_worker.start()

    def watch_read(self, results):
        self.watch_worker = None
        self.watch.take(results)
        self.show_watch_values()

    def show_watch(self):
        """The watched rows (made again when one comes or goes)."""
        t = self.watch_table
        t.setRowCount(len(self.watch.entries))
        for r, e in enumerate(self.watch.entries):
            tip = note_tip(self.win.session.slave(e.position), (e.index, e.sub))
            for c, text in enumerate([str(e.position), "0x%04X:%02X" % (e.index, e.sub), e.name]):
                t.setItem(r, c, item(text, tip=tip if c in (1, 2) else None))
            for c in (3, 4):
                t.setItem(r, c, item("", font=mono()))
            stop = QPushButton(tr("Remove"))
            stop.clicked.connect(lambda _c=False, k=e.key: self.unwatch(k))
            t.setCellWidget(r, 5, stop)
        t.setVisible(bool(self.watch.entries))
        t.setFixedHeight(t.horizontalHeader().height() + 4 + sum(t.rowHeight(r) for r in range(t.rowCount())))
        self.show_watch_values()

    def show_watch_values(self):
        now = time.monotonic()
        t = self.watch_table
        for r, e in enumerate(self.watch.entries):
            value, bits = t.item(r, 3), t.item(r, 4)
            if value is None or bits is None:
                continue
            value.setText(sdowatch.shown(e, self.win.hex_values))
            value.setToolTip(e.error or e.text)
            bits.setText("" if e.error else sdowatch.bits_on(e.value))
            fresh = now - e.changed < sdowatch.CHANGED_S
            for item in (value, bits):
                f = item.font()
                f.setBold(fresh)
                item.setFont(f)
                item.setForeground(QBrush(RED if e.error else AMBER if fresh else self.palette().text().color()))

    def sdo_run_command(self):
        """Run a command object once: confirmed, and not while a drive is enabled."""
        t = self._sdo_target()
        pos = self.position
        s = self.win.session.slave(pos) if isinstance(pos, int) and pos >= 0 else None
        if not t or s is None:
            return
        entry = self.win.session.dictionary(pos).entries.get(t)
        reason = guidance.command_reason(s, t[0], entry)
        said = quirks.object_tip(s, *t)
        value = self.sdo_value.text().strip()
        if not value:
            self.win.status(tr("Type the value the command takes"))
            return
        dtype = self.sdo_type.currentData()
        try:
            enabled = testmode.drives_enabled(self.win.session.cfg, tool.upload)
        except (tool.ToolError, OSError) as e:
            QMessageBox.warning(self, TITLE, tr("Could not tell whether a drive is enabled (%s): "
                                "not run.") % e)
            return
        if enabled:
            QMessageBox.warning(self, TITLE, tr("Not run: %s %s enabled. Disable the drive first.")
                                % (", ".join(enabled), "is" if len(enabled) == 1 else "are"))
            return
        if QMessageBox.question(
                self, TITLE, tr("Run the command 0x%04X:%02X on slave %d, writing %s?\n\n%s%s\n\n"
                "It runs once, now; it is not written at start.") % (
                    t[0], t[1], pos, value, (reason[1] + "\n") if reason else "", said or
                    tr("Check in the drive's manual what writing it does.")),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            tool.download(pos, t[0], t[1], value, dtype)
        except tool.ToolError as e:
            QMessageBox.warning(self, TITLE, tr("The slave refused:\n%s") % e)
            return
        self.win.status(tr("Ran command 0x%04X:%02X = %s on slave %d") % (t[0], t[1], value, pos))

    def sdo_write(self):
        t = self._sdo_target()
        value = self.sdo_value.text().strip()
        pos = self.position
        s = self.win.session.slave(pos) if isinstance(pos, int) and pos >= 0 else None
        if not t or not value or s is None:
            return
        why = testmode.sdo_write_refused(s, *t)
        if why:
            QMessageBox.warning(self, TITLE, tr("Not written: %s") % why)
            return
        if QMessageBox.question(
                self, TITLE, tr("Write %s to 0x%04X:%02X of slave %d?\n\nThe slave keeps it until "
                "it restarts (or for good, if it stores it). To have it written at every start, "
                "add it under Settings on the Bus tab.") % (value, t[0], t[1], pos),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            tool.download(pos, t[0], t[1], value, self.sdo_type.currentData())
        except tool.ToolError as e:
            QMessageBox.warning(self, TITLE, tr("The slave refused:\n%s") % e)
            return
        self.win.status(tr("Wrote 0x%04X:%02X = %s to slave %d") % (t[0], t[1], value, pos))


# -- the LinuxCNC tab

def config_pins(cfg):
    """(slave position, signal, pin, HAL type, direction) of the pins a
    configuration gives."""
    rows = []
    for s in (cfg or {}).get("slaves") or []:
        name = s.get("name")
        for direction in ("outputs", "inputs"):
            way = tr("to the slave") if direction == "outputs" else tr("from the slave")
            for pdo in (s.get("process-data") or {}).get(direction) or []:
                for e in pdo.get("entries") or []:
                    if "pin" in e:
                        rows.append((s["position"], e.get("object"), "%s.%s" % (name, e["pin"]),
                                     e.get("hal-type"), way))
                    for i, p in enumerate(e.get("split") or []):
                        if p:
                            rows.append((s["position"], tr("%s bit %d") % (e.get("object"), i),
                                         "%s.%s" % (name, p), "bool", way))
        names = config.axes(s)
        ways = {"in": tr("to the slave"), "out": tr("from the slave"), "io": tr("both ways")}
        every = halpins.pins(cfg, settings=False)
        for n, a in enumerate(names):
            what = tr("CiA 402 axis %d") % n if len(names) > 1 else tr("CiA 402 profile")
            for pin, (t, d) in every.items():
                if pin.startswith(a + ".") and "." not in pin[len(a) + 1:] and d in ways:
                    rows.append((s["position"], what, pin, t, ways[d]))
        if name and s.get("unused") is not True:
            for pin, t, d in halpins.SLAVE:
                rows.append((s["position"], tr("the slave"), halpins.named("%s.%s" % (name, pin)), t, ways[d]))
        for ch in s.get("encoders") or []:
            prefix = "%s.%s." % (name, ch.get("name"))
            pins = sorted((p, t, d) for p, (t, d) in halpins.pins(cfg).items()
                          if p.startswith(prefix) and d in ("in", "out", "io"))
            for p, t, d in pins:
                rows.append((s["position"], tr("encoder %s") % ch.get("index"), p, t,
                             {"in": tr("to the slave"), "out": tr("from the slave"),
                              "io": tr("both ways")}[d]))
            if not pins:
                rows.append((s["position"], tr("encoder %s") % ch.get("index"), prefix + "*", "",
                             tr("the channel's pins: Help, Encoder channels")))
    return rows


# the profile's and the slave's pins that tell the state: shown in the pin table with
# "Status pins" ticked, or when a filter text finds them
STATUS_PINS = {"cia-state", "statusword", "error-code", "fault-reason", "waiting-for-cmd",
               "opmode-display", "pos-zero"}


def status_pin(pin):
    """Whether a pin of the pin table is one of the state's (stat-*, drv-*, opmode-*
    and the like, the slave's slave-* and DC pins) rather than one to connect."""
    last = pin.rsplit(".", 1)[-1]
    if last == "drv-fault":
        return False
    return (last in STATUS_PINS or last.startswith(("stat-", "drv-", "opmode-", "slave-", "subdevice-"))
            or last in ("dc-diff-ns", "dc-diff-max-ns", "error-count", "inputs-after-sync0-ns",
                        "outputs-before-sync0-ns")) and last != "opmode-cmd"


class JointRow(QWidget):
    """One joint of the INI file and the drive it is connected to."""

    def __init__(self, page, joint, letter, jtype):
        super().__init__()
        self.page, self.joint = page, joint
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        badge = label(letter or "–", "axisBadge")
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(34, 34)
        lay.addWidget(badge)
        text = QVBoxLayout()
        text.setSpacing(0)
        text.addWidget(label(tr("joint.%d") % joint, "jointName"))
        text.addWidget(label(jtype.lower(), "hint"))
        lay.addLayout(text)
        lay.addSpacing(12)
        lay.addWidget(label("→", "hint"))
        self.drive = QuietCombo()
        self.drive.setMinimumWidth(220)
        self.drive.currentIndexChanged.connect(self.edited)
        lay.addWidget(self.drive)
        lay.addWidget(label(tr("counts per unit"), "hint"))
        # a text field, not a spin box: the value is kept and shown with all its
        # digits (66.6666666666666), and typed freely; taken when you leave it
        self.scale = QLineEdit()
        self.scale.setFont(mono())
        self.scale.setMinimumWidth(160)
        self.scale.setToolTip(tr("The drive's pos-scale: counts per machine unit (mm or degree), "
                              "with . as the decimal point. Kept in the INI file as "
                              "[JOINT_n]SCALE: a change there shows here"))
        self.scale.editingFinished.connect(self.scale_edited)
        lay.addWidget(self.scale)
        self.value = 1.0          # the scale shown, as a number
        self.calc = QPushButton(tr("Calculate..."))
        self.calc.setToolTip(tr("The scale from the drive's counts per motor revolution and the "
                             "screw's or pulley's lead"))
        self.calc.clicked.connect(self.calculate)
        lay.addWidget(self.calc)
        self.tested = pill("", "green")
        lay.addWidget(self.tested)
        # in a configuration to try: what the program put on the joint, or that you changed it
        self.made = label("", "hint")
        lay.addWidget(self.made)
        lay.addStretch(1)

    def fill(self, cfg, tested):
        """Fill from the configuration without editing it."""
        self.drive.blockSignals(True)
        self.scale.blockSignals(True)
        self.drive.clear()
        self.drive.addItem(tr("not connected here"), None)
        for name in integrate.drives(cfg):
            self.drive.addItem(name, name)
        j = next((j for j in integrate.joints(cfg) if j.get("joint") == self.joint), None)
        i = self.drive.findData(j["slave"]) if j else 0
        self.drive.setCurrentIndex(max(i, 0))
        self.show_scale(float(j.get("scale", 1.0)) if j else 1.0)
        self.scale.setEnabled(j is not None)
        self.calc.setEnabled(j is not None)
        name = j["slave"] if j else None
        set_pill(self.tested, tr("moved on the workbench") if name in tested else "", "green")
        self.drive.blockSignals(False)
        self.scale.blockSignals(False)

    def calculate(self):
        """Counts per unit from counts per revolution, lead and gear."""
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Scale of joint.%d - %s") % (self.joint, TITLE))
        form = QFormLayout(dlg)
        boxes = {}
        for key, text, value, dec, tip in (
                ("counts", tr("Counts per motor revolution"), 10000, 0,
                 tr("What the drive counts per revolution in its position units: for a stepper "
                 "drive its pulses per revolution setting, for a servo its encoder resolution "
                 "(0x608F) through its gear (0x6091)")),
                ("lead", tr("Units per screw revolution"), 5, 4,
                 tr("The lead of the screw, or the travel per pulley revolution, in machine units "
                 "(mm or inch; degrees for a rotary axis)")),
                ("gear", tr("Motor revolutions per screw revolution"), 1, 4,
                 tr("The belt or gear reduction; 1 for a motor on the screw"))):
            b = QDoubleSpinBox()
            b.setRange(0, 1e9)
            b.setDecimals(dec)
            b.setValue(value)
            b.setToolTip(tip)
            form.addRow(text, b)
            boxes[key] = b
        result = label("", "mono")
        form.addRow(tr("Counts per unit"), result)

        def show():
            try:
                result.setText("%.6g" % integrate.scale_from(
                    boxes["counts"].value(), boxes["lead"].value(), boxes["gear"].value()))
            except ValueError as e:
                result.setText(str(e))
        for b in boxes.values():
            b.valueChanged.connect(show)
        show()
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec_() != QDialog.Accepted:
            return
        try:
            value = integrate.scale_from(boxes["counts"].value(), boxes["lead"].value(),
                                         boxes["gear"].value())
        except ValueError:
            return
        self.show_scale(value)
        self.edited()

    @staticmethod
    def scale_text(value):
        """A scale as typed: all its digits, . as the decimal point, no needless .0."""
        text = repr(float(value))
        return text[:-2] if text.endswith(".0") else text

    def show_scale(self, value):
        self.value = float(value)
        self.scale.setText(self.scale_text(value))
        self.scale.setCursorPosition(0)

    def scale_edited(self):
        text = self.scale.text().strip()
        try:
            value = float(text)
            if value != value or abs(value) == float("inf"):
                raise ValueError
        except ValueError:
            self.page.win.status(tr("joint.%d: %r is not a number (use . as the decimal point)")
                                 % (self.joint, text))
            self.show_scale(self.value)
            return
        if value == self.value:
            return
        self.value = value
        self.edited()

    def edited(self, *_):
        cfg = self.page.win.session.cfg
        if cfg is None:
            return
        name = self.drive.currentData()
        scale = self.value
        if name and scale == 0:
            scale = 1.0
        if name and not any(j.get("joint") == self.joint for j in integrate.joints(cfg)):
            # a drive newly chosen: its scale as the test or the HAL files had it
            known = self.page.known_scales.get(name)
            if known:
                scale = known
        integrate.set_joint(cfg, self.joint, name, scale)
        self.page.win.changed()


class HalPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.rows = []
        self.rows_for = None
        self.known_scales = {}
        self.proposal = {}
        self.plan = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        # one column, in the order of the work: joints, pins, the checks
        # (HAL check and the file side by side), and writing last, full width
        # for the pins table and the changes
        lay = QVBoxLayout(content)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(16)
        self.scroller = scroll(content)
        outer.addWidget(self.scroller)
        # the bar under the page: what is left before writing, and Write, always in view
        bar = QFrame()
        bar.setObjectName("applyBar")
        self.bar = QHBoxLayout(bar)
        self.bar.setContentsMargins(24, 8, 24, 8)
        self.bar_text = label("", wrap=True)
        self.bar.addWidget(self.bar_text, 1)
        go = QPushButton(tr("What is written ↓"))
        go.setObjectName("link")
        go.setToolTip(tr("To the Write into LinuxCNC card: what is written, and why"))
        go.clicked.connect(self.to_apply)
        self.bar.addWidget(go)
        outer.addWidget(bar)
        self.bar_frame = bar

        # a LinuxCNC that runs: watching it (read only) is done from here
        self.running_card = Card(N_("LinuxCNC that runs"))
        rr = QHBoxLayout()
        self.running_text = label("", wrap=True)
        rr.addWidget(self.running_text, 1)
        self.watch = QPushButton(tr("Watch LinuxCNC"))
        self.watch.clicked.connect(lambda: win.start_watch())
        rr.addWidget(self.watch)
        self.unwatch = QPushButton(tr("Stop watching"))
        self.unwatch.clicked.connect(win.stop_test)
        rr.addWidget(self.unwatch)
        self.compare = QPushButton(tr("Compare with the files"))
        self.compare.setToolTip(tr("Whether LinuxCNC's running HAL has what EtherCAT Setup's two HAL "
                                   "files say: a change made by hand with halcmd, or one Write could "
                                   "not make while LinuxCNC ran"))
        self.compare.clicked.connect(self.compare_running)
        rr.addWidget(self.compare)
        self.running_card.add(rr)
        lay.addWidget(self.running_card)

        # without an INI file there is nothing to connect or write: only the choice
        self.no_ini = Card(N_("Machine INI file"))
        self.no_ini.add(label(
            tr("EtherCAT Setup writes the EtherCAT part into a LinuxCNC configuration: the "
            "joints connected to the drives, the slaves' pins to the machine's, and two HAL "
            "files beside the INI file. Below: the EtherCAT part as it is so far, on its own."),
            wrap=True))
        self.no_ini.add(label(
            tr("No machine yet? Copy one of LinuxCNC's simulated configurations with its "
            "configuration picker (sim, axis), then choose its INI file here: Start, "
            "Tasks, New machine from a sim configuration, has the steps."),
            "hint", wrap=True))
        nrow = QHBoxLayout()
        choose = QPushButton(tr("Open the INI file..."))
        choose.setObjectName("primary")
        choose.clicked.connect(win.choose_ini)
        nrow.addWidget(choose)
        make = QPushButton(tr("Make a configuration to try..."))
        make.setToolTip(tr("Adds a LinuxCNC part (AXIS) in a new folder, a joint per CSP drive in bus "
                           "order, and chooses it"))
        make.clicked.connect(win.make_try_config)
        nrow.addWidget(make)
        nrow.addStretch(1)
        self.no_ini.lay.addLayout(nrow)
        lay.addWidget(self.no_ini)
        # everything else, shown once there is an INI file
        self.work = QWidget()
        wlay = QVBoxLayout(self.work)
        wlay.setContentsMargins(0, 0, 0, 0)
        wlay.setSpacing(16)
        lay.addWidget(self.work)

        self.axes = Card(N_("Joints"), tr("Choose the drive for each joint."))
        # always shown: the INI file in use, and a button to choose another
        # one or to read the same one again
        self.ini_row = QWidget()
        nl = QHBoxLayout(self.ini_row)
        nl.setContentsMargins(0, 0, 0, 0)
        self.ini_text = label("", "hint", wrap=True)
        nl.addWidget(self.ini_text, 1)
        self.ini_button = QPushButton(tr("INI file..."))
        self.ini_button.setToolTip(tr("Choose the machine's INI file, or the same one to read it again"))
        self.ini_button.clicked.connect(win.choose_ini)
        nl.addWidget(self.ini_button)
        self.axes.add(self.ini_row)
        # LinuxCNC writes the .expanded file again at every start
        self.expanded_warning = self.axes.add(label(wrap=True))
        self.expanded_warning.setObjectName("warnText")
        self.expanded_warning.hide()
        self.try_text = self.axes.add(label(
            tr("A configuration to try the bus in: beside each joint, what the program put on it "
            "(guessed, kept) or that you changed it. What the program does not see: whether it "
            "is the right axis, the right way and the right distance. That is yours to see in "
            "the machine."), "hint", wrap=True))
        self.try_text.hide()
        self.rows_box = QVBoxLayout()
        self.axes.lay.addLayout(self.rows_box)
        row = QHBoxLayout()
        self.take_over = QPushButton(tr("Take over from the HAL files"))
        self.take_over.setToolTip(tr("Connect the joints to the drives as the machine's HAL files connect "
                                  "them now, with their pos-scale"))
        self.take_over.clicked.connect(self.do_take_over)
        row.addWidget(self.take_over)
        self.take_over_text = label("", "hint", wrap=True)
        row.addWidget(self.take_over_text, 1)
        self.axes.lay.addLayout(row)
        wlay.addWidget(self.axes)

        # an lcec configuration: the old pins and what takes their place
        self.lcec_card = Card(N_("From lcec"),
                              tr("The machine's HAL files use lcec. Each pin of lcec (and of the "
                                 "cia402 component, where the profile does not replace it) needs the "
                                 "EtherCAT pin that takes its place, or to be taken out; writing then "
                                 "comments those lines out and puts them back with the new pins."))
        self.lcec_text = self.lcec_card.add(label("", "hint", wrap=True))
        self.lcec_problems = self.lcec_card.add(label("", "problemText", wrap=True))
        row = QHBoxLayout()
        self.lcec_names = QPushButton(tr("Name the slaves as lcec did"))
        self.lcec_names.clicked.connect(self.do_lcec_names)
        row.addWidget(self.lcec_names)
        self.lcec_bits = QPushButton(tr("Take lcec's bit pins"))
        self.lcec_bits.clicked.connect(self.do_lcec_bits)
        row.addWidget(self.lcec_bits)
        self.lcec_suggest = QPushButton(tr("Use the suggestions"))
        self.lcec_suggest.setToolTip(tr("Choose the suggested pin for every old pin that has no "
                                     "choice yet"))
        self.lcec_suggest.clicked.connect(self.do_lcec_suggestions)
        row.addWidget(self.lcec_suggest)
        row.addStretch(1)
        self.lcec_card.lay.addLayout(row)
        self.lcec_table = table([tr("Old pin"), tr("Used in"), tr("New pin"), "", tr("Suggested because")], 4)
        self.lcec_table.setWordWrap(True)
        self.lcec_table.setTextElideMode(Qt.ElideNone)
        self.lcec_card.add(self.lcec_table)
        self.lcec_filter = TableFilter(self.lcec_card, self.lcec_table, self.lcec_row_open,
                                       tr("Only those without a new pin"))
        self.lcec_settings_text = self.lcec_card.add(label("", "hint", wrap=True))
        self.lcec_settings = table(["Slave", tr("Object"), tr("Name"), tr("lcec wrote"), tr("Now"), ""], 2)
        self.lcec_card.add(self.lcec_settings)
        row = QHBoxLayout()
        self.lcec_add_all = QPushButton(tr("Add all these settings"))
        self.lcec_add_all.clicked.connect(lambda: self.add_lcec_settings(
            fromlcec.for_add_all(self.lcec_hints)))
        row.addWidget(self.lcec_add_all)
        row.addStretch(1)
        self.lcec_card.lay.addLayout(row)
        self.lcec_found = None
        self.lcec_rows = []
        self.lcec_hints = []
        wlay.addWidget(self.lcec_card)

        # what the machine still gets from the simulation, or from nothing
        self.wiring_card = Card(N_("Common LinuxCNC pins"),
                                tr("Connect EtherCAT pins to LinuxCNC as needed."))
        self.wiring_text = self.wiring_card.add(label("", "hint", wrap=True))
        self.wiring = table([tr("LinuxCNC pin"), tr("Type"), tr("Now"), tr("Status"), tr("Slave pin"), "Invert"], 2)
        self.wiring.setWordWrap(True)
        self.wiring.setTextElideMode(Qt.ElideNone)
        self.wiring_card.add(self.wiring)
        self.wiring_info = label("", "hint", wrap=True)
        self.wiring_info.setTextFormat(Qt.RichText)
        self.wiring_info.setTextInteractionFlags(Qt.TextBrowserInteraction)
        self.wiring_info.setOpenExternalLinks(True)
        self.wiring_card.add(self.wiring_info)
        self.wiring.itemSelectionChanged.connect(self.show_pin_info)
        self.wiring_rows = []
        wlay.addWidget(self.wiring_card)

        pins = Card(N_("EtherCAT pins"),
                    tr("The slaves' pins, from the Bus tab."))
        self.pins = table(["Slave", tr("Source"), tr("HAL pin"), tr("Type"), tr("Direction"), tr("Connected to")], 5)
        pins.add(self.pins)
        self.status_box = QCheckBox(tr("Status pins"))
        self.status_box.setToolTip(tr("Also the pins that tell the state (stat-*, drv-*, opmode-*, "
                                      "the slave's); a filter text finds them too"))
        pins.add_head(self.status_box)
        self.pins_filter = TableFilter(pins, self.pins, folded=self.pin_folded)
        self.status_box.toggled.connect(self.pins_filter.apply)
        self.pins_card = pins
        row = QHBoxLayout()
        self.take_over_io = QPushButton(tr("Take over from the HAL files"))
        self.take_over_io.setToolTip(tr("Show the slaves' pins here as the machine's HAL files (not the "
                                     "POSTGUI ones) connect them now; those lines stay where they "
                                     "are and apply: a connection is changed there"))
        self.take_over_io.clicked.connect(self.do_take_over_io)
        row.addWidget(self.take_over_io)
        self.take_over_io_text = label("", "hint", wrap=True)
        row.addWidget(self.take_over_io_text, 1)
        pins.lay.addLayout(row)
        self.other_nets = pins.add(label("", "hint", wrap=True))
        self.io_proposal = {}
        self.hal_signals = {}
        self.hal_uses = {}
        # in both views (the configuration as it is so far, 2026-12-17); changed only in
        # the advanced view
        wlay.addWidget(pins)

        # values for the parameters of the slaves (setp lines in ecatsetup.hal)
        self.params_card = Card(N_("Parameters"),
                                tr("Values for the slaves' parameters, written as setp lines in "
                                "ecatsetup.hal. Leave the value empty to keep the default."))
        self.params = table([tr("Parameter"), tr("Type"), tr("Default"), tr("Value")])
        self.params.itemChanged.connect(self.param_edited)
        self.params_card.add(self.params)
        self.params_filter = TableFilter(
            self.params_card, self.params,
            lambda r: bool(self.params.item(r, 3) and self.params.item(r, 3).text().strip()),
            tr("Only those with a value"))
        self.params_text = self.params_card.add(label("", "hint", wrap=True))
        wlay.addWidget(expert_only(win, self.params_card))

        # the HAL files against the configuration
        self.check_card = Card(N_("HAL check"), tr("The machine's HAL files, ecatsetup-load.hal and ecatsetup.hal "
                                            "against this configuration, as LinuxCNC would read "
                                            "them: pins that do not exist (a slave renamed, an "
                                            "entry removed), pins on two nets, two writers."))
        self.check_text = self.check_card.add(label("", wrap=True))
        self.check_table = table(["", tr("Where"), "What"], 2)
        self.check_table.setWordWrap(True)      # a long message is read whole, not cut off
        self.check_table.setTextElideMode(Qt.ElideNone)
        self.check_table.horizontalHeader().sectionResized.connect(
            lambda *_: QTimer.singleShot(0, self.fit_check_table))
        self.check_card.add(self.check_table)
        wlay.addWidget(self.check_card)

        # writing: what and why on the left, the changes beside them
        apply = Card(N_("Write into LinuxCNC"))
        cols = QHBoxLayout()
        cols.setSpacing(16)
        side = QVBoxLayout()
        side.setSpacing(8)
        self.apply_text = label("", wrap=True)
        side.addWidget(self.apply_text)
        self.files = QVBoxLayout()
        self.files.setSpacing(4)
        side.addLayout(self.files)
        self.code = QPlainTextEdit()
        self.code.setObjectName("code")
        self.code.setReadOnly(True)
        self.code.setFont(mono())
        self.code.setMinimumHeight(260)
        self.code.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.problems = label("", "problemText", wrap=True)
        side.addWidget(self.problems)
        self.notes = label("", "hint", wrap=True)
        side.addWidget(self.notes)
        self.check_at_start = QCheckBox(tr("Check the HAL files when LinuxCNC starts"))
        self.check_at_start.setToolTip(tr("ecatsetup-load.hal runs ecatsetup --check-hal first: "
                                       "LinuxCNC stops with a clear message when a HAL file uses "
                                       "a pin the configuration does not have. Takes a second."))
        self.check_at_start.toggled.connect(self.check_at_start_edited)
        side.addWidget(self.check_at_start)
        self.ready_box = QCheckBox(tr("Machine off when the bus is not ready"))
        self.ready_box.setToolTip(tr("ecatsetup.hal connects ecat.0.ready to motion.enable: the machine "
                                     "goes off, with the cause, when a slave leaves OP or the process "
                                     "data stops."))
        self.ready_box.toggled.connect(self.ready_edited)
        side.addWidget(self.ready_box)
        # ecat's HAL files on their own, without a LinuxCNC configuration
        self.export_button = QPushButton(tr("Export HAL files..."))
        self.export_button.setToolTip(
            tr("ecatsetup-load.hal, ecatsetup.hal, the configuration and what the INI file needs "
            "(ecatsetup-ini.txt), into a chosen folder: the files as they are in a "
            "configuration of their own. No INI file is needed or changed."))
        self.export_button.clicked.connect(self.export)
        self.try_button = QPushButton(tr("Make a configuration to try..."))
        self.try_button.setToolTip(
            tr("A LinuxCNC configuration of its own in a new folder (~/linuxcnc/configs/ecat-try): "
            "AXIS, a joint per drive in bus order, the scales guessed (100 counts per unit), slow and careful limits, "
            "the e-stop only in the program. Jog each axis and put right what is wrong."))
        self.try_button.clicked.connect(self.win.make_try_config)
        self.start_button = QPushButton(tr("Start LinuxCNC"))
        self.start_button.setToolTip(
            tr("Start LinuxCNC with this INI file (the workbench is stopped first) and watch it "
            "read only. Nothing moves until the machine is switched on in its GUI; closing "
            "the GUI gives the bus back."))
        self.start_button.clicked.connect(self.win.start_linuxcnc)
        ex = QHBoxLayout()
        ex.addWidget(self.export_button)
        ex.addWidget(self.try_button)
        ex.addStretch(1)
        side.addLayout(ex)
        # Write and Show all changes are in the bar under the page (always in view)
        self.write_button = QPushButton(tr("Write"))
        self.write_button.setObjectName("primary")
        self.write_button.clicked.connect(self.write)
        self.show_button = QPushButton(tr("Show all changes..."))
        self.show_button.clicked.connect(self.show_changes)
        self.bar.addWidget(self.show_button)
        self.bar.addWidget(self.write_button)
        self.bar.addWidget(self.start_button)
        side.addStretch(1)
        cols.addLayout(side, 2)
        cols.addWidget(self.code, 3)
        apply.lay.addLayout(cols)
        wlay.addWidget(apply)
        self.apply_card = apply
        lay.addStretch(1)

    # what is shown

    def refresh(self):
        s = self.win.session
        if self.win.tabs.currentWidget() is not self:
            # built when the page is shown (show_current): its pin table is
            # the slowest part of the window to fill
            return
        self.show_running()
        has_ini = self.ini() is not None
        self.no_ini.setVisible(not has_ini)
        # without an INI file the ecat part as it is so far (the user, 2026-12-17): its pins,
        # the joints in bus order, its HAL files on their own; the machine's cards need one
        self.work.setVisible(s.cfg is not None or has_ini)
        self.bar_frame.setVisible(s.cfg is not None or has_ini)
        self.show_pins()
        self.show_params()
        if True:
            self.show_joints()
            self.show_lcec()
            self.show_wiring()
            self.show_plan()
            self.show_check()
        self.axes.setVisible(has_ini)
        self.check_card.setVisible(has_ini)
        if not has_ini:
            self.wiring_card.hide()
            self.lcec_card.hide()
        # blue is the next step: Write while there is something to write, then Start LinuxCNC
        # not while something stops Write: the bar says what (it said "Written" with Write
        # grey and the configuration in error, 2026-12-17)
        start_next = self.start_button.isEnabled() and not self.plan_errors and (
            not self.write_button.isEnabled() or self.win.linuxcnc_stale() is None)
        if start_next:
            self.bar_text.setText(tr("Written: %s has what the configuration gives. Start "
                                  "LinuxCNC with it.") % os.path.basename(self.ini()))
        for b, on in ((self.write_button, not start_next), (self.start_button, start_next)):
            if b.objectName() != ("primary" if on else ""):
                b.setObjectName("primary" if on else "")
                restyle(b)
        self.check_at_start.blockSignals(True)
        self.check_at_start.setChecked(integrate.check_at_start(s.cfg))
        self.check_at_start.setEnabled(s.cfg is not None)
        self.check_at_start.blockSignals(False)
        self.ready_box.blockSignals(True)
        self.ready_box.setChecked(integrate.ready_to_motion(s.cfg))
        self.ready_box.setEnabled(s.cfg is not None)
        self.ready_box.blockSignals(False)
        for f in (self.lcec_filter, self.pins_filter, self.params_filter):
            f.apply()

    def show_running(self):
        """The card LinuxCNC that runs, from who drives the bus."""
        win = self.win
        win.update_owner(refresh=False)
        o = win.owner
        self.running_card.setVisible(o in (busowner.LINUXCNC, busowner.WATCHING))
        self.watch.setVisible(o == busowner.LINUXCNC)
        self.watch.setEnabled(win.session.cfg is not None and not win.busy)
        self.unwatch.setVisible(o == busowner.WATCHING)
        self.compare.setVisible(self.ini() is not None)
        self.running_text.setText(
            tr("LinuxCNC runs. Watch it to see its pins and the bus (Bus, Run) and to set the "
               "EtherCAT inputs it does not connect; nothing moves, starts or stops from here.")
            if o == busowner.LINUXCNC else
            tr("LinuxCNC is watched: Bus, Run shows its pins (a slave) and the synchronisation "
            "(the master)."))

    def to_apply(self):
        self.to_card(self.apply_card)

    def to_card(self, card):
        """Scroll so that a card is at the top of the page."""
        try:
            bar = self.scroller.verticalScrollBar()
            y = card.mapTo(self.scroller.widget(), card.rect().topLeft()).y()
            bar.setValue(min(bar.maximum(), max(0, y - 12)))
        except RuntimeError:        # the window went before the timer
            pass

    def lcec_row_open(self, r):
        """From lcec's row r has no new pin chosen yet."""
        w = self.lcec_table.cellWidget(r, 2)
        return isinstance(w, QComboBox) and not w.currentText().strip()

    @staticmethod
    def param_shown(value, htype):
        if value is None:
            return ""
        if htype == "bool":
            return "true" if value else "false"
        return str(value)

    def show_params(self):
        cfg = self.win.session.cfg
        known = halpins.parameters(cfg) if cfg is not None else {}
        values = {e.get("pin"): e.get("value") for e in integrate.params(cfg)} \
            if cfg is not None else {}
        self.params.blockSignals(True)
        self.params.setRowCount(0)
        for pin in sorted(known):
            htype, default = known[pin]
            r = self.params.rowCount()
            self.params.insertRow(r)
            self.params.setItem(r, 0, item(pin, font=mono()))
            self.params.setItem(r, 1, item(htype))
            self.params.setItem(r, 2, item(self.param_shown(default, htype)))
            self.params.setItem(r, 3, item(self.param_shown(values.get(pin), htype),
                                           editable=True, font=mono()))
        self.params.blockSignals(False)
        fit_table(self.params, minimum=1)
        self.params_card.setVisible(bool(known))

    def param_edited(self, it):
        cfg = self.win.session.cfg
        if cfg is None or it.column() != 3:
            return
        pin = self.params.item(it.row(), 0).text()
        htype = halpins.parameters(cfg).get(pin, (None,))[0]
        text = it.text().strip()
        try:
            value = self.parse_param(text, htype)
            if value is not None and pin in halpins.encoder_scales(cfg) and value == 0:
                raise ValueError(tr("the scale must not be 0"))
        except ValueError as e:
            self.params_text.setText("%s: %s" % (pin, e))
            QTimer.singleShot(0, self.show_params)
            return
        self.params_text.setText("")
        if value == next((e.get("value") for e in integrate.params(cfg)
                          if e.get("pin") == pin), None):
            return
        integrate.set_param(cfg, pin, value)
        QTimer.singleShot(0, self.win.changed)

    @staticmethod
    def parse_param(text, htype):
        """The value a parameter's cell says (None: empty, the default); ValueError
        with the reason when it does not fit the type."""
        if text == "":
            return None
        if htype == "bool":
            t = text.lower()
            if t in ("true", "1", "yes", "on"):
                return True
            if t in ("false", "0", "no", "off"):
                return False
            raise ValueError(tr("true or false"))
        try:
            if htype == "real":
                v = float(text)
                if v != v or abs(v) == float("inf"):
                    raise ValueError
                return v
            v = int(text, 0)
        except ValueError:
            raise ValueError(tr("a number") if htype == "real" else tr("a whole number")) from None
        if htype == "uint" and v < 0:
            raise ValueError(tr("a whole number, not negative"))
        return v

    def check_at_start_edited(self, on):
        cfg = self.win.session.cfg
        if cfg is None or on == integrate.check_at_start(cfg):
            return
        lc = cfg.setdefault("linuxcnc", {})
        if on:
            lc["check-hal-at-start"] = True
        else:
            lc.pop("check-hal-at-start", None)
            if not lc:
                cfg.pop("linuxcnc", None)
        self.win.changed()

    def ready_edited(self, on):
        cfg = self.win.session.cfg
        if cfg is None or on == integrate.ready_to_motion(cfg):
            return
        lc = cfg.setdefault("linuxcnc", {})
        if on:
            lc.pop("ready-to-motion", None)
            if not lc:
                cfg.pop("linuxcnc", None)
        else:
            lc["ready-to-motion"] = False
        self.win.changed()

    def show_check(self):
        s, ini = self.win.session, self.ini()
        t = self.check_table
        t.setRowCount(0)
        t.setVisible(False)
        if ini is None or s.cfg is None:
            self.check_text.setText(tr("Choose the machine's INI file to check its HAL files."))
            fit_table(t, minimum=1)
            return
        try:
            found = halcheck.check(ini, s.cfg)
        except OSError as e:
            self.check_text.setText(str(e))
            return
        errors = sum(1 for f in found if f.severity == "error")
        self.check_text.setText(
            tr("The HAL files match the configuration.") if not found else
            tr("%s, %s. Errors are what HAL would refuse at start, or what cannot work.") % (
                ntr("%d error", "%d errors", errors) % errors,
                ntr("%d warning", "%d warnings", len(found) - errors) % (len(found) - errors)))
        t.setRowCount(len(found))
        t.setVisible(bool(found))
        for r, f in enumerate(sorted(found, key=lambda f: (f.severity != "error", f.file, f.line))):
            colour = RED if f.severity == "error" else AMBER
            t.setItem(r, 0, item("ERROR" if f.severity == "error" else "WARN", colour=colour))
            t.setItem(r, 1, item("%s:%d" % (f.file, f.line) if f.line else f.file, font=mono()))
            t.setItem(r, 2, item(f.text, colour=colour, tip=f.text))
        self.fit_check_table()

    def fit_check_table(self):
        """Rows as tall as their wrapped text, at the column's present width."""
        t = self.check_table
        t.resizeRowsToContents()
        fit_table(t, minimum=1)

    def show_pins(self):
        s, ini = self.win.session, self.ini()
        self.hal_signals, self.io_proposal, self.hal_uses, self.hal_sigs = {}, {}, {}, {}
        if ini and s.cfg is not None:
            try:
                self.hal_signals = integrate.signals(integrate.user_hal_files(ini), ini)
                self.io_proposal = integrate.propose_nets(ini, s.cfg)
                self.hal_uses, self.hal_sigs = halcheck.uses(ini)
            except OSError:
                pass
        try:
            own_files = integrate.own_names(ini) if ini else {integrate.LOAD_FILE, integrate.MAIN_FILE}
        except OSError:
            own_files = {integrate.LOAD_FILE, integrate.MAIN_FILE}
        own = integrate.slave_pins(s.cfg)
        chosen = fromlcec.choices(s.cfg)
        offered = integrate.suggestions(ini)
        shown = set()
        view = self.view_cfg()
        joint_of = integrate.joint_pins(view)
        open_sig = {pin: integrate.default_signal(pin).lower()
                    for _, _, pins in integrate.open_net_pins(view) for pin in pins}
        editable = bool(self.win.expert)
        self.pin_status = []
        with filling(self.pins):
            self.pins.setRowCount(0)
            for row in config_pins(s.cfg):
                r = self.pins.rowCount()
                self.pins.insertRow(r)
                self.pin_status.append(status_pin(row[2]))
                for c, v in enumerate(row):
                    self.pins.setItem(r, c, item(v, font=mono() if c in (1, 2) else None))
                pin = row[2]
                if pin in joint_of:
                    # a joint's connection: the Joints card's (without an INI file: as Make
                    # a configuration to try would make it, a joint per CSP drive in bus order)
                    n = joint_of[pin]
                    self.pins.setItem(r, 5, item(
                        (tr("joint %d (Joints card)") if ini else tr("joint %d, in bus order")) % n,
                        colour=GREY))
                    continue
                if pin not in own or s.cfg is None:
                    self.pins.setItem(r, 5, item(""))
                    continue
                shown.add(pin)
                htype, way = own[pin]
                net = integrate.net_of(s.cfg, pin)
                elsewhere = [u for u in self.hal_uses.get(pin, []) if u.signal and
                             u.file not in own_files]
                if net is None and elsewhere:
                    # connected by the HAL files as they are now (by hand, or by the From lcec
                    # card): shown, not edited here, since a net here would be a second signal
                    self.pins.setItem(r, 5, hal_connection_item(pin, elsewhere, self.hal_sigs))
                    continue
                olds = sorted(o for o, n in chosen.items() if n == pin)
                planned = {sig: sorted(chosen.get(x, x) or "" for x in pins if x not in olds)
                           for sig, pins in self.hal_signals.items() if any(o in pins for o in olds)}
                if net is None and planned:
                    # chosen on the From lcec card, in the HAL files once applied
                    it = item("  ".join("%s: %s" % (sig, " ".join(x for x in ps if x)) if any(ps)
                                        else sig for sig, ps in sorted(planned.items())),
                              font=mono(), colour=GREY)
                    it.setToolTip(tr("Takes the place of %s (From lcec card); written into the machine's HAL "
                                  "files by Apply, on this page.") % ", ".join(olds))
                    self.pins.setItem(r, 5, it)
                    continue
                others = [x for x in (net or {}).get("pins", []) if x != pin]
                if not editable:
                    # the simple view shows what the configuration is; changed in the advanced view
                    text = " ".join(others) or (tr("open net %s") % open_sig[pin] if pin in open_sig else "")
                    self.pins.setItem(r, 5, item(text, font=mono() if others else None,
                                                 colour=None if others else GREY))
                    continue
                box = QuietCombo()
                box.setEditable(True)
                box.setInsertPolicy(QComboBox.NoInsert)
                box.addItem("")
                for x in offered:
                    k = integrate.known_pin(x)
                    if k and k[0] == htype and (k[1] == "io" if way == "io" else k[1] not in (way, "io")):
                        box.addItem(x)
                for sig, sig_pins in sorted(self.hal_signals.items()):
                    # a signal of the HAL files that has a LinuxCNC pin of the right kind on it
                    if any((k := integrate.known_pin(x)) and k[0] == htype and
                           (k[1] == "io" if way == "io" else k[1] not in (way, "io"))
                           for x in sig_pins):
                        box.addItem(sig)
                box.setEditText(" ".join(others))
                if pin in open_sig and not others:
                    box.lineEdit().setPlaceholderText(tr("open net %s") % open_sig[pin])
                box.lineEdit().setCursorPosition(0)
                box.setFont(mono())
                box.setMinimumWidth(260)
                tip = [tr("net %s") % net["signal"]] if net else []
                theirs = [(sig, sorted(p for p in pins if p != pin))
                          for sig, pins in self.hal_signals.items() if pin in pins]
                for sig, pins in theirs:
                    tip.append(tr("In the machine's HAL files: %s %s") % (sig, " ".join(pins)))
                for u in self.hal_uses.get(pin, []):
                    tip.append("  %s:%d %s" % (u.file, u.line, "net %s" % u.signal if u.signal
                                               else "setp"))
                if not tip:
                    tip.append(tr("Not connected; type LinuxCNC pins, or choose one"))
                box.setToolTip("\n".join(tip))
                box.lineEdit().editingFinished.connect(lambda p=pin, b=box: self.pin_edited(p, b))
                box.activated.connect(lambda _i, p=pin, b=box: self.pin_edited(p, b))
                put_in_cell(self.pins, r, 5, box)
        fit_table(self.pins, minimum=1)
        self.status_box.setText(tr("Status pins (%d)") % sum(self.pin_status))
        rest = [n for n in integrate.nets(s.cfg)
                if not any(x in shown for x in n.get("pins") or [])]
        self.other_nets.setText(tr("Also connected: ") + "; ".join(
            "%s (%s)" % (n.get("signal"), " ".join(n.get("pins") or [])) for n in rest))
        self.other_nets.setVisible(bool(rest))
        self.take_over_io.setVisible(bool(self.io_proposal))
        self.take_over_io_text.setVisible(bool(self.io_proposal))
        self.take_over_io_text.setText(tr("The machine's HAL files connect ") + ", ".join(
            "%s (%s)" % (sig, " ".join(p for p in pins if integrate.is_own(s.cfg, p)))
            for sig, pins in sorted(self.io_proposal.items())) + ".")

    def pin_folded(self, r):
        return not self.status_box.isChecked() and r < len(getattr(self, "pin_status", [])) \
            and self.pin_status[r]

    def view_cfg(self):
        """The configuration as the page shows it: with an INI file as it is; without
        one, with a joint per CSP drive in bus order where it has none (as Make a
        configuration to try would make it)."""
        cfg = self.win.session.cfg
        if cfg is None or self.ini() is not None or integrate.joints(cfg):
            return cfg
        out = copy.deepcopy(cfg)
        for n, name in enumerate(list(integrate.drives(out))[:len(tryconfig.LETTERS)]):
            integrate.set_joint(out, n, name, 1.0)
        return out

    TAKE_OUT = N_("(take it out)")

    def show_lcec(self):
        """The card From lcec: the old pins of an lcec configuration, and lcec's settings."""
        s, ini = self.win.session, self.ini()
        self.lcec_found, self.lcec_rows, self.lcec_hints = None, [], []
        t = self.lcec_table
        t.setRowCount(0)
        if ini is not None and s.cfg is not None:
            try:
                self.lcec_found = fromlcec.find(ini)
            except OSError:
                self.lcec_found = None
        f = self.lcec_found
        self.lcec_card.setVisible(f is not None)
        if f is None:
            return
        cfg = s.cfg
        allrows = fromlcec.rows(f, cfg)
        self.lcec_rows = rows = [r for r in allrows if not r.auto]
        undecided = [r for r in rows if not r.decided]
        auto = len(allrows) - len(rows)
        text = []
        if f.xml_path and f.xml is not None:
            text.append(tr("Suggestions from %s.") % os.path.basename(f.xml_path))
        text += [n[0].upper() + n[1:] + "." for n in f.notes]
        text += [n + "." for n in fromlcec.glue_notes(f, cfg)]
        if auto:
            text.append(ntr("%d pin of the cia402 component and the lcec pins it connects to is "
                            "taken care of by the profile.",
                            "%d pins of the cia402 component and the lcec pins it connects to are "
                            "taken care of by the profile.", auto) % auto)
        text.append(tr("%d of %d old pins still need a choice.") % (len(undecided), len(rows))
                    if undecided else tr("Every old pin has its new pin, or is taken out."))
        self.lcec_text.setText(" ".join(text))
        self.lcec_problems.setText("\n".join("\u2717 " + x for x in f.problems))
        self.lcec_problems.setVisible(bool(f.problems))
        self.lcec_suggest.setVisible(any(r.suggestion for r in undecided))
        names = fromlcec.names(f, cfg)
        self.lcec_names.setVisible(bool(names))
        self.lcec_names.setToolTip(tr("Rename ") + ", ".join("%s to %s" % kv for kv in names.items()))
        bits = fromlcec.bit_fields(f, cfg)
        self.lcec_bits.setVisible(bool(bits))
        self.lcec_bits.setToolTip(
            tr("Give these entries a pin per bit, named as in the XML file (its complexEntry "
            "lines), in place of one pin for the whole entry: ") + "; ".join(
                "%s %s: %s" % (n, o, ", ".join(p for p in sp if p))
                for (n, o), sp in bits.items()))
        pins = sorted(p for p in halpins.pins(cfg) if not p.startswith("ecat.")) + \
            sorted(p for p in halpins.pins(cfg) if p.startswith("ecat."))
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            colour = None if r.decided else RED
            t.setItem(i, 0, item(r.pin, font=mono(), colour=colour,
                                 tip=None if r.decided else tr("No new pin chosen yet")))
            t.setItem(i, 1, item(", ".join("%s:%d" % u for u in r.uses)))
            box = QuietCombo()
            box.setEditable(True)
            box.setInsertPolicy(QComboBox.NoInsert)
            box.addItem("")
            box.addItem(tr(self.TAKE_OUT))
            if r.suggestion:
                box.addItem(r.suggestion)
            for x in pins:
                if x != r.suggestion:
                    box.addItem(x)
            box.setEditText("" if not r.decided else r.new or tr(self.TAKE_OUT))
            box.lineEdit().setPlaceholderText(r.suggestion or "")
            box.setFont(mono())
            box.setMinimumWidth(260)
            box.setToolTip(tr("The EtherCAT pin that takes the place of %s in the machine's HAL files, or %s: "
                           "its lines go") % (r.pin, tr(self.TAKE_OUT)))
            box.lineEdit().editingFinished.connect(lambda r=r, b=box: self.lcec_edited(r, b))
            box.activated.connect(lambda _i, r=r, b=box: self.lcec_edited(r, b))
            t.setCellWidget(i, 2, box)
            if r.suggestion and not r.decided:
                use = QPushButton(tr("Use"))
                use.setToolTip(tr("Use the suggestion %s for %s") % (r.suggestion, r.pin))
                use.clicked.connect(lambda _c=False, r=r: self.lcec_use(r))
                t.setCellWidget(i, 3, use)
            else:
                t.setItem(i, 3, item(""))
            t.setItem(i, 4, item(r.why, tip=r.why))
        t.setVisible(bool(rows))
        t.resizeRowsToContents()
        fit_table(t, minimum=1)
        # lcec's settings, as suggestions
        dicts = {x.idx: s.dictionary(x.idx) for x in (f.xml.slaves if f.xml else [])}
        self.lcec_hints = hints = fromlcec.setting_hints(f, cfg, dicts)
        st = self.lcec_settings
        st.setRowCount(len(hints))
        for i, h in enumerate(hints):
            st.setItem(i, 0, item(h.slave, font=mono()))
            if h.zero_at_start:
                st.setItem(i, 1, item("cia402.zero-at-start", font=mono(), colour=GREY, tip=h.what))
                st.setItem(i, 2, item(tr("Start position (optional, not needed with ecat: not added "
                                      "by Add all)"), tip=h.what, colour=GREY))
                st.setItem(i, 3, item("true"))
                st.setItem(i, 4, item("false"))
            else:
                slave = next((x for x in cfg.get("slaves") or [] if x.get("position") == h.position),
                             None)
                st.setItem(i, 1, item(h.setting["object"], font=mono(),
                                      tip=note_tip(slave, h.setting["object"])))
                st.setItem(i, 2, item(h.setting.get("name", ""),
                                      tip=note_tip(slave, h.setting["object"], h.what)))
                v = h.setting.get("value", h.setting.get("data"))
                ttype = h.setting.get("type")
                st.setItem(i, 3, item(show_value(v, ttype, self.win.hex_values), font=mono(),
                                      tip=h.what))
                st.setItem(i, 4, item(tr("not set") if h.now is None else
                                      show_value(h.now, ttype, self.win.hex_values), font=mono()))
            add = QPushButton(tr("Add"))
            add.clicked.connect(lambda _c=False, h=h: self.add_lcec_settings([h]))
            st.setCellWidget(i, 5, add)
        st.setVisible(bool(hints))
        fit_table(st, minimum=1)
        self.lcec_add_all.setVisible(len(hints) > 1)
        self.lcec_settings_text.setText(
            tr("lcec wrote these settings at every start; the configuration does not have them, or "
            "has another value. A drive that does not keep them has its own values again after "
            "a power cycle. Add those that are still wanted.") if hints else
            "" if f.xml is None else tr("lcec's settings are all in the configuration."))

    def lcec_edited(self, row, box):
        cfg = self.win.session.cfg
        if cfg is None:
            return
        text = box.currentText().strip()
        if text == "":
            if row.decided:
                fromlcec.set_choice(cfg, row.pin, None, decided=False)
                QTimer.singleShot(0, self.win.changed)
            return
        new = None if text == tr(self.TAKE_OUT) else text
        if new is not None and new not in halpins.pins(cfg):
            self.win.statusBar().showMessage(tr("%s is not a pin or parameter of this configuration")
                                             % new, 10000)
            QTimer.singleShot(0, self.show_lcec)
            return
        if row.decided and row.new == new and not row.auto:
            return
        fromlcec.set_choice(cfg, row.pin, new)
        QTimer.singleShot(0, self.win.changed)

    def lcec_use(self, row):
        """Take one row's suggestion."""
        cfg = self.win.session.cfg
        if cfg is None or not row.suggestion:
            return
        fromlcec.set_choice(cfg, row.pin, row.suggestion)
        QTimer.singleShot(0, self.win.changed)

    def do_lcec_suggestions(self):
        cfg = self.win.session.cfg
        if cfg is None:
            return
        for r in self.lcec_rows:
            if not r.decided and r.suggestion:
                fromlcec.set_choice(cfg, r.pin, r.suggestion)
        self.win.changed()

    def do_lcec_names(self):
        cfg = self.win.session.cfg
        if cfg is None or self.lcec_found is None:
            return
        renamed = fromlcec.take_names(self.lcec_found, cfg)
        self.win.status(tr("Renamed ") + ", ".join("%s to %s" % kv for kv in renamed.items()))
        self.win.changed()

    def do_lcec_bits(self):
        cfg = self.win.session.cfg
        if cfg is None or self.lcec_found is None:
            return
        done = fromlcec.take_bit_fields(self.lcec_found, cfg)
        self.win.status(tr("Bit pins taken for ") + ", ".join("%s %s" % d for d in done))
        self.win.changed()

    def add_lcec_settings(self, hints):
        cfg = self.win.session.cfg
        if cfg is None or not hints:
            return
        for h in hints:
            fromlcec.add_setting(cfg, h)
        self.win.changed()

    STATUS_TEXT = {"simulated": "simulated", "open": N_("not connected"), "connected": "connected"}

    def show_wiring(self):
        s, ini = self.win.session, self.ini()
        t = self.wiring
        t.setRowCount(0)
        self.wiring_rows = []
        if ini is None or s.cfg is None:
            self.wiring_card.setVisible(False)
            return
        try:
            self.wiring_rows = wiring.rows(ini, s.cfg)
        except OSError as e:
            self.wiring_text.setText(tr("The HAL files could not be read: %s") % e)
            self.wiring_rows = []
        self.wiring_card.setVisible(bool(self.wiring_rows))
        own = integrate.slave_pins(s.cfg)
        todo = [r for r in self.wiring_rows if r.todo]
        has_bits = any(ht == "bool" for ht, _ in own.values())
        # no count in the title: the table shows it, and not every row needs a pin (the user, 2026-12-17)
        text = "" if todo else tr("Everything here is connected to the machine.")
        if todo and not has_bits:
            text += (tr("The slaves give no bit pins yet: on the Bus tab, choose \"bit field\" "
                     "as the HAL type of a digital input or output entry to get one pin per bit."))
        self.wiring_text.setText(text)
        t.setRowCount(len(self.wiring_rows))
        for i, r in enumerate(self.wiring_rows):
            colour = (GREEN if r.status == "connected" else
                      AMBER if r.status == "simulated" else RED)
            arrow = {"in": tr("\u2192 LinuxCNC"), "out": tr("LinuxCNC \u2192"), "io": "\u2194"}[r.way]
            doc = pindocs.info(r.pin)
            t.setItem(i, 0, item(r.pin, font=mono(), tip="%s (%s)%s" % (
                r.pin, arrow, "\n" + doc.text if doc else "")))
            t.setItem(i, 1, item(r.htype))
            # connected: "replaces" the simulation the window's connection takes the place
            # of; else the net's other pins, without the slave's pin itself (it said
            # "replaces E7000.in-1" of E7000.in-1, 2026-12-17)
            if r.status != "connected":
                now = r.now
            elif r.replaces:
                now = tr("replaces ") + r.now
            else:
                now = ", ".join(x for x in r.now.split(", ") if x and x != r.slave)
            where = r.where + (tr(": a .tcl file, change it by hand") if r.tcl and r.status != "open"
                               else "")
            t.setItem(i, 2, item(now, tip="\n".join(x for x in (now, where) if x)))
            st = tr(self.STATUS_TEXT.get(r.status, r.status))
            if r.target != r.pin:
                st += tr(" (at %s)") % r.target
            t.setItem(i, 3, item(st, colour=colour, tip=where or None))
            box = QuietCombo()
            box.addItem("")
            want = {"in": "out", "out": "in", "io": "io"}[r.way]
            for pin, (ht, w) in sorted(own.items()):
                if w == want and ht == r.htype:
                    box.addItem(pin)
            if r.slave and box.findText(r.slave) < 0:
                box.addItem(r.slave)
            box.setCurrentText(r.slave)
            box.setFont(mono())
            box.setMinimumWidth(220)
            box.setEnabled(box.count() > 1)
            box.setToolTip(tr("The slave's %s pin to connect to %s") % (
                {"in": "input", "out": "output", "io": tr("handshake pin (both ways)")}[r.way],
                r.target) if box.count() > 1 else
                tr("No slave pin of type %s %s: make one on the Bus tab") % (
                    r.htype, {"in": tr("from the machine"), "out": tr("to the machine"),
                              "io": tr("that both sides drive (such as an encoder channel's "
                                    "index-enable)")}[r.way]))
            box.currentTextChanged.connect(lambda text, row=r: self.wiring_edited(row, text))
            put_in_cell(t, i, 4, box)
            inv = QCheckBox()
            state = integrate.pin_inverted(s.cfg, r.slave) if r.slave else None
            inv.setEnabled(state is not None)
            inv.setChecked(bool(state))
            inv.setToolTip(
                tr("Make the slave's pin the opposite of its bit (for a normally closed switch such "
                "as an E-stop). It is a property of the pin: every net it is in gets it, and "
                "the Process data page shows it in the Invert column") if state is not None else
                tr("Only a bit pin (a bool pin or a bit of a bit field) can be inverted: connect one "
                "first") if not r.slave else tr("Only a bit pin can be inverted"))
            inv.toggled.connect(lambda on, pin=r.slave: self.wiring_inverted(pin, on))
            put_in_cell(t, i, 5, inv, (6, 0, 6, 0))
        t.resizeRowsToContents()
        fit_table(t, minimum=1)
        self.show_pin_info()

    def show_pin_info(self):
        """What the selected LinuxCNC pin does, with links to LinuxCNC's documentation
        (the text is in pindocs.py; nothing is fetched)."""
        rows = self.wiring.selectionModel().selectedRows() if self.wiring_rows else []
        if not rows or rows[0].row() >= len(self.wiring_rows):
            self.wiring_info.setText(tr("Select a pin to see what it does."))
            return
        pin = self.wiring_rows[rows[0].row()].pin
        doc = pindocs.info(pin)
        if doc is None:
            self.wiring_info.setText(tr("<b>%s</b>: no documentation known (a pin of the machine's own "
                                     "component, or one LinuxCNC does not document).")
                                     % html.escape(pin))
            return
        self.wiring_info.setText(
            tr('<b>%s</b>: %s<br><a href="%s">Documentation of the pin</a> &nbsp;|&nbsp; '
            '<a href="%s">The whole %s page</a>') % (
                html.escape(pin), html.escape(doc.text), doc.pin_url, doc.page_url,
                html.escape(doc.title)))

    def wiring_edited(self, row, slave_pin):
        cfg = self.win.session.cfg
        if cfg is None or slave_pin == row.slave:
            return
        wiring.connect(cfg, row, slave_pin)
        QTimer.singleShot(0, self.win.changed)

    def wiring_inverted(self, pin, on):
        cfg = self.win.session.cfg
        if cfg is None or not pin or integrate.pin_inverted(cfg, pin) == on:
            return
        if integrate.set_pin_inverted(cfg, pin, on):
            QTimer.singleShot(0, self.win.changed)

    def pin_edited(self, pin, box):
        cfg = self.win.session.cfg
        if cfg is None:
            return
        others = box.currentText().replace(",", " ").split()
        signal = None
        ini = self.ini()
        if ini and others:
            # a signal's name stands for the pins on it in the HAL files
            try:
                g = wiring.graph(ini, cfg)
                pins, signal, dropped, conflicts = wiring.expand_signals(
                    g, integrate.slave_pins(cfg).get(pin, (None, "out"))[1], others)
            except OSError:
                pins, signal, dropped, conflicts = others, None, [], []
            if conflicts:
                QMessageBox.information(
                    self, tr("Net with another writer"),
                    tr("%s is written by %s in the machine's HAL files. A net has one writer: take that "
                    "line out there, or choose another net.") % (
                        signal or tr("The net"), ", ".join(conflicts)))
                QTimer.singleShot(0, self.win.changed)
                return
            if dropped:
                self.win.statusBar().showMessage(
                    tr("%s: %s gives way (it is a simulation)") % (signal or "signal",
                                                               ", ".join(dropped)), 10000)
            others = pins
        net = integrate.net_of(cfg, pin)
        if others == [x for x in (net or {}).get("pins", []) if x != pin]:
            return
        integrate.set_net(cfg, pin, others, signal)
        # the box sends this from its own signal: rebuild the table after it
        QTimer.singleShot(0, self.win.changed)

    def do_take_over_io(self):
        cfg = self.win.session.cfg
        for sig, pins in sorted(self.io_proposal.items()):
            own = [x for x in pins if integrate.is_own(cfg, x)]
            integrate.set_net(cfg, own[0], [x for x in pins if x != own[0]], sig)
        self.win.changed()

    def ini(self):
        p = self.win.session.ini_path
        return p if p and os.path.exists(p) else None

    def show_joints(self):
        s, ini = self.win.session, self.ini()
        self.ini_text.setText(
            tr("INI file: %s") % ini if ini else
            tr("Choose the machine's INI file to connect its joints to drives."))
        # "INI file..." either way (the user, 2026-12-17); EN casual keeps its own words
        self.ini_button.setText(tr("Other INI file or read again...") if ini and i18n.current() == "en-plain"
                                else tr("INI file..."))
        expanded = bool(ini and ini.endswith(integrate.EXPANDED))
        self.expanded_warning.setVisible(expanded)
        if expanded:
            src = integrate.expanded_source(ini)
            name = os.path.basename(src) if src else tr("the INI file")
            self.expanded_warning.setText(
                tr("%s is the file LinuxCNC writes from %s at every start. It may be out of date "
                "(joints that were removed since), and nothing can be written into it: choose "
                "%s with INI file...") % (os.path.basename(ini), name, name))
        joints = []
        if ini:
            try:
                joints = integrate.ini_joints(ini)
            except OSError:
                joints = []
        key = (ini, tuple(joints))
        if key != self.rows_for:
            for r in self.rows:
                r.setParent(None)
            self.rows = [JointRow(self, j, letter, jtype) for j, letter, jtype in joints]
            for r in self.rows:
                self.rows_box.addWidget(r)
            self.rows_for = key
        # the proposal follows the configuration (a drive renamed, a profile chosen)
        self.proposal = {}
        self.known_scales = {}
        if ini and s.cfg is not None:
            try:
                self.proposal = integrate.propose_joints(ini, s.cfg)
                files = integrate.user_hal_files(ini)
                setp = integrate.setp_values(files, ini)
                e = integrate.read_ini(ini)
                for name in integrate.drives(s.cfg):
                    v = integrate.resolve(setp.get("%s.pos-scale" % name), e)
                    try:
                        if v is not None:
                            self.known_scales[name] = float(v)
                    except ValueError:
                        pass
                # an lcec configuration's cia402 component had the scale
                for name, scale in self.proposal.values():
                    self.known_scales.setdefault(name, scale)
            except OSError:
                pass
        self.axes.hint.setText(tr("Joints from %s. Choose the drive for each; ecatsetup.hal "
                               "connects them.") % os.path.basename(ini) if ini else "")
        tested = set(self.win.tested_drives)
        is_try = bool(ini) and tryconfig.is_try(ini)
        self.try_text.setVisible(is_try)
        for r in self.rows:
            r.fill(s.cfg, tested)
            r.setEnabled(s.cfg is not None)
            r.made.setText(tryconfig.joint_status(ini, s.cfg, r.joint)
                           if is_try and s.cfg is not None else "")
        pending = {j: v for j, v in self.proposal.items()
                   if j not in {x.get("joint") for x in integrate.joints(s.cfg)}}
        self.take_over.setVisible(bool(pending))
        self.take_over_text.setVisible(bool(pending))
        self.take_over_text.setText(tr("The machine's HAL files connect ") + ", ".join(
            "joint.%d to %s" % (j, name) for j, (name, _) in sorted(pending.items())) + ".")

    def do_take_over(self):
        cfg = self.win.session.cfg
        for j, (name, scale) in sorted(self.proposal.items()):
            if j not in {x.get("joint") for x in integrate.joints(cfg)}:
                integrate.set_joint(cfg, j, name, scale)
        self.win.changed()

    def yaml_name(self):
        """Where Write puts the configuration: the INI file itself ([ETHERCAT];
        ethercat.yaml is being moved out, the user 2026-12-14)."""
        ini = self.ini()
        if ini:
            return os.path.basename(ini)
        return os.path.basename(self.win.session.path) if self.win.session.path \
            else "ethercat.ini"

    def show_plan(self):
        s, ini = self.win.session, self.ini()
        while self.files.count():
            w = self.files.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
        self.plan = None
        self.plan_errors = []
        self.export_button.setEnabled(s.cfg is not None and not self.win.busy)
        self.try_button.setEnabled(s.cfg is not None and not self.win.busy)
        self.start_button.setVisible(bool(ini))
        self.start_button.setEnabled(self.win.can_start_linuxcnc())
        if ini is None or s.cfg is None:
            self.bar_text.setText(tr("No machine chosen: the EtherCAT part on its own, a joint per CSP drive "
                                  "in bus order. Make a configuration to try... adds a LinuxCNC part "
                                  "(AXIS); Open the INI file... chooses a machine."))
            self.bar_text.setObjectName("")
            restyle(self.bar_text)
            self.apply_text.setText(tr("Choose the machine's INI file (Bus tab, Master, or the Joints "
                                       "card): the files are written in its folder. Without one, "
                                       "Export HAL files gives EtherCAT Setup's HAL files as they are "
                                       "on their own (shown here)."))
            text, errors = "", []
            if s.cfg is not None:
                # both files, as Export HAL files... gives them, with the joints in bus order
                ep = integrate.export_hal(self.view_cfg(), None)
                errors = ep.errors
                texts = {c.name: c.new for c in ep.changes}
                text = "\n".join("# ---- %s ----\n%s" % (name, texts.get(name, ""))
                                 for name in (integrate.LOAD_FILE, integrate.MAIN_FILE))
            self.code.setPlainText(text)
            self.problems.setText("\n".join("✗ " + e for e in errors))
            self.problems.setVisible(bool(errors))
            self.notes.setText("")
            self.write_button.setEnabled(False)
            self.show_button.setEnabled(False)
            self.write_button.setText(tr("Write"))
            return
        d = os.path.dirname(os.path.abspath(ini))
        try:
            self.plan = p = integrate.plan(ini, s.cfg, self.yaml_name(), s.drive_max_counts())
        except OSError as e:
            self.problems.setText(str(e))
            self.write_button.setEnabled(False)
            return
        self.apply_text.setText(
            tr("Written in the configuration folder %s. In the machine's own HAL files only what stands in "
            "for hardware is commented out (the simulation's lines, lcec's); their other lines "
            "stay and apply before the window's. Every changed file is kept as .bak.") % d)
        dest = os.path.join(d, self.yaml_name())
        # in the INI file's [ETHERCAT] (branch ini-config), the INI file's row says so
        rows = [] if integrate.in_ini(ini, self.yaml_name()) else \
            [("change" if os.path.exists(dest) else "new", self.yaml_name(), tr("the bus"))]
        rows += [(c.kind, c.name, c.what) for c in p.changes]
        for kind, name, what in rows:
            r = QWidget()
            rl = QHBoxLayout(r)
            rl.setContentsMargins(0, 0, 0, 0)
            rl.addWidget(pill(kind, {"new": "blue", "remove": "grey"}.get(kind, "amber")))
            n = label(name)
            n.setFont(mono())
            rl.addWidget(n)
            rl.addWidget(label(what, "hint"))
            rl.addStretch(1)
            self.files.addWidget(r)
        main_name = integrate.target_names(ini)["main"]
        main = next((c for c in p.changes if c.name == main_name and c.kind != "remove"), None)
        if main is None:
            path = os.path.join(d, main_name)
            text = open(path, errors="replace").read() if os.path.exists(path) else ""
        else:
            text = main.new
        self.code.setPlainText(text)
        errors = self.plan_errors = list(p.errors) + config.check(s.cfg)
        # a long error (a list of pins) is cut: the card it names has the list
        self.problems.setText("\n".join("✗ " + (e if len(e) < 240 else e[:e.find(": ", 0, 200) + 1 or 200]
                                                 + tr(" … (the list is on that card)")) for e in errors))
        self.problems.setToolTip("\n".join(errors))
        self.problems.setVisible(bool(errors))
        self.bar_text.setText(
            (ntr("✗ %d thing to settle before writing: %s", "✗ %d things to settle before writing: %s",
                 len(errors)) % (len(errors), errors[0][:120] + ("…" if len(errors[0]) > 120 else "")))
            if errors else ntr("Ready to write %d file into %s.", "Ready to write %d files into %s.",
                               len(p.changes) + 1) % (len(p.changes) + 1, d))
        self.bar_text.setObjectName("problemText" if errors else "")
        restyle(self.bar_text)
        self.notes.setText("\n".join(["\u26a0 " + w for w in p.warnings] +
                                    ["· " + n for n in p.notes]))
        self.write_button.setText(tr("Write to %s") % os.path.basename(d))
        # while LinuxCNC is watched too: the changes are made in it as well (make_live)
        self.write_button.setEnabled(not errors and not self.win.busy and
                                     (self.win.test is None or self.win.test.watching))
        self.show_button.setEnabled(True)

    def export(self):
        """ecat's HAL files, the configuration and ecatsetup-ini.txt into a
        folder (integrate.export_hal): no INI file needed or changed."""
        s = self.win.session
        if s.cfg is None:
            return
        ini = self.ini()
        start = os.path.dirname(os.path.abspath(ini)) if ini else os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, tr("Export the HAL files to"), start)
        if not d:
            return
        p = integrate.export_hal(self.view_cfg(), d)      # what the page shows
        if p.errors:
            QMessageBox.warning(self, TITLE, tr("Not exported, the configuration has errors:\n\n%s")
                                % "\n".join("- " + e for e in p.errors))
            return
        if ini and os.path.samefile(d, os.path.dirname(os.path.abspath(ini))):
            QMessageBox.warning(self, TITLE, tr("%s is the folder of the INI file: there, Write puts "
                                "the files in place and changes the INI file. Export to "
                                "another folder.") % d)
            return
        if not p.changes:
            self.win.status(tr("Nothing to change: the files in %s are up to date") % d)
            return
        if QMessageBox.question(
                self, TITLE, tr("Write these files in %s?\n\n%s\n\nEvery existing file is kept "
                "as .bak.") % (d, "\n".join("%s: %s" % (c.name, c.what) for c in p.changes)
                              + ("\n\n" + "\n".join("- " + n for n in p.notes) if p.notes else "")),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        if p.edited and QMessageBox.warning(
                self, TITLE, tr("%s in %s was changed by hand since EtherCAT Setup wrote it. "
                "Exporting replaces the change.\n\nWrite anyway?") % (", ".join(p.edited), d),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            written = integrate.apply(p, overwrite_edited=True)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, TITLE, tr("Not all was written:\n%s") % e)
            return
        self.win.status(tr("Exported %s to %s") % (", ".join(os.path.basename(x) for x in written), d))

    def changes_text(self):
        out = []
        integrate.describe(self.plan, out.append)
        return "\n".join(out)

    def show_changes(self):
        if self.plan is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("Changes - %s") % TITLE)
        dlg.resize(900, 650)
        dl = QVBoxLayout(dlg)
        text = QPlainTextEdit(self.changes_text())
        text.setReadOnly(True)
        text.setFont(mono())
        dl.addWidget(text)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(dlg.reject)
        dl.addWidget(box)
        dlg.exec_()

    def write(self):
        s, ini = self.win.session, self.ini()
        if self.plan is None or ini is None:
            return False
        if self.win.test is not None and not self.win.test.watching:
            QMessageBox.warning(self, TITLE, tr("Stop the workbench first."))
            return False
        d = os.path.dirname(os.path.abspath(ini))
        dest = os.path.join(d, self.yaml_name())
        # LinuxCNC runs with this configuration: the changes are made in its HAL too, where
        # they can be (the user, 2026-12-14: no stop, change, start to try a switch)
        live = livehal.changes(self.plan, s.cfg) if self.runs_with(ini) else None
        if live is not None and s.dirty:
            live.restart.insert(0, tr("%s: ecat reads it at its start (a bit pin's invert is "
                                   "changed at once)") % self.yaml_name())
        running = "" if live is None else (
            ntr("\n\nLinuxCNC runs with this configuration: %d change made in it now as well%s; "
                "the rest at its next start.",
                "\n\nLinuxCNC runs with this configuration: %d changes made in it now as well%s; "
                "the rest at its next start.", len(live.now)) % (
                len(live.now),
                tr(" (%d with the machine off)") % len(live.machine_off) if live.machine_off else ""))
        if QMessageBox.question(
                self, TITLE, tr("Write these files in %s?\n\n%s\n\nEvery existing file is kept as "
                ".bak.%s") % (d, write_summary(self.yaml_name(), self.plan), running),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return False
        if self.plan.warnings and QMessageBox.warning(
                self, TITLE, tr("%s\n\nWrite here anyway?") % "\n\n".join(self.plan.warnings),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return False
        in_ini = integrate.in_ini(ini, self.yaml_name())
        if self.plan.edited and in_ini and QMessageBox.warning(
                # the HAL files are read back (branch ini-config): only these lines go
                self, TITLE, tr("%s\n\nWrite anyway?") % "\n\n".join(
                    n[0].upper() + n[1:] for n in self.plan.lost),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return False
        if self.plan.edited and not in_ini and QMessageBox.warning(
                self, TITLE, tr("%s was changed by hand since EtherCAT Setup wrote it. Writing "
                "replaces the change (Show all changes shows it as removed); move it into a "
                "HAL file of the machine's own first if it is needed.\n\nWrite anyway?")
                % ", ".join(self.plan.edited),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return False
        try:
            # the plan writes the INI file, with the joints' scales
            if integrate.in_ini(ini, self.yaml_name()):
                # and the configuration in its [ETHERCAT]; the file of its own the INI
                # file named before is kept as .bak
                moved = s.yaml_to_move()
                written = integrate.apply(self.plan, overwrite_edited=True)
                if moved:
                    os.replace(moved, moved + ".bak")
                    written.append(moved + ".bak")
                s.written_by_plan(dest)
            else:
                s.save(dest, write_ini=False, beside=True)
                written = integrate.apply(self.plan, overwrite_edited=True)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, TITLE, tr("Not all was written:\n%s") % e)
            s.stamp()
            self.win.refresh(keep_page=True)
            return False
        s.stamp()
        self.win.status(tr("Wrote %s") % ", ".join(os.path.basename(x) for x in [dest] + written))
        self.rows_for = None
        if live:
            self.make_live(live)
        self.win.refresh(keep_page=True)
        return True

    def compare_running(self):
        """What of ecat's HAL files the running LinuxCNC's HAL does not have."""
        ini = self.ini()
        if ini is None:
            return
        if not self.runs_with(ini):
            QMessageBox.information(self, TITLE, tr("LinuxCNC does not run with %s.")
                                    % os.path.basename(ini))
            return
        try:
            pins = testmode.parse_pins(testmode.halcmd("-s", "show", "pin"))
            params = testmode.parse_pins(testmode.halcmd("-s", "show", "param"))
            values = {}
            for sec, key, v in integrate.read_ini(ini):
                values.setdefault((sec, key), v)
        except (testmode.TestError, OSError) as e:
            QMessageBox.warning(self, TITLE, tr("The running HAL could not be read:\n%s") % e)
            return
        out = livehal.drift(os.path.dirname(os.path.abspath(ini)), values, pins, params)
        QMessageBox.information(self, TITLE, (
            tr("The running HAL differs from EtherCAT Setup's files:\n\n%s\n\nWrite makes the files' "
            "connections and values in it; what is not in it at all comes with the next start.")
            % "\n".join("- " + x for x in out)) if out else
            tr("The running HAL has what EtherCAT Setup's two HAL files say."))

    @staticmethod
    def runs_with(ini):
        """Whether a LinuxCNC runs now with this INI file."""
        from . import rtcheck
        r = rtcheck.running_linuxcnc()
        try:
            return r is not None and os.path.samefile(r[1], ini)
        except OSError:
            return False

    def make_live(self, live):
        """Make a written plan's changes in the HAL of the LinuxCNC that runs; those that
        move an axis (a scale, the axis order) only with the machine off, after asking."""
        def on():
            try:
                return livehal.machine_on(lambda *a: testmode.halcmd(*a, check=False))
            except OSError:
                return False
        machine_on = on()
        while live.machine_off and machine_on:
            answer = QMessageBox.question(
                self, TITLE, tr("These changes move an axis, so they are made only with the machine "
                "off:\n\n%s\n\nSwitch the machine off in AXIS (F2) and press Retry; Ignore "
                "leaves them for the next start.") % "\n".join("- " + c.text for c in live.machine_off),
                QMessageBox.Retry | QMessageBox.Ignore)
            if answer != QMessageBox.Retry:
                break
            machine_on = on()
        done, failed = livehal.run(live, testmode.halcmd_lines, machine_on)
        lines = []
        if done:
            lines += [tr("Made in LinuxCNC now:")] + ["- " + c.text for c in done]
        if failed:
            lines += [""] * bool(lines) + [tr("Not made now (at the next start):")] + \
                ["- %s: %s" % (c.text, why) for c, why in failed]
        if live.restart:
            lines += [""] * bool(lines) + [tr("At the next start of LinuxCNC:")] + \
                ["- " + t for t in live.restart]
        if any(c.machine_off for c in done):
            lines += ["", tr("A scale or a joint's connection changed: home the axes again "
                          "(Home All) before moving.")]
        if lines:
            QMessageBox.information(self, TITLE, "\n".join(lines))


# -- the window

# -- the computer's timing (the real-time check)

PERIOD_CARD = N_("Servo period check")
MEASURE_CARD = N_("Thread latency")
RT_WAYS = [("attach", N_("Attached to running HAL")), ("threads", N_("Threads only (halrun, no I/O)"))]
RT_LOADS = [("as-used", N_("Current use")), ("rest", N_("Idle")), ("stress", "stress-ng"),
            ("heavy", N_("stress-ng incl. cache"))]
NO_HAL_BASELINE = N_("Baseline measured attached to running HAL: start LinuxCNC, or New baseline for "
                     "threads only.")
ROOT_TEXT = N_("Root (sudo): SMI count; rtla timerlat (threads only)")
RT_LENGTHS = [(60, N_("1 min")), (300, N_("5 min")), (900, N_("15 min")), (3600, "1 h")]


def rtflow_item(finding):
    from . import rtflow
    return rtflow.item_key(finding)


class FindingView(QFrame):
    """One finding: what was seen, why, what to do, and in Improve mode Try."""

    def __init__(self, page, f, n):
        super().__init__()
        self.setObjectName("finding")
        self.f = f
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 6, 0, 10)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.addWidget(label("%d. %s" % (n, f.title), "rowTitle"), 1)
        kind = {"runtime": tr("run-time change"), "permanent": tr("needs a restart"), "bios": tr("in the BIOS"),
                "advice": "advice", "measure": tr("measure again")}
        # plain text, not pills: they looked like buttons
        head.addWidget(label(tr("%s · gain %s") % (kind.get(f.kind, f.kind), f.gain), "hint"))
        if f.kind == "runtime" and getattr(f, "commands", None):
            head.addWidget(label(tr("no restart"), "hint"))
        self.try_button = QPushButton(tr("Try"))
        self.try_button.setToolTip(tr("Run the command(s) below as root now (sudo), and measure "
                                   "again the same way to see what it did. Undo is one press; "
                                   "no restart is needed."))
        self.try_button.clicked.connect(lambda: page.try_finding(f))
        head.addWidget(self.try_button)
        lay.addLayout(head)
        rule = getattr(f, "rule", None)

        def line(name, text):
            if text:
                lab = label("<b>%s</b> %s" % (name, html.escape(" ".join(str(text).split()))), wrap=True)
                lab.setTextFormat(Qt.RichText)
                lay.addWidget(lab)
        line(tr("Evidence:"), f.evidence)
        line(tr("Cause:"), getattr(f, "cause", None))
        line(tr("Action:"), getattr(f, "action", None))
        cmds = list(getattr(f, "commands", []) or [])
        kp = getattr(f, "kernel_param", None)
        if cmds or kp:
            code = QPlainTextEdit("\n".join(["# Try it runs, as root (no restart):"] + cmds if cmds else []) +
                                  ("\n" if cmds and kp else "") +
                                  ((tr("# optional, later, to keep it for good (a kernel parameter: needs a "
                                    "restart; not done here): %s") if f.kind == "runtime" else
                                    tr("# kernel parameter (needs a restart; not done here): %s")) % kp
                                   if kp else ""))
            code.setReadOnly(True)
            code.setFont(mono())
            code.setFixedHeight(22 * (len(cmds) + (2 if cmds else 0) + (1 if kp else 0)) + 8)
            lay.addWidget(code)
        line(tr("Risk:"), getattr(f, "risk", None))
        line(tr("Cost:"), getattr(f, "cost", None))
        line(tr("Verify:"), getattr(f, "check", None))
        undo = getattr(f, "undo", None) or "; ".join(getattr(f, "undo_commands", []) or [])
        line(tr("Undo:"), undo)
        if rule is not None:
            src = "; ".join((("<a href=\"%s\">%s</a>") % (html.escape(s["url"]), html.escape(s.get("text", "")))
                             if s.get("url") else html.escape(s.get("text", ""))) for s in f.source)
            lab = label(tr("<b>Source:</b> %s &nbsp; <b>Seen where ecat is developed:</b> %s") % (
                src, html.escape(f.seen or tr("no, from the documentation"))), "hint", wrap=True)
            lab.setTextFormat(Qt.RichText)
            lab.setOpenExternalLinks(True)
            lay.addWidget(lab)


def timing_answer(run):
    """The Computer tab's answer in words, from the latest run (None: none yet)."""
    from .rtcheck import period_text
    if run is None:
        return (tr("Not measured yet. <b>Measure</b> below runs the real-time threads for a minute "
                "and only reads: it changes nothing on this computer."))
    budgets = run.budgets()
    if not budgets:
        return tr("The last run recorded no cycles: measure again.")
    worst = min(budgets, key=lambda b: b.share_left)
    bad_frames = run.bus is not None and run.bus["wc_bad"]
    left = tr("%.0f %% of each %s cycle left in the slowest thread (%s)") % (
        100 * worst.share_left, period_text(worst.period), worst.thread)
    frames = ("" if run.bus is None else
              tr(", and EtherCAT frames came back every cycle") if not bad_frames else
              tr(", but EtherCAT frames were lost: see the findings"))
    if worst.share_left >= 0.5 and not bad_frames:
        return tr("<b>Suitable.</b> This computer keeps up with ease: %s%s.") % (left, frames)
    if worst.share_left >= 0.2 and not bad_frames:
        return (tr("<b>Suitable, with less margin.</b> %s%s. The findings below say what would give "
                "more.") % (left[0].upper() + left[1:], frames))
    return (tr("<b>Not reliable.</b> %s%s. The findings below say what to change, most to gain "
            "first.") % (left[0].upper() + left[1:], frames))


class TimingPage(QWidget):
    """The real-time check: the computer, a measurement, its budget, the
    findings and the changes, in the guided order of rtflow.Flow."""

    def __init__(self, win):
        super().__init__()
        from . import rtflow
        self.win = win
        self.flow = rtflow.Flow()
        self.worker = None
        self.cancel = None
        self.period_running = False
        self.sudo_ok = None
        self.last_result = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        lay = page_layout(content)
        self.scroller = scroll(content)
        outer.addWidget(self.scroller)

        row = QHBoxLayout()
        row.addWidget(label(tr("Real-time timing"), "bigTitle"))
        # the mode, a two-button switch beside the title; self.improve holds it
        self.improve = QCheckBox()
        self.improve.toggled.connect(self.improve_toggled)
        self.improve.hide()
        self.look_button = QPushButton(tr("Measure only"))
        self.improve_button = QPushButton(tr("Measure and change (sudo)"))
        self.look_button.setToolTip(tr("Reads and measures; changes nothing on this computer."))
        self.improve_button.setToolTip(
            tr("Also allows Try on a finding's run-time change (asks first, with the command). No restart "
            "needed; Undo takes it back, and a restart does too."))
        switch = QHBoxLayout()
        switch.setSpacing(0)
        for b in (self.look_button, self.improve_button):
            b.setCheckable(True)
            switch.addWidget(b)
        self.look_button.setChecked(True)
        self.look_button.clicked.connect(lambda: self.improve.setChecked(False))
        self.improve_button.clicked.connect(lambda: self.improve.setChecked(True))
        row.addSpacing(12)
        row.addLayout(switch)
        # what runs for a measurement (rtstate): a column per state, each adding one thing, with its
        # status or the button that starts it (the master, the workbench; never LinuxCNC, nothing stopped)
        from . import rtstate
        self.state = rtstate.State()
        sgrid = QHBoxLayout()
        sgrid.setSpacing(6)
        self.state_cells = []
        for c, (lv, head) in enumerate(rtstate.COLUMNS):
            # a framed column: its heading over its status or button, both centred
            box = QFrame()
            box.setObjectName("stateColumn")
            col = QVBoxLayout(box)
            col.setContentsMargins(10, 4, 10, 6)
            col.setSpacing(3)
            col.addWidget(label(tr(head), "fieldName"), 0, Qt.AlignHCenter)
            pill = label("")
            act = QPushButton("")
            act.setObjectName("primary")
            act.clicked.connect(lambda _=False, c=c: self.state_action(c))
            col.addWidget(pill, 0, Qt.AlignHCenter)
            col.addWidget(act, 0, Qt.AlignHCenter)
            sgrid.addWidget(box)
            self.state_cells.append((pill, act))
        row.addSpacing(24)
        row.addLayout(sgrid)
        row.addStretch(1)
        self.save_report = QPushButton(tr("Save report..."))
        self.save_report.setToolTip(tr("One file with the computer, every run, the changes and what is "
                                    "left: what was seen, done and got. Only reads."))
        self.save_report.clicked.connect(self.write_report)
        row.addWidget(self.save_report)
        lay.addLayout(row)


        # the answer first: does the servo period suit this computer. "Fast enough" is always for a
        # period, and a longer period is the plain cure for most of what makes a computer too slow, so
        # the question is asked of the period (2026-12-05, the user). With ecat running, Measure here
        # tests it beside LinuxCNC with load in steps (rtperiod); otherwise the threads' measurement
        # below answers (timing_answer).
        self.period_card = Card(
            PERIOD_CARD,
            tr("Estimated minimum period and lost cycles, measured on the master with this configuration "
            "(cyclic) or beside the running LinuxCNC. Read-only."))
        self.answer_card = self.period_card
        self.answer = label("", wrap=True)
        self.answer.setTextFormat(Qt.RichText)
        self.period_card.add(self.answer)
        # laid out as the Measure card below: a form, then the blue Measure, Stop and the progress
        pform = CompactForm()
        self.period_target = label("", "hint", wrap=True)
        self.period_target.setTextFormat(Qt.RichText)
        loads = QVBoxLayout()
        loads.setSpacing(4)
        self.period_rest = QCheckBox(tr("None (always measured)"))
        self.period_rest.setChecked(True)
        self.period_rest.setEnabled(False)
        self.period_memory = QCheckBox(tr("Memory: stress-ng on non-isolated CPUs"))
        self.period_memory.setToolTip(tr("stress-ng --stream on the CPUs that are not isolated, for one step."))
        self.period_graphics = QCheckBox(tr("Memory + graphics: stress-ng + full-screen glxgears"))
        self.period_graphics.setToolTip(
            tr("For one step a window with spinning gears (glxgears) covers the whole screen, with stress-ng "
            "beside it; it closes by itself at the end of the step or at the first lost cycle. Like a browser "
            "with moving pages, but harder. Needs the package mesa-utils."))
        for c in (self.period_rest, self.period_memory, self.period_graphics):
            c.setChecked(True)
            loads.addWidget(c)
        pform.addRow(tr("Loads"), loads)
        self.period_length = QuietCombo()
        for secs, text in ((30, "30 s"), (60, tr("1 min")), (120, tr("2 min"))):
            self.period_length.addItem(text, secs)
        self.period_length.setCurrentIndex(1)
        pform.addRow(tr("Duration per load"), self.period_length)
        self.period_card.add(pform)
        prow = QHBoxLayout()
        self.period_button = QPushButton(tr("Measure"))
        self.period_button.setObjectName("primary")
        self.period_button.setToolTip(
            tr("The load runs on the CPUs that are not isolated. It is stopped at the first lost cycle (a single "
            "one is held), so that it does not stop a machine that moves."))
        self.period_button.clicked.connect(self.measure_period)
        prow.addWidget(self.period_button)
        self.period_stop = QPushButton(tr("Stop"))
        self.period_stop.clicked.connect(self.stop)
        prow.addWidget(self.period_stop)
        # what it measures beside, right of the buttons (only while ecat runs)
        prow.addSpacing(8)
        prow.addWidget(self.period_target, 1)
        self.period_progress = label("", "hint", wrap=True)
        prow.addWidget(self.period_progress, 1)
        self.period_card.add(prow)
        # the result: what it says, a row per load, and how to read the estimates
        self.period_result = QWidget()
        rl = QVBoxLayout(self.period_result)
        rl.setContentsMargins(0, 0, 0, 0)
        self.period_verdict = label("", wrap=True)
        self.period_verdict.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rl.addWidget(self.period_verdict)
        self.period_table = table(list(rtperiod_head()) + [tr("Note")], stretch=len(rtperiod_head()))
        self.period_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.period_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.period_table.setWordWrap(False)
        rl.addWidget(self.period_table)
        self.period_notes = label("", "hint", wrap=True)
        self.period_notes.setTextInteractionFlags(Qt.TextSelectableByMouse)
        rl.addWidget(self.period_notes)
        self.period_result.hide()
        self.period_card.add(self.period_result)
        lay.addWidget(self.period_card)

        # where the work is
        self.step_card = Card(N_("Procedure"), tr("Steps advance automatically; stopping is possible at any step (change "
                              "log and undo commands kept)."))
        # every step in order, the present one marked; they only show, they are not buttons
        from . import rtflow
        strip = QHBoxLayout()
        strip.setSpacing(6)
        self.step_labels = []
        for n, name in enumerate(rtflow.STEPS):
            if n:
                strip.addWidget(label("\u203a", "hint"))
            lab = label("%d %s" % (n + 1, tr(name)), "hint")
            self.step_labels.append(lab)
            strip.addWidget(lab)
        strip.addStretch(1)
        self.step_card.add(strip)
        self.step_pill = self.step_labels[0]
        srow = QHBoxLayout()
        self.step_text = label("", wrap=True)
        srow.addWidget(self.step_text, 1)
        self.keep_button = QPushButton(tr("Keep change"))
        self.keep_button.clicked.connect(self.keep)
        srow.addWidget(self.keep_button)
        self.undo_button = QPushButton(tr("Undo change"))
        self.undo_button.clicked.connect(lambda: self.undo())
        srow.addWidget(self.undo_button)
        self.again = QPushButton(tr("New baseline"))
        self.again.setToolTip(tr("A new baseline (the change log stays)."))
        self.again.clicked.connect(self.start_again)
        srow.addWidget(self.again)
        self.step_card.add(srow)
        lay.addWidget(self.step_card)

        # measure
        self.measure_card = Card(MEASURE_CARD,
                                 tr("Start latency of each real-time thread, every cycle, with system events at "
                                 "the spikes. For a period that does not hold, a short period, or I/O other "
                                 "than ecat (Mesa, parport)."))
        form = CompactForm()
        self.way = QuietCombo()
        for key, text in RT_WAYS:
            text = tr(text)
            self.way.addItem(text, key)
        form.addRow(tr("Method"), self.way)
        # the method follows the measuring state (beside a running HAL, or the threads in halrun)
        self.way.hide()
        form.labelForField(self.way).hide()
        self.load = QuietCombo()
        for key, text in RT_LOADS:
            text = tr(text)
            self.load.addItem(text, key)
        form.addRow(tr("Load"), self.load)
        self.load_warn = label("", "warnText", wrap=True)
        self.load_warn.hide()
        self.load.currentIndexChanged.connect(self.show_load_warning)
        form.addRow("", self.load_warn)
        self.length = QuietCombo()
        for secs, text in RT_LENGTHS:
            text = tr(text)
            self.length.addItem(text, secs)
        self.length.currentIndexChanged.connect(self.show_bound)
        form.addRow(tr("Duration"), self.length)
        self.root = QCheckBox(tr(ROOT_TEXT))
        self.root.setToolTip(tr("rtla is never run beside LinuxCNC: starting and stopping it can delay the "
                             "machine's real-time threads."))
        form.addRow("", self.root)
        self.roundtrip = QCheckBox(tr("EtherCAT frame round trip"))
        self.roundtrip.setToolTip(
            tr("Beside the running HAL with ecat only. The master stamps every frame; nothing on the network "
            "card or in the kernel is switched for it, so it can run beside a machine that runs. Needs "
            "the EtherCAT master 1.8 or newer. The time on the wire needs the raw transport and a card "
            "that stamps frames (e.g. Intel igc)."))
        form.addRow("", self.roundtrip)
        self.way.currentIndexChanged.connect(
            lambda *_: self.roundtrip.setEnabled(self.worker is None and self.way.currentData() == "attach"))
        self.measure_card.add(form)
        # the statistics of a run's length: in the tooltip of Length, not in the way
        self.bound = label("", "hint", wrap=True)
        self.bound.hide()
        self.measure_card.add(self.bound)
        mrow = QHBoxLayout()
        self.measure_button = QPushButton(tr("Measure"))
        self.measure_button.setObjectName("primary")
        self.measure_button.clicked.connect(self.measure)
        mrow.addWidget(self.measure_button)
        self.stop_button = QPushButton(tr("Stop"))
        self.stop_button.clicked.connect(self.stop)
        mrow.addWidget(self.stop_button)
        # the card's hint names Start again when the way is locked to the baseline's; in Look mode the
        # step card (and its Start again) is hidden, so the card has its own
        self.again_here = QPushButton(tr("New baseline"))
        self.again_here.setToolTip(tr("A new baseline, to measure another way (the change log stays)."))
        self.again_here.clicked.connect(self.start_again)
        mrow.addWidget(self.again_here)
        self.progress = label("", "hint", wrap=True)
        mrow.addWidget(self.progress, 1)
        self.measure_card.add(mrow)
        # the latest run in a few lines, and where its findings are
        self.summary = QFrame()
        self.summary.setObjectName("summaryBox")
        sl = QVBoxLayout(self.summary)
        sl.setContentsMargins(10, 8, 10, 8)
        self.summary_text = label("", wrap=True)
        self.summary_text.setTextFormat(Qt.RichText)
        sl.addWidget(self.summary_text)
        grow = QHBoxLayout()
        self.goto_findings = QPushButton(tr("Findings"))
        self.goto_findings.clicked.connect(lambda: self.scroll_to(self.find_card))
        grow.addWidget(self.goto_findings)
        self.goto_result = QPushButton(tr("Full result"))
        self.goto_result.clicked.connect(lambda: self.scroll_to(self.result_card))
        grow.addWidget(self.goto_result)
        self.summary_todo = QPushButton(tr("Manual changes..."))
        self.summary_todo.setToolTip(tr("The lasting changes, as a list to save (the same as in Findings)."))
        self.summary_todo.clicked.connect(lambda: self.show_todo())
        grow.addWidget(self.summary_todo)
        grow.addStretch(1)
        sl.addLayout(grow)
        self.summary.hide()
        self.measure_card.add(self.summary)
        lay.addWidget(self.measure_card)

        # the result
        self.result_card = Card(N_("Latest run"), tr("Budget, spikes and counters per thread; comparison with the previous "
                                "run."))
        self.rt_plot = RoundtripPlot()
        self.rt_plot.hide()
        self.result_card.add(self.rt_plot)
        self.result = QPlainTextEdit()
        self.result.setReadOnly(True)
        self.result.setFont(mono())
        self.result.setMinimumHeight(260)
        self.result_card.add(self.result)
        lay.addWidget(self.result_card)

        # findings
        self.find_card = Card(N_("Findings"), tr("Largest gain first. Run-time changes: Try (with Measure and change). Kernel "
                              "parameters, BIOS: manual, restart required."))
        trow = QHBoxLayout()
        self.todo_button = QPushButton(tr("Manual changes (GRUB, sysctl, BIOS)..."))
        self.todo_button.setToolTip(
            tr("A list to save: kernel parameters (one new GRUB line), sysctl, a start-up service and the BIOS, "
            "from the changes kept and the findings; each with how to take it back. EtherCAT Setup itself "
            "changes nothing that lasts after a restart."))
        self.todo_button.clicked.connect(self.show_todo)
        trow.addWidget(self.todo_button)
        trow.addStretch(1)
        self.find_card.add(trow)
        self.find_box = QVBoxLayout()
        self.find_card.add(self.find_box)
        lay.addWidget(self.find_card)

        # changes
        self.change_card = Card(N_("Change log"), "")
        self.change_table = table(["Change", tr("State"), tr("Measured"), "When"], stretch=0)
        self.change_card.add(self.change_table)
        crow = QHBoxLayout()
        self.undo_selected = QPushButton(tr("Undo selected"))
        self.undo_selected.clicked.connect(self.undo_chosen)
        crow.addWidget(self.undo_selected)
        crow.addStretch(1)
        self.change_card.add(crow)
        lay.addWidget(self.change_card)

        # the computer: one line, the whole table on request
        self.inv_card = Card(N_("System inventory"))
        irow = QHBoxLayout()
        self.inv_summary = label("", wrap=True)
        irow.addWidget(self.inv_summary, 1)
        self.inv_toggle = QPushButton(tr("Show all"))
        self.inv_toggle.setCheckable(True)
        self.inv_toggle.toggled.connect(self.show_inventory)
        irow.addWidget(self.inv_toggle)
        self.read_button = QPushButton(tr("Re-read"))
        self.read_button.setToolTip(tr("Read what the computer is again (after a change made elsewhere)."))
        self.read_button.clicked.connect(self.read_computer)
        irow.addWidget(self.read_button)
        self.inv_card.add(irow)
        self.inv_table = table(["", "Value"], stretch=1)
        self.inv_card.add(self.inv_table)
        self.inv_table.hide()
        lay.addWidget(self.inv_card)
        lay.addStretch(1)
        self.finding_views = []
        self.show_bound()
        # LinuxCNC started or stopped while the page is shown: the top card follows (a look at /proc
        # every 2 s; refresh only when it changed)
        self.lcnc_seen = None
        self.lcnc_timer = QTimer(self)
        self.lcnc_timer.setInterval(2000)
        self.lcnc_timer.timeout.connect(self.watch_linuxcnc)
        self.lcnc_timer.start()
        self.show_last_period_run()
        if not self.period_result.isVisibleTo(self):
            self.show_answer(None)

    # -- showing

    def show_load_warning(self, *_):
        """With load chosen and stress-ng missing, say so before the run: the
        run would otherwise be measured at rest. Looked up again each time, so
        it goes away once stress-ng is installed."""
        import shutil
        missing = self.load.currentData() in ("stress", "heavy") and shutil.which("stress-ng") is None
        self.load_warn.setText(tr("\u26a0 stress-ng is not installed, so there is no load to measure with. "
                               "Install it (sudo apt install stress-ng) or choose another load.")
                               if missing else "")
        self.load_warn.setVisible(missing)
        return missing

    def show_bound(self, *_):
        from . import rtcheck
        secs = self.length.currentData() or 60
        self.bound.setText(
            tr("A run with no spike over a limit says there are fewer than %s per hour (95 %%); "
            "to claim fewer than one per hour, a run of %s is needed.") % (
                rtcheck.number_text(rtcheck.rate_bound(0, secs)),
                rtcheck.duration_text(rtcheck.seconds_needed(1))))
        self.length.setToolTip(tr("How long to measure. ") + self.bound.text())

    def refresh(self):
        from . import rtcheck, rtflow
        from . import rtstate
        f = self.flow
        running = self.worker is not None
        if not running:
            self.state = self.detect_state()
        st = self.state
        hal = st.hal or running
        lock = bool(f.baseline) and not running
        for w in (self.way, self.load, self.length):
            w.setEnabled(not running and not lock)
        ref = f.run(f.baseline[0]) if lock else None
        chosen = self.chosen_state(ref)
        self.show_state(st, running)
        # the method follows what runs: beside a running HAL, else the threads in halrun
        if not running:
            self.way.setCurrentIndex(max(0, self.way.findData(st.way)))
        why = None if running else rtstate.blocked(st, chosen)
        blocked = why is not None
        if blocked and lock:
            why = "%s (%s)" % (why, tr("the baseline's state; New baseline to change"))
        if lock:
            self.load.setCurrentIndex(max(0, self.load.findData(ref.load)))
            i = min(range(len(RT_LENGTHS)), key=lambda k: abs(RT_LENGTHS[k][0] - ref.seconds))
            self.length.setCurrentIndex(i)
            self.measure_card.hint.setText(
                tr(NO_HAL_BASELINE) if blocked and ref.way == "attach" and not st.hal else
                tr("Settings locked to the baseline (New baseline to change)."))
        if self.sudo_ok is None:
            self.sudo_ok = rtflow.can_sudo()
        self.root.setEnabled(bool(self.sudo_ok) and not running and not lock)
        self.root.setText(tr(ROOT_TEXT) + (tr(" (locked by baseline)") if lock and self.sudo_ok else ""))
        self.roundtrip.setEnabled(not running and self.way.currentData() == "attach")
        # the frames' times come from the userspace master only
        self.roundtrip.setVisible(not masterkind.is_kernel())
        if masterkind.is_kernel():
            self.roundtrip.setChecked(False)
        self.show_load_warning()
        if not self.sudo_ok:
            self.root.setChecked(False)
            self.root.setToolTip(tr("sudo would ask for a password, which the window cannot give: "
                                 "use ecatsetup --rt-check --rt-root in a terminal"))
        self.measure_button.setEnabled(not running and f.inventory is not None and not blocked)
        self.measure_button.setToolTip(why or "")
        self.stop_button.setEnabled(running)
        lcnc = rtcheck_running_linuxcnc()
        self.lcnc_seen = self.lcnc_state()
        # the servo period is measured from ecat's send time and lost frames: it needs + EtherCAT
        # (ecat in a running HAL); the card stays readable and says so
        ecat_runs = st.level == rtstate.CYCLE
        needs = tr("Needs + EtherCAT (ecat in a running HAL): Start the workbench above, or start "
                   "LinuxCNC with this configuration, best with a G-code program running.")
        if not ecat_runs and not running:
            self.period_target.setText("")      # the card's text and the title row say it
        elif lcnc:
            self.period_target.setText(tr("<b>%s</b> (%s), running.") % (
                html_escape(lcnc[0]), html_escape(lcnc[1])))
        else:
            self.period_target.setText(tr("halrun without LinuxCNC: less work per cycle than LinuxCNC."))
        self.period_button.setEnabled(not running and ecat_runs)
        self.period_button.setToolTip(
            tr("The load runs on the CPUs that are not isolated. It is stopped at the first lost cycle (a single "
            "one is held), so that it does not stop a machine that moves.") if ecat_runs or running else needs)
        self.period_stop.setEnabled(running and self.period_running)
        self.period_length.setEnabled(not running)
        self.period_memory.setEnabled(not running)
        self.period_graphics.setEnabled(not running)
        self.read_button.setEnabled(not running)
        on = self.improve.isChecked()
        self.look_button.setChecked(not on)
        self.improve_button.setChecked(on)
        self.look_button.setObjectName("" if on else "primary")
        self.improve_button.setObjectName("primary" if on else "")
        restyle(self.look_button)
        restyle(self.improve_button)

        # the guided steps belong to improving the computer; Look only measures
        self.step_card.setVisible(on)
        step, text = f.step()
        for n, lab in enumerate(self.step_labels):
            name = tr(rtflow.STEPS[n])
            if n == step:
                lab.setObjectName("")
                set_pill(lab, "Step %d of %d · %s" % (n + 1, len(rtflow.STEPS), name),
                         "green" if step == 5 else "blue")
            else:
                lab.setText("\u2713 %s" % name if n < step else "%d %s" % (n + 1, name))
                lab.setProperty("pill", None)
                lab.setObjectName("hint")
                restyle(lab)
            lab.setToolTip(tr("Where the check is now.") if n == step else tr("Done.") if n < step
                           else tr("Comes later; the check moves on by itself."))
        self.step_pill = self.step_labels[step]
        self.step_text.setText(text)
        ch = f.log.find(f.pending) if f.pending else None
        self.keep_button.setVisible(ch is not None)
        self.undo_button.setVisible(ch is not None)
        self.keep_button.setEnabled(ch is not None and ch.run_after is not None and not running)
        self.undo_button.setEnabled(ch is not None and not running)
        self.again.setEnabled(not running)
        self.again_here.setVisible(lock and not self.improve.isChecked())
        self.again_here.setEnabled(not running)

        inv = f.inventory
        self.inv_table.setRowCount(0)
        for fact in (inv.facts if inv else []):
            r = self.inv_table.rowCount()
            self.inv_table.insertRow(r)
            self.inv_table.setItem(r, 0, item(fact.label_text(), tip=fact.source))
            self.inv_table.setItem(r, 1, item(fact.value_text(), tip=fact.source))
        fit_table(self.inv_table)
        if inv is None:
            self.inv_summary.setText(tr("Not read yet."))
        else:
            def v(key):
                x = inv.fact(key)
                return x.value_text() if x else "?"
            parts = [v("cpu_model"), tr("kernel %s%s") % (v("kernel"), tr(", PREEMPT_RT") if inv.data.get("preempt_rt")
                                                       else tr(", not PREEMPT_RT")),
                     tr("isolated CPU %s") % v("isolated")]
            if inv.fact("threads"):
                parts.append(v("threads"))
            if inv.fact("io"):
                parts.append("I/O " + v("io"))
            self.inv_summary.setText(" · ".join(parts))

        latest = f.run(f.latest) if f.latest else None
        text = latest.text() if latest else tr("No run yet.")
        if self.last_result:
            text += "\n\n" + rtflow.comparison_text(*self.last_result)
        self.result.setPlainText(text)
        self.rt_plot.set_roundtrip(latest.roundtrip if latest else None, roundtrip_caption(latest))
        self.show_findings()
        self.show_summary(latest)
        self.show_changes()

    def scroll_to(self, card):
        """Scroll so that the card's top is at the top of the page (as far as
        the page goes)."""
        bar = self.scroller.verticalScrollBar()
        bar.setValue(min(bar.maximum(), max(0, card.y() - 12)))

    def show_summary(self, latest):
        """Under Measure: the latest run's budget per thread, the comparison
        with the run before, and how many findings there are, with the most
        to gain named."""
        from . import rtflow
        from html import escape
        from . import rtcheck
        from .rtcheck import period_text
        self.show_answer(latest)
        if latest is None:
            self.summary.hide()
            return
        lines = []
        for b in latest.budgets():
            colour = RED if b.share_left < 0.2 else AMBER if b.share_left < 0.5 else GREEN
            lines.append(tr("<b>%s</b>: <span style='color:%s'>%s</span>, %.0f µs of %s left (%.0f %%); "
                         "started at most %.1f µs late") % (
                             escape(b.thread), colour.name(), escape(b.verdict_text()), b.left_us,
                             escape(period_text(b.period)), 100 * b.share_left, b.late_us))
        if not lines:
            lines.append(tr("No cycles were recorded."))
        if latest.bus is not None:
            bad = latest.bus["wc_bad_per_s"]
            colour = RED if bad >= 1 else AMBER if latest.bus["wc_bad"] else GREEN
            lines.append(tr("<b>EtherCAT frames</b>: <span style='color:%s'>%s</span>") % (
                colour.name(), escape(rtcheck.bus_detail(latest.bus, *latest.bus_times()))))
        if self.last_result:
            lines.append(tr("Compared with the run before: <b>%s</b>") % escape(rtflow.verdict_text(self.last_result[1])))
        found, _ = self.flow.findings()
        if found:
            now = [x for x in found if x.kind == "runtime" and x.commands]
            later = len(found) - len(now)
            parts = []
            if now:
                parts.append(tr("%d can be tried now, no restart") % len(now))
            if later:
                parts.append(tr("%d need a restart, the BIOS or are advice") % later)
            lines.append(ntr("<b>%d finding</b> (%s). Most to gain: %s.",
                             "<b>%d findings</b> (%s). Most to gain: %s.", len(found)) % (
                len(found), "; ".join(parts), escape(found[0].title)))
        else:
            lines.append(tr("No finding: no rule applies to this run."))
        self.summary_text.setText(tr("<br>").join(lines))
        self.goto_findings.setVisible(bool(found))
        self.summary.show()

    def show_findings(self):
        from . import rtflow
        for v in self.finding_views:
            self.find_box.removeWidget(v)
            v.hide()
            v.setParent(None)
            v.deleteLater()
        self.finding_views = []
        f = self.flow
        pending = f.log.find(f.pending) if f.pending else None
        if pending is not None:
            v = QFrame()
            v.setObjectName("finding")
            vl = QVBoxLayout(v)
            vl.setContentsMargins(0, 6, 0, 10)
            head = QHBoxLayout()
            head.addWidget(label(tr("On trial: %s") % pending.title, "rowTitle"), 1)
            undo = QPushButton(tr("Undo"))
            undo.setToolTip("\n".join([tr("Runs as root:")] + pending.undo_commands))
            undo.clicked.connect(lambda: self.undo())
            undo.setEnabled(self.worker is None)
            head.addWidget(undo)
            keep = QPushButton(tr("Keep"))
            keep.setEnabled(pending.run_after is not None and self.worker is None)
            keep.setToolTip(tr("Measure again first, to see what it did.") if pending.run_after is None
                            else tr("Keep it in force (until the next restart)."))
            keep.clicked.connect(self.keep)
            head.addWidget(keep)
            vl.addLayout(head)
            what = (tr("Done as root: %s. Next: measure again (Measure, above), same way and load; then "
                    "Keep or Undo.") % "; ".join(pending.commands) if pending.run_after is None
                    else tr("Measured after it: %s. Next: Keep or Undo.") % rtflow.verdict_text(pending.verdict))
            vl.addWidget(label(what, wrap=True))
            v.undo_button, v.keep_button = undo, keep
            self.find_box.addWidget(v)
            self.finding_views.append(v)
            self.pending_view = v
        else:
            self.pending_view = None
        found, ctx = f.findings()
        if pending is not None:
            found = [x for x in found if not (x.id == pending.rule and rtflow_item(x) == (pending.item or ""))]
        for n, fd in enumerate(found, 1):
            v = FindingView(self, fd, n)
            v.try_button.setVisible(fd.kind == "runtime" and bool(fd.commands))
            v.try_button.setEnabled(self.improve.isChecked() and self.flow.tryable(fd) and self.worker is None)
            if not self.improve.isChecked():
                v.try_button.setToolTip(tr("Measure and change (sudo) at the top first: then this runs the command(s) "
                                        "below as root; measure again to see what it did."))
            elif not self.flow.tryable(fd):
                v.try_button.setToolTip(tr("One change at a time: keep or undo the change being tried "
                                        "first (or this one is in force already)."))
            self.find_box.addWidget(v)
            self.finding_views.append(v)
        if not found and pending is None:
            v = QFrame()
            QVBoxLayout(v).addWidget(label(tr("Inventory missing: Re-read.") if self.flow.inventory is None
                                           else tr("No findings."), "hint"))
            self.find_box.addWidget(v)
            self.finding_views.append(v)

    def show_changes(self):
        from . import rtflow
        log = self.flow.log
        t = self.change_table
        t.setRowCount(0)
        for c in log.changes:
            r = t.rowCount()
            t.insertRow(r)
            tip = "\n".join(["$ " + x for x in c.commands] + ["undo: " + x for x in c.undo_commands])
            t.setItem(r, 0, item(c.title, tip=tip))
            t.setItem(r, 1, item(rtflow.state_text(c.state) + (tr(", by hand") if c.by_hand else ""),
                                 colour=AMBER if c.in_force else GREY))
            t.setItem(r, 2, item(rtflow.verdict_text(c.verdict) or "-"))
            t.setItem(r, 3, item(time.strftime("%Y-%m-%d %H:%M", time.localtime(c.tried or 0))))
            t.item(r, 0).setData(Qt.UserRole, c.id)
        fit_table(t, 2)
        self.change_card.hint.setText(
            tr("What was already done, here or with ecatsetup --rt-check --improve; changes to try are "
            "the findings above. \"undone\" means taken back. Each change with its undo command is in "
            "%s; the undo script %s has every undo command of what is still in force, newest first "
            "(read it, then sudo sh it).") % (rtflow.changes_path(), rtflow.undo_script_path()))
        self.undo_selected.setEnabled(self.worker is None and any(c.in_force for c in log.changes))

    def show_inventory(self, on):
        self.inv_table.setVisible(on)
        self.inv_toggle.setText(tr("Hide") if on else tr("Show all"))

    # -- actions

    def read_computer(self):
        ini = self.win.session.ini_path if self.win.session.ini_path and \
            os.path.exists(self.win.session.ini_path) else None
        self.flow.take_inventory(ini)
        self.win.status(tr("Read the computer%s") % (tr(" and %s") % os.path.basename(ini) if ini else ""))
        self.refresh()

    def improve_toggled(self, on):
        if on and QMessageBox.question(
                self, TITLE, tr("Measure and change: the findings' run-time changes, one at a time, "
                "with sudo. Every change is logged with the command that takes it back, and "
                "run-time changes are gone after a restart anyway.\n\nAllow changes?")) != QMessageBox.Yes:
            self.improve.blockSignals(True)
            self.improve.setChecked(False)
            self.improve.blockSignals(False)
        self.refresh()

    def threads(self):
        f = self.flow
        th = (f.inventory.data.get("threads") if f.inventory else None) or []
        return th or [("servo-thread", 1000000)]

    def detect_state(self):
        """What runs (rtstate.State), from this window's view of the bus owner."""
        from . import rtstate
        lc = rtcheck_running_linuxcnc()
        pid, _ = self.win.processes()
        log = getattr(self.win, "master_log", None)
        return rtstate.detect(
            workbench=self.win.owner == busowner.WORKBENCH,
            free_master=(log.pid if log else None) or pid or 0, linuxcnc=lc[0] if lc else "")

    def chosen_state(self, ref=None):
        """The level to measure: the baseline's (ref), else what runs."""
        from . import rtstate
        have = self.state.level
        if ref is not None:
            locked = getattr(ref, "state", None)
            if locked is None:      # a baseline from before the states: its method only
                if ref.way == self.state.way:
                    return have
                return rtstate.CYCLE if ref.way == "attach" else rtstate.NIC
            return locked
        return have

    def workbench_block(self):
        """None when the workbench can start from here, else why not."""
        if self.win.session.cfg is None:
            return tr("no configuration")
        if self.win.test is not None:
            return tr("a test runs")
        return busowner.why_not("workbench", self.win.owner)

    def show_state(self, st, running):
        from . import rtstate
        for (pill, act), cell in zip(self.state_cells, rtstate.cells(st, self.workbench_block())):
            button = cell.kind == "button"
            pill.setVisible(not button)
            act.setVisible(button)
            if button:
                act.setText(cell.text)
                act.setToolTip(cell.tip)
                act.setEnabled(cell.enabled and not running)
                act.setProperty("action", cell.action)
            else:
                set_pill(pill, ("\u2713 " if cell.kind == "ok" else "") + cell.text,
                         {"ok": "green", "warn": "amber"}.get(cell.kind, "grey"))
                pill.setToolTip(cell.tip)

    def state_action(self, column):
        """A column's button: start what the state lacks (never LinuxCNC)."""
        act = self.state_cells[column][1].property("action")
        if act == "start-master":
            self.win.offer_master_start(force=True)
        elif act == "start-workbench":
            self.win.start_test(stay=True)
        self.refresh()

    def measure(self):
        import threading
        from . import rtcheck
        if self.worker is not None or self.flow.inventory is None:
            return
        if self.show_load_warning():
            return
        way, load, secs = self.way.currentData(), self.load.currentData(), self.length.currentData()
        root = self.root.isChecked() and self.root.isEnabled()
        rt = self.roundtrip.isChecked() and self.roundtrip.isEnabled()
        inv = self.flow.inventory
        threads = self.threads()
        self.cancel = threading.Event()
        cancel = self.cancel

        level = self.state.level

        def work(progress):
            if way == "attach":
                r = rtcheck.measure_attach(secs, load, inv, progress, root, cancel, rt)
            else:
                r = rtcheck.measure_threads(threads, secs, load, inv, progress, root, cancel)
            r.state = level
            return r
        self.worker = Worker(work, self)
        self.worker.progress.connect(self.progress.setText)
        self.worker.done.connect(self.measured)
        self.worker.failed.connect(self.measure_failed)
        self.progress.setText(tr("Starting..."))
        self.worker.start()
        self.refresh()

    def stop(self):
        if self.cancel is not None:
            self.cancel.set()
            (self.period_progress if self.period_running else self.progress).setText(tr("Stopping..."))

    def measure_period(self):
        """The servo period for this computer (rtperiod), beside the running LinuxCNC."""
        import threading
        from . import rtperiod
        if self.worker is not None:
            return
        secs = self.period_length.currentData()
        steps = ("rest",) + (("memory",) if self.period_memory.isChecked() else ()) + (
            ("graphics",) if self.period_graphics.isChecked() else ())
        self.cancel = threading.Event()
        cancel = self.cancel

        def work(progress):
            return rtperiod.measure(secs, progress, cancel, steps=steps)
        self.period_running = True
        self.worker = Worker(work, self)
        self.worker.progress.connect(self.period_progress.setText)
        self.worker.done.connect(self.period_measured)
        self.worker.failed.connect(self.period_failed)
        self.period_progress.setText(tr("Starting..."))
        self.worker.start()
        self.refresh()

    def period_measured(self, run):
        from . import rtperiod
        self.worker = None
        self.period_running = False
        self.period_progress.setText(tr("Done."))
        self.show_period_run(run)
        try:
            saved = tr("Saved in ") + rtperiod.save(run).replace(".json", ".txt")
        except OSError as e:
            saved = tr("Not saved: %s") % e
        self.period_notes.setText(self.period_notes.text() + "\n" + saved)
        self.period_result.show()
        self.refresh()

    @staticmethod
    def lcnc_state():
        from . import rtcheck
        return rtcheck.running_linuxcnc(), rtcheck.rtapi_app_running()

    def watch_linuxcnc(self):
        if self.isVisible() and self.worker is None and self.lcnc_state() != self.lcnc_seen:
            self.refresh()

    def show_answer(self, latest=None):
        """The top card's line from the threads' measurement, when there is no period test to show."""
        if self.period_result.isVisibleTo(self):
            self.answer.hide()
            return
        self.answer.setText((tr("From the threads' measurement (<i>%s</i>, below): ") % tr(MEASURE_CARD)
                             + timing_answer(latest)) if latest is not None else
                            tr("Not measured yet. With LinuxCNC and ecat running, <b>Measure</b> here tests the "
                            "servo period; <b>Measure</b> under <i>%s</i> times the threads, also without "
                            "LinuxCNC or with other I/O. Both only read: they change nothing on this "
                            "computer.") % tr(MEASURE_CARD))
        self.answer.show()

    def show_period_run(self, run, saved_at=None):
        """A run in the card: its verdict, a row per load (lost cycles red, none green), the notes."""
        from . import rtperiod
        if not any(s.seconds for s in run.steps):
            self.period_verdict.setText(tr("Nothing measured."))
            self.period_table.setRowCount(0)
            self.period_table.hide()
            self.period_notes.setText("\n".join(run.notes_lines()[1:]))
            return
        self.period_verdict.setText("\n".join(run.verdict_lines()))
        t = self.period_table
        rows = run.rows()
        t.setRowCount(len(rows))
        for r, (row, cells) in enumerate(zip(rows, run.table_cells())):
            for c, text in enumerate(cells + [row["note"]]):
                colour = None
                if c == 1:
                    colour = {"lost": RED, "holds": GREEN}.get(row["verdict"], GREY)
                t.setItem(r, c, item(text, colour=colour,
                                     tip=tr(rtperiod.STEP_TEXT[row["name"]]) if c == 0 else (row["note"] or None)))
        t.resizeRowsToContents()
        self.fit_period_table()
        t.show()
        notes = run.notes_lines()
        if saved_at:
            notes.append(tr("Measured %s at %.0f \u00b5s.") % (saved_at, run.period_us))
        self.period_notes.setText("\n".join(notes))
        self.period_result.show()
        self.answer.hide()

    def fit_period_table(self):
        """The period table as tall as its rows. Again when the page is shown:
        made before it, the header had its unstyled height (25 instead of 30)
        and the last row was cut until something filled the table again."""
        t = self.period_table
        t.setFixedHeight(max(t.horizontalHeader().height(), t.horizontalHeader().sizeHint().height())
                         + sum(t.rowHeight(r) for r in range(t.rowCount())) + 2 * t.frameWidth())

    def showEvent(self, event):
        super().showEvent(event)
        if self.period_table.rowCount():
            self.fit_period_table()

    def show_last_period_run(self):
        """The latest saved period test, so that the answer stays after the window is closed."""
        from . import rtperiod
        last = rtperiod.latest()
        if last is not None:
            run, when = last
            self.show_period_run(run, saved_at=when)

    def period_failed(self, text):
        self.worker = None
        self.period_running = False
        self.period_progress.setText(text)
        self.refresh()

    def measured(self, run):
        self.worker = None
        self.last_result = self.flow.add_run(run)
        self.progress.setText(tr("Done: %s") % os.path.basename(self.flow.latest))
        self.win.status(tr("Measured; the run is saved in %s") % self.flow.latest)
        self.refresh()

    def measure_failed(self, text):
        self.worker = None
        self.progress.setText(text)
        self.refresh()

    def try_finding(self, fd):
        from . import rtflow
        f = self.flow
        if QMessageBox.question(
                self, TITLE, tr("Try \"%s\"?\n\nThis runs as root now:\n  %s\n\nNo restart is needed. "
                "Undo it takes it back at once (it runs: %s), and a restart takes it back too.\n\nThen "
                "measure again the same way to see what it did.") % (
                    fd.title, "\n  ".join(fd.commands), "; ".join(fd.undo_commands))) != QMessageBox.Yes:
            return
        try:
            ch = rtflow.try_change(f.log, fd, f.reference)
        except rtflow.SudoError as e:
            if not e.needs_password:
                QMessageBox.warning(self, TITLE, tr("The change could not be made: %s\n\nNothing was "
                                    "changed (what went before it was undone).") % e)
                return
            text = "\n".join(rtflow.shell_line(c) for c in fd.commands)
            box = QMessageBox(self)
            box.setWindowTitle(TITLE)
            box.setText(tr("sudo needs a password, which the window cannot give. Run this in a "
                        "terminal, then press \"I ran it\":"))
            box.setDetailedText(text)
            box.setInformativeText(text)
            ran = box.addButton(tr("I ran it"), QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.exec_()
            if box.clickedButton() is not ran:
                return
            ch = rtflow.record_by_hand(f.log, fd, f.reference)
        f.tried(ch)
        self.last_result = None
        self.win.status(tr("Tried: %s. Measure again the same way.") % ch.title)
        self.refresh()

    def keep(self):
        self.flow.keep()
        self.last_result = None
        self.refresh()

    def undo(self, change=None):
        from . import rtflow
        f = self.flow
        pending = change is None
        ch = f.log.find(f.pending) if pending else change
        if ch is None:
            return
        try:
            if pending:
                f.undo()
            else:
                rtflow.undo_change(f.log, ch)
        except rtflow.SudoError as e:
            if not e.needs_password:
                QMessageBox.warning(self, TITLE, tr("Undo failed: %s") % e)
                return
            text = "\n".join(rtflow.shell_line(c) for c in ch.undo_commands)
            if QMessageBox.question(self, TITLE, tr("sudo needs a password. Run this in a terminal, then "
                                    "press Yes:\n\n%s") % text) != QMessageBox.Yes:
                return
            if pending:
                f.undo(by_hand=True)
            else:
                rtflow.undo_change(f.log, ch, by_hand=True)
        self.flow.refresh_inventory()
        self.last_result = None
        self.refresh()

    def undo_chosen(self):
        r = self.change_table.currentRow()
        if r < 0:
            return
        ch = self.flow.log.find(self.change_table.item(r, 0).data(Qt.UserRole))
        if ch is None or not ch.in_force:
            return
        self.undo(None if ch.id == self.flow.pending else ch)

    def start_again(self):
        self.flow.reset()
        self.last_result = None
        self.refresh()

    def show_todo(self):
        from . import rttodo
        try:
            text = rttodo.text(self.flow)
        except Exception as e:      # a list that cannot be made must not end the window
            QMessageBox.warning(self, TITLE, tr("The list could not be made: %s: %s\n\nPlease tell the "
                                "developers, with Save report.") % (type(e).__name__, e))
            return
        TodoDialog(self, text).exec_()

    def write_report(self):
        from . import rtflow
        path, _ = QFileDialog.getSaveFileName(self, tr("Save report - %s") % TITLE,
                                              os.path.join(os.path.expanduser("~"), rtflow.default_report_name()),
                                              tr("Report (*.md);;All files (*)"))
        if not path:
            return
        with open(path, "w") as fh:
            with i18n.english():
                fh.write(rtflow.report(self.flow))
        self.win.status(tr("Wrote %s; look it through before sending it") % path)


class IntoIniDialog(QDialog):
    """The offer to move ethercat.yaml into the INI file (MainWindow.offer_into_ini)."""


class TodoDialog(QDialog):
    """The real-time check's lasting changes for the user to make
    (rttodo.text): shown, copied or saved."""

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setWindowTitle(tr("To do by hand - %s") % TITLE)
        self.resize(900, 700)
        lay = QVBoxLayout(self)
        lay.addWidget(label(tr("EtherCAT Setup changes nothing that lasts after a restart. These are the changes "
                            "in the forms that do last, to make by hand one group at a time, measuring again "
                            "after each. Save the list or copy it."), "hint", wrap=True))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(mono())
        self.text.setPlainText(text)
        lay.addWidget(self.text, 1)
        row = QHBoxLayout()
        self.save_button = QPushButton(tr("Save..."))
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(lambda _checked=False: self.save())
        row.addWidget(self.save_button)
        copy = QPushButton(tr("Copy"))
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.text.toPlainText()))
        row.addWidget(copy)
        row.addStretch(1)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.saved = None

    def save(self, path=None):
        from . import rttodo
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, tr("Save the list - %s") % TITLE,
                                                  os.path.join(os.path.expanduser("~"), rttodo.default_name()),
                                                  tr("Markdown (*.md);;Text (*.txt);;All files (*)"))
        if not path:
            return
        with open(path, "w") as fh:
            fh.write(self.text.toPlainText() + "\n")
        self.saved = path
        self.parent().win.status(tr("Wrote %s") % path)


def next_step(win):
    """(what to do next, button text, MainWindow.go target) from where things
    stand: the master, the bus, the file, the INI file, LinuxCNC's files."""
    s = win.session
    win.update_owner(refresh=False)
    if win.owner == busowner.WORKBENCH:
        return (tr("The workbench runs: the slaves' outputs and drives under Bus, Run."), tr("Run"), "test")
    if win.owner == busowner.WATCHING:
        return (tr("LinuxCNC watched: its pins and the bus under Bus, Run."), tr("Run"), "live")
    if not s.bus and s.cfg is None:
        if win.owner == busowner.NONE:
            return (tr("No master runs. Next: the idle master, then the bus."),
                    tr("Start the master..."), "master")
        return (tr("Next: the slaves on the bus, what they can do, and a proposal for each."),
                tr("Read the bus"), "scan")
    if s.cfg is None:
        return (tr("Next: the machine's INI file, or a configuration from the bus's proposals "
                "(Update the file from the bus)."), tr("Open the INI file..."), "open")
    errors, problems, _notes = s.check()
    if errors or problems:
        n = len(errors + problems)
        return (ntr("%d error in the configuration, listed on the Bus tab.",
                    "%d errors in the configuration, listed on the Bus tab.", n) % n,
                tr("Bus"), "bus")
    if not s.ini_path:
        return (tr("Next: a configuration to try the bus in, or the machine's INI file."),
                tr("Make a configuration to try..."), "tryconfig")
    if s.dirty and s.path and not win.machine_ini():
        return (tr("Changes not saved."), tr("Save"), "save")
    stale = win.linuxcnc_stale()
    if stale:
        return (tr("Not written into LinuxCNC.") + " " + stale, tr("LinuxCNC"), "write")
    if win.owner == busowner.LINUXCNC:
        return (tr("LinuxCNC runs with this configuration; watching it shows its pins."),
                tr("Watch LinuxCNC"), "watch")
    if win.lcnc_started is not None:
        return (tr("LinuxCNC is starting; watched once ecat is loaded."), "", None)
    if tryconfig.is_try(s.ini_path):
        return (tr("Everything written. Next: LinuxCNC (homing, then each axis jogged a little), "
                "or the drives on the workbench first."), tr("Start LinuxCNC"), "startlcnc")
    return (tr("Everything written. Next: LinuxCNC, or the slaves on the workbench first."),
            tr("Start LinuxCNC"), "startlcnc")


# the way to a running machine, as the Start page shows it
PATH = [("bus", N_("Bus"), N_("the slaves, what they can do, a proposal for each")),
        ("ini", N_("Machine"), N_("its INI file: the files are written into its folder")),
        ("joints", N_("Joints"), N_("the drive that moves each joint, and its counts per unit")),
        ("connect", N_("Other connections"), N_("limit and home switches, e-stop, spindle: a slave pin for each")),
        ("write", N_("Writing"), N_("the bus into the INI file, two HAL files beside it")),
        ("try", N_("Trial"), N_("on the workbench (Bus, Run), then in LinuxCNC"))]
PATH_TITLES = {k: title for k, title, _ in PATH}

# the Start page's three stages: (key, card title, the PATH steps in it, its buttons as
# (go target, text)); every button is there all the time, enabled when it can be used
STAGES = [("bus", N_("Bus"), ("bus",),
           [("master", N_("Start the master...")), ("scan", N_("Read the bus")), ("test", N_("Workbench"))]),
          ("config", N_("Configuration"), ("ini", "joints", "connect"),
           [("tryconfig", N_("Make a configuration to try...")), ("ini", N_("Open the INI file...")),
            ("hal", N_("Joints and pins"))]),
          ("linuxcnc", N_("LinuxCNC"), ("write", "try"),
           [("write", N_("Write...")), ("startlcnc", N_("Start LinuxCNC")), ("watch", N_("Watch LinuxCNC"))])]


def stage_step(win, key):
    """The PATH step a stage's guide link opens: the first not done in it."""
    steps = path_steps(win)
    keys = next(k for s, _, k, _ in STAGES if s == key)
    return next((k for k in keys if steps[k] != "done"), keys[-1])


def stage_texts(win):
    """{stage: a line or two on where it stands}."""
    s = win.session
    ini = s.ini_path if s.ini_path and os.path.exists(s.ini_path) else None
    if s.bus:
        bus = ntr("%d slave read.", "%d slaves read.", len(s.bus)) % len(s.bus)
    elif win.owner == busowner.NONE:
        bus = tr("No master runs.")
    else:
        bus = tr("Not read yet.")
    if s.cfg is not None:
        errors, problems, _ = s.check()
        if errors or problems:
            n = len(errors + problems)
            bus += " " + ntr("The configuration has %d error (Bus tab).",
                             "The configuration has %d errors (Bus tab).", n) % n
    if ini is None and s.path and iniconfig.is_ini(s.path):
        conf = tr("%s: the bus alone, without a LinuxCNC machine.") % os.path.basename(s.path)
    if ini is None:
        conf = conf if s.path and iniconfig.is_ini(s.path) else tr("No machine chosen.")
        lcnc = tr("The machine first.")
    else:
        conf = os.path.basename(ini) + (" " + tr("(made to try the bus in)") if tryconfig.is_try(ini) else "")
        if s.cfg is not None:
            free, empty = joints_left(win, ini)
            if free and empty:
                conf += ". " + (tr("drives without a joint: %s") % ", ".join(free)).capitalize() + "."
            else:
                conf += ". " + tr("Joints connected.")
        stale = win.linuxcnc_stale()
        if win.owner == busowner.LINUXCNC:
            lcnc = tr("LinuxCNC runs") + (" " + tr("with this configuration.") if win.lcnc_started else ".")
            if stale:
                lcnc += " " + tr("Not all is written.")
        elif win.lcnc_started is not None:
            lcnc = tr("LinuxCNC is starting.")
        elif stale:
            lcnc = tr("Not written yet.")
        elif s.cfg is None:
            lcnc = tr("No configuration open.")
        else:
            lcnc = tr("Written: ready to start.")
    return {"bus": bus, "config": conf, "linuxcnc": lcnc}


def stage_button(win, target):
    """(text, enabled, shown) of a stage card's button."""
    s = win.session
    ini = s.ini_path if s.ini_path and os.path.exists(s.ini_path) else None
    if target == "master":
        return (tr("Start the master..."), True, win.owner == busowner.NONE and not s.bus)
    if target == "scan":
        return (tr("Read the bus again") if s.bus else tr("Read the bus"),
                win.owner != busowner.NONE, not (win.owner == busowner.NONE and not s.bus))
    if target == "test":
        return (tr("Workbench"), bool(s.bus) or s.cfg is not None, True)
    if target == "tryconfig":
        return (tr("Make a configuration to try..."), s.cfg is not None, True)
    if target == "ini":
        return (tr("Another INI file...") if ini else tr("Open the INI file..."), True, True)
    if target == "hal":
        return (tr("Joints and pins"), ini is not None and s.cfg is not None, True)
    if target == "write":
        return (tr("Write..."), ini is not None and win.linuxcnc_stale() is not None, True)
    if target == "startlcnc":
        return (tr("Start LinuxCNC"), win.can_start_linuxcnc(),
                win.owner != busowner.LINUXCNC and win.lcnc_started is None)
    if target == "watch":
        watching = win.test is not None and win.test.watching
        return (tr("Watch LinuxCNC"), not watching,
                win.owner == busowner.LINUXCNC or win.lcnc_started is not None)
    return ("", False, False)

_wiring_cache = {}


def wiring_left(win, ini):
    """How many of LinuxCNC's inputs and outputs are still simulated or open
    (Common LinuxCNC pins), or None when it cannot be said. Kept per INI file and
    configuration: the guide asks at every refresh."""
    from . import wiring
    s = win.session
    try:
        key = (ini, os.path.getmtime(ini), s.dumps())
    except OSError:
        return None
    if key not in _wiring_cache:
        try:
            left = sum(1 for r in wiring.rows(ini, s.cfg) if r.todo)
        except Exception:       # a HAL file it cannot read: the LinuxCNC page says why
            left = None
        _wiring_cache.clear()
        _wiring_cache[key] = left
    return _wiring_cache[key]


def joints_left(win, ini):
    """(drives not connected to a joint, joints without a drive) of the
    configuration and the INI file; ([], []) when there is nothing to do."""
    from . import integrate
    s = win.session
    drives = sorted(integrate.drives(s.cfg))
    used = {j.get("joint"): j.get("slave") for j in integrate.joints(s.cfg)}
    try:
        joints = [j for j, _l, _t in integrate.ini_joints(ini)] if ini else []
    except OSError:
        joints = []
    free = [d for d in drives if d not in used.values()]
    empty = [j for j in joints if j not in used]
    return free, empty

# the tasks shown on the Start page at once; the others behind More tasks
FIRST_TASKS = (N_("Bus trial in LinuxCNC"), N_("New machine from a sim configuration"),
               N_("Conversion from lcec"))


def path_steps(win):
    """{key: "done" | "now" | "later"} for PATH: done as far as things stand,
    the first that is not done is now."""
    s = win.session
    ini = s.ini_path if s.ini_path and os.path.exists(s.ini_path) else None
    done = {"bus": bool(s.bus) or s.path is not None, "ini": ini is not None}
    has = ini is not None and s.cfg is not None
    if has:
        free, empty = joints_left(win, ini)
        # every drive has its joint, or every joint its drive (more drives than joints:
        # a spindle in CSP; more joints than drives: steppers beside them)
        done["joints"] = not free or not empty
    else:
        done["joints"] = False
    done["connect"] = has and wiring_left(win, ini) == 0
    written = bool(ini and s.cfg is not None and os.path.exists(
        os.path.join(os.path.dirname(os.path.abspath(ini)), win.hal_page.yaml_name())))
    done["write"] = written and win.linuxcnc_stale() is None
    # written: what is left to connect was the user's choice (a simulated pin kept)
    if done["write"]:
        done["joints"] = done["connect"] = True
    done["try"] = False
    out, now = {}, False
    for key, _, _ in PATH:
        if done[key]:
            out[key] = "done"
        elif not now:
            out[key], now = "now", True
        else:
            out[key] = "later"
    return out


def guide_step(win, key):
    """The guide's text for a step and its one action: (text, (button, go
    target) or None)."""
    from . import integrate
    s = win.session
    ini = s.ini_path if s.ini_path and os.path.exists(s.ini_path) else None
    if key == "bus":
        if not s.bus and win.owner == busowner.NONE:
            return (tr("No master runs. Start it: then the bus can be read."),
                    (tr("Start the master..."), "master"))
        if not s.bus:
            return (tr("Read the bus: the program finds the slaves and proposes a configuration for "
                    "each."), (tr("Read the bus"), "scan"))
        if s.cfg is None:
            return (tr("%d slaves read. Take them into a configuration.") % len(s.bus),
                    (tr("Update the file from the bus"), "update"))
        return (tr("%d slaves read, each with a proposal. A slave's page (Bus, choose it in the "
                "list) says what it is and whether something is left.") % len(s.bus), None)
    if key == "ini":
        if ini is None and s.cfg is not None:
            return (tr("Make a configuration to try the bus in: AXIS, an axis per drive, the "
                    "scales guessed, to jog and put right. Or choose the INI file of the "
                    "machine's own configuration (Joints card), a copy of it."),
                    (tr("Make a configuration to try..."), "tryconfig"))
        if ini is None:
            return (tr("Choose the INI file of the LinuxCNC configuration to run the machine: its "
                    "joints are read from it, and the files are written into its folder. Work "
                    "on a copy of it."), (tr("Open the INI file..."), "ini"))
        return (tr("The machine: %s.") % ini, (tr("Another INI file..."), "ini"))
    if key == "joints":
        if ini is None or s.cfg is None:
            return (tr("Choose the machine first (step 2)."), None)
        free, empty = joints_left(win, ini)
        drives = integrate.drives(s.cfg)
        if not drives:
            return (tr("No drive here runs in CSP, the mode a joint needs: nothing to connect."), None)
        if not free or not empty:
            return (tr("Every drive has its joint. Check the counts per unit: Calculate... works "
                       "them out from the screw.") if not free else
                    tr("Every joint has its drive. Check the counts per unit: Calculate... works "
                       "them out from the screw."), None)
        return (tr("On the Joints card, choose the drive for each joint, and its counts per unit "
                "(Calculate... works them out from the screw). Not connected yet: %s.")
                % ", ".join(free), None)
    if key == "connect":
        if ini is None or s.cfg is None:
            return (tr("Choose the machine first (step 2)."), None)
        left = wiring_left(win, ini)
        if left is None:
            return (tr("The HAL files could not be read: the LinuxCNC tab says why."), None)
        if left == 0:
            return (tr("Everything LinuxCNC needs from the machine is connected."), None)
        return (casual_keeps("Common LinuxCNC pins has %d that the simulation still drives or that "
                             "nothing drives: limit and home switches, e-stop, spindle. Choose the slave "
                             "pin for each the machine has; the rest stay as they are.",
                             "Still to connect lists %d of LinuxCNC's inputs and outputs that the simulation "
                             "still drives or that nothing drives: limit and home switches, e-stop, spindle. "
                             "Choose the slave pin for each the machine has; the rest stay as they are.")
                % left, None)
    if key == "write":
        if ini is None or s.cfg is None:
            return (tr("Choose the machine first (step 2)."), None)
        errors, problems, _ = s.check()
        n = len(errors) + len(problems)
        if n:
            return (ntr("The file has %d error: it goes first. The slave marked red in the list "
                        "says what.", "The file has %d errors: they go first. The slaves marked red "
                        "in the list say what.", n) % n, (tr("Show them"), "bus"))
        stale = win.linuxcnc_stale()
        if stale:
            return (tr("Write the files into the machine's folder: %s") % stale,
                    (tr("Write into LinuxCNC..."), "write"))
        return (tr("Written: LinuxCNC's folder has what the configuration gives."), None)
    if key == "try" and ini and tryconfig.is_try(ini):
        return (tr("Start LinuxCNC: home (nothing moves) and jog each axis a little. Is it the "
                "right axis, the right way, the right distance? Closing AXIS gives the bus back "
                "for the workbench."), (tr("Start LinuxCNC"), "startlcnc"))
    if key == "try" and ini:
        return (tr("Try each slave on the workbench first (Bus, Run) if it has never run: an "
                "output, an input, a drive's first move with someone at the machine. Then start "
                "LinuxCNC: nothing moves until the machine is switched on in its GUI, and "
                "closing the GUI gives the bus back."), (tr("Start LinuxCNC"), "startlcnc"))
    if key == "try":
        return (tr("Start the workbench and try each slave: an output, an input, a drive's first "
                "move (with someone at the machine). Then start LinuxCNC."), (tr("To the workbench"), "test"))
    return ("", None)


class GuideBar(QFrame):
    """The guide under the tabs: one step of the way to a running machine at a
    time (PATH), what to do in it, its one action, Back and Next. Each step
    shows the page where it is done."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("guide")
        self.key = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 10, 24, 10)
        lay.setSpacing(12)
        self.number = pill("", "blue")
        lay.addWidget(self.number, 0, Qt.AlignTop)
        self.title = label("", "guideTitle")
        self.title.setStyleSheet("font-weight: 700;")
        lay.addWidget(self.title, 0, Qt.AlignTop)
        self.text = label("", wrap=True)
        lay.addWidget(self.text, 1)
        self.action = QPushButton()
        self.action.setObjectName("primary")
        self.action.clicked.connect(lambda: win.go(self.action.property("target")))
        lay.addWidget(self.action, 0, Qt.AlignTop)
        self.back = QPushButton()
        self.back.clicked.connect(lambda: self.step(-1))
        lay.addWidget(self.back, 0, Qt.AlignTop)
        self.next = QPushButton()
        self.next.clicked.connect(lambda: self.step(1))
        lay.addWidget(self.next, 0, Qt.AlignTop)
        self.close_button = close = QToolButton()
        close.setText("✕")
        close.setAutoRaise(True)
        close.clicked.connect(win.close_guide)
        lay.addWidget(close, 0, Qt.AlignTop)
        self.retranslate()
        self.hide()

    def retranslate(self):
        """The bar's fixed texts in the current language (the step's own at show_step)."""
        self.back.setText("◂ " + tr("Back"))
        self.next.setText(tr("Next") + " ▸")
        self.close_button.setToolTip(tr("Close the guide (Start, or the step in the header, opens it again)"))
        self.show_step()

    def step(self, d):
        keys = [k for k, _, _ in PATH]
        i = keys.index(self.key) + d
        if 0 <= i < len(keys):
            self.win.open_guide(keys[i])

    def show_step(self):
        if self.key is None:
            return
        keys = [k for k, _, _ in PATH]
        i = keys.index(self.key)
        status = path_steps(self.win)[self.key]
        set_pill(self.number, tr("✓ %d of %d") % (i + 1, len(keys)) if status == "done" else
                 tr("Step %d of %d") % (i + 1, len(keys)), "green" if status == "done" else "blue")
        self.title.setText(tr(PATH_TITLES[self.key]))
        text, todo = guide_step(self.win, self.key)
        self.text.setText(text)
        self.action.setVisible(todo is not None)
        if todo is not None:
            self.action.setText(todo[0])
            self.action.setProperty("target", todo[1])
            self.action.setEnabled(not self.win.busy)
        self.back.setEnabled(i > 0)
        self.next.setEnabled(i < len(keys) - 1)


class StartPage(QWidget):
    """Where to begin: the way to a running machine with the next step, then the
    tasks, each with its steps and where to do them."""

    def __init__(self, win):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        lay = page_layout(content)
        outer.addWidget(scroll(content))
        lay.addWidget(label(tr("Start"), "bigTitle"))
        self.state = label("", "hint", wrap=True)
        lay.addWidget(self.state)
        # the way to a running machine in three stages (STAGES), each a card with its
        # buttons always there; the button of the next step is the blue one (the user,
        # 2026-12-14: the way from the bus to LinuxCNC easy to see and to reach)
        head = QHBoxLayout()
        head.addWidget(label(tr("Commissioning").upper(), "cardTitle"))
        head.addStretch(1)
        self.guide_button = QPushButton(tr("Step-by-step guide"))
        self.guide_button.setToolTip(tr("A bar under the tabs leads through the steps: what to do "
                                     "in each, its button, Back and Next"))
        self.guide_button.clicked.connect(lambda: win.open_guide())
        head.addWidget(self.guide_button)
        lay.addLayout(head)
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.stages = {}
        self.stage_buttons = {}         # go target: its button on a stage card
        for n, (key, title, _steps, buttons) in enumerate(STAGES, 1):
            if n > 1:
                arrow = label("→", "hint")
                cards.addWidget(arrow, 0, Qt.AlignVCenter)
            card = Card(title, topic="stage")
            num = pill(str(n), "grey")
            num.setFixedWidth(26)
            num.setAlignment(Qt.AlignCenter)
            card.head.insertWidget(0, num)
            state = label("", wrap=True)
            card.add(state)
            for target, text in buttons:
                b = QPushButton(tr(text))
                b.clicked.connect(lambda _=False, t=target: win.go(t))
                card.add(b)
                self.stage_buttons[target] = b
            card.lay.addStretch(1)
            more = QPushButton(tr("Guide") + " ▸")
            more.setObjectName("link")
            more.setFlat(True)
            more.setToolTip(tr("The guide at this stage, and the page where it is done"))
            more.clicked.connect(lambda _=False, k=key: win.open_guide(stage_step(win, k)))
            card.add(more)
            cards.addWidget(card, 1)
            self.stages[key] = (card, num, state, n)
        lay.addLayout(cards)
        row = QHBoxLayout()
        self.next_text = label("", wrap=True)
        row.addWidget(self.next_text, 1)
        # the next step when no stage card has its button (open a file, save, the errors)
        self.next_button = QPushButton()
        self.next_button.setObjectName("primary")
        self.next_button.clicked.connect(lambda: win.go(self.next_target))
        row.addWidget(self.next_button)
        lay.addLayout(row)
        self.next_target = None
        lay.addWidget(label(tr("Tasks"), "bigTitle"))
        lay.addWidget(label(tr("Steps in order, per task."), "hint"))
        self.buttons = []
        self.task_cards = []
        more_box = QWidget()
        more_lay = QVBoxLayout(more_box)
        more_lay.setContentsMargins(0, 0, 0, 0)
        more_lay.setSpacing(16)
        more_box.hide()
        self.more_tasks = QToolButton()
        self.more_tasks.setAutoRaise(True)
        self.more_tasks.setCheckable(True)
        self.more_box = more_box
        n_more = sum(1 for t in tasks.TASKS if t[0] not in FIRST_TASKS)
        self.more_tasks.setText(tr("More tasks (%d)") % n_more + " ▸")
        self.more_tasks.toggled.connect(lambda on: (more_box.setVisible(on), self.more_tasks.setText(
            (tr("More tasks (%d)") % n_more) + " " + ("▾" if on else "▸"))))
        for title, when, steps in tasks.TASKS:
            card = Card(title, when)
            more = QToolButton()
            more.setText(tr("Steps") + " ▸")
            more.setAutoRaise(True)
            more.setCheckable(True)
            card.add_head(more)
            body = QWidget()
            bl = QVBoxLayout(body)
            bl.setContentsMargins(0, 0, 0, 0)
            body.hide()
            more.toggled.connect(lambda on, b=body, m=more: (b.setVisible(on),
                                                             m.setText(tr("Steps") + (" ▾" if on else " ▸"))))
            card.add(body)
            self.task_cards.append((card, more))
            for n, (text, target, button) in enumerate(steps, 1):
                row = QHBoxLayout()
                num = pill(str(n), "blue")
                num.setFixedWidth(26)
                num.setAlignment(Qt.AlignCenter)
                row.addWidget(num)
                row.addWidget(label(tr(text), wrap=True), 1)
                if button:      # a step done outside the window (in LinuxCNC) has none
                    b = QPushButton(tr(button))
                    b.clicked.connect(lambda _c=False, t=target: win.go(t))
                    row.addWidget(b)
                    self.buttons.append((target, b))
                bl.addLayout(row)
            (lay if title in FIRST_TASKS else more_lay).addWidget(card)
        lay.addWidget(self.more_tasks, 0, Qt.AlignLeft)
        lay.addWidget(more_box)
        lay.addStretch(1)

    def show_state(self, win):
        s = win.session
        machine = win.machine_ini()
        parts = [tr("machine: %s") % (os.path.basename(machine) if machine else tr("none")),
                 tr("configuration: %s") % (
                     tr("none") if s.cfg is None else
                     tr("in the machine's INI file") if machine and s.path and
                     os.path.abspath(s.path) == os.path.abspath(machine) else
                     tr("from the bus, not written yet") if not s.path else os.path.basename(s.path)),
                 tr("bus: %s") % (tr("%d slaves read") % len(s.bus) if s.bus else tr("not read"))]
        self.state.setText("   ·   ".join(parts))
        steps = path_steps(win)
        texts = stage_texts(win)
        for key, title, keys, _ in STAGES:
            card, num, state, n = self.stages[key]
            st = [steps[k] for k in keys]
            st = "done" if all(x == "done" for x in st) else "now" if "now" in st else "later"
            set_pill(num, "✓" if st == "done" else str(n),
                     "green" if st == "done" else "blue" if st == "now" else "grey")
            card.set_tone("now" if st == "now" else None)
            state.setText(texts[key])
        for target, b in self.stage_buttons.items():
            text, enabled, shown = stage_button(win, target)
            b.setText(text)
            b.setEnabled(enabled and not win.busy)
            b.setVisible(shown)
        step = next_step(win)
        text, button, self.next_target = step
        self.next_text.setText(text)
        on_card = self.stage_buttons.get(self.next_target)
        for target, b in self.stage_buttons.items():
            name = "primary" if b is on_card and b.isVisibleTo(self) else ""
            if b.objectName() != name:
                b.setObjectName(name)
                restyle(b)
        self.next_button.setText(button or "")
        self.next_button.setVisible(bool(button) and (on_card is None or on_card.isHidden()))


class NavTabs(QStackedWidget):
    """Pages under a white strip of tabs, as in the mockups."""

    def __init__(self):
        super().__init__()
        self.strip = QFrame()
        self.strip.setObjectName("nav")
        lay = QHBoxLayout(self.strip)
        lay.setContentsMargins(12, 0, 12, 0)
        self.bar = QTabBar()
        self.bar.setDrawBase(False)
        self.bar.setExpanding(False)
        lay.addWidget(self.bar)
        lay.addStretch(1)
        self.bar.currentChanged.connect(self.setCurrentIndex)

    def addTab(self, page, text):
        self.addWidget(page)
        self.bar.addTab(text)

    def replace(self, old, new):
        """Put page new where old was (its tab stays)."""
        i = self.indexOf(old)
        shown = self.currentIndex() == i
        self.removeWidget(old)
        self.insertWidget(i, new)
        if shown:
            # removing the shown page made the stack show its neighbour; the tab
            # bar still has this tab, so its currentChanged does not come
            QStackedWidget.setCurrentIndex(self, i)

    def addGap(self):
        """A thin line between groups of tabs: a disabled tab with no text over an
        empty page (never shown), so that tab and page indexes stay one."""
        self.addWidget(QWidget())
        i = self.bar.addTab("")
        self.bar.setTabEnabled(i, False)

    # a page that is not a tab of its own (Run and Diagnose live in the Bus tab):
    # MainWindow sets these so that tabs.setCurrentWidget(page) and
    # tabs.currentWidget() speak of the page the user sees
    redirect = None     # f(page): show a page that is not a tab
    inner = None        # f(): the page shown inside the current tab, or None

    def setCurrentWidget(self, page):
        i = self.indexOf(page)
        if i < 0 and self.redirect is not None:
            self.redirect(page)
            return
        self.bar.setCurrentIndex(i)

    def currentWidget(self):
        page = super().currentWidget()
        inner = self.inner() if self.inner is not None else None
        return inner if inner is not None else page

class MainWindow(QMainWindow):
    OFFER_INTO_INI = None       # None: offered, except in the tests (offer_into_ini_now)

    def __init__(self, session):
        use_point()
        i18n.use_terms()
        i18n.use()
        super().__init__()
        self.session = session
        self.reports = {}       # position -> diagnose.Report
        self.worker = None
        self.test = None        # testmode.TestRun while the workbench runs
        self.bringup_seen = {}  # position -> bringup.Seen: what the workbench saw (this session)
        self.current = None     # the chosen slave's position, MASTER_ITEM, or None
        self.messages_by_slave = {}
        self.owner = busowner.NONE          # who drives the bus (busowner), set by update_owner
        self.lcnc_started = None            # a LinuxCNC this window started (lcncstart.Started)
        self.lcnc_texts = []                # its errors and warnings about EtherCAT (events.Text)
        self.lcnc_watch_pending = False     # watch it once ecat is loaded
        self.lcnc_timer = QTimer(self)
        self.lcnc_timer.setInterval(1000)
        self.lcnc_timer.timeout.connect(self.check_started_linuxcnc)
        self.live_states = {}               # position -> (state, pill kind) while a run has the bus
        self.master_offer_off = False       # "Don't ask again this session"
        self.master_restart_asked = False   # a master that does not fit was offered a restart
        self.master_just_started = False    # a failed read after a start is not offered again
        self.restore_offered = False        # left drive values offered once a master answers
        self.into_ini_asked = set()         # configurations of their own offered to move into the INI
        self.test_timer = QTimer(self)
        self.external = None    # an externaltune.Handover while a tuning program runs the bus
        self.external_timer = QTimer(self)
        self.external_timer.timeout.connect(self.step_external)
        self.test_timer.setInterval(200)
        self.test_timer.timeout.connect(self.poll_test)
        self.pending_timer = QTimer(self)
        self.pending_timer.setInterval(25)
        self.pending_timer.timeout.connect(self.pending_tick)
        self.drive_tests = {}   # slave name -> drivetest.DriveTest
        self.tested_drives = set()  # drives moved in the test since the program started
        # the heartbeat: a drive is shut down in the servo thread if it stops
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(100)
        self.heartbeat.timeout.connect(self.tick)
        QApplication.instance().applicationStateChanged.connect(self.app_state)
        self.resize(1440, 940)
        self.theme = theme_setting()
        apply_theme(self.theme)
        self.setStyleSheet(style(self.theme))

        self.hex_values = False     # SDO values shown in hex (Settings and the SDO card)
        # the simple view (a new user's) or the advanced view: ExpertBox follows it
        self.expert = expert_setting()
        self.help_from = None   # the page F1 or a ? came from, for Back
        self.pending_language = None    # chosen while the bus was in use: taken at its end
        self.pending_terms = None       # the same for the terms (i18n.TERMS)
        # The master's messages: the idle master's from the system journal
        # (masterlog.py), and a mark on the Bus tab (Diagnose) for errors and
        # warnings that came while another tab was shown.
        self.master_log = masterlog.MasterLog()
        self.news_seen = time.time()
        self.news_mark = None
        self.news_timer = QTimer(self)
        self.news_timer.setInterval(2000)
        self.news_timer.timeout.connect(self.check_news)
        self.news_timer.start()
        # the configuration's files changed by someone else (an editor): read again
        self.disk_timer = QTimer(self)
        self.disk_timer.setInterval(2000)
        self.disk_timer.timeout.connect(self.check_disk)
        self.disk_timer.start()
        self.disk_asking = False
        QShortcut(QKeySequence(Qt.Key_F1), self, self.f1)
        self._build_ui()
        # the start page when there is nothing yet, else where the work is
        if session.cfg is not None or session.bus:
            self.tabs.setCurrentWidget(self.bus_page)
        self.refresh()

    def _build_ui(self):
        """The window's widgets: the header, the pages, the guide, the menu. Made
        again, in the new language, by set_language; the state is MainWindow's."""
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.expert_boxes = []
        self.header = Header(self)
        lay.addWidget(self.header)
        self.tabs = NavTabs()
        self.start_page = StartPage(self)
        self.bus_page = BusPage(self)
        self.trouble_page = TroubleshootPage(self)
        self.live_page = LivePage(self)
        self.test_page = TestPage(self)
        self.hal_page = HalPage(self)
        self.timing_page = TimingPage(self)
        from .helpview import HelpView
        self.help_page = HelpView(helpdocs.Docs())
        self.help_page.back.connect(self.help_back)
        # Run and Diagnose of the chosen slave (or the master) are modes of the
        # Bus tab, not tabs of their own
        for p in (self.test_page, self.live_page, self.trouble_page):
            self.bus_page.modes.addWidget(p)
        self.tabs.redirect = self.show_tab
        self.tabs.inner = self.inner_page
        self.tabs.addTab(self.start_page, tr("Start"))
        self.tabs.addTab(self.bus_page, tr("Bus"))
        self.tabs.addTab(self.hal_page, tr("LinuxCNC"))
        self.tabs.addTab(self.timing_page, tr("Real-time"))
        self.tabs.addTab(self.help_page, tr("Help"))
        self.tabs.currentChanged.connect(
            lambda _: self.open_news() if self.tabs.currentWidget() is self.trouble_page
            else setattr(self.trouble_page, "new_since", None))     # seen: no longer bold
        QShortcut(QKeySequence(Qt.Key_Escape), self.help_page, self.help_back)
        self.tabs.currentChanged.connect(lambda _: self.show_current())
        lay.addWidget(self.tabs.strip)
        self.guide = GuideBar(self)
        lay.addWidget(self.guide)
        lay.addWidget(self.tabs, 1)
        self.setCentralWidget(central)
        self.lcnc_label = QLabel(tr("LinuxCNC: ") + lcnc_env.describe())
        self.lcnc_label.setToolTip(tr("The LinuxCNC the tests (halrun) and the HAL files' library "
                                   "come from; set `linuxcnc:` in %s") % settings.path())
        bad = lcnc_env.unsupported()
        if bad:
            self.lcnc_label.setText(tr("LinuxCNC: %s: ecat does not load in it") % lcnc_env.describe())
            self.lcnc_label.setStyleSheet("color: %s" % RED.name())
            self.lcnc_label.setToolTip(bad)
        self.statusBar().addPermanentWidget(self.lcnc_label)
        self._actions()

    def go(self, target):
        """A start page button: a page or an action."""
        pages = {"bus": self.bus_page, "status": self.trouble_page, "test": self.test_page,
                 "live": self.live_page,
                 "hal": self.hal_page, "timing": self.timing_page}
        actions = {"scan": self.read_bus, "open": self.open_file, "update": self.update_from_bus,
                   "esi": self.add_esi, "watch": self.start_watch, "ini": self.choose_ini,
                   "tryconfig": self.make_try_config, "startlcnc": self.start_linuxcnc,
                   "save": self.save, "write": self.go_write,
                   "master": lambda: self.offer_master_start(force=True),
                   "examine": lambda: self.examine(None)}
        if target in pages:
            self.show_tab(pages[target])
        elif target.startswith("help:"):
            self.show_help(target[len("help:"):])
        elif target in actions and not self.busy:
            actions[target]()

    def now_step(self):
        """The first step of PATH that is not done ("try" when all are)."""
        steps = path_steps(self)
        return next((k for k, _, _ in PATH if steps[k] == "now"), "try")

    def open_guide(self, key=None):
        """The guide at a step (the one to do now when none is given), and the
        page where the step is done."""
        key = key or self.now_step()
        self.guide.key = key
        self.guide.show()
        self.guide.show_step()
        self.header.step.hide()
        if key == "bus":
            self.show_tab(self.bus_page)
            if self.bus_page.mode != "configure":
                self.bus_page.set_mode("configure")
        elif key == "try":
            self.show_tab(self.test_page)
        else:
            self.show_tab(self.hal_page)
            hp = self.hal_page
            card = {"joints": hp.axes, "connect": hp.wiring_card, "write": hp.apply_card}.get(key)
            if card is not None:
                QTimer.singleShot(0, lambda c=card: hp.to_card(c))

    def close_guide(self):
        self.guide.key = None
        self.guide.hide()
        self.refresh(keep_page=True)

    def show_step_button(self):
        """The header's step: where things stand on the way, a click opens the guide."""
        b = self.header.step
        if self.test is not None or self.guide.key is not None:
            b.hide()
            return
        key = self.now_step()
        keys = [k for k, _, _ in PATH]
        b.setText(tr("Step %d of %d: %s") % (keys.index(key) + 1, len(keys), tr(PATH_TITLES[key])) + " ▸")
        b.setToolTip(guide_step(self, key)[0] + "\n" + tr("Click: the guide, one step at a time."))
        b.show()

    @property
    def slave_page(self):
        return self.bus_page.slave

    @property
    def master_page(self):
        return self.bus_page.master

    @property
    def messages(self):
        return self.bus_page.list.messages

    def _actions(self):
        menu = QMenu(self)
        self.shortcut_actions = []      # on the window: taken off when the menu is made again

        def act(text, slot, key=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if key:
                a.setShortcut(key)
                self.addAction(a)
                self.shortcut_actions.append(a)
            menu.addAction(a)
            return a

        self.a_open = act(tr("Open the INI file..."), self.open_file, QKeySequence.Open)
        self.a_import = act(tr("Import lcec XML..."), self.import_xml)
        menu.addSeparator()
        self.a_save = act(tr("Save"), self.save, QKeySequence.Save)
        self.a_save_as = act(tr("Save as..."), self.save_as, QKeySequence.SaveAs)
        menu.addSeparator()
        self.a_read = act(tr("Read the bus"), self.read_bus, QKeySequence.Refresh)
        self.a_update = act(tr("Update the file from the bus"), self.update_from_bus)
        self.a_check = act(tr("Check"), self.check)
        self.a_esi = act(tr("Add ESI files..."), self.add_esi)
        menu.addSeparator()
        self.a_test = act(tr("Start the workbench"), self.start_test)
        self.a_watch = act(tr("Watch LinuxCNC that runs"), self.start_watch)
        self.a_test_stop = act(tr("Stop the workbench or the watching"), self.stop_test)
        menu.addSeparator()
        self.a_expert = QAction(tr("Advanced view"), self, checkable=True)
        self.a_expert.setChecked(self.expert)
        self.a_expert.setToolTip(tr(EXPERT_TIP))
        self.a_expert.triggered.connect(self.set_expert)
        menu.addAction(self.a_expert)
        look = menu.addMenu(tr("Appearance"))
        group = QActionGroup(self)
        self.a_theme = {}
        for key, name in THEME_NAMES.items():
            a = QAction(tr(name), self, checkable=True)
            a.setChecked(key == self.theme)
            a.triggered.connect(lambda _=False, k=key: self.set_theme(k))
            group.addAction(a)
            look.addAction(a)
            self.a_theme[key] = a
        # the terms: slave and master, or ETG's SubDevice and MainDevice
        terms = menu.addMenu(tr("EtherCAT terms"))
        group = QActionGroup(self)
        self.a_terms = {}
        for key, text in i18n.TERMS:
            a = QAction(text, self, checkable=True)
            a.setChecked(key == i18n.terms())
            a.triggered.connect(lambda _=False, k=key: self.set_terms(k))
            group.addAction(a)
            terms.addAction(a)
            self.a_terms[key] = a
        menu.addSeparator()
        act("Quit", self.close, QKeySequence.Quit)
        self.header.menu_button.setMenu(menu)

    def set_expert(self, on, save=True):
        """The simple or the advanced view, at once, and kept in settings.yaml."""
        self.expert = bool(on)
        for box in self.expert_boxes:
            box.follow()
        for note in self.findChildren(ExpertNote):
            note.update_note()
        for w in (getattr(self, "a_expert", None), self.header.expert):
            if w is not None and w.isChecked() != self.expert:
                w.blockSignals(True)
                w.setChecked(self.expert)
                w.blockSignals(False)
        if save:
            try:
                data = settings.load()
                data["expert"] = self.expert
                settings.save(data)
            except OSError as e:
                self.status(tr("Could not save the view: %s") % e)
        self.refresh(keep_page=True)
        # texts that differ between the views (view_text, the profile's hint)
        for widget in getattr(self, "view_widgets", []):
            try:
                widget.setText(view_text(self, widget.property("view_source")))
            except RuntimeError:        # deleted
                pass
        page = getattr(self, "slave_page", None)
        if page is not None and isinstance(page.position, int):
            page.show_slave(page.position)

    def set_language(self, lang, save=True):
        """The window's language, kept in settings.yaml: the whole window is made
        again in it at once, on the page it showed. While the bus is in use (the
        workbench, watching, a measurement, a tuning program) or a worker runs,
        the change waits for its end (the status line says so)."""
        if lang not in i18n.NAMES:
            return
        if save:
            try:
                data = settings.load()
                data["language"] = lang
                settings.save(data)
            except OSError as e:
                self.status(tr("Could not save the language: %s") % e)
        self.header.show_language(lang)
        if lang == i18n.current() and self.pending_language is None:
            return
        self.pending_language = lang
        why = self.language_waits_for()
        if why:
            self.status(tr("The language changes when %s ends.") % why)
            return
        self.take_language()

    def set_terms(self, choice, save=True):
        """slave/master or SubDevice/MainDevice (i18n.TERMS), kept in settings.yaml:
        the window is made again at once, as for a language change (and waits as
        it does). The configuration's pin names follow; the files are written
        with them at the next Write."""
        if choice not in dict(i18n.TERMS):
            return
        if save:
            try:
                data = settings.load()
                data["terms"] = choice
                settings.save(data)
            except OSError as e:
                self.status(tr("Could not save the terms: %s") % e)
        for key, a in getattr(self, "a_terms", {}).items():
            a.setChecked(key == choice)
        if choice == i18n.terms() and self.pending_terms is None:
            return
        self.pending_terms = choice
        if self.pending_language is None:
            self.pending_language = i18n.current()
        why = self.language_waits_for()
        if why:
            self.status(tr("The terms change when %s ends.") % why)
            return
        self.take_language()

    def language_waits_for(self):
        """What a language change waits for (the window's own text), or None."""
        if self.test is not None:
            return tr("the watching") if getattr(self.test, "watching", False) else tr("the workbench")
        if self.external is not None:
            return tr("the tuning program")
        if self.drive_tests:
            return tr("the drive test")
        if getattr(self.timing_page, "worker", None) is not None:
            return tr("the measurement")
        if self.worker is not None:
            return tr("the work under way")
        return None

    def take_language(self):
        """Make the window again in pending_language, keeping what it showed: the
        tab, the Bus tab's mode, the chosen slave, the help section, the guide."""
        lang, self.pending_language = self.pending_language, None
        if lang is None:
            return
        choice, self.pending_terms = self.pending_terms, None
        if choice is not None and choice != i18n.terms():
            i18n.use_terms(choice)
            if self.session.cfg is not None:
                config.renamed_pins(self.session.cfg)
        i18n.use(lang)
        names = ("start_page", "bus_page", "test_page", "live_page", "trouble_page",
                 "hal_page", "timing_page", "help_page")
        page_name = lambda page: next((n for n in names if getattr(self, n, None) is page), None)
        shown = page_name(QStackedWidget.currentWidget(self.tabs))
        mode = self.bus_page.mode
        help_from = page_name(self.help_from)
        last_page = page_name(getattr(self, "last_page", None))
        section = self.help_page.current
        guide = self.guide.key
        old_timing, old_trouble = self.timing_page, self.trouble_page
        for a in getattr(self, "shortcut_actions", []):
            self.removeAction(a)
        self.statusBar().removeWidget(self.lcnc_label)
        self.lcnc_label.deleteLater()
        old = self.centralWidget()
        self._build_ui()
        old.deleteLater()
        # the Real-time tab's work (runs, the change on trial) and Diagnose's scope
        tp = self.timing_page
        tp.flow, tp.last_result, tp.sudo_ok = old_timing.flow, old_timing.last_result, old_timing.sudo_ok
        self.trouble_page.new_since = old_trouble.new_since
        self.help_from = getattr(self, help_from) if help_from else None
        if last_page:
            self.last_page = getattr(self, last_page)
        if section is not None:
            self.help_page.show_section(section, remember=False)
        if self.help_from is not None:
            name = next((tr(t) for a, t, _ in self.TAB_NAMES if a == help_from), "")
            self.help_page.set_back(tr("\u2190 Back to %s") % name if name else None)
        self.bus_page.mode = mode
        for k, b in self.bus_page.mode_buttons.items():
            b.setChecked(k == mode)
        if self.current is not None:
            self.bus_page.list.select(self.current)
        self.tabs.bar.setCurrentIndex(self.tabs.indexOf(getattr(self, shown or "start_page")))
        if guide is not None:
            self.guide.key = guide
            self.guide.show()
            self.guide.show_step()
        self.news_mark = None
        if getattr(self, "news_shown", None):
            self.show_news(*self.news_shown)
        self.header.show_language(lang)
        self.refresh(keep_page=True)
        self.show_current()
        self.status(tr("Language: %s") % i18n.NAMES[lang] + (
            " · " + dict(i18n.TERMS)[choice] if choice is not None else ""))

    def set_theme(self, theme, save=True):
        """Light or dark mode, at once, and kept in settings.yaml."""
        if theme not in THEMES:
            return
        self.theme = theme
        apply_theme(theme)
        self.setStyleSheet(style(theme))
        if theme in getattr(self, "a_theme", {}):
            self.a_theme[theme].setChecked(True)
        if save:
            try:
                data = settings.load()
                data["theme"] = theme
                settings.save(data)
            except OSError as e:
                self.status(tr("Could not save the mode: %s") % e)
        # table text and messages take the new colours when drawn again
        for t in self.findChildren(QTableWidget):
            t.shown_rows = None         # put_rows: fill again with the new colours
        self.refresh()
        self.update()

    # -- state shown

    @property
    def busy(self):
        return self.worker is not None

    def status(self, text):
        self.statusBar().showMessage(text, 8000)
        page = getattr(self, "test_page", None)
        if page is not None and not page.starting.isHidden():
            page.starting_text.setText(text)

    def positions(self):
        s = self.session
        return sorted({x.get("position") for x in (s.cfg or {}).get("slaves") or []} | set(s.bus))

    def device(self, pos):
        f, b = self.session.slave(pos), self.session.bus.get(pos)
        return (f or {}).get("device") or (b.proposal.name if b else "?")

    def file_problem(self, pos):
        """(text, pill kind) for a slave's entry in the list, or None."""
        s = self.session
        if s.cfg is None:
            return None
        if s.slave(pos) is None:
            return tr("not in file"), "amber"
        if s.bus and pos not in s.bus:
            return tr("not on bus"), "red"
        n = len(self.messages_by_slave.get(pos, []))
        if n:
            return ntr("%d problem", "%d problems", n) % n, "red"
        return None

    def bus_summary(self):
        s = self.session
        if s.bus_error and not s.bus:
            if masterkind.is_kernel(s.cfg):
                return tr("No master running: Start the master (sudo systemctl start ethercat), then Read the bus.")
            return tr("No master running: Start the master (sudo ethercat-uspace start), then Read the bus.")
        if not s.bus:
            return tr("The bus has not been read.")
        if s.cfg is None:
            return tr("%d slaves on the bus.") % len(s.bus)
        odd = [pos for pos in self.positions() if self.file_problem(pos)]
        where = tr("the saved configuration") if not s.dirty else tr("the configuration")
        try:
            ch = s.bus_changes()
        except Exception:      # the summary must not fail on an odd file
            ch = None
        if ch is not None and (ch.moved or ch.new or ch.gone):
            return (tr("The bus differs from %s: %s. Update the file from the bus keeps the names and pins of "
                    "slaves that moved.") % (where, ch.summary()))
        if not odd:
            return tr("The bus matches %s.") % where
        return ntr("The bus matches %s, except slave %s.", "The bus matches %s, except slaves %s.",
                   len(odd)) % (where, ", ".join(map(str, odd)))

    def set_hex_values(self, on):
        """Show SDO values in hex (or decimal) in the Settings table and the SDO card."""
        if on == self.hex_values:
            return
        self.hex_values = on
        for box in (self.slave_page.hex_box, self.test_page.hex_box):
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)
        self.test_page.show_watch_values()
        s = self.session.slave(self.slave_page.position)
        if s is not None:
            self.slave_page.show_settings(s)

    def changed(self):
        """The configuration was edited: check it, show it, mark the list."""
        self.check(quiet=True)
        self.refresh(keep_page=True)
        if isinstance(self.current, int) and self.current != MASTER_ITEM:
            self.slave_page.show_problems()
        self.sync_inverts()

    def sync_inverts(self):
        """A bit pin inverted or no longer inverted in the file is inverted the same way
        in the HAL that runs (the workbench or LinuxCNC, watched): a switch is tried at
        once, without a restart (the user, 2026-12-14). The file keeps it once saved."""
        run, cfg = self.test, self.session.cfg
        if run is None or not getattr(run, "running", False) or cfg is None or \
                not hasattr(run, "set_inverts"):
            return
        try:
            done = run.set_inverts(halpins.invert_values(cfg))
        except (testmode.TestError, OSError) as e:
            self.status(tr("Invert not changed in the running HAL: %s") % e)
            return
        if done:
            self.status(tr("%s now in the running HAL%s") % (
                ", ".join(done), tr("; Write keeps it for the next start") if self.session.dirty
                else ""))

    def refresh(self, keep_page=False):
        s = self.session
        name = os.path.basename(s.path) if s.path else (tr("new configuration") if s.cfg else "")
        self.setWindowTitle("%s%s - %s" % (name, " *" if s.dirty else "", TITLE) if name else TITLE)
        m = (s.cfg or {}).get("master") or {}
        cfg_name = os.path.basename(os.path.dirname(os.path.abspath(s.path))) if s.path else (
            "new" if s.cfg else "none")
        self.header.info.setText("   ".join(x for x in (
            tr("config: %s%s") % (cfg_name, " *" if s.dirty and s.path else ""),
            *((tr("kernel master"), None) if masterkind.is_kernel() else (m.get("interface"), m.get("transport"))),
            tr("cycle %s%s") % (period_text(s.period or 1000000),
                                                tr(" (from INI)") if s.period_from_ini else
                                                "" if s.period else tr(" (default)"))) if x))
        self.header.info.setToolTip(self.header.info.text())
        testing = self.test is not None
        self.update_owner(refresh=False)
        if testing:
            if not self.header.status.text().startswith((tr("● Workbench"), tr("● Watching"))):
                set_pill(self.header.status, busowner.label(self.owner, "starting" if
                                                            self.owner == busowner.WORKBENCH else ""),
                         busowner.kind(self.owner))
        else:
            # who drives the bus, and what was read from it
            kind = busowner.kind(self.owner)
            if s.bus:
                bad = {p for p in self.positions() if self.file_problem(p)}
                bad |= {p for p, b in s.bus.items() if b.info.get("state") not in ("OP", "PREOP")}
                n = len(bad)
                detail = (ntr("%d slave needs attention", "%d slaves need attention", n) % n if n else
                          tr("%d slaves read") % len(s.bus))
                if n:
                    kind = "amber"
            else:
                detail = tr("bus not read") if self.owner != busowner.NONE else ""
            set_pill(self.header.status, busowner.label(self.owner, detail, masterkind.is_kernel()), kind)
        self.header.status.setToolTip(busowner.explain(self.owner, masterkind.is_kernel()) + tr("\nClick for what can be "
                                      "started or stopped from here."))
        has_cfg = s.cfg is not None
        # the technical line (file, card, transport, cycle) is the advanced view's; the step
        # says where a new user stands (it has what was the "not written" mark)
        self.header.info.setVisible(self.expert)
        self.show_step_button()
        if self.guide.key is not None:
            self.guide.show_step()
        machine = self.machine_ini() if has_cfg else None
        self.header.mark_dirty(has_cfg and s.dirty, new=has_cfg and not s.path, machine=(
            os.path.basename(os.path.dirname(os.path.abspath(machine))),
            s.dirty or self.linuxcnc_stale() is not None) if machine else None)
        self.a_save.setText(tr("Write into LinuxCNC") if machine else tr("Save"))
        self.header.save.setEnabled(has_cfg and not self.busy)
        self.header.save.setVisible(not testing)
        self.header.stop.setVisible(testing)
        self.header.stop.setEnabled(not self.busy)
        for a in (self.a_save, self.a_save_as, self.a_check):
            a.setEnabled(has_cfg and not self.busy)
        # Save as... is for an INI file of the bus alone: with a machine, Write is the way
        self.a_save_as.setEnabled(has_cfg and not self.busy and not machine)
        self.a_update.setEnabled(bool(s.bus) and not self.busy)
        for a in (self.a_read, self.a_import, self.a_open, self.a_esi):
            a.setEnabled(not self.busy)
        self.a_test.setEnabled(has_cfg and not self.busy and not testing and
                               busowner.why_not("workbench", self.owner) is None)
        self.a_watch.setEnabled(has_cfg and not self.busy and not testing)
        self.a_test_stop.setEnabled(testing and not self.busy)
        if self.current is None or (self.current != MASTER_ITEM and
                                    self.current not in self.positions()):
            self.current = MASTER_ITEM if (s.cfg is not None or s.bus) else None
        self.bus_page.list.fill()
        self.hal_page.refresh()
        if not keep_page:
            self.show_current()
        else:
            self.trouble_page.fill_slaves()
            self.live_page.fill_slaves()
            self.test_page.fill_slaves()
            # the Start page says where things stand: up to date on it too (2026-12-14:
            # after Make a configuration to try it still said "machine: none")
            if self.tabs.currentWidget() is self.start_page:
                self.start_page.show_state(self)

    def select(self, key, source=None):
        self.current = key
        if source is not self.bus_page.list:
            self.bus_page.list.select(key)
        self.show_current()

    def select_slave(self, pos):
        self.select(pos)

    def inner_page(self):
        """The page shown inside the Bus tab when it is not Configure."""
        if QStackedWidget.currentWidget(self.tabs) is not self.bus_page:
            return None
        page = self.bus_page.modes.currentWidget()
        return None if page is self.bus_page.scroll else page

    def show_tab(self, page):
        """Show a page: a tab, or a mode of the Bus tab (the workbench and the
        Live page are Run, the Diagnose page Diagnose)."""
        bp = self.bus_page
        if page in (self.test_page, self.live_page, self.trouble_page):
            if page is self.trouble_page:
                bp.mode = "diagnose"
            else:
                bp.mode = "run"
                self.update_owner(refresh=False)
                if page is self.test_page and not isinstance(self.current, int) or \
                        page is self.test_page and self.current == MASTER_ITEM:
                    first = [p for p in self.positions() if self.session.slave(p) is not None]
                    if first:
                        self.current = first[0]
                        bp.list.select(self.current)
                elif page is self.live_page and not (self.owner == busowner.WATCHING and
                                                     isinstance(self.current, int) and
                                                     self.current >= 0):
                    self.current = MASTER_ITEM
                    bp.list.select(self.current)
            news = page is self.trouble_page
            page = bp
        elif page is bp:
            bp.mode = "configure"       # the Bus tab asked for by name: the file's side
            news = False
        else:
            news = False
        for k, b in bp.mode_buttons.items():
            b.setChecked(k == bp.mode)
        if QStackedWidget.currentWidget(self.tabs) is page:
            self.show_current()
        else:
            self.tabs.bar.setCurrentIndex(self.tabs.indexOf(page))
        if news:
            self.open_news()

    # the Help tab

    TAB_NAMES = (("start_page", N_("Start"), "tab:start"), ("bus_page", N_("Bus"), "tab:bus"),
                 ("test_page", N_("Bus, Run"), "tab:test"), ("live_page", N_("Bus, Run"), "tab:live"),
                 ("trouble_page", N_("Bus, Diagnose"), "tab:status"),
                 ("hal_page", N_("LinuxCNC"), "tab:hal"), ("timing_page", N_("Real-time"), "tab:timing"))

    def help_context(self, page=None):
        """(text, topic) for what the user works with on a page: the page, or on
        the Bus page the chosen slave's kind."""
        page = page if page is not None else (self.help_from or getattr(self, "last_page", None)
                                              or self.tabs.currentWidget())
        name, topic = "", "tab:start"
        for attr, text, key in self.TAB_NAMES:
            if getattr(self, attr, None) is page:
                name, topic = tr(text), key
        if page is self.bus_page and self.current is not None:
            if self.current == MASTER_ITEM:
                return tr("Bus, the master"), "tab:bus"
            s = self.session.slave(self.current) if self.session.cfg else None
            if s is not None:
                kind = s.get("profile") or "generic"
                if kind != "cia402" and s.get("modules"):
                    kind = "modules"
                elif kind != "cia402" and s.get("encoders"):
                    kind = "encoder"
                elif kind != "cia402" and s.get("serial"):
                    kind = "serial"
                what = {"cia402": tr("CiA 402 drive"), "encoder": tr("encoder channel"), "serial": tr("serial channel"),
                        "modules": tr("modular device")}.get(kind, "slave")
                return tr("slave %s (%s), %s") % (self.current, s.get("name"), what), "profile:" + kind
        return name, topic

    def f1(self):
        """F1: the help for what one works with; on the Help tab, back again."""
        if self.tabs.currentWidget() is self.help_page:
            self.help_back()
            return
        where, topic = self.help_context(self.tabs.currentWidget())
        self.show_help(topic)

    def show_help(self, topic):
        """The Help tab at a topic (helpdocs.TOPICS key), with Back to the page one was on."""
        page = self.tabs.currentWidget()
        if page is not self.help_page:
            self.help_from = page
            name = next((tr(t) for a, t, _ in self.TAB_NAMES if getattr(self, a, None) is page), "")
            self.help_page.set_back(tr("\u2190 Back to %s") % name if name else None)
        self.help_page.show_topic(topic)
        self.tabs.setCurrentWidget(self.help_page)

    def help_back(self):
        if self.help_from is not None and self.tabs.currentWidget() is self.help_page:
            page, self.help_from = self.help_from, None
            self.help_page.set_back(None)
            self.tabs.setCurrentWidget(page)

    def show_current(self):
        key = self.current
        if QStackedWidget.currentWidget(self.tabs) is self.bus_page:
            bp = self.bus_page
            target = bp.page_for(key, self.owner)
            if bp.modes.currentWidget() is not target:
                bp.modes.setCurrentWidget(target)
            scope = "bus" if key == MASTER_ITEM or key is None else "slave"
            self.live_page.set_scope(scope)
            self.trouble_page.set_scope(scope)
        page = self.tabs.currentWidget()
        if page is not self.trouble_page:
            self.trouble_page.new_since = None      # news seen: no longer bold
        if page is self.help_page:
            where, topic = self.help_context()
            self.help_page.suggest(where, topic)
            return
        self.last_page = page
        if self.help_from is not None:      # left the Help tab by its tab: no Back any more
            self.help_from = None
            self.help_page.set_back(None)
        if page is self.bus_page:
            stack = self.bus_page.stack
            if key is None:
                stack.setCurrentWidget(self.bus_page.empty)
            elif key == MASTER_ITEM:
                self.bus_page.master.show_config()
                stack.setCurrentWidget(self.bus_page.master)
            else:
                self.bus_page.slave.show_slave(key)
                stack.setCurrentWidget(self.bus_page.slave)
        elif page is self.trouble_page:
            self.trouble_page.show_slave()
        elif page is self.live_page:
            self.live_page.show_slave()
        elif page is self.test_page:
            self.test_page.show_slave()
        elif page is self.hal_page:
            # the slowest page to build (the plan reads the machine's files): an hourglass
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                self.hal_page.refresh()
            finally:
                QApplication.restoreOverrideCursor()
        elif page is self.start_page:
            self.start_page.show_state(self)
        elif page is self.timing_page:
            if self.timing_page.flow.inventory is None:
                self.timing_page.read_computer()
            else:
                self.timing_page.refresh()

    def place_slave_list(self, page):
        """The slave list is one widget, shown on the left of the tabs that are
        about one slave (Bus, Workbench, Live, Diagnose): the same choice
        everywhere. Off the Bus tab it shows only the slaves."""
        lst = self.bus_page.list
        side = getattr(page, "side", None)
        if side is None or lst.parent() is page or side.indexOf(lst) >= 0:
            return
        side.addWidget(lst)
        lst.set_compact(page is not self.bus_page)
        lst.show()

    def set_messages(self, groups):
        """groups: [(colour, prefix, [message])]."""
        lst = self.messages
        lst.clear()
        for colour, prefix, msgs in groups:
            for m in msgs:
                it = QListWidgetItem("%s%s" % (prefix, m))
                it.setForeground(QBrush(colour))
                it.setData(Qt.UserRole, slave_of(m))
                lst.addItem(it)
        lst.setVisible(lst.count() > 0 and not self.bus_page.list.compact)

    def message_activated(self, it):
        pos = it.data(Qt.UserRole)
        if pos is not None:
            self.show_tab(self.bus_page)
            self.select(pos)

    # -- work in a thread

    def run(self, what, fn, done):
        if self.busy:
            return
        self.worker = Worker(fn, self)
        self.worker.progress.connect(self.status)
        self.worker.done.connect(lambda result: self._finished(done, result))
        self.worker.failed.connect(self._failed)
        self.status(what)
        QApplication.setOverrideCursor(Qt.BusyCursor)
        self.refresh(keep_page=True)
        self.worker.start()

    def _finish_worker(self):
        self.worker.wait()
        self.worker = None
        QApplication.restoreOverrideCursor()

    def _finished(self, done, result):
        self._finish_worker()
        done(result)
        self.refresh()

    def _failed(self, text, kind=None):
        kind = kind or getattr(self.worker, "kind", None)
        detail = getattr(self.worker, "detail", None)
        detail = detail if isinstance(detail, str) else None
        self._finish_worker()
        self.test_page.starting.hide()
        if kind == "master":
            if masterkind.is_kernel(self.session.cfg):
                # why IgH's kernel master does not answer, read only (kernelcheck.py)
                text = "\n".join([text, ""] + kernelcheck.explain(kernelcheck.check()))
            self.session.bus_error = text
        self.set_messages([(RED, "", text.splitlines())])
        self.status(text.splitlines()[0])
        self.refresh()
        if kind == "master" and not self.master_just_started:
            QTimer.singleShot(0, self.offer_master_start)
        self.master_just_started = False
        if kind == "workbench":
            # the messages are not on the Workbench: without this the button seems dead
            QMessageBox.warning(self, TITLE, tr("The workbench did not start.") + "\n\n" + (detail or text))

    # -- starting the master

    def offer_master_start(self, force=False):
        """No master answers: show the sudo command and start the master if
        the user confirms. Never while LinuxCNC runs or a test is on, and
        not again for the session once the box was ticked (the button
        still works)."""
        if self.busy or self.test is not None or masterstart.linuxcnc_running():
            return
        if self.master_offer_off and not force:
            return
        p = masterstart.plan(self.session.cfg)
        if p.needs_interface:
            # no file names the card, nor ethercat-uspace.conf: ask, or the master
            # would not start (and the bus could not be read to make a file)
            nic = self.ask_master_interface()
            if nic is None:
                return
            p = masterstart.plan(self.session.cfg, interface=nic)
        if p.switch:
            # from one master to the other: shown, never run from here (the user, 2026-12-25)
            box = QMessageBox(self)
            box.setWindowTitle(TITLE)
            box.setIcon(QMessageBox.Information)
            box.setText(tr("Network card is in use. Commands to switch:"))
            box.setInformativeText("\n".join(p.notes + ([""] if p.notes else []) + [masterstart.text(p)]))
            box.setTextInteractionFlags(Qt.TextSelectableByMouse)
            box.setStandardButtons(QMessageBox.Close)
            box.exec_()
            return
        box = QMessageBox(self)
        box.setWindowTitle(TITLE)
        box.setIcon(QMessageBox.Question)
        box.setText(tr("No master is running. Start one with this command?"))
        box.setInformativeText("\n".join(p.notes + ([""] if p.notes else []) + [
            masterstart.text(p), "",
            tr("The window itself does not run as root; sudo must work without a password "
            "here, or the master is started in a terminal.")]))
        again = QCheckBox(tr("Don't ask again this session"))
        box.setCheckBox(again)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        yes = box.exec_() == QMessageBox.Yes
        if again.isChecked():
            self.master_offer_off = True
        if not yes:
            return

        def work(progress):
            progress(tr("Starting the master..."))
            return masterstart.run(p, noninteractive=True)

        def done(result):
            ok, message = result
            if not ok:
                self.set_messages([(RED, "", message.splitlines())])
                self.status(message.splitlines()[0])
                return
            self.master_just_started = True
            self.read_bus()

        self.run(tr("Starting the master..."), work, done)

    def ask_master_interface(self):
        """The network card to start the master on, chosen by the user; None if
        cancelled or there is none."""
        cards = masterstart.wired()
        if not cards:
            QMessageBox.warning(self, TITLE, tr("No master is running, and no wired network card "
                                "was found to start one on."))
            return None
        items = ["%s  (%s)" % (n, "link" if up else tr("no link")) for n, up in cards]
        choice, ok = QInputDialog.getItem(
            self, TITLE, tr("No master is running, and nothing names its network card (no "
            "configuration file yet, and no INTERFACE in ethercat-uspace.conf).\n\n"
            "Which network card are the slaves connected to?"), items, 0, False)
        if not ok:
            return None
        return cards[items.index(choice)][0]

    def offer_master_restart(self):
        """The master that runs has no link, sees no slaves or sits on another
        network card than the file's: show the commands and restart it on the
        file's card if the user confirms. Once a session, never while LinuxCNC
        runs or a test is on, and never for a master a program has activated."""
        if self.busy or self.test is not None or self.master_restart_asked \
                or masterstart.linuxcnc_running():
            return
        try:
            why = masterstart.stale_reason(
                masterstart.master_status(tool.run("master")), self.session.cfg)
        except tool.ToolError:
            return
        if not why:
            return
        self.master_restart_asked = True
        p = masterstart.restart_plan(self.session.cfg)
        box = QMessageBox(self)
        box.setWindowTitle(TITLE)
        box.setIcon(QMessageBox.Question)
        box.setText(tr("The master that runs %s. Restart it?") % why)
        box.setInformativeText("\n".join(p.notes + ([""] if p.notes else []) + [
            masterstart.text(p), "",
            tr("The window itself does not run as root; sudo must work without a password "
            "here, or the commands are run in a terminal.")]))
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        if box.exec_() != QMessageBox.Yes:
            return

        def work(progress):
            progress(tr("Restarting the master..."))
            return masterstart.run(p, noninteractive=True)

        def done(result):
            ok, message = result
            if not ok:
                self.set_messages([(RED, "", message.splitlines())])
                self.status(message.splitlines()[0])
                return
            self.master_just_started = True
            self.read_bus()

        self.run(tr("Restarting the master..."), work, done)

    # -- actions

    def read_bus(self):
        def done(bus):
            notes = []
            if self.session.cfg is None:
                notes += self.session.new()
            self.master_just_started = False
            self.status(tr("Read %d slaves") % len(bus))
            self.check(extra=notes)
            QTimer.singleShot(0, self.offer_master_restart)
            if not self.restore_offered:
                # once a master answers: before that it could not write them back, and
                # its question would stand in front of the offer to start one
                self.restore_offered = True
                QTimer.singleShot(0, self.offer_restore)
        self.run(tr("Reading the bus..."), lambda progress: self.session.read_bus(progress), done)

    def update_from_bus(self):
        s = self.session
        ch = s.bus_changes()
        if ch is not None and ch.any:
            lines = []
            for name, dev, a, b in ch.moved:
                lines.append(tr("moved: %s (%s), position %d -> %d; keeps its name and pins")
                             % (name, dev or "?", a, b))
            for pos, dev in ch.new:
                lines.append(tr("new: position %d, %s; proposed from its own data") % (pos, dev or "?"))
            for name, dev, pos in ch.gone:
                lines.append(tr("missing: %s (%s) at position %d; left out") % (name, dev or "?", pos))
            for name, pos in ch.modules:
                lines.append(tr("modules: %s at %d has other modules; propose it again afterwards")
                             % (name, pos))
            for name, pos, a, b in ch.revision:
                lines.append(tr("revision: %s at %d, %s -> %s; check its process data")
                             % (name, pos, a, b))
            then = update.consequences(s.cfg, ch, s.ini_path if s.ini_path and
                                       os.path.exists(s.ini_path) else None)
            text = tr("The bus differs from the configuration:\n\n") + "\n".join(lines)
            if then:
                text += tr("\n\nWhat depends on the missing slaves:\n") + "\n".join(then[:12])
                if len(then) > 12:
                    text += tr("\n... and %d more (the HAL check lists them)") % (len(then) - 12)
            text += tr("\n\nUpdate the configuration? (The file is written only on %s.)") % (
                tr("Write") if self.machine_ini() else tr("Save"))
            if QMessageBox.question(self, TITLE, text,
                                    QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
                return
        before = copy.deepcopy(self.session.cfg)
        notes = self.session.update_from_bus()
        self.status(tr("Updated from the bus") if self.session.cfg != before else
                    tr("The file matches the bus"))
        self.check(extra=notes or [tr("Update: the file matches the bus")])
        self.refresh()

    def propose_again(self, pos, mode, pdo_set):
        if self.session.slave(pos) is not None and QMessageBox.question(
                self, TITLE, tr("Replace slave %d's process data, pins, DC and settings with a new "
                "proposal from the bus? Its name, and the pin names of objects it still maps, are "
                "kept; other changes made to it are lost "
                "(until %s, the file is not changed).") % (pos, tr("Write") if self.machine_ini() else tr("Save")),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            self.refresh(keep_page=True)     # the PDO assignment box back to the one in use
            return
        self.run(tr("Reading slave %d...") % pos,
                 lambda progress: self.session.propose_again(pos, mode, pdo_set),
                 lambda notes: self.check(extra=[tr("slave %d: proposed again: %s") % (pos, n)
                                                 for n in notes] or
                                          [tr("slave %d: proposed again") % pos]))

    def use_own_pdos(self, pos):
        """Way A: the slave's own PDO mapping, nothing written."""
        self.run(tr("Taking slave %d's own PDO mapping...") % pos,
                 lambda progress: self.session.use_own_pdos(pos),
                 lambda notes: (self.changed(), self.check(extra=[tr("slave %d: its own PDO mapping") % pos])))

    def assign_pdos(self, pos, indexes):
        """The user ticked the slave's PDOs: the slave is read and only its PDOs replaced."""
        text = ", ".join("0x%04X" % i for i in indexes)
        self.run(tr("Reading slave %d...") % pos,
                 lambda progress: self.session.assign_pdos(pos, indexes),
                 lambda notes: (self.changed(), self.check(extra=[T_("slave %d: PDOs: %s") % (pos, text)])))

    def apply_way(self, pos, way, pdo_set=None):
        """The user chose a way to get the PDOs: the slave is read and only its PDOs replaced."""
        self.run(tr("Reading slave %d...") % pos,
                 lambda progress: self.session.apply_pdos(pos, way=None if pdo_set else way,
                                                          pdo_set=pdo_set),
                 lambda notes: (self.changed(), self.check(extra=[T_("slave %d: PDOs: %s") % (pos, way)])))

    def change_profile(self, pos, profile):
        if QMessageBox.question(
                self, TITLE, tr("Run slave %d as %s? Its PDOs are proposed again for that profile "
                "(pins may change); its name, settings and DC stay.") % (pos, tr(PROFILE_TEXT[profile])),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return False
        self.run(tr("Reading slave %d...") % pos,
                 lambda progress: self.session.change_profile(pos, profile),
                 lambda notes: (self.changed(), self.check(extra=[T_("slave %d: profile %s") % (pos, PROFILE_TEXT[profile])]
                                                           + [T_("slave %d: %s") % (pos, n) for n in notes])))
        return True

    def add_esi(self):
        path = QFileDialog.getExistingDirectory(self, tr("A folder of ESI files"), self.start_dir())
        if not path:
            return
        self.session.esi_paths.append(path)
        self.session.esi_devices = esi.load_dirs(self.session.esi_paths)
        try:
            settings.add_esi_folder(os.path.abspath(path))   # remembered for the next run
        except OSError:
            pass
        self.status(tr("%d device descriptions read") % len(self.session.esi_devices))
        if self.session.bus:
            self.read_bus()

    def check(self, quiet=False, extra=()):
        errors, problems, notes = self.session.check()
        # the PDOs against the ESI files: what the device would refuse. Shown apart from the
        # file's errors, since they do not stop a save (an ESI file can be wrong too)
        pdo = self.session.pdo_problems()
        esi_errors = [t for lv, t in pdo if lv == "error"]
        by_slave = {}
        for m in errors + esi_errors + problems:
            by_slave.setdefault(slave_of(m), []).append(m)
        self.messages_by_slave = by_slave
        # DC settings the slaves do not describe: warned about, not errors
        dc = self.session.dc_problems()
        groups = [(RED, tr("Error: "), errors), (RED, tr("ESI file: "), esi_errors), (RED, tr("Bus: "), problems),
                  (AMBER, tr("Warning: "), [t for lv, t in dc + pdo if lv == "warning"]),
                  (GREY, tr("Bus: "), notes), (GREY, "", note_summary([t for lv, t in dc + pdo if lv == "note"])),
                  (GREY, "", list(extra))]
        if not quiet:
            if self.session.cfg is not None and not errors and not problems and not esi_errors:
                groups.append((GREEN, "", [tr("No errors in the file") +
                                           (tr(", and the bus matches it") if self.session.bus else
                                            tr("; the bus was not read"))]))
            elif self.session.cfg is not None and not errors and not problems:
                groups.append((GREY, "", [tr("No errors in the file itself: it can be saved; the ESI "
                                          "file's objections above are what the device may refuse")]))
            self.status(tr("%d errors") % len(errors + problems + esi_errors)
                        if errors or problems or esi_errors else
                        tr("Checked: no errors") if self.session.cfg is not None else "")
        self.set_messages(groups)
        if not quiet:
            self.refresh(keep_page=True)

    def examine(self, positions):
        """Diagnose slaves (only reads) and show them on the Diagnose page."""
        def work(progress):
            on_bus = set(tool.slave_positions())
            pos_list = [p for p in (positions or self.positions() or sorted(on_bus))
                        if p in on_bus]
            progress(ntr("Examining %d slave (watching the error counters for 2 s)...",
                         "Examining %d slaves (watching the error counters for 2 s)...", len(pos_list))
                     % len(pos_list))
            reports = diagnose.examine(pos_list, 2.0)
            states = {pos: tool.slave_info(pos) for pos in pos_list}
            return reports, states

        def done(result):
            reports, states = result
            for r in reports:
                self.reports[r.position] = r
            for pos, info in states.items():
                if pos in self.session.bus:
                    self.session.bus[pos].info.update(state=info["state"],
                                                      al_status_code=info.get("al_status_code"))
            bad = [r for r in reports if report_bad(r, self.owner)]
            self.status(ntr("Examined %d slave; %d need attention", "Examined %d slaves; %d need attention",
                            len(reports)) % (len(reports), len(bad)))
            if positions and len(positions) == 1:
                self.current = positions[0]
                self.bus_page.list.select(self.current)
            if self.tabs.currentWidget() is not self.trouble_page:
                self.tabs.setCurrentWidget(self.trouble_page)
        self.run("Examining...", work, done)

    def diagnose(self, positions):
        self.examine(positions)

    def save_report(self):
        """Write a report file for asking for help (report.py)."""
        from . import report
        s = self.session
        base = os.path.dirname(os.path.abspath(s.ini_path or s.path or os.path.expanduser("~/x")))
        path, _ = QFileDialog.getSaveFileName(self, tr("Save report - %s") % TITLE,
                                              os.path.join(base, report.default_name()),
                                              tr("Report (*.md);;All files (*)"))
        if not path:
            return
        cfg_path = s.path if s.path and os.path.exists(s.path) else None

        def work(progress):
            progress(tr("Writing the report (diagnosing the bus if a master runs)..."))
            with i18n.english():
                text = report.build(cfg_path, s.ini_path if s.ini_path and os.path.exists(s.ini_path)
                                    else None)
            with open(path, "w") as f:
                f.write(text)
            return path

        def done(p):
            self.status(tr("Wrote %s; look it through before posting it") % p)
        self.run(tr("Writing the report..."), work, done)

    def save_capture(self):
        """Write a capture of the bus for a developer (capture.py)."""
        from . import capture
        s = self.session
        base = os.path.dirname(os.path.abspath(s.ini_path or s.path or os.path.expanduser("~/x")))
        path, _ = QFileDialog.getSaveFileName(self, tr("Save capture - %s") % TITLE,
                                              os.path.join(base, capture.default_name()),
                                              tr("Capture (*.tar.gz);;All files (*)"))
        if not path:
            return
        cfg_path = s.path if s.path and os.path.exists(s.path) else None
        ini_path = s.ini_path if s.ini_path and os.path.exists(s.ini_path) else None

        def work(progress):
            progress(tr("Capturing the bus (about a minute)..."))
            notes = capture.record(path, s.esi_paths, cfg_path, ini_path, progress=progress)
            return path, notes

        def done(result):
            p, notes = result
            self.status(tr("Wrote %s") % p)
            text = "\n".join(capture.describe(p))
            QMessageBox.information(
                self, TITLE, tr("Wrote %s.\n\n%s\n\nIt holds bus data, the configuration and the "
                "INI lines the report holds, and no other files. Look it through before sending "
                "it.") % (p, text))
        self.run(tr("Capturing the bus..."), work, done)

    # -- the I/O test

    def start_test(self, stay=False):
        """Start the workbench; stay: keep the tab shown (the Real-time tab starts it only
        to measure beside it), else show the workbench's page."""
        if self.session.cfg is None or self.test is not None:
            return
        if self.external is not None and not self.end_external():
            return
        errors = config.check(self.session.cfg)
        if errors:
            self.check()
            QMessageBox.warning(self, TITLE, tr("The configuration has errors; fix them first."))
            return
        if QMessageBox.question(
                self, TITLE, tr("Start the workbench?\n\nThis window then runs the bus: the ecat component runs "
                "this configuration (as edited, saved or not) in halrun with a servo thread of %s, "
                "and takes the slaves to OP. LinuxCNC must not run.\n\nOutputs of I/O slaves can "
                "then be set: make sure nothing wired to them can do harm. CiA 402 drives stay "
                "disabled until limits are written to one and a button is held.")
                % period_text(self.session.period or 1000000),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            run = testmode.TestRun(copy.deepcopy(self.session.cfg), self.session.period)
        except testmode.TestError as e:
            QMessageBox.warning(self, TITLE, str(e))
            return

        def started(_):
            self.test_page.starting.hide()
            self.live_states = {}
            self.test = run
            self.test_timer.start()
            self.heartbeat.start()
            self.pending_timer.start()
            self.set_messages([(GREEN, "", [tr("The workbench runs; log: %s") % run.log_path])])
            if stay:
                self.update_owner()
                self.timing_page.refresh()
            elif self.tabs.currentWidget() is not self.test_page:
                self.tabs.setCurrentWidget(self.test_page)
        self.test_page.starting_text.setText(tr("Starting the workbench..."))
        self.test_page.starting.show()
        self.run(tr("Starting the workbench..."), lambda progress: run.start(progress), started)

    def start_watch(self):
        if self.test is not None:
            self.watch_while_testing()
            return
        if self.session.cfg is None:
            QMessageBox.information(self, TITLE, tr("Watching LinuxCNC needs a configuration: open "
                                    "the INI file LinuxCNC runs with."))
            return
        run = testmode.WatchRun(copy.deepcopy(self.session.cfg), self.session.period)

        def started(_):
            self.test = run
            self.test_timer.start()
            self.set_messages([(GREEN, "", [tr("Watching LinuxCNC: the EtherCAT inputs it does not "
                                               "connect can be set; nothing moves from here.")])] + (
                [(AMBER, "", [tr("Not in LinuxCNC's HAL, so not shown: %s. LinuxCNC may run another "
                              "version of this configuration.") % ", ".join(run.missing)])]
                if run.missing else []))
            if not isinstance(self.current, int) or self.current < 0:
                # watching is often started from the Start page: show a slave, not an empty page
                first = self.positions()[:1]
                if first:
                    self.current = first[0]
            if self.tabs.currentWidget() is not self.live_page:
                self.tabs.setCurrentWidget(self.live_page)
            self.refresh()
        self.run(tr("Looking for LinuxCNC..."), lambda progress: run.start(progress), started)

    def watch_busy_choice(self):
        """What to do when Watch LinuxCNC is pressed while the workbench runs:
        "live" (show Bus, Run), "stop" (stop the test) or None."""
        box = QMessageBox(self)
        box.setWindowTitle(TITLE)
        box.setIcon(QMessageBox.Information)
        box.setText(tr("The workbench is running: its live values are under Bus, Run."))
        box.setInformativeText(
            tr("Watching LinuxCNC is for a LinuxCNC that runs, and LinuxCNC cannot run "
            "while the workbench has the bus. Stop the workbench first, then start LinuxCNC "
            "and press Watch LinuxCNC again."))
        to_live = box.addButton(tr("Show Bus, Run"), QMessageBox.AcceptRole)
        stop = box.addButton(tr("Stop the workbench"), QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Close)
        box.setDefaultButton(to_live)
        box.exec_()
        return {to_live: "live", stop: "stop"}.get(box.clickedButton()) if box.clickedButton() else None

    def watch_while_testing(self):
        if self.test.watching:          # already watched: its values are under Bus, Run
            self.show_tab(self.live_page)
            return
        choice = self.watch_busy_choice()
        if choice == "live":
            self.show_tab(self.live_page)
        elif choice == "stop":
            self.stop_test()

    def stop_test(self, then=None):
        """Stop the workbench; then(), if given, runs once it has stopped, in
        place of starting the idle master again. (A button's clicked passes its
        checked state, False, here: only a callable counts.)"""
        if not callable(then):
            then = None
        if self.test is None:
            return
        self.test_timer.stop()
        self.test_page.response.stop()
        run = self.test
        tests = list(self.drive_tests.values())

        def work(progress):
            failed = []
            run.disable_drives()
            for dt in tests:
                progress(tr("Writing the drive's own limits back to %s") % dt.name)
                failed += ["%s %s" % (dt.name, f) for f in dt.restore()]
            if tuning.pending():
                progress(tr("Writing back the settings that were being tried"))
                failed += tuning.undo_all(_writer)[1]
            run.stop()
            return failed

        def stopped(failed):
            self.heartbeat.stop()
            self.pending_timer.stop()
            self.drive_tests = {}
            if failed:
                QMessageBox.warning(self, TITLE, tr("Not all of the drives' values could be written "
                                    "back; they are kept in %s:\n%s")
                                    % (drivetest.RESTORE_FILE, "\n".join(failed)))
            watched = run.watching
            self.test = None
            self.live_page.sync.reset()
            if watched:
                self.set_messages([(GREY, "", [tr("Stopped watching; LinuxCNC was not touched.")])])
                self.refresh()
                return
            self.set_messages([(GREY, "", [tr("The workbench stopped.")])])
            if then is not None:
                then()
                return
            try:
                tool.master_mac()
            except tool.ToolError:
                self.master_back()
        self.run(tr("Stopping the workbench..."), work, stopped)

    # -- a tuning program that runs the bus itself (externaltune.py)

    def start_external(self, handover):
        try:
            handover.start()
        except (testmode.TestError, OSError) as e:
            QMessageBox.warning(self, TITLE, tr("%s was not started:\n%s") % (handover.tuner.name, e))
            self.master_back()
            return
        self.external = handover
        self.external_timer.start(250)
        self.set_messages([(GREY, "", [tr("%s is starting; it runs the bus until it is closed.")
                                       % handover.tuner.name])])

    def end_external(self):
        """Ask to end the tuning program that runs the bus (its page may be a
        browser tab, closed without ending it). True when it has ended."""
        h = self.external
        why = h.busy()
        if why:
            QMessageBox.information(self, TITLE, tr("%s: finish there first, then try again.") % why)
            return False
        if QMessageBox.question(
                self, TITLE, tr("%s still runs the bus (closing its page in the browser does not end "
                "it). End it and give the bus back?") % h.tuner.name,
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return False
        h.close()
        # the workbench takes the bus next: the idle master is not started again
        self.external_timer.stop()
        self.external = None
        return True

    def step_external(self):
        h = self.external
        if h is None:
            self.external_timer.stop()
            return
        was = h.state
        state = h.step()
        if state == "running" and was == "starting":
            lines = [tr("%s runs the bus, with %s as its axis. Close it to give the bus back; if its "
                     "page is in the browser, Start the workbench here ends it.")
                     % (h.tuner.name, h.machine["axes"][0]["name"])]
            lines += ["%s: %s" % (h.tuner.name, w) for w in h.warnings]
            self.set_messages([(GREY, "", lines)])
        if state not in ("ended", "failed"):
            return
        self.external_timer.stop()
        self.external = None
        if state == "failed":
            QMessageBox.warning(self, TITLE, h.error)
        else:
            self.set_messages([(GREY, "", [tr("%s was closed. Start the workbench again to measure "
                                           "the drive.") % h.tuner.name])])
        self.master_back()

    def set_pin(self, pin, value):
        if self.test is None:
            return
        try:
            self.test.set_pin(pin, value)
        except (testmode.TestError, ValueError) as e:
            self.status(str(e))

    def pending_tick(self):
        if self.test is not None and not self.test.watching:
            self.test_page.response.tick()
        if self.test is not None and not self.test.watching and not self.busy and \
                any(dt.pending is not None or dt.homing for dt in self.drive_tests.values()):
            self.service_pending()

    def tick(self):
        """The drives' heartbeat, every 100 ms while the test runs."""
        if self.test is not None:
            try:
                self.test.tick_watchdogs()
            except (testmode.TestError, OSError):
                pass

    def app_state(self, state):
        """A held button can lose its release when the window loses focus:
        then no drive stays enabled."""
        if state != Qt.ApplicationActive and self.test is not None:
            self.test.disable_drives()

    def offer_restore(self):
        """Limits a crashed drive test left in drives, and settings being tried
        (the Response card): offer to put them back."""
        if tuning.pending() and not testmode.test_holder():
            text = "\n".join(tr("slave %s (%s): %s back to %s") % (
                e["position"], e.get("slave"), config.obj(e["index"], e["subindex"]), e["original"])
                for e in tuning.pending())
            if QMessageBox.question(
                    self, TITLE, tr("Settings were being tried in drives when EtherCAT Setup ended:\n\n"
                    "%s\n\nWrite the drives' own values back now? (A master must run.)") % text,
                    QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes:
                done, failed = tuning.undo_all(_writer)
                if failed:
                    QMessageBox.warning(self, TITLE, tr("Not written back (kept in %s):\n%s")
                                        % (tuning.TRIALS_FILE, "\n".join(failed)))
                else:
                    self.status(tr("Written back: %s") % "; ".join(done))
        if testmode.test_holder():
            # while another window runs a test, the values are its own
            return
        pending = drivetest.drop_unchanged()
        if not pending:
            return
        text = "\n".join(tr("slave %s (%s): 0x%04X:%02X back to %s") % (
            e.get("position"), e.get("slave"), e["index"], e["subindex"], e["original"])
            for e in pending)
        if QMessageBox.question(
                self, TITLE, tr("A drive test ended without writing these drive values back:\n\n%s"
                "\n\nWrite them back now? (A master must run.)") % text,
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            done, failed = drivetest.restore_pending()
        except testmode.TestError as e:
            QMessageBox.warning(self, TITLE, str(e))
            return
        if failed:
            QMessageBox.warning(self, TITLE, tr("Not written back (kept in %s):\n%s")
                                % (drivetest.RESTORE_FILE, "\n".join(failed)))
        else:
            self.status(tr("Written back: %s") % "; ".join(done))

    def service_pending(self):
        """A PP move, PV run or homing asked for while the drive was
        enabling: given as soon as the drive is enabled (every 25 ms). A
        homing that ended: the drive is disabled (the axis does not go on
        pressing against its stop) and the Move card says how it went."""
        for dt in list(self.drive_tests.values()):
            if dt.homing:
                try:
                    result = dt.home_result()
                    # homed in CSP: first see that the drive follows its target
                    if result == "homed" and dt.start_follow_check():
                        self.status(tr("%s: homed; checking that the drive follows its target...") % dt.name)
                    elif result:
                        dt.enable(False)
                        self.test_page.move.home_finished(dt, result)
                except testmode.TestError as e:
                    self.status(str(e))
            elif getattr(dt, "check", None) is not None:
                try:
                    follows = dt.follow_step()
                    if follows:
                        dt.enable(False)
                        self.test_page.move.home_finished(dt, "homed", follows == "follows")
                except testmode.TestError as e:
                    self.status(str(e))
            if dt.pending is not None:
                try:
                    on = dt.pin("stat-op-enabled") == "TRUE"
                    if dt.tick(on):
                        self.tested_drives.add(dt.name)
                except testmode.TestError as e:
                    self.status(str(e))

    def poll_test(self):
        run = self.test
        if run is None or self.busy:
            return
        if not run.running:
            self.test_timer.stop()
            tail = run.log_tail()
            run.stop()
            self.test = None
            self.live_page.sync.reset()
            if run.watching:
                self.set_messages([(AMBER, "", [tr("LinuxCNC has stopped: the watching ended.")])])
            else:
                self.set_messages([(RED, "", [tr("The test stopped by itself (halrun ended):")] +
                                    tail.splitlines())])
            self.refresh()
            return
        try:
            m = run.pins("ecat.0.")
        except testmode.TestError:
            return
        self.service_pending()
        # every drive's way to OP and its first move, for the card Bring-up: once a second
        self.bringup_polls = getattr(self, "bringup_polls", 0) + 1
        if self.bringup_polls % 5 == 1:
            try:
                every = {n: p.value for n, p in run.pins("").items()}
            except testmode.TestError:
                every = {}
            if not run.watching:
                self.test_page.saw_every_drive(run, every)
            states = live_states(self.session.cfg, every)
            if states != self.live_states:
                self.live_states = states
                self.bus_page.list.fill()

        def get(n):
            n = halpins.named("ecat.0." + n)
            return m[n].value if n in m else "?"
        try:
            responding = int(get("slaves-responding"), 0)
        except ValueError:
            responding = "?"
        all_op = get("all-op") == "TRUE"
        set_pill(self.header.status, "● %s · %s · %s, %s%s" % (
            tr("Watching LinuxCNC") if run.watching else tr("Workbench"),
            tr("nothing moves") if run.watching else
            tr("drive can move") if any(dt.prepared for dt in self.drive_tests.values()) else "I/O",
            tr("all OP") if all_op else tr("NOT all OP"), tr("%s slaves") % responding,
            "" if get("link-up") == "TRUE" else tr(", link DOWN")),
            ("blue" if all_op else "red") if run.watching else "green" if all_op else "red")
        if self.tabs.currentWidget() is self.test_page:
            self.test_page.update_values()
        elif self.tabs.currentWidget() is self.live_page:
            live = self.live_page
            # the long-term monitoring's pins of every slave: all pins, every 2 s
            self.monitor_polls = getattr(self, "monitor_polls", 0) + 1
            if self.monitor_polls % 10 == 1:
                try:
                    every = {n: p.value for n, p in run.pins("").items()}
                except testmode.TestError:
                    every = {}
                live.sync.monitor = monitor_rows(self.session.cfg, every, live.sync.dc_seen)
                live.update_overview(every)
            live.sync.show_sync(lambda n: m["ecat.0." + n].value if "ecat.0." + n in m
                                else None, run.period)
            live.update_pins()
            live.apply_scope()

    # -- files

    def machine_ini(self):
        """The machine's INI file when one is chosen, else None. The
        configuration is then in it and Write is how it is kept (Save is for an
        INI file of the bus alone, without a machine)."""
        ini = self.session.ini_path
        return ini if ini and os.path.exists(ini) and not iniconfig.is_bus_only(ini) else None

    def keep_hint(self):
        """How a change is kept: Write with a machine, else Save."""
        return tr("write it into LinuxCNC to keep it") if self.machine_ini() else \
            tr("save the configuration to keep it")

    def ask_save(self):
        """True if it is fine to drop the configuration being edited."""
        if not self.session.dirty:
            return True
        machine = self.machine_ini()
        if machine:
            box = QMessageBox(QMessageBox.Question, TITLE,
                              tr("The configuration has changes that are not written into %s. "
                              "Write them?") % os.path.basename(machine), parent=self)
            write = box.addButton(tr("Write..."), QMessageBox.AcceptRole)
            drop = box.addButton(tr("Discard"), QMessageBox.DestructiveRole)
            box.addButton(QMessageBox.Cancel)
            box.exec_()
            if box.clickedButton() is write:
                return self.write_into_linuxcnc()
            return box.clickedButton() is drop
        r = QMessageBox.question(self, TITLE, tr("The configuration has changes that are not saved. "
                                 "Save them?"), QMessageBox.Save | QMessageBox.Discard |
                                 QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return self.save()
        return r == QMessageBox.Discard

    def start_dir(self):
        for p in (self.session.path, self.session.ini_path):
            if p:
                return os.path.dirname(os.path.abspath(p))
        return os.path.expanduser("~/linuxcnc/configs")

    def open_file(self):
        """The one way to an INI file (2026-12-14, the configuration is in it): a
        machine's INI file chooses the machine and opens the configuration it
        holds; one without it keeps the configuration shown (the bus's proposal)
        for it. An INI file of the bus alone (or an old ethercat.yaml) is opened."""
        path, _ = QFileDialog.getOpenFileName(self, tr("Open the INI file"), self.start_dir(),
                                              tr("INI file (*.ini);;Old EtherCAT configuration "
                                              "(*.yaml *.yml);;All files (*)"))
        if not path:
            return
        if iniconfig.is_ini(path) and not iniconfig.is_bus_only(path):
            named = integrate.ini_config(path)
            if named and os.path.exists(named):
                # the configuration in it (or the ethercat.yaml it names, offered into
                # it) replaces the one shown
                if not self.ask_save():
                    return
                self.session.cfg = self.session.path = self.session.saved = None
            self.set_ini(path)
            return
        if not self.ask_save():
            return
        self.load(path)

    choose_ini = open_file

    def write_into_linuxcnc(self):
        """Save with a machine chosen: Write on the LinuxCNC page (the
        configuration into its INI file, ecat's HAL files beside it). True when
        written."""
        self.show_tab(self.hal_page)
        self.hal_page.refresh()
        return bool(self.hal_page.write())

    def load(self, path):
        try:
            self.session.load(path)
        except Exception as e:
            QMessageBox.warning(self, TITLE, tr("Cannot read %s:\n%s") % (path, e))
            return False
        self.check()
        self.refresh()
        return True

    def import_xml(self):
        if not self.ask_save():
            return
        path, _ = QFileDialog.getOpenFileName(self, tr("Import an lcec XML file"), self.start_dir(),
                                              tr("lcec configuration (*.xml);;All files (*)"))
        if not path:
            return
        try:
            notes = self.session.import_xml(path)
        except Exception as e:
            QMessageBox.warning(self, TITLE, tr("Cannot import %s:\n%s") % (path, e))
            return
        if not self.session.bus:
            notes.insert(0, tr("the bus was not read: imported from the XML file alone"))
        self.check(extra=["Import: %s" % n for n in notes])
        self.refresh()

    def save(self):
        if self.machine_ini():
            return self.write_into_linuxcnc()
        if not self.session.path or not iniconfig.is_ini(self.session.path):
            # an old ethercat.yaml is not written again: saved as an INI file
            return self.save_as()
        return self._save(self.session.path)

    def save_as(self):
        # the machine's INI file, or an INI file of the bus alone (loaded by hand)
        start = self.session.path if iniconfig.is_ini(self.session.path) else (
            self.session.ini_path or os.path.join(self.start_dir(), "ethercat.ini"))
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the EtherCAT configuration"), start,
                                              tr("EtherCAT configuration (*.ini)"))
        if path and not iniconfig.is_ini(path):
            path += ".ini"
        if path and os.path.exists(path) and not iniconfig.is_bus_only(path):
            # a machine's INI file: that is choosing the machine and Write, which shows
            # what changes (2026-12-14: Save as into ecat-try-5 dropped its joints unasked)
            return self.write_into_machine(path)
        return self._save(path) if path else False

    def write_into_machine(self, ini):
        """The configuration shown written into a machine's INI file chosen as
        the place to save it: the machine chosen, then Write. One that already
        has a configuration is replaced only when the user says so."""
        s = self.session
        if integrate.ini_config(ini):
            n = len(integrate.joints(s.cfg))
            if QMessageBox.warning(
                    self, TITLE, tr("%s is a machine's INI file that has an EtherCAT configuration "
                    "already. Writing this one into it replaces that one, with its joints and "
                    "connections: this one has %s.\n\nOpen the INI file... opens the one it "
                    "has instead.\n\nWrite this configuration into it?") % (
                        os.path.basename(ini), tr("no joints") if not n else
                        ntr("%d joint", "%d joints", n) % n),
                    QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
                return False
        self.set_ini(ini, open_config=False)
        return self.write_into_linuxcnc()

    def _save(self, path):
        changed = [p for p in self.session.changed_on_disk() if p == path or p != self.session.path]
        if changed and QMessageBox.warning(
                self, TITLE, tr("%s changed on disk since EtherCAT Setup read it. Saving writes what "
                "is shown here over it.\n\nSave anyway?") % ", ".join(os.path.basename(p) for p in changed),
                QMessageBox.Save | QMessageBox.Cancel) != QMessageBox.Save:
            return False
        existed = os.path.exists(path)
        folder = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(folder):
            if QMessageBox.question(
                    self, TITLE, tr("The folder does not exist:\n%s\n\nCreate it and save %s there?")
                    % (folder, os.path.basename(path)),
                    QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
                return False
            try:
                os.makedirs(folder)
            except OSError as e:
                QMessageBox.warning(self, TITLE, tr("Cannot create %s:\n%s") % (folder, e))
                return False
        try:
            self.session.save(path)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, TITLE, str(e))
            self.check()
            return False
        self.status(tr("Wrote %s%s") % (path, tr(" (the old file is %s.bak)") % path if existed else ""))
        self.refresh(keep_page=True)
        return True

    def check_disk(self):
        """The YAML or the INI file changed on disk (edited by hand): read them
        again. With changes here not saved, ask first; Keep mine asks no more
        until the files change again."""
        s = self.session
        if self.disk_asking or self.busy or self.test is not None or QApplication.activeModalWidget():
            return
        changed = s.changed_on_disk()
        if not changed:
            return
        names = ", ".join(os.path.basename(p) for p in changed)
        if s.dirty:
            self.disk_asking = True
            try:
                r = QMessageBox.question(
                    self, TITLE, tr("%s changed on disk (edited outside EtherCAT Setup).\n\nRead it "
                    "again? What was changed here and not saved is dropped. Keep mine keeps what "
                    "is shown here; saving then writes it over the file.") % names,
                    QMessageBox.Yes | QMessageBox.No)
            finally:
                self.disk_asking = False
            if r != QMessageBox.Yes:
                s.stamp()
                self.status(tr("Kept what is shown here; %s on disk differs") % names)
                return
        try:
            s.reload()
        except Exception as e:      # a half-written file: try again at the next tick
            self.status(tr("%s changed on disk and cannot be read yet: %s") % (names, e))
            return
        self.check()
        self.refresh(keep_page=True)
        self.status(tr("%s changed on disk: read again") % names)

    def make_try_config(self):
        """A LinuxCNC configuration to try the bus in (tryconfig): AXIS, a
        joint per CSP drive in bus order, the scales guessed, careful limits.
        Written into a new folder, then opened here as the machine."""
        from . import tryconfig
        s = self.session
        if s.cfg is None:
            self.status(tr("Read the bus first: the configuration to try is made from it"))
            return
        # the configuration shown goes into the new one: nothing to save first. Only a
        # machine's changes not written into it are asked about (2026-12-14: the question
        # opened Save as, and a file of the bus alone was saved before the configuration
        # to try was made, which the user took for the configuration)
        if self.machine_ini() and not self.ask_save():
            return
        # where: the user's choice, the first free ecat-try[-n] offered (the user,
        # 2026-12-14: "låt mej spara där jag väljer")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Where to make the configuration to try - %s") % TITLE,
            os.path.join(tryconfig.free_folder(), tryconfig.NAME + ".ini"),
            tr("LinuxCNC INI file (*.ini)"))
        if not path:
            return
        if not iniconfig.is_ini(path):
            path += ".ini"
        p = tryconfig.make(s.cfg, directory=os.path.dirname(os.path.abspath(path)),
                           ini_name=os.path.basename(path))
        if p.errors:
            QMessageBox.warning(self, TITLE, tr("No configuration to try can be made:\n\n%s")
                                % "\n".join("- " + e for e in p.errors))
            return
        by = {j["joint"]: j.get("slave") for j in integrate.joints(p.cfg)}
        rows = ["%s: %s" % (x, tr("simulated (no drive)") if n in p.simulated else
                            by[n] + (tr(", scale guessed") if n in p.guessed else ""))
                for n, x in enumerate(p.letters)]
        if QMessageBox.question(
                self, TITLE, tr("Make a LinuxCNC configuration to try the bus in?\n\n%s\n\n"
                "AXIS, the axes in bus order:\n%s\n\nWhat the bus cannot say is guessed: "
                "jog each axis in AXIS and see whether the order, the direction and the "
                "distance are right, then put them right here (Joints card) or in the INI "
                "file. Slow, +-%g around where each axis is homed; homing does not move.\n\n"
                "The e-stop is only in the program (F1). No input of the machine stops it."
                "%s") % (os.path.join(p.directory, p.ini_name), "\n".join("  " + r for r in rows), tryconfig.TRAVEL,
                        "".join("\n\n" + n[0].upper() + n[1:] + "." for n in p.notes)),
                QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
            return
        try:
            ini, written = tryconfig.write(p)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, TITLE, tr("Not all was written:\n%s") % e)
            return
        # the configuration is the INI file's [ETHERCAT] (branch ini-config)
        if self.load(ini):
            self.set_ini(ini)
        self.status(tr("Made %s: start it with  linuxcnc %s") % (p.directory, ini))
        QMessageBox.information(
            self, TITLE, tr("Made in %s:\n%s\n\nStart it with\n\n  linuxcnc %s\n\n"
            "or from LinuxCNC's configuration picker (My Configurations, %s).") % (
                p.directory, "\n".join("  " + os.path.basename(x) for x in written), ini,
                os.path.basename(p.directory)))

    def can_start_linuxcnc(self):
        """Whether Start LinuxCNC can be pressed now: an INI file, nothing
        started or watched yet (start_linuxcnc says what else is missing)."""
        ini = self.session.ini_path
        return (bool(ini) and os.path.exists(ini) and self.session.cfg is not None
                and not self.busy and self.lcnc_started is None
                and self.owner != busowner.LINUXCNC
                and not (self.test is not None and self.test.watching))

    def start_linuxcnc(self):
        """Start LinuxCNC with the machine's INI file (lcncstart; any
        configuration since 2026-12-14, the user): the workbench stopped
        first, then watched read only once ecat is loaded."""
        s = self.session
        ini = s.ini_path
        if not ini or not os.path.exists(ini):
            self.status(tr("Choose the machine's INI file first"))
            return
        stale = self.linuxcnc_stale()
        if stale:
            QMessageBox.information(self, TITLE, tr("Write into LinuxCNC first: %s") % stale)
            return

        def launch():
            why = lcncstart.why_not(ini)
            if why:
                QMessageBox.warning(self, TITLE, tr("LinuxCNC is not started: %s.") % why)
                return
            try:
                self.lcnc_started = lcncstart.Started(ini)
            except OSError as e:
                QMessageBox.warning(self, TITLE, tr("LinuxCNC could not be started: %s") % e)
                return
            self.lcnc_watch_pending = True
            self.lcnc_timer.start()
            self.status(tr("Starting LinuxCNC with %s (its messages in %s)")
                        % (os.path.basename(ini), self.lcnc_started.log))
            self.refresh(keep_page=True)
        if self.test is not None:
            if QMessageBox.question(
                    self, TITLE, tr("The workbench has the bus. Stop it (the drives' own limits are "
                    "written back) and start LinuxCNC?"),
                    QMessageBox.Yes | QMessageBox.Cancel) != QMessageBox.Yes:
                return
            self.stop_test(then=launch)
            return
        launch()

    def note_linuxcnc_texts(self, st):
        """LinuxCNC's errors and warnings about EtherCAT (lcncstart.texts) among
        the window's messages: the event log, the slave's messages, the dot on
        the Bus tab. The status bar names a new one."""
        got = lcncstart.texts(st.lines)
        if len(got) > len(self.lcnc_texts):
            t = got[-1]
            self.status(tr("LinuxCNC: ") + t.text)
        self.lcnc_texts = got

    def check_started_linuxcnc(self):
        """Every second while a LinuxCNC this window started runs: watch it once
        ecat is loaded; say so when it has stopped."""
        st = self.lcnc_started
        if st is None:
            self.lcnc_timer.stop()
            return
        code = st.exited()
        if code is None:
            st.read()
        self.note_linuxcnc_texts(st)
        if code is not None:
            self.lcnc_timer.stop()
            self.lcnc_started, self.lcnc_watch_pending = None, False
            if self.test is not None and self.test.watching:
                self.stop_test()
            if code == 0:
                self.status(tr("LinuxCNC has stopped: the workbench can start again"))
            else:
                tail = st.tail()
                QMessageBox.warning(self, TITLE, tr("LinuxCNC stopped with exit code %d. %s") % (
                    code, tr("What it said (all of it in %s):\n\n%s") % (st.log, tail) if tail
                    else tr("Its messages are in the window LinuxCNC showed when it stopped.")))
            self.update_owner()
            self.refresh(keep_page=True)
            return
        if not self.lcnc_watch_pending or self.busy or self.test is not None:
            return
        if lcncstart.ecat_loaded():
            self.lcnc_watch_pending = False
            self.start_watch()
        elif time.monotonic() - st.since > 120:
            self.lcnc_watch_pending = False
            self.status(tr("LinuxCNC runs, but ecat is not loaded in it yet: Watch LinuxCNC by hand "
                        "when it is"))

    def set_ini(self, path, open_config=True):
        """Use an INI file; for the .expanded file LinuxCNC writes, offer the
        INI file it is made from. open_config: open the configuration it has
        when none is open (not when the one shown is to be written into it)."""
        src = integrate.expanded_source(path)
        if src and QMessageBox.question(
                self, TITLE, tr("%s is the file LinuxCNC writes from %s at every start, with its "
                "#INCLUDEs in place. It is not up to date until the next start, and what is "
                "written into it is lost then.\n\nUse %s instead?") % (
                    os.path.basename(path), os.path.basename(src),
                    os.path.basename(src))) == QMessageBox.Yes:
            path = src
        period = servo_period(path)
        self.session.ini_path = path
        self.session.period_from_ini = period is not None
        if period is not None:
            self.session.period = period
        self.session.use_ini_scales()
        self.refresh(keep_page=True)
        self.bus_page.master.show_config()
        if open_config:
            self.open_ini_config()

    def open_ini_config(self):
        """With no file open, open the configuration the INI file names
        ([ETHERCAT]CONFIG): what LinuxCNC runs. A new configuration with
        changes is dropped only when the user says so."""
        s = self.session
        if s.path or not s.ini_path:
            return
        path = integrate.ini_config(s.ini_path)
        if not path or not os.path.exists(path):
            return
        if s.dirty and QMessageBox.question(
                self, TITLE, tr("%s names %s, the configuration LinuxCNC runs with.\n\nOpen it? "
                "The new configuration shown now is not saved and is dropped.") % (
                    os.path.basename(s.ini_path), path),
                QMessageBox.Open | QMessageBox.Cancel) != QMessageBox.Open:
            return
        if self.load(path) and self.isVisible():
            self.offer_into_ini()

    def offer_into_ini(self):
        """The configuration the INI file names is a file of its own
        (ethercat.yaml): offer to move it into the INI file's [ETHERCAT], with
        the changes shown first. Asked once per file and session."""
        s = self.session
        old = s.yaml_to_move()
        if not old or old in self.into_ini_asked or not self.offer_into_ini_now():
            return
        self.into_ini_asked.add(old)
        try:
            p = s.into_ini_plan()
        except (OSError, ValueError) as e:
            self.status(tr("Cannot plan the move into %s: %s") % (os.path.basename(s.ini_path), e))
            return
        if p.errors:
            self.status(tr("Not moved into %s: %s") % (os.path.basename(s.ini_path), "; ".join(p.errors)))
            return
        out = []
        integrate.describe(p, out.append)
        ini = os.path.basename(s.ini_path)
        dlg = IntoIniDialog(self)
        dlg.setWindowTitle(tr("Into the INI file - %s") % TITLE)
        dlg.resize(900, 650)
        dl = QVBoxLayout(dlg)
        lead = QLabel(
            tr("The configuration is in %s. EtherCAT Setup now keeps it in %s itself: the bus in "
            "its [ETHERCAT] section, the joints and connections in EtherCAT Setup's HAL files, so that "
            "there is one place for each and a line changed by hand applies. %s is kept as "
            "%s.bak.%s\n\nThe changes:") % (
                os.path.basename(old), ini, os.path.basename(old), os.path.basename(old),
                ("\n\n" + "\n".join(p.lost))
                if p.edited else ""))
        lead.setWordWrap(True)
        dl.addWidget(lead)
        text = QPlainTextEdit("\n".join(out))
        text.setReadOnly(True)
        text.setFont(mono())
        dl.addWidget(text)
        box = QDialogButtonBox()
        box.addButton(tr("Move into %s") % ini, QDialogButtonBox.AcceptRole)
        box.addButton(tr("Not now"), QDialogButtonBox.RejectRole)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        dl.addWidget(box)
        if dlg.exec_() != QDialog.Accepted:
            return
        try:
            written = s.move_into_ini(p)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, TITLE, tr("Not all was written:\n%s") % e)
            return
        self.check()
        self.refresh()
        self.status(tr("Moved into %s: %s") % (ini, ", ".join(os.path.basename(x) for x in written)))

    @staticmethod
    def offer_into_ini_now():
        """Whether to offer the move (tests that build a window ask for it: a
        modal dialog would wait for nobody there)."""
        return MainWindow.OFFER_INTO_INI if MainWindow.OFFER_INTO_INI is not None \
            else not os.environ.get("ECATSETUP_TEST_STATE")

    def news(self):
        """(errors, warnings) among the recorder's events and the master's
        messages (the recorder's and the idle master's) since the Diagnose
        tab was last shown."""
        return self.news_lines()[:2]

    def news_lines(self):
        """(errors, warnings, the first new one as a line or None). What came
        with a stop (events.stop_began) is no news."""
        found = []
        try:
            log = events.read(events.PATH)
        except events.EventsError:
            log = None
        if log is not None:
            notes = events.annotate(log.events, events.names_of(self.session.cfg))
            began = events.stop_began(log.events)
            found += [(e.time,) + notes[e.index] for e in log.events]
            found += [(t.time,) + events.text_shown(t, n, began) for t, n in events.folded(log.texts or [])]
        found += [(t.time, t.severity, events.text_line(t, n))
                  for t, n in events.folded(self.master_log.texts() + self.lcnc_texts)]
        new = sorted(f for f in found if f[0] > self.news_seen and f[1] != "info")
        sevs = [f[1] for f in new]
        first = "%s %s" % (events.stamp(new[0][0])[11:], new[0][2]) if new else None
        return sevs.count("error"), sevs.count("warn"), first

    def update_owner(self, refresh=True):
        """Who drives the bus now (busowner); the window is laid out again when
        that changed."""
        log = getattr(self, "master_log", None)
        pid, lcnc = self.processes()
        pid = (log.pid if log else None) or pid
        if not pid and not lcnc and self.test is None and not self.busy:
            # another master that answers (the kernel's, or one this process
            # cannot see) counts as the idle master
            try:
                tool.master_mac()
                pid = -1
            except tool.ToolError:
                pass
        state = busowner.owner(self.test, pid, lcnc)
        if state == self.owner:
            return
        self.owner = state
        if refresh and not self.busy:
            self.refresh(keep_page=True)
            # Run shows the workbench or LinuxCNC's pins, as the owner says
            if QStackedWidget.currentWidget(self.tabs) is self.bus_page:
                self.show_current()

    def linuxcnc_stale(self):
        """Why the configuration folder of the INI file is behind the
        configuration (what Write would change), or None: no INI file, or
        nothing to write."""
        s = self.session
        ini = s.ini_path
        if s.cfg is None or not ini or not os.path.exists(ini) or self.busy:
            return None
        name = self.hal_page.yaml_name()
        try:
            p = integrate.plan(ini, s.cfg, name, s.drive_max_counts())
            if integrate.in_ini(ini, name):
                same = True     # in the INI file's [ETHERCAT]: the plan's INI change says it
            else:
                with open(os.path.join(os.path.dirname(os.path.abspath(ini)), name)) as f:
                    same = f.read() == s.dumps()
        except OSError:
            p, same = None, False
        if p is not None and p.errors:
            return None     # nothing can be written yet: the HAL page says why
        changed = [c.name for c in (p.changes if p else []) if c.kind != "remove"]
        if not same:
            changed.insert(0, name)
        if not changed:
            return None
        return tr("Write would change %s in %s.") % (", ".join(changed),
                                                os.path.dirname(os.path.abspath(ini)))

    def go_write(self):
        """The header's \"not written\" label: to the HAL page's Apply card."""
        self.show_tab(self.hal_page)
        QTimer.singleShot(0, self.hal_page.to_apply)

    @staticmethod
    def processes():
        """(the idle master's pid or None, whether LinuxCNC runs): what
        update_owner sees of this computer (the tests give their own)."""
        return masterlog.free_master_pid(), masterstart.linuxcnc_running()

    def owner_menu(self, where):
        """The header label's menu: what runs, and what can be started or
        stopped from here."""
        self.update_owner()
        menu = QMenu(self)
        info = menu.addAction(busowner.explain(self.owner, masterkind.is_kernel()))
        info.setEnabled(False)
        menu.addSeparator()

        def item(text, slot, action=None, enabled=True):
            a = menu.addAction(text)
            why = busowner.why_not(action, self.owner) if action else None
            a.setEnabled(enabled and why is None and not self.busy)
            if why:
                a.setText("%s  (%s)" % (text, why))
            a.triggered.connect(slot)
            return a
        if self.owner == busowner.WORKBENCH:
            item(tr("Stop the workbench"), self.stop_test)
        elif self.owner == busowner.WATCHING:
            item(tr("Stop watching"), self.stop_test)
        else:
            item(tr("Start the master..."), lambda: self.offer_master_start(force=True), "start-master")
            item(tr("Start the workbench"), self.start_test, "workbench",
                 enabled=self.session.cfg is not None)
            item(tr("Watch LinuxCNC"), self.start_watch, "watch",
                 enabled=self.session.cfg is not None)
        if not masterkind.is_kernel():      # the kernel master never goes away
            menu.addSeparator()
            again = menu.addAction(tr("Start the idle master again after the workbench"))
            again.setCheckable(True)
            again.setChecked(master_back_wanted())
            again.toggled.connect(set_master_back)
        menu.exec_(where)

    def master_back(self):
        """After the workbench: the idle master does not come back by itself.
        Start it again without asking when that is wanted and sudo needs no
        password; otherwise offer it. The kernel master stays loaded: nothing to do."""
        if masterkind.is_kernel():
            return
        if not master_back_wanted() or masterstart.linuxcnc_running():
            QTimer.singleShot(0, self.offer_master_start)
            return
        p = masterstart.plan(self.session.cfg)
        if p.needs_interface:
            QTimer.singleShot(0, self.offer_master_start)
            return

        def work(progress):
            progress(tr("Starting the idle master again..."))
            return masterstart.run(p, noninteractive=True)

        def done(result):
            ok, message = result
            if not ok:
                self.set_messages([(AMBER, "", [tr("The idle master could not be started again "
                                                "by itself:")] + message.splitlines())])
                QTimer.singleShot(0, lambda: self.offer_master_start(force=True))
                return
            self.status(tr("The idle master runs again: the slaves wait in PREOP"))
            self.update_owner()
        self.run(tr("Starting the idle master again..."), work, done)

    def check_news(self):
        """Every 2 s: follow the idle master, see who drives the bus, and
        mark the Bus, Diagnose."""
        if self.pending_language is not None and self.language_waits_for() is None:
            self.take_language()
        self.master_log.poll()
        self.update_owner()
        if self.tabs.currentWidget() is self.trouble_page:
            self.seen_news()
        else:
            self.show_news(*self.news_lines())

    def open_news(self):
        """The Bus, Diagnose was opened: with news, the event log card shows
        what is new in bold."""
        errors, warnings = self.news()
        since = self.news_seen
        self.seen_news()
        if errors or warnings:
            self.trouble_page.show_new(since)

    def seen_news(self):
        self.news_seen = time.time()
        self.show_news(0, 0)

    def show_news(self, errors, warnings, first=None):
        """A red (errors) or amber (warnings only) dot on the Bus tab and its
        Diagnose mode."""
        self.news_shown = (errors, warnings, first)     # made again with the window (language)
        i = self.tabs.indexOf(self.bus_page)
        bar = self.tabs.bar
        if not errors and not warnings:
            if self.news_mark is not None:
                bar.setTabButton(i, QTabBar.RightSide, None)
                self.news_mark = None
            bar.setTabToolTip(i, "")
            self.bus_page.mark_mode("diagnose", "")
            return
        self.bus_page.mark_mode("diagnose", "●")
        if self.news_mark is None:
            self.news_mark = QLabel("●")
            bar.setTabButton(i, QTabBar.RightSide, self.news_mark)
        self.news_mark.setStyleSheet("color: %s; font-size: 14px;" % (RED if errors else AMBER).name())
        parts = ([ntr("%d error", "%d errors", errors) % errors] if errors else []) + \
                ([ntr("%d warning", "%d warnings", warnings) % warnings] if warnings else [])
        tip = tr("New since last looked at: %s from the master or the event log%s.\n" \
              "Bus, the master, Diagnose: the event log card shows them in bold.") % (
                  tr(" and ").join(parts), tr(", the first:\n") + first if first else "")
        bar.setTabToolTip(i, tip)
        self.news_mark.setToolTip(tip)

    def closeEvent(self, event):
        if self.busy or not self.ask_save():
            event.ignore()
            return
        self.news_timer.stop()
        self.master_log.close()
        if getattr(self, "device_dialog", None) is not None:
            self.device_dialog.close()
        tp = self.timing_page
        if tp.worker is not None:
            # a measurement runs: stop it, so that halrun and the HAL lines it added go
            tp.stop()
            tp.worker.wait(30000)
        if self.test is not None:
            self.test_timer.stop()
            self.test.disable_drives()
            for dt in self.drive_tests.values():
                dt.restore()
            self.drive_tests = {}
            tuning.undo_all(_writer)
            self.test.stop()
            self.heartbeat.stop()
            self.pending_timer.stop()
            self.test = None
            self.live_page.sync.reset()
        event.accept()


def main(path=None, esi_paths=(), ini_path=None, mode="csp", read_bus=True):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    use_point()
    app.setApplicationName(TITLE)
    # the ESI folders given before, then those on the command line
    esi_paths = list(dict.fromkeys(settings.esi_folders() + list(esi_paths)))
    # ESI files not read before take a while (Beckhoff's set: about a minute, once;
    # then they come from the cache): say so instead of showing nothing
    notice = None
    n, size = esi.uncached(esi_paths)
    if size > 20 * 1024 * 1024:
        notice = QLabel(tr("EtherCAT Setup: reading %d ESI files (%d MB) for the first time.\n"
                        "This takes about %d s once; later starts take them from a cache.")
                        % (n, size // (1024 * 1024), max(5, size // (25 * 1024 * 1024))))
        notice.setWindowTitle(TITLE)
        notice.setContentsMargins(24, 18, 24, 18)
        notice.show()
        app.processEvents()
    if path and not ini_path and os.path.exists(path) and iniconfig.is_ini(path) \
            and not iniconfig.is_bus_only(path):
        # a machine's INI file on the command line chooses the machine, as Open the
        # INI file... does (it was only read as the configuration: the LinuxCNC page
        # asked for an INI file, 2026-12-17)
        ini_path, path = os.path.abspath(path), None
    win = MainWindow(Session(esi_paths, ini_path, mode))
    if notice is not None:
        notice.close()
    if path:
        if os.path.exists(path):
            win.load(path)
        else:
            win.session.path = path
    elif ini_path:
        # no file given: the one the INI file names, as LinuxCNC runs it
        win.open_ini_config()
    win.show()
    # a configuration of its own (ethercat.yaml) the INI file names: offered into the INI file
    QTimer.singleShot(400, win.offer_into_ini)
    if ini_path and integrate.expanded_source(ini_path):
        QTimer.singleShot(300, lambda: win.set_ini(ini_path))
    if read_bus:
        win.read_bus()          # offers to put back left values once the bus is read
    else:
        win.restore_offered = True
        QTimer.singleShot(500, win.offer_restore)
    from . import quirks
    quirks.load()
    if quirks.problems:
        QTimer.singleShot(700, lambda: QMessageBox.warning(
            win, TITLE, tr("Device files that could not be read (they are not used):\n\n")
            + "\n".join(quirks.problems)))
    return app.exec_()
