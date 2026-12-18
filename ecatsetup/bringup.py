"""Bringing a drive up: what is known, missing, or shows only when tried, for the
goal "to OP and moving" (docs/development.md "Device facts: properties, advice,
and bringing up a new drive", item 3). No Qt: the slave page's card shows the rows.

The rows are worked out again each time from the configuration's slave, what was
read from the bus, the device's notes and measured results, and what the workbench
saw in this window's session (`Seen`). What the workbench saw is not stored: it
belongs to the session and the machine.
"""

import os
import time
from dataclasses import dataclass, field

from . import config, diagnose, measured
from .i18n import N_, tr

GOAL = N_("To OP and moving")
HOMING = N_("Homing and switches")
GOALS = (GOAL, HOMING)
OK, MISSING, TRY, BAD = "ok", "missing", "try", "bad"
MARKS = {OK: "✓", MISSING: "!", TRY: "?", BAD: "✗"}

# a drive whose position at the start of a run is within this many counts of where
# the run before ended kept it; one that starts within it of 0 did not
SAME_COUNTS = 2


@dataclass
class Row:
    key: str
    state: str          # OK, MISSING, TRY or BAD
    what: str           # the row's name
    text: str           # what is known, or how the gap is filled
    card: str = None    # devicedataview.CARDS: where it is filled
    plain: str = None   # the text for the window's simple view, when it differs


@dataclass
class Seen:
    """What the workbench saw of one slave in this session."""
    op: str = None              # the time it was first seen in OP
    not_op: str = None          # why not, while the workbench ran
    enabled: str = None         # the time "Operation enabled" was first seen
    stuck: str = None           # held in "Switch on disabled" while enable was asked
    fault: int = None           # 0x603F at a fault
    moved: float = None         # mm the drive followed a move
    runs: list = field(default_factory=list)    # [first, last, run] drv-actual-position per run
    homed: str = None           # the Move card's last homing: "homed" or "error"
    follows_after: bool = None  # whether the drive followed its target after it
    since: dict = field(default_factory=dict)   # how long a state has lasted (monotonic)
    fault_at: float = None      # the move's distance when the fault came: a new move clears it
    last_moved: float = 0.0     # the move's distance last seen

    WAIT = 10           # s on the workbench without OP before it counts as not reaching it
    HELD = 3            # s in "Switch on disabled" with enable on

    def now(self):
        return time.strftime("%H:%M")

    def key(self):
        """What the card shows of it: when this changes, the card is worked out again."""
        return (self.op, self.not_op, self.enabled, self.stuck, self.fault, bool(self.moved),
                tuple((r[0], r[2]) for r in self.runs), tuple(r[1] for r in self.runs[:-1]),
                self.homed, self.follows_after)

    def _lasted(self, what, on, seconds, clock):
        if not on:
            self.since.pop(what, None)
            return False
        start = self.since.setdefault(what, clock)
        return clock - start >= seconds

    # what the workbench reports, cycle by cycle (gui.TestPage.update_values)
    def saw(self, run, op, state=None, error=None, position=None, enable_asked=False,
            moved=None, clock=None):
        clock = time.monotonic() if clock is None else clock
        if op and self.op is None:
            self.op = self.now()
        if op:
            self.not_op = None
        if self._lasted(("op", run), not op, self.WAIT, clock) and self.op is None:
            self.not_op = tr("not in OP after %d s on the workbench") % self.WAIT
        if state == 4 and self.enabled is None:
            self.enabled = self.now()
            self.stuck = None
        if self._lasted("held", state == 1 and enable_asked, self.HELD, clock) and self.enabled is None:
            self.stuck = self.now()
        if moved is not None:
            self.last_moved = moved
        if state in (6, 7) and error:
            if self.fault != error or self.fault_at is None:
                self.fault_at = self.last_moved
            self.fault = error
        if moved is not None and abs(moved) > 0.01 and state == 4:
            self.moved = max(abs(moved), self.moved or 0)
            # enabled again and moved since the fault: it follows again
            if self.fault and self.enabled and abs(moved - (self.fault_at or 0.0)) > 0.01:
                self.fault = self.fault_at = None
        if op and position is not None:
            if not self.runs or self.runs[-1][2] != run:
                self.runs.append([position, position, run])
            else:
                self.runs[-1][1] = position


