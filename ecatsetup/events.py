"""The flight recorder of the ecat component: reading its file.

The component keeps time-stamped events of the bus in a ring buffer in a
memory-mapped file (component/ecat_events.h), /dev/shm/ecat-events, and
the previous run's as /dev/shm/ecat-events.prev. They can be read while
LinuxCNC runs and after it has stopped. The layout here must match
ecat_events.h (VERSION).

From version 2 the file also keeps the master's own messages (its log,
such as "EtherCAT WARNING 0-2: Slave seems not to support distributed
clocks!"), up to level info, in a second ring after the events.
"""

import os
import re
import struct
import time
from dataclasses import dataclass, replace

from . import diagnose
from .i18n import N_, ntr, tr

PATH = os.environ.get("ECAT_EVENTS") or "/dev/shm/ecat-events"
MAGIC = 0x56454345
VERSION = 2
VERSIONS = (1, 2)       # version 1 has no messages
HEADER = struct.Struct("<IIIIQQII256s")
RECORD = struct.Struct("<QQHhIII")
TEXT_HEADER = struct.Struct("<QII")      # after the events: next, count, record size
TEXT_LEN = 216
TEXT = struct.Struct("<QQiI%ds" % TEXT_LEN)
# syslog levels of the master's messages
LEVELS = {0: "error", 1: "error", 2: "error", 3: "error", 4: "warn"}

START, ACTIVATED, STOP = 1, 2, 3
LINK, MASTER_AL, RESPONDING, WC = 10, 11, 12, 13
SLAVE_AL, SLAVE_ONLINE, SLAVE_OP, DC_SYNC = 20, 21, 22, 23
DRIVE_FAULT, DRIVE_BLOCK, DRIVE_CLEAR, PARAM_WRITE = 30, 31, 32, 33
# b of PARAM_WRITE (ECAT_PARAM_* in ecat_events.h)
PARAM_WRITTEN, PARAM_REFUSED, PARAM_MISFIT = 0, 1, 2
GUARD, LATE, SHIFT, TAKE_DOWN = 40, 41, 42, 43
# long-term monitoring (component/ecat_monitor_core.h): a code is kind << 8 | port
MON_DC, MON_DC_OVER, MON_ONSET, MON_SUM, MON_WC, MON_START, MON_WATCH = 50, 51, 52, 53, 54, 55, 56
MONITOR_EVENTS = (MON_DC, MON_DC_OVER, MON_ONSET, MON_SUM, MON_WC, MON_WATCH)
# ECAT_EV_MON_WATCH's a: bit i the counter of index i (ecat_monitor_core.c code_of), and the DC clock
MON_INDEX_CODES = [k << 8 | p for k in (1, 2, 3) for p in range(4)] + [k << 8 for k in range(4, 10)]
MON_WATCH_DC = 1 << 18
MON_WC_CODE = 0xFF00          # the master's cycles with the working counter not complete (MON_WC)
MON_FRAMES_LOST = 10        # the kind of the master's lost frames (slave -1)
MON_PERIOD_S = 600          # ECAT_MON_PERIOD_S: the summaries' period
MON_DC_LIMIT_NS = 1000      # ECAT_MON_DC_LIMIT_NS
# kind: (what, severity when it grows)
MON_KINDS = {
    1: (N_("rx errors (invalid frames received)"), "warn"),
    2: (N_("phy errors (the physical layer)"), "warn"),
    3: (N_("link lost"), "error"),
    4: (N_("frames the chip could not process (0x030C)"), "warn"),
    5: (N_("PDI errors, the bus to the slave's processor (0x030D)"), "warn"),
    6: (N_("process data watchdog expired: outputs late (0x0442)"), "warn"),
    7: (N_("PDI watchdog expired: the slave's processor stopped answering (0x0443)"), "error"),
    8: (N_("SM events missed: a frame came after the slave's cycle started (0x1C32:0B)"), "warn"),
    9: (N_("cycles too short for the slave (0x1C32:0C)"), "warn"),
    10: (N_("frames lost (sent by the master, never came back)"), "warn"),
}

# how serious an event is, for the window: "info", "warn" or "error"
WC_STATES = {0: N_("zero"), 1: N_("incomplete"), 2: N_("complete")}
GUARD_STATES = {0: N_("the servo thread runs the bus again"), 1: N_("the servo thread stopped; "
                "taking the slaves to PREOP"), 2: N_("done")}
WHY_FOLLOWING_ERROR = 13   # the workbench's own check (ferror-max)
FAULT_REASONS = {
    1: N_("drive fault"), 2: N_("no valid process data (working counter, or the slave not in OP)"),
    3: N_("\"Operation enabled\" not reached in time"), 4: N_("the drive left \"Operation enabled\""),
    5: N_("watchdog (the heartbeat stopped)"), 6: N_("mode not reported, not changed or not stopped in time"),
    7: N_("a command that is not a number (NaN, infinite) or a mode not in the file"),
    8: N_("homing error"), 9: N_("homing not done in time"), 10: N_("PP move not done in time"),
    11: N_("the master's DC sync check timed out"),
    12: N_("moved more than home-max-travel while homing"),
    13: N_("following error above ferror-max (the workbench's check)")}


class EventsError(Exception):
    pass


@dataclass
class Event:
    index: int
    time: float         # seconds since the epoch
    type: int
    slave: int          # position; -1 for the master
    a: int
    b: int


# "EtherCAT ERROR 0-2: ...", "EtherCAT WARNING 0-main-2: ...", "EtherCAT 0-2: ..."
_SLAVE_TEXT = re.compile(r"EtherCAT(?: [A-Z]+)? \d+-(?:[A-Za-z]+-)?(\d+): ")


@dataclass
class Text:
    """One of the master's messages."""
    index: int
    time: float         # seconds since the epoch
    level: int          # syslog level: 3 error, 4 warning, 6 info
    text: str
    source: str = ""    # "" from the recorder (ecat), else e.g. "idle master" (masterlog.py)

    @property
    def slave(self):
        """The position of the slave it is about, or None."""
        m = _SLAVE_TEXT.match(self.text)
        return int(m.group(1)) if m else None

    @property
    def severity(self):
        return LEVELS.get(self.level, "info")


@dataclass
class Log:
    path: str
    start: float
    period_ns: int
    pid: int
    config: str
    total: int          # events written since the start
    events: list        # [Event], oldest first; the oldest may have been overwritten
    texts: list = None  # [Text], the master's messages, oldest first (None: version 1)
    texts_total: int = 0

    @property
    def lost(self):
        return self.total - len(self.events)

    @property
    def running(self):
        """Whether the process that writes it still runs."""
        try:
            with open("/proc/%d/cmdline" % self.pid, "rb") as f:
                return b"rtapi_app" in f.read()
        except OSError:
            return False


def read(path=PATH):
    """The log in a recorder file."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise EventsError(tr("no event log at %s (%s): ecat has not run since the computer "
                          "started, or is older than this program") % (path, e.strerror))
    if len(data) < HEADER.size:
        raise EventsError(tr("%s is too short") % path)
    magic, version, n, size, start, nxt, period, pid, config = HEADER.unpack_from(data)
    if magic != MAGIC or version not in VERSIONS or size != RECORD.size:
        raise EventsError(tr("%s is not an event log of this version (%d)") % (path, VERSION))
    if len(data) < HEADER.size + n * size:
        raise EventsError(tr("%s is too short") % path)
    events = []
    for i in range(max(0, nxt - n), nxt):
        seq, t, typ, slave, a, b, _ = RECORD.unpack_from(data, HEADER.size + (i % n) * size)
        if seq == i + 1:
            events.append(Event(i, t / 1e9, typ, slave, a, b))
    log = Log(path, start / 1e9, period, pid, config.split(b"\0", 1)[0].decode(errors="replace"),
              nxt, events)
    if version >= 2:
        log.texts, log.texts_total = _texts(data, HEADER.size + n * size, path)
    return log


def _texts(data, at, path):
    """The master's messages of a version 2 file, from offset at."""
    if len(data) < at + TEXT_HEADER.size:
        raise EventsError(tr("%s is too short") % path)
    nxt, n, size = TEXT_HEADER.unpack_from(data, at)
    at += TEXT_HEADER.size
    if size != TEXT.size or len(data) < at + n * size:
        raise EventsError(tr("%s is not an event log of this version (%d)") % (path, VERSION))
    out = []
    for i in range(max(0, nxt - n), nxt):
        seq, t, level, _, raw = TEXT.unpack_from(data, at + (i % n) * size)
        if seq == i + 1:
            out.append(Text(i, t / 1e9, level, raw.split(b"\0", 1)[0].decode(errors="replace")))
    return out, nxt