def _objects(slave, direction):
    out = set()
    for pdo in ((slave.get("process-data") or {}).get(direction) or []):
        for e in pdo.get("entries") or []:
            try:
                out.add(config.parse_obj(e.get("object")))
            except (ValueError, TypeError):
                pass
    return out


def _start_position(slave, seen):
    """The start position row, from what two runs of the workbench showed."""
    c = slave.get("cia402") or {}
    ticked = bool(c.get("zero-at-start"))
    runs = [r for r in (seen.runs if seen else []) if r]
    kept = None
    before = after = None
    if len(runs) >= 2:
        before, after = runs[-2][1], runs[-1][0]
        if abs(after - before) <= SAME_COUNTS and abs(after) > SAME_COUNTS:
            kept = True
        elif abs(after) <= SAME_COUNTS and abs(before) > SAME_COUNTS:
            kept = False
    if ticked:
        return Row("start", OK, tr("Start position"), tr("counts from 0 at start (ticked)"), "operation")
    if kept is True:
        return Row("start", OK, tr("Start position"),
                   tr("the drive keeps its position over a restart of the bus (%d counts at the end "
                   "of one run, %d at the start of the next). Nothing is needed: LinuxCNC takes "
                   "the position as it is, and the profile holds it while the drive enables. Start "
                   "position: Position counts from 0 at start is only for a machine that should "
                   "read 0 at start") % (before, after), "operation")
    if kept is False:
        return Row("start", OK, tr("Start position"),
                   tr("the drive starts from 0 by itself (it ended a run at %d counts and started "
                   "the next at %d)") % (before, after))
    return Row("start", OK, tr("Start position"),
               tr("not known yet whether the drive keeps its position when it is restarted; "
               "either way works. Seen after two workbench runs, if the drive moved in the first"),
               "workbench")