# The master reads a slave's object dictionary entry by entry, every subindex up to
# the highest. An object with gaps in its subindexes (allowed; 0x1C32/0x1C33 of
# ETG.1020 have them) gives two warnings per gap: these are folded into one line.
_SDO_INFO_GAP = re.compile(r"EtherCAT WARNING (\d+-(?:[A-Za-z]+-)?\d+): SDO information error "
                           r"response while fetching SDO entry (0x[0-9A-Fa-f]{4}):[0-9A-Fa-f]{2}!$")
_SUBINDEX_ABORT = "SDO abort message 0x06090011:"


def _gaps_folded(texts):
    """texts with each run of "subindex does not exist" warnings of one slave
    as a single info line."""
    out = []
    i = 0
    while i < len(texts):
        m = _SDO_INFO_GAP.match(texts[i].text)
        if m is None:
            out.append(texts[i])
            i += 1
            continue
        tag, objects, n, first = m.group(1), [], 0, texts[i]
        while i < len(texts):
            m = _SDO_INFO_GAP.match(texts[i].text)
            if m is None or m.group(1) != tag:
                break
            n += 1
            if m.group(2).upper() not in objects:
                objects.append(m.group(2).upper())
            i += 1
            if i < len(texts) and texts[i].text.startswith("EtherCAT WARNING %s: %s" % (tag, _SUBINDEX_ABORT)):
                i += 1
        out.append(Text(first.index, first.time, 6, ntr(
            "EtherCAT %s: object dictionary: %d subindex of %s does not exist (gaps in the numbering, "
            "which is allowed; the master asks for every subindex up to the highest)",
            "EtherCAT %s: object dictionary: %d subindexes of %s do not exist (gaps in the numbering, "
            "which is allowed; the master asks for every subindex up to the highest)", n) % (
                tag, n, ", ".join(o.replace("0X", "0x") for o in objects)), first.source))
    return out


def folded(texts):
    """[(Text, times)]: a message repeated right after itself is shown once, and
    the warnings about gaps in an object's subindexes as one line."""
    out = []
    for t in _gaps_folded(list(texts)):
        if out and out[-1][0].text == t.text and out[-1][0].level == t.level:
            out[-1][1] += 1
        else:
            out.append([t, 1])
    return [(t, n) for t, n in out]


def text_line(t, times=1):
    """A master's message as shown: the text, and how often it came."""
    return "%s: %s%s" % (tr(t.source or "master"), t.text, tr(" (%d times)") % times if times > 1 else "")


def slave_texts(log, position):
    """The master's messages about one slave, oldest first, folded. Those
    that came with the stop (stop_began) are info, marked so."""
    began = stop_began(log.events)
    return folded([replace(t, level=6, text=t.text + tr(AT_STOP))
                   if at_stop(t, began) and t.severity != "info" else t
                   for t in (log.texts or []) if t.slave == position])


def slave_messages(position, paths=None):
    """The master's messages about a slave from the latest run that has any:
    (path, [(Text, times)]); (None, []) if no run has any."""
    for path in paths or (PATH, PATH + ".prev"):
        try:
            found = slave_texts(read(path), position)
        except EventsError:
            continue
        if found:
            return path, found
    return None, []


def merged(log, events=None, texts=None):
    """Events and the master's messages in time order: [("event", Event) or
    ("text", (Text, times))]."""
    evs = log.events if events is None else events
    tx = folded(log.texts or []) if texts is None else texts
    # what is monitored is for the Long-term counters card, not a line of the log
    rows = [(e.time, 0, e.index, ("event", e)) for e in evs if e.type != MON_WATCH]
    rows += [(t.time, 1, t.index, ("text", (t, n))) for t, n in tx]
    return [r[3] for r in sorted(rows, key=lambda r: r[:3])]


def _wc(v):
    return tr(WC_STATES[v]) if v in WC_STATES else v


def _al(state):
    s = diagnose.AL_STATES.get(state & 0x0F, "0x%X" % (state & 0x0F))
    return s + (" + ERROR" if state & 0x10 else "")


def _states(bits):
    names = [n for b, n in ((1, "INIT"), (2, "PREOP"), (4, "SAFEOP"), (8, "OP")) if bits & b]
    return "+".join(names) or tr("none")


def text(e, names=None, minutes=None):
    """(severity, text) of an event; names: {position: slave name}."""
    who = tr("master") if e.slave < 0 else tr("slave %d (%s)") % (e.slave, names[e.slave]) \
        if names and e.slave in names else tr("slave %d") % e.slave
    t = e.type
    if t == START:
        return "info", ntr("ecat loaded, %d slave in the file", "ecat loaded, %d slaves in the file", e.a) % e.a
    if t == ACTIVATED:
        return "info", tr("master activated, servo period %d us") % (e.a // 1000)
    if t == STOP:
        return "info", tr("ecat unloading")
    if t == LINK:
        return ("info", tr("link up")) if e.a else ("error", tr("link DOWN: cable, or the first slave's power"))
    if t == MASTER_AL:
        return ("info" if e.a in (0x08, 0x02) or not e.b else "warn",
                tr("slaves' states: %s (was %s)") % (_states(e.a), _states(e.b)))
    if t == RESPONDING:
        return ("warn" if e.a < e.b else "info",
                tr("%d slaves respond (was %d)") % (e.a, e.b))
    if t == WC:
        # from zero, on the way up at the start, incomplete is normal
        return ("info" if e.a == 2 or (e.a == 1 and e.b == 0) else "error",
                (tr("working counter %s (was %s)") if e.a == 2 or e.b == 0 else
                 tr("working counter %s (was %s): process data not exchanged with every slave"))
                % (_wc(e.a), _wc(e.b)))
    if t == SLAVE_AL:
        return ("warn" if e.a & 0x10 or (e.b & 0x0F) == 8 else "info",
                tr("%s: %s (was %s)") % (who, _al(e.a), _al(e.b) if e.b else tr("unknown")))
    if t == SLAVE_ONLINE:
        return ("info", tr("%s online") % who) if e.a else ("error", tr("%s OFFLINE") % who)
    if t == SLAVE_OP:
        return ("info", tr("%s operational") % who) if e.a else ("warn", tr("%s not operational") % who)
    if t == DC_SYNC:
        return ("error", tr("%s: DC sync check timed out (clock not within 10 us)") % who) if e.a \
            else ("info", tr("%s: DC sync check passed") % who)
    if t == DRIVE_FAULT:
        return "error", tr("%s: drive fault %s (status word 0x%04X)") % (
            who, diagnose.error_text(e.a), e.b)
    if t == DRIVE_CLEAR:
        return "info", (tr("%s: drive fault cleared (axis %d)") % (who, e.b) if e.b else tr("%s: drive fault cleared") % who)
    if t == PARAM_WRITE:
        obj = "0x%04X:%02X" % (e.a >> 8, e.a & 0xFF)
        if e.b == PARAM_WRITTEN:
            return "info", tr("%s: setting %s written from its HAL parameter (changed while running)") % (who, obj)
        if e.b == PARAM_REFUSED:
            return "error", (tr("%s: setting %s: the slave did not take the value of its HAL parameter; "
                             "it keeps the one before") % (who, obj))
        return "error", (tr("%s: setting %s: the value of its HAL parameter does not fit the setting; "
                         "not written") % (who, obj))
    if t == DRIVE_BLOCK:
        reason = tr(FAULT_REASONS[e.a]) if e.a in FAULT_REASONS else "?"
        if e.b:
            return "error", tr("%s: the profile shut the drive down (axis %d): fault-reason %d, %s") % (
                who, e.b, e.a, reason)
        return "error", tr("%s: the profile shut the drive down: fault-reason %d, %s") % (who, e.a, reason)
    if t == GUARD:
        if e.a == 2:
            if e.b & 0x0C:
                return "error", tr("stop guard: gave up, slaves still in %s (outputs zero)") % _states(e.b)
            return "info", tr("stop guard: done, outputs zero, slaves in %s") % _states(e.b)
        return ("info" if e.a == 0 else "warn", tr("stop guard: %s") % (tr(GUARD_STATES[e.a]) if e.a in GUARD_STATES else e.a))
    if t == LATE:
        if e.b:
            return "warn", tr("servo thread late: %d us since its last write, %d more within the second") % (
                e.a, e.b)
        return "warn", tr("servo thread late: %d us since its last write") % e.a
    if t == TAKE_DOWN:
        return "info", tr("take-down: outputs zero, slaves to PREOP (an orderly stop)") if e.a \
            else tr("take-down cleared: slaves to OP")
    if t == SHIFT:
        return ("info" if e.b in (1, 2) else "warn",
                tr("SYNC0 shift %d us, turn-around 1 cycle") % (e.a // 1000) if e.b == 1 else
                tr("SYNC0 shift %d us, turn-around %d cycles") % (e.a // 1000, e.b))
    if t == MON_DC:
        return ("info" if e.a <= MON_DC_LIMIT_NS else "warn",
                tr("%s: DC clock at most %d ns off the reference clock in %d min (%d samples)")
                % (who, e.a, minutes or MON_PERIOD_S // 60, e.b))
    if t == MON_DC_OVER:
        return "warn", tr("%s: DC clock %d ns off the reference clock (more than %d ns)") % (who, e.a, e.b)
    if t in (MON_ONSET, MON_SUM):
        what, sev = monitor_counter(e.a)
        if t == MON_ONSET:
            return sev, tr("%s: %s began to grow (+%d)") % (who, what, e.b)
        return sev, tr("%s: %s: +%d in %d min") % (who, what, e.b, minutes or MON_PERIOD_S // 60)
    if t == MON_START:
        return "info", (tr("long-term monitoring started, with the master's frame statistics") if e.a & 1 else
                        tr("long-term monitoring started (this master has no frame statistics: lost "
                           "frames are not counted)"))
    if t == MON_WATCH:
        return "info", tr("%s: long-term monitoring of %d counters") % (who, bin(e.a).count("1"))
    if t == MON_WC:
        return "warn", tr("working counter not complete in %d cycles in %d min (%d zero, %d incomplete): " \
                       "frames lost or late") % (e.a + e.b, minutes or MON_PERIOD_S // 60, e.a, e.b)
    return "info", tr("event %d (%s, %d, %d)") % (t, who, e.a, e.b)


def monitor_counter(code):
    """(what, severity) of a monitored counter's code (kind << 8 | port)."""
    kind, port = code >> 8, code & 0xFF
    what, sev = MON_KINDS.get(kind, ("counter %d" % kind, "warn"))
    what = tr(what) if kind in MON_KINDS else tr("counter %d") % kind
    return (tr("port %d %s") % (port, what) if kind in (1, 2, 3) else what), sev


@dataclass
class Counter:
    """One row of the Long-term counters card."""
    code: int           # kind << 8 | port; MON_WC_CODE: the master's working counter
    what: str
    total: object       # the growth recorded; None: no value yet (monitored, no period ended)
    onsets: list        # [(time, growth)]: when it began to grow


@dataclass
class SlaveHistory:
    """What the long-term monitoring recorded about one slave (or the master, -1) in a run."""
    dc: list            # [(time, largest |difference| ns in the period)], oldest first
    dc_over: list       # [(time, |difference| ns)]: beyond the limit
    counters: list      # [Counter], the monitored ones in code order, then any other that grew
    listed: bool        # the run says what is monitored (MON_WATCH; an older ecat does not)
    measured_s: int     # the periods ended (summaries written), in s
    dc_watched: bool    # the DC clock is monitored

    @property
    def grew(self):
        return [c for c in self.counters if c.total]


def counter_totals(log):
    """{(slave, code): growth recorded in a run}: the periods' sums, and the
    onsets after the last sum (a sum includes the onsets of its period)."""
    total, pending = {}, {}
    for e in log.events:
        if e.type == MON_SUM:
            total[(e.slave, e.a)] = total.get((e.slave, e.a), 0) + e.b
            pending[(e.slave, e.a)] = 0
        elif e.type == MON_ONSET:
            pending[(e.slave, e.a)] = pending.get((e.slave, e.a), 0) + e.b
    for k, n in pending.items():
        if n:
            total[k] = total.get(k, 0) + n
    return total


def frame_stats(log):
    """Whether the run counted the master's lost frames (MON_START bit 0)."""
    return any(e.type == MON_START and e.a & 1 for e in log.events)


def _what(code):
    if code == MON_WC_CODE:
        return tr("cycles with the working counter not complete")
    return monitor_counter(code)[0]


def history(log):
    """{position: SlaveHistory} from a run's long-term monitoring events; -1: the master."""
    watched, measured, dc, over, onsets, total, pending = {}, {}, {}, {}, {}, {}, {}
    seen = set()
    for e in log.events:
        if e.type not in MONITOR_EVENTS:
            continue
        seen.add(e.slave)
        if e.type == MON_WATCH:
            if e.slave < 0:
                codes = ({MON_WC_CODE} if e.a & 1 else set()) | ({MON_FRAMES_LOST << 8} if e.a & 2 else set())
                bits = 0
            else:
                codes = {c for i, c in enumerate(MON_INDEX_CODES) if e.a >> i & 1}
                bits = e.a & MON_WATCH_DC
            w = watched.setdefault(e.slave, [set(), 0])
            w[0] |= codes
            w[1] |= bits
            measured[e.slave] = measured.get(e.slave, 0) + e.b
        elif e.type == MON_DC:
            dc.setdefault(e.slave, []).append((e.time, e.a))
        elif e.type == MON_DC_OVER:
            over.setdefault(e.slave, []).append((e.time, e.a))
        elif e.type == MON_WC:
            key = (e.slave, MON_WC_CODE)
            total[key] = total.get(key, 0) + e.a + e.b
        elif e.type == MON_ONSET:
            key = (e.slave, e.a)
            onsets.setdefault(key, []).append((e.time, e.b))
            pending[key] = pending.get(key, 0) + e.b
        else:   # a period's sum includes its onsets
            key = (e.slave, e.a)
            total[key] = total.get(key, 0) + e.b
            pending[key] = 0
    for key, n in pending.items():
        if n:
            total[key] = total.get(key, 0) + n
    out = {}
    for slave in seen:
        codes, bits = watched.get(slave, (set(), 0))
        listed = slave in watched
        ended = measured.get(slave, 0) > 0
        rows = []
        order = sorted(codes | {c for s_, c in total if s_ == slave} | {c for s_, c in onsets if s_ == slave},
                       key=lambda c: (c == MON_WC_CODE, c >> 8, c & 0xFF))
        for c in order:
            n = total.get((slave, c), 0)
            rows.append(Counter(c, _what(c), n if n or ended or not listed else None, onsets.get((slave, c), [])))
        out[slave] = SlaveHistory(dc.get(slave, []), over.get(slave, []), rows, listed,
                                  measured.get(slave, 0), bool(bits) or slave in dc)
    return out


# An ecat older than the take-down event: the stop is found from its end (the
# stop guard, or ecat unloading) back over what a stop gives, at most this long.
STOP_LEAD_S = 3.0
AT_STOP = N_(" (at the stop)")


def _stop_like(e):
    """What an orderly stop gives: the working counter dropping, the slaves
    going down without an error, the servo thread ending."""
    if e.type == WC:
        return e.a != 2
    if e.type == SLAVE_AL:
        return not e.a & 0x10 and (e.a & 0x0F) in (1, 2, 4)
    if e.type == SLAVE_OP:
        return not e.a
    if e.type == GUARD:
        return e.a == 1
    return e.type in (MASTER_AL, LATE)


def stop_began(evs):
    """When the run's stop began (time), or None while it runs (or the end is
    not in the log). What comes from then on is the stop, not a fault: the
    working counter drops when the slaves go to PREOP, the servo thread ends
    late, the master closes. From the take-down event (LinuxCNC's shutdown,
    the workbench's stop); with an older ecat, back from the stop guard or the
    unloading over what a stop gives."""
    downs = [e for e in evs if e.type == TAKE_DOWN]
    if downs:
        return downs[-1].time if downs[-1].a else None
    end = None
    for i, e in enumerate(evs):
        if e.type == STOP or (e.type == GUARD and e.a == 1 and not any(
                x.type == GUARD and x.a == 0 for x in evs[i + 1:])):
            end = i
            break
    if end is None:
        return None
    began = evs[end].time
    for e in reversed(evs[:end]):
        if e.time < evs[end].time - STOP_LEAD_S:
            break
        if e.type in MONITOR_EVENTS:
            continue
        if not _stop_like(e):
            break
        began = e.time
    return began


def at_stop(e, began):
    """Whether an event or a message of the recorder came with the stop."""
    if began is None or e.time < began:
        return False
    if isinstance(e, Text):
        return not e.source         # the idle master's are its own
    return _stop_like(e)


def text_severity(t, began):
    """A message's severity: the recorder's from the stop on are info."""
    return "info" if at_stop(t, began) else t.severity


def text_shown(t, times, began):
    """(severity, line) of a message, marked when it came with the stop."""
    line = text_line(t, times)
    if at_stop(t, began) and t.severity != "info":
        return "info", line + tr(AT_STOP)
    return t.severity, line


def period_minutes(evs):
    """{event index: minutes} of the period summaries (MON_DC, MON_SUM, MON_WC) that a
    MON_WATCH after them gives the length of: the period at the stop is shorter than
    MON_PERIOD_S. Others (an ecat without MON_WATCH) are not in it."""
    out, pending = {}, {}
    for e in evs:
        if e.type in (MON_DC, MON_SUM, MON_WC):
            pending.setdefault(e.slave, []).append(e.index)
        elif e.type == MON_WATCH:
            for i in pending.pop(e.slave, []):
                if e.b:
                    out[i] = max(1, int(e.b / 60 + 0.5))
    return out


def annotate(evs, names=None):
    """{event index: (severity, text)} for events in order, with what the events
    before them say: the master reading the bus again, the slaves still
    coming up, or the stop (stop_began) are not faults. An event whose
    context is not in the list (the log was overwritten) gets its own text."""
    out = {}
    responding = master_al = link = None
    began = stop_began(evs)
    lengths = period_minutes(evs)
    for e in evs:
        sev, msg = text(e, names, lengths.get(e.index))
        if at_stop(e, began):
            sev, msg = "info", msg + (tr(AT_STOP) if sev != "info" else "")
        elif e.type == LINK:
            link = e.a
        elif e.type == RESPONDING:
            responding = e.a
        elif e.type == MASTER_AL:
            master_al = e.a
        elif e.type == SLAVE_ONLINE and not e.a and link and responding is not None \
                and 0 <= e.slave < responding:
            # after a cable break the master reads the bus again and every slave is
            # offline for a while, also those that answer: only those beyond it are
            sev, msg = "info", tr("%s offline while the master reads the bus again " \
                "(it responds)") % (tr("slave %d") % e.slave if not names or e.slave not in names
                                    else tr("slave %d (%s)") % (e.slave, names[e.slave]))
        elif e.type == WC and e.a != 2 and e.b == 2 and link and master_al not in (None, 0, 8):
            sev, msg = "info", tr("working counter %s (was %s): the slaves are still coming up") % (
                _wc(e.a), _wc(e.b))
        elif e.type == WC and e.a == 0 and e.b == 1 and link and master_al not in (None, 0, 8):
            sev, msg = "info", tr("working counter zero (was incomplete): the slaves are still " \
                "coming up")
        out[e.index] = (sev, msg)
    return out


def stamp(t, ms=True):
    """A time for the log (milliseconds); ms=False: whole seconds (the Long-term counters card)."""
    whole = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))
    return whole + ".%03d" % (int(t * 1000) % 1000) if ms else whole


def report(log, names=None, out=print, last=None):
    """A log as text, oldest first."""
    out(tr("Event log %s: ecat %s at %s, %s, servo period %s us") % (
        log.path, tr("running") if log.running else tr("stopped"), stamp(log.start), log.config or "?",
        log.period_ns // 1000 if log.period_ns else "?"))
    if log.lost > 0:
        out(tr("(%d older events were overwritten)") % log.lost)
    if log.texts is not None and log.texts_total > len(log.texts):
        out(tr("(%d older messages of the master were overwritten)")
            % (log.texts_total - len(log.texts)))
    rows = merged(log)
    rows = rows[-last:] if last else rows
    texts = annotate(log.events, names)
    began = stop_began(log.events)
    marks = {"info": "", "warn": "WARN", "error": "ERROR"}
    for kind, x in rows:
        if kind == "event":
            sev, msg = texts[x.index]
            out("%s %-5s %s" % (stamp(x.time), marks[sev], msg))
        else:
            t, n = x
            sev, line = text_shown(t, n, began)
            out("%s %-5s %s" % (stamp(t.time), marks[sev], line))
    if not rows:
        out(tr("(no events)"))


def names_of(cfg):
    return {s.get("position"): s.get("name") for s in (cfg or {}).get("slaves") or []}