def rows(slave, proposal=None, problems=(), seen=None, period_us=None, dictionary=None):
    """The rows for the goal, for a CiA 402 drive ([] for another slave).
    problems: [(level, text)] or [(level, text, English text)] (sorted by the English
    words when the window shows another language) the configuration check and the PDO check give for this
    slave; seen: Seen or None; period_us: the servo period; dictionary: the slave's
    object dictionary (coe.Dictionary) or None."""
    if not isinstance(slave, dict) or slave.get("profile") != "cia402" or slave.get("unused"):
        return []
    out = []
    p = proposal
    # the ESI file: PDO sets, DC modes, names
    if p is None:
        out.append(Row("esi", TRY, tr("ESI file"), tr("the SubDevice has not been read from the bus "
                                                      "(Read the bus)")))
    elif not getattr(p, "esi_path", None):
        out.append(Row("esi", MISSING, tr("ESI file"),
                       tr("none: the PDO choice and DC modes come from one (Choose ESI files...)"), "source"))
    elif not getattr(p, "esi_exact", True):
        out.append(Row("esi", MISSING, tr("ESI file"),
                       tr("for revision 0x%08X, the SubDevice is 0x%08X: what it gave is worth a "
                          "check")
                       % (p.esi_revision or 0, p.revision or 0), "source"))
    else:
        out.append(Row("esi", OK, tr("ESI file"), os.path.basename(p.esi_path)))

    # process data and the mode
    # (level, text[, the text in English]): sorted by the English words, shown as given
    problems = [(x[0], x[1], x[2] if len(x) > 2 else x[1]) for x in problems]
    errors = [(t, en) for level, t, en in problems if level == "error"]
    warnings = [(t, en) for level, t, en in problems if level == "warning"]
    # an error about a setting the file lacks (such as PP's 0x607D) is the settings', not
    # the process data's
    settings = [t for t, en in errors if "needs the setting" in en]
    pd = [t for t, en in errors if ("PDO" in en or "process" in en or "mode" in en) and t not in settings]
    pd_warn = [t for t, en in warnings if "PDO" in en]
    if pd:
        out.append(Row("pdo", BAD, tr("Process data"), pd[0], "process-data"))
    elif pd_warn:
        out.append(Row("pdo", MISSING, tr("Process data"), pd_warn[0], "process-data"))
    else:
        out.append(Row("pdo", OK, tr("Process data"),
                       tr("what the profile needs is mapped") if p is not None and getattr(p, "esi_path", None)
                       else tr("as proposed (not checked against an ESI file)"), "process-data"))
    if settings:
        out.append(Row("settings", BAD, tr("Settings"), settings[0].split(": ", 1)[-1] + (
            tr("; Add what the device needs on the Settings card takes the drive's present values")
            if "0x607D" in settings[0] else ""), "settings"))
    outputs, inputs = _objects(slave, "outputs"), _objects(slave, "inputs")
    mode = (slave.get("cia402") or {}).get("mode", "csp")
    unseen = (0x6061, 0) not in inputs
    if (0x6060, 0) in outputs:
        out.append(Row("mode", MISSING if unseen else OK, tr("Mode"),
                       (tr("%s, set every cycle (0x6060 mapped); not read back (0x6061 not mapped)") if unseen
                        else tr("%s, set every cycle (0x6060 mapped)")) % mode.upper(), "operation"))
    elif config.mode_setting(slave) is not None:
        out.append(Row("mode", MISSING if unseen else OK, tr("Mode"),
                       (tr("%s, set once at start (0x6060:00); not read back (0x6061 not mapped)") if unseen
                        else tr("%s, set once at start (0x6060:00)")) % mode.upper(), "operation"))
    elif (0x6061, 0) in inputs:
        out.append(Row("mode", OK, tr("Mode"), tr("%s, seen in 0x6061: the drive must be in it already") % mode.upper(),
                       "operation", plain=tr("%s, seen in the drive's status: the drive must be in it "
                       "already") % mode.upper()))
    else:
        out.append(Row("mode", BAD, tr("Mode"), tr("neither set nor seen: 0x6060 or 0x6061 mapped, or 0x6060:00 "
                       "set, is needed"), "process-data",
                       plain=tr("neither set nor seen: put right in the advanced view (Process data)")))

    # sync
    dc = slave.get("dc") or {}
    if dc.get("assign-activate"):
        res = measured.results(slave)
        ok = [r for r in res if r.get("result") == "ok"]
        refused = sorted(r["period-us"] for r in res if r.get("result") == "refused")
        if period_us and any(period_us <= x for x in refused):
            out.append(Row("sync", BAD, tr("Synchronization"), tr("DC; the device refused SYNC0 at %g us, and the "
                           "servo period is %g us: a longer one is needed") % (max(refused), period_us),
                           "sync"))
        elif ok:
            shortest = min(r["period-us"] for r in ok)
            text = (tr("measured: runs at %g us (refused %s us)") % (shortest, ", ".join("%g" % x for x in refused))
                    if refused else tr("measured: runs at %g us") % shortest)
            if period_us and period_us < shortest:
                out.append(Row("sync", MISSING, tr("Synchronization"), tr("DC; the period %g us is shorter than any "
                               "measured on this device (%s)") % (period_us, text), "sync"))
            else:
                out.append(Row("sync", OK, tr("Synchronization"), "DC, SYNC0; " + text, "operation"))
        else:
            out.append(Row("sync", TRY, tr("Synchronization"), tr("DC, SYNC0; the shortest period the device takes is not "
                           "known: shows when the workbench runs (Remember this period)"), "sync"))
    else:
        out.append(Row("sync", MISSING, tr("Synchronization"), tr("free run: a CSP drive usually needs DC (SYNC0); "
                       "no DC mode is chosen"), "operation"))

    # PP and PV: the drive plans its own moves, so its velocity limit belongs in the settings
    c = slave.get("cia402") or {}
    if {"pp", "pv"} & set([mode] + list(c.get("modes") or [])):
        if dictionary is None or not dictionary.objects:
            out.append(Row("velocity", TRY, tr("Velocity limit"), tr("whether the drive has a velocity limit "
                           "(0x607F) shows with its dictionary"), "settings"))
        else:
            lacking = config.velocity_limits_missing(slave, lambda i, sub: i in dictionary.objects)
            if lacking:
                out.append(Row("velocity", MISSING, tr("Velocity limit"),
                               tr("%s is not in the settings: in PP and PV the drive plans its own moves "
                               "with it; Add what the device needs takes its present value")
                               % ", ".join("0x%04X:%02X" % (i, sub) for _, i, sub, _ in lacking),
                               "settings"))
            else:
                out.append(Row("velocity", OK, tr("Velocity limit"), tr("in the settings, or the drive has "
                               "no such object"), "settings"))

    # what the workbench saw
    s = seen or Seen()
    if s.op:
        out.append(Row("op", OK, tr("Reaches OP"), tr("seen at %s") % s.op, "workbench"))
    elif s.not_op:
        out.append(Row("op", BAD, tr("Reaches OP"), (
            tr("%s: Diagnose shows its AL status code and what it means; when it is 0x0036 (SYNC0 "
               "cycle time), the device refused this servo period: worth remembering on the "
               "Synchronisation card (Bus, the MainDevice, Run), so that it is known for the device")
            if dc.get("assign-activate") else
            tr("%s: Diagnose shows its AL status code and what it means")) % s.not_op, "diagnose"))
    else:
        out.append(Row("op", TRY, tr("Reaches OP"), tr("shows when the workbench runs"), "workbench"))
    def fault():
        """The fault seen, in words (the standard's, and the device's notes')."""
        return tr("fault %s") % diagnose.error_text(s.fault, slave)
    # a fault before "Operation enabled" was seen is the enable's; one after it, the move's
    if s.enabled:
        out.append(Row("enable", OK, tr("Enables"), tr("\"Operation enabled\" seen at %s") % s.enabled, "move"))
    elif s.fault:
        out.append(Row("enable", BAD, tr("Enables"), fault(), "diagnose"))
    elif s.stuck:
        out.append(Row("enable", BAD, tr("Enables"),
                       tr("stays in \"Switch on disabled\" while enable is held: usually the hardware "
                       "(STO, an enable input, the power stage), not the configuration"), "move"))
    else:
        out.append(Row("enable", TRY, tr("Enables"), tr("shows once the limits are written and Enable "
                       "is held on the Move card"), "move"))
    if s.enabled and s.fault:
        out.append(Row("follows", BAD, tr("Follows"), (
            tr("%s after a move of %.2f mm: Reset fault on the Move card clears it for the next jog")
            % (fault(), s.moved) if s.moved else
            tr("%s: Reset fault on the Move card clears it for the next jog") % fault()), "move"))
    elif s.moved:
        out.append(Row("follows", OK, tr("Follows"), tr("followed a move of %.2f mm") % s.moved, "move"))
    else:
        out.append(Row("follows", TRY, tr("Follows"), tr("shows once it is jogged on the Move card"), "move"))
    out.append(_start_position(slave, s))
    return out


def homing_rows(slave, seen=None, support=(None, None), axis=0):
    """The rows for the goal "homing and switches", for a CiA 402 drive ([] for another
    slave). support: (methods, where) as homing.supported gives them (the window reads
    0x60E3); seen: Seen or None."""
    from . import homing, switches
    if not isinstance(slave, dict) or slave.get("profile") != "cia402" or slave.get("unused"):
        return []
    out = []
    c = slave.get("cia402") or {}
    if "hm" not in (c.get("modes") or []):
        return [Row("hm", MISSING, tr("Homing by the drive"),
                    tr("not among the drive's modes: Homing (hm) under Operation and synchronization gives the "
                    "homing card"), "operation")]
    out.append(Row("hm", OK, tr("Homing by the drive"), tr("among the drive's modes")))
    nums, where = support or (None, None)
    if nums:
        out.append(Row("methods", OK, tr("Methods"), tr("%s (from the %s)") % (_numbers(nums), where), "homing"))
    else:
        out.append(Row("methods", TRY, tr("Methods"),
                       tr("not known: every method of the standard may be tried; the drive's manual "
                       "lists them (the notes on this device may say)"), "homing"))
    chosen = homing.choice(slave, axis)
    if not chosen:
        out.append(Row("method", MISSING, tr("Method"), tr("none chosen yet (the homing card)"), "homing"))
        return out
    n = chosen["method"]
    m = homing.method(n, slave)
    own = n not in homing.CATALOG or n in (36, 37)
    if own:
        out.append(Row("method", TRY, tr("Method"),
                       tr("%d: the standard leaves its meaning to the drive: what it does is in the "
                       "drive's manual (the notes on this device may say); shows when it homes") % n,
                       "homing"))
        out.append(Row("extras", TRY, tr("Settings it needs"),
                       tr("a method of the drive's own may need settings of the drive's own (such as "
                       "torque limits for torque homing): its manual and the notes on this "
                       "device say which; they go under Settings"), "settings"))
    else:
        out.append(Row("method", OK, tr("Method"), "%d: %s" % (n, m.text), "homing"))
    need = switches.needed(slave, axis)
    if not need:
        out.append(Row("switches", OK, tr("Switches"), tr("the method needs none")))
    else:
        what = tr(" and the ").join(tr(switches.TEXT[k]) for k in need)
        if (seen or Seen()).homed == "homed":
            out.append(Row("switches", OK, tr("Switches"), tr("the method needs the %s: homing found it") % what))
        else:
            out.append(Row("switches", TRY, tr("Switches"),
                           tr("the method needs the %s: on the workbench its box on the Switches card "
                           "lights while the drive sees it pressed. Which input it is, and its "
                           "polarity, the drive's manual says (set under Settings)") % what, "switches"))
    if m.uses_index:
        out.append(Row("index", TRY, tr("Index pulse"), tr("the method needs the encoder's index pulse: "
                       "shows when it homes"), "move"))
    s = seen or Seen()
    if s.homed == "homed":
        out.append(Row("homed", OK, tr("Homes"), tr("homed on the workbench")))
    elif s.homed:
        out.append(Row("homed", BAD, tr("Homes"), tr("homing failed on the workbench: Diagnose shows the "
                       "drive's error code"), "diagnose"))
    else:
        out.append(Row("homed", TRY, tr("Homes"), tr("shows with Home (hold) on the Move card, the emergency "
                       "stop within reach"), "move"))
    if s.follows_after is True:
        out.append(Row("after", OK, tr("Follows after homing"), tr("it followed its target after homing")))
    elif s.follows_after is False:
        out.append(Row("after", BAD, tr("Follows after homing"),
                       tr("it did not follow its target after homing: the homing card's Enable the drive "
                       "again after homing, saved, and a new homing put that right"), "homing"))
    else:
        out.append(Row("after", TRY, tr("Follows after homing"), tr("the Move card checks it after a homing"),
                       "move"))
    return out


def _numbers(nums):
    """17, 18, 19 ... as 17-19."""
    nums = sorted(nums)
    out, start = [], None
    for i, n in enumerate(nums):
        if start is None:
            start = n
        if i + 1 == len(nums) or nums[i + 1] != n + 1:
            out.append(str(start) if start == n else "%d-%d" % (start, n))
            start = None
    return ", ".join(out)


def summary(found):
    """One line: how far the goal is."""
    if not found:
        return ""
    bad = sum(r.state == BAD for r in found)
    missing = sum(r.state == MISSING for r in found)
    tries = sum(r.state == TRY for r in found)
    if not (bad or missing or tries):
        return tr("Ready: everything for this goal is known.")
    bits = []
    if bad:
        bits.append(tr("%d to put right") % bad)
    if missing:
        bits.append(tr("%d missing") % missing)
    if tries:
        bits.append(tr("%d to try on the workbench") % tries)
    return ", ".join(bits) + "."
