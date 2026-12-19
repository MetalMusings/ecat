"""The CiA 402 drive test: enable one drive and move it in small steps,
within limits written to the drive itself, while the workbench
(testmode.TestRun) runs. A drive in CSP is jogged through a limit3 in
HAL; a drive in PP moves by steps to a target the drive plans itself; a
drive in PV runs at a low velocity while a button is held; a drive with
`hm` in its modes homes by its own method.

Safety, in layers:

- Nothing moves without a deliberate act: the window enables the drive
  only while a button is held (hold-to-enable), and every jog is a held
  button too.
- The heartbeat: the drive's watchdog pin must keep changing
  (testmode.WATCHDOG_MS); if this program hangs or dies, the servo thread
  shuts the drive down by itself.
- Limits in the drive, where it has the objects: travel (0x607D) around
  the position at the start. The drive's own values are read first and
  written back when the test ends; until then they are also kept in a
  file (RESTORE_FILE), so that they can be put back after a crash. Its
  own following-error window and torque limit are not touched, as in
  LinuxCNC: the test is a coarse check that the drive moves at all, and
  homing by torque (which some drives limit with 0x6072) homes as it will
  in LinuxCNC.
- A following-error check of its own (CSP): the profile shuts the drive
  down when |pos-cmd - pos-fb| exceeds ferror-max (fault-reason 13), in
  the servo thread, like motion's FERROR in LinuxCNC.
- Limits in HAL, in the servo thread: the limit3 in front of pos-cmd
  keeps velocity, acceleration and travel low, whatever the drive has
  (CSP). In PP and PV the drive plans the motion itself: this program
  keeps the target within the travel and the velocity within the
  maximum, and writes the maximum profile velocity (0x607F) to the drive
  where it has it.
- The profile only acts on a rising edge of pp-start or home once the
  drive is in "Operation enabled": a move or homing asked for while the
  drive is still enabling waits (pending) until tick() sees it enabled.
"""

import json
import os
import time
from dataclasses import asdict, dataclass

from . import config, homing, testmode, tool
from .i18n import N_, tr
from . import quirks as q

RESTORE_FILE = os.path.join(os.environ.get("XDG_STATE_HOME") or
                            os.path.expanduser("~/.local/state"), "ecatsetup", "drive-limits.json")

# Defaults, in machine units (mm) and seconds.
DEFAULTS = {"scale": 1.0, "max-velocity": 5.0, "max-acceleration": 50.0, "travel": 20.0,
            "following-error": 2.0}

# where a drive keeps a limit the workbench writes (the CiA 402 object; a device file's
# `limits:` for a drive that keeps it elsewhere): the velocity limit in PP and PV. The
# travel (0x607D) is planned apart.
STANDARD_LIMITS = {
    "max-velocity": (0x607F, 0, "uint32"),
}

# the modes a drive can be moved in here
MOVABLE = ("csp", "pp", "pv")


def mode_of(slave):
    return ((slave or {}).get("cia402") or {}).get("mode")


# opmode-cmd's values for the modes a drive can switch to (0: its Mode of operation)
OPMODE = {"pp": 1, "pv": 3, "csp": 8}


def move_modes(slave):
    """The modes the workbench can move a drive in: its Mode of operation, then PP and PV
    where they are ticked under Can also switch to (the profile switches with opmode-cmd;
    the process data already hold their objects). CSP only as the Mode of operation: the
    workbench's limit3 chain is made for those drives."""
    c = (slave or {}).get("cia402") or {}
    main = c.get("mode")
    out = [main] if main in MOVABLE else []
    return out + [m for m in ("pp", "pv") if m in (c.get("modes") or []) and m != main]


def can_home(slave):
    return "hm" in (((slave or {}).get("cia402") or {}).get("modes") or [])


def testable(slave):
    """Whether the drive test can move or home this slave."""
    return (slave or {}).get("profile") == "cia402" and (bool(move_modes(slave))
                                                         or can_home(slave))


# Homing methods (0x6098) that leave the axis where it is; every other method
# drives it to a switch, a stop or an index pulse.
HOMING_STAYS = (35,)

# machine units the target moves after a homing, to see that the drive follows
FOLLOW_STEP = 0.5


def homing_text(method):
    """What a homing method (0x6098) does, for the window."""
    if method is None:
        return tr("the drive's homing method could not be read")
    if method in HOMING_STAYS:
        return tr("method %d: takes the current position as home; the axis does not move") % method
    if method in (17, 1, 33):
        return tr("method %d: MOVES the axis in the negative direction until a limit switch, "
                  "index or stop") % method
    if method in (18, 2, 34):
        return tr("method %d: MOVES the axis in the positive direction until a limit switch, "
                  "index or stop") % method
    if method == 36:
        return tr("method 36: on an ECT60 torque homing, MOVES the axis against a stop until the "
                  "torque limit (0x2030) is reached")
    if method < 0:
        return tr("method %d (manufacturer specific): may MOVE the axis") % method
    return tr("method %d: MOVES the axis to a home switch or an index pulse") % method


@dataclass
class Limit:
    name: str           # travel-min, travel-max, following-error, max-torque
    index: int
    subindex: int
    dtype: str          # the ethercat tool's type
    value: int
    text: str           # what it means, for the window (its language)
    original: int = None
    text_en: str = None  # the same in English: drive-limits.json's "text"


def _limit(name, index, subindex, dtype, value, template, args):
    """A Limit whose text is the template in the window's language, and in
    English for the file."""
    return Limit(name, index, subindex, dtype, value, tr(template) % args,
                 text_en=template % args)


identity = q.identity


def plan_limits(slave, has_object, scale, start_counts, settings, axis=0, mode=None):
    """The limits to write to a drive, and notes on those it cannot take.

    has_object(index, subindex): whether the drive's dictionary has it;
    scale: counts per machine unit; start_counts: the drive's position;
    axis: the axis of a drive with several, whose CiA 402 objects are at
    index + axis * 0x800."""
    off = axis * config.AXIS_OFFSET
    if off:
        # planned as axis 0, then moved to the axis's objects
        limits, notes = plan_limits(
            slave, lambda i, sub: has_object(i + off if 0x6000 <= i < 0x6800 else i, sub),
            scale, start_counts, settings, mode=mode)
        for lim in limits:
            if 0x6000 <= lim.index < 0x6800:
                lim.text = lim.text.replace("0x%04X" % lim.index, "0x%04X" % (lim.index + off))
                if lim.text_en:
                    lim.text_en = lim.text_en.replace("0x%04X" % lim.index, "0x%04X" % (lim.index + off))
                lim.index += off
        return limits, notes
    limits, notes = [], []
    mode = mode or mode_of(slave) or "csp"
    travel = int(round(abs(settings["travel"] * scale)))
    if mode == "pv":
        notes.append(tr("PV runs while a button is held: there is no travel limit"))
    elif has_object(0x607D, 1) and has_object(0x607D, 2):
        limits += [_limit("travel-min", 0x607D, 1, "int32", start_counts - travel,
                          N_("travel %+g mm from start (0x607D:01)"), -settings["travel"]),
                   _limit("travel-max", 0x607D, 2, "int32", start_counts + travel,
                          N_("travel %+g mm from start (0x607D:02)"), settings["travel"])]
    else:
        notes.append(tr("no software position limits (0x607D) in the drive: travel is limited "
                        "in HAL only") if mode == "csp" else
                     tr("no software position limits (0x607D) in the drive: travel is limited "
                        "in this program's targets only"))
    if mode in ("pp", "pv"):
        where = STANDARD_LIMITS["max-velocity"]
        if has_object(where[0], where[1]):
            limits.append(_limit("max-velocity", where[0], where[1], where[2],
                                 int(round(abs(settings["max-velocity"] * scale))),
                                 N_("max profile velocity %g mm/s (0x%04X:%02X)"),
                                 (settings["max-velocity"], where[0], where[1])))
        else:
            notes.append(tr("no max profile velocity (0x607F) in the drive: the velocity is "
                            "limited by this program's commands only"))
    if mode == "pp" and has_object(0x6081, 0):
        # the profile velocity of the moves: also here, for a drive whose 0x6081 is not in
        # the process data (no pp-velocity pin)
        limits.append(_limit("profile-velocity", 0x6081, 0, "uint32",
                             int(round(abs(settings["max-velocity"] * scale))),
                             N_("profile velocity %g mm/s (0x6081)"), settings["max-velocity"]))
    if mode == "csp":
        notes.append(tr("following error over %g mm stops the drive (the workbench's own check, "
                        "in the servo thread, as LinuxCNC's FERROR)") % abs(settings["following-error"]))
    if mode == "csp":
        notes.append(tr("velocity %g mm/s and acceleration %g mm/s2 are limited in HAL (limit3)")
                     % (settings["max-velocity"], settings["max-acceleration"]))
    else:
        notes.append(tr("the drive ramps with its own acceleration (0x6083/0x6084)"))
    return limits, notes


def pending_restores():
    """Limits written by a drive test that were not put back (a crash)."""
    try:
        with open(RESTORE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def drop_unchanged():
    """Entries a test wrote with the value the drive already had: nothing to put
    back. Left out of the file; the rest are returned (what is still to write)."""
    entries = pending_restores()
    left = [e for e in entries if e.get("value") != e.get("original")]
    if len(left) != len(entries):
        if left:
            _save_restores(left)
        elif os.path.exists(RESTORE_FILE):
            os.remove(RESTORE_FILE)
    return left


def _entry(lim, position, name):
    """drive-limits.json's entry of a limit: its text in English."""
    e = dict(asdict(lim), position=position, slave=name)
    e["text"] = e.pop("text_en") or e["text"]
    return e


def _save_restores(entries):
    os.makedirs(os.path.dirname(RESTORE_FILE), exist_ok=True)
    tmp = RESTORE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(entries, f, indent=1)
    os.replace(tmp, RESTORE_FILE)


def restore_pending():
    """Put back limits a crashed test left in drives. Returns (done, failed)
    as readable strings; failed entries stay in the file. While another
    window runs a test the entries are its own: nothing is written."""
    holder = testmode.test_holder()
    if holder:
        raise testmode.TestError(tr("Another EtherCAT Setup (process %s) is running a test: the drive "
                                    "values in %s are that test's; it writes them back itself")
                                 % (holder, RESTORE_FILE))
    done, failed, keep = [], [], []
    for e in pending_restores():
        try:
            tool.download(e["position"], e["index"], e["subindex"], str(e["original"]), e["dtype"])
            done.append(tr("slave %d 0x%04X:%02X = %d") % (e["position"], e["index"], e["subindex"],
                                                       e["original"]))
        except tool.ToolError as x:
            failed.append(tr("slave %d 0x%04X:%02X: %s") % (e["position"], e["index"], e["subindex"], x))
            keep.append(e)
    if keep:
        _save_restores(keep)
    elif os.path.exists(RESTORE_FILE):
        os.remove(RESTORE_FILE)
    return done, failed


class DriveTest:
    """One drive, prepared for moving: limits written, HAL set up."""

    def __init__(self, run, slave, coe=None, settings=None, axis=0, home_hold=False, mode=None):
        if not testable(slave):
            raise testmode.TestError(tr("%s cannot be moved in the test: only cia402 drives in "
                                        "CSP, PP or PV, or with hm in their modes") % slave["name"])
        self.run, self.slave, self.coe = run, slave, coe
        self.settings = dict(DEFAULTS, **(settings or {}))
        names = config.axes(slave)
        if not 0 <= axis < len(names):
            raise testmode.TestError(tr("%s has no axis %d") % (slave["name"], axis))
        self.axis = axis
        self.name = names[axis]         # the axis's pin prefix
        self.position = slave["position"]
        self.mode = mode or mode_of(slave)
        if mode is not None and mode not in move_modes(slave):
            raise testmode.TestError(tr("%s cannot be moved in %s on the workbench") % (slave["name"], mode))
        # another mode than the Mode of operation: switched to with opmode-cmd while disabled
        self.opmode = OPMODE[self.mode] if self.mode != mode_of(slave) else 0
        self.homes = can_home(slave)
        # homing as through cia402_homecomp in LinuxCNC: home held while the
        # button is, a failure only stops the homing (the profile's home-hold)
        self.home_hold = bool(home_hold) and self.homes
        if self.mode == "csp":
            self.limit3, self.sel, _ = testmode.jog_names(run.drives.index(self.name))
        else:
            self.limit3 = self.sel = None
        self.limits, self.notes = [], []
        self.start = None       # machine units, at prepare()
        self.homing = False         # a homing was started and has not ended
        self.home_seen = False      # ... and the profile has been seen homing
        self.homing_method = None   # 0x6098 of the drive, read at prepare()
        self.home_moves_ok = False  # the user accepts a homing that moves the axis
        self.target = None
        self.pending = None     # ("move", target), ("run", velocity) or ("home",)
        self.check = None       # after a homing: does the drive follow? (follow_step)
        self.prepared = False

    def _switches(self):
        """Whether the axis has the pin opmode-cmd (modes to switch to)."""
        c = self.slave.get("cia402") or {}
        return bool(set(c.get("modes") or []) - {"hm", c.get("mode")})

    @property
    def moves(self):
        """Whether the drive can be moved (not only homed)."""
        return self.mode in MOVABLE

    def _has(self, index, subindex):
        if self.coe is not None and self.coe.objects:
            return (index, subindex) in self.coe.entries
        # without the dictionary, ask the drive: the tool refuses a type of
        # another size ("Data type mismatch"), so try each size
        return any(tool.upload(self.position, index, subindex, t) is not None
                   for t in ("uint8", "uint16", "uint32"))

    HOMING_TYPES = {"SINT": "int8", "INT": "int16", "DINT": "int32",
                    "USINT": "uint8", "UINT": "uint16", "UDINT": "uint32"}

    def _homing_limits(self):
        """The settings of the homing chosen for this axis (homing.py), written for
        the test and put back with the limits. The test then homes by the same
        method and settings as LinuxCNC will."""
        chosen = homing.choice(self.slave, self.axis)
        if not chosen:
            return []
        out = []
        for st in homing.plan(self.slave, chosen["method"], chosen, self.axis):
            index, sub = config.parse_obj(st["object"])
            dtype = self.HOMING_TYPES.get(str(st["type"]).upper())
            if dtype is None or not self._has(index, sub):
                self.notes.append(tr("homing: 0x%04X:%02X is not in the drive (or has a type this "
                                     "program does not write): left as it is") % (index, sub))
                continue
            name = st.get("name", "")
            out.append(Limit("homing", index, sub, dtype, int(st["value"]),
                             tr("homing %s (0x%04X:%02X)") % (tr(name), index, sub),
                             text_en="homing %s (0x%04X:%02X)" % (name, index, sub)))
        self.notes.append(tr("homing by method %d, as chosen for this axis") % chosen["method"])
        return out

    def pin(self, name):
        p = self.run.pins("%s.%s" % (self.name, name)).get("%s.%s" % (self.name, name))
        if p is None:
            raise testmode.TestError(tr("%s.%s: no such pin") % (self.name, name))
        return p.value

    def prepare(self):
        """Write the limits to the drive and to HAL. The drive stays disabled."""
        s = self.settings
        if s["scale"] == 0:
            raise testmode.TestError(tr("the scale (counts per mm) cannot be 0"))
        first = {"%s.enable" % self.name: "FALSE",
                 "%s.pos-scale" % self.name: repr(float(s["scale"]))}
        if self.opmode or self._switches():
            first["%s.opmode-cmd" % self.name] = str(self.opmode)
        if self.mode in ("pp", "pv", "csp"):
            # the drive's velocity units taken as counts per second (in CSP for
            # velocity-fb and the feedforward's 0x60B1)
            first["%s.velo-scale" % self.name] = repr(float(s["scale"]))
        if self.mode == "pv":
            first["%s.velocity-cmd" % self.name] = "0"
        if self.mode == "pp":
            first["%s.pp-start" % self.name] = "FALSE"
        if self.homes:
            first["%s.home" % self.name] = "FALSE"
            first["%s.home-hold" % self.name] = "TRUE" if self.home_hold else "FALSE"
        if self.mode == "csp":
            first["%s.ferror-max" % self.name] = repr(float(abs(s["following-error"])))
        self.run.setp_many(first)
        counts = int(self.pin("drv-actual-position"))
        self.limits, self.notes = plan_limits(self.slave, self._has, s["scale"], counts, s,
                                              self.axis, self.mode)
        if self.opmode:
            self.notes.insert(0, tr("in %s: switched to with opmode-cmd %d; back to %s at Done")
                              % (self.mode.upper(), self.opmode, mode_of(self.slave).upper()))
        if self.homes:
            self.limits += self._homing_limits()
        # the drive's own values first, kept in a file until put back
        for lim in self.limits:
            lim.original = tool.upload(self.position, lim.index, lim.subindex, lim.dtype)
            if lim.original is None:
                raise testmode.TestError(tr("cannot read 0x%04X:%02X from slave %d")
                                         % (lim.index, lim.subindex, self.position))
        # each original is in the file before its limit is written, so that
        # a crash at any point leaves nothing in the drive without a way back
        tried = []
        try:
            for lim in self.limits:
                _save_restores(pending_restores() + [_entry(lim, self.position, self.name)])
                tried.append(lim)
                tool.download(self.position, lim.index, lim.subindex, str(lim.value), lim.dtype)
        except tool.ToolError as e:
            self.limits = tried
            self.restore()
            raise testmode.TestError(tr("the drive refused 0x%04X:%02X = %d: %s")
                                     % (lim.index, lim.subindex, lim.value, e))
        if self.homes:
            self.homing_method = tool.upload(self.position, 0x6098 + self.axis * config.AXIS_OFFSET,
                                             0, "int8")
        self.start = float(self.pin("pos-fb"))
        self.target = self.start
        travel = abs(s["travel"])
        if self.mode == "csp":
            self.run.setp_many({
                "%s.maxv" % self.limit3: repr(float(abs(s["max-velocity"]))),
                "%s.maxa" % self.limit3: repr(float(abs(s["max-acceleration"]))),
                "%s.min" % self.limit3: repr(self.start - travel),
                "%s.max" % self.limit3: repr(self.start + travel),
                "%s.in1" % self.sel: repr(self.start)})
        elif self.mode == "pp":
            values = {"%s.pp-relative" % self.name: "FALSE"}
            # the pin is there only when 0x6081 is in the process data; else the drive's
            # own 0x6081, written above, sets the velocity
            if "%s.pp-velocity" % self.name in self.run.pins("%s.pp-velocity" % self.name):
                values["%s.pp-velocity" % self.name] = repr(float(abs(s["max-velocity"])))
            self.run.setp_many(values)
        self.prepared = True

    def enable(self, on):
        """Hold-to-enable: on while the button is held. The target starts
        where the drive is, so that enabling does not move it. Off also
        drops a pending move, a PV velocity and the start edges."""
        if not self.prepared:
            raise testmode.TestError(tr("prepare the drive first"))
        values = {}
        if on:
            self.check_inside()
            if self.mode == "csp":
                self.target = float(self.pin("pos-fb"))
                values["%s.in1" % self.sel] = repr(self.target)
        else:
            self.pending = None
            self.homing = False
            self.check = None
            if self.mode == "pv":
                values["%s.velocity-cmd" % self.name] = "0"
            if self.mode == "pp":
                values["%s.pp-start" % self.name] = "FALSE"
            if self.homes:
                values["%s.home" % self.name] = "FALSE"
        values["%s.enable" % self.name] = "TRUE" if on else "FALSE"
        self.run.setp_many(values)

    def _clamp(self, target):
        travel = abs(self.settings["travel"])
        return min(max(target, self.start - travel), self.start + travel)

    def check_inside(self):
        """Refuses to enable a drive that stands outside the test's travel (moved
        by hand since prepare(), or the coordinates moved): a jog would be clamped
        into the travel and move the other way, and the drive's own limits
        (0x607D) are around the old place too (2026-12-19, X ran into its end stop)."""
        if self.start is None:
            return
        travel = abs(self.settings["travel"])
        pos = float(self.pin("pos-fb"))
        # two counts: where a jog to the edge settles
        slack = 2.0 / abs(self.settings.get("scale") or 1.0)
        if not self.start - travel - slack <= pos <= self.start + travel + slack:
            raise testmode.TestError(
                tr("%s stands at %g, outside the test's travel %g..%g (moved by hand?): not enabled; "
                   "prepare the drive again") % (self.name, pos, self.start - travel, self.start + travel))

    @staticmethod
    def _onward(base, target, delta):
        """A jog never moves against its direction: the travel's edge behind the
        base is the base."""
        return max(target, base) if delta > 0 else min(target, base) if delta < 0 else base

    def jog(self, delta):
        """Move the target by delta (machine units), within the travel. In
        CSP the limit3 follows at once; in PP the move starts once the
        drive is enabled (tick)."""
        if not self.prepared or self.target is None:
            raise testmode.TestError(tr("prepare the drive first"))
        if self.mode == "csp":
            self.target = self._onward(self.target, self._clamp(self.target + delta), delta)
            self.run.setp_many({"%s.in1" % self.sel: repr(self.target)})
        elif self.mode == "pp":
            # from where the drive is: a step never adds up beyond the travel
            fb = float(self.pin("pos-fb"))
            self.target = self._onward(fb, self._clamp(fb + delta), delta)
            self.pending = ("move", self.target)
        else:
            raise testmode.TestError(tr("%s is in %s: it is run, not jogged") % (self.name, self.mode))
        return self.target

    def run_velocity(self, sign):
        """PV: run at the maximum velocity, sign +1 or -1, while held."""
        if not self.prepared:
            raise testmode.TestError(tr("prepare the drive first"))
        if self.mode != "pv":
            raise testmode.TestError(tr("%s is not in PV") % self.name)
        self.pending = ("run", sign * abs(self.settings["max-velocity"]))

    def home_refused(self):
        """Why a homing cannot start now, or None when it can."""
        if not self.prepared:
            return tr("prepare the drive first")
        if not self.homes:
            return tr("%s has no hm in its modes") % self.name
        if self.homing_method not in HOMING_STAYS and not self.home_moves_ok:
            return (tr("homing here would move the axis: %s. Tick \"The homing may move the axis\" "
                       "when it is free to move and the emergency stop is within reach.")
                    % homing_text(self.homing_method))
        return None

    def home(self):
        """Home by the drive's method, once it is enabled (tick)."""
        why = self.home_refused()
        if why is not None:
            raise testmode.TestError(why)
        self.pending = ("home",)

    def tick(self, enabled):
        """Called with the drive's stat-op-enabled: starts a pending move,
        run or homing once the drive is enabled. Returns what it started."""
        if self.pending is None or not enabled:
            return None
        what, self.pending = self.pending, None
        if what[0] == "move":
            self.run.setp_many({"%s.pp-target" % self.name: repr(what[1]),
                                "%s.pp-start" % self.name: "TRUE"})
        elif what[0] == "run":
            self.run.setp_many({"%s.velocity-cmd" % self.name: repr(what[1])})
        elif what[0] == "home":
            self.run.setp_many({"%s.home" % self.name: "TRUE"})
            self.homing = True
            self.home_seen = False
        return what[0]

    def home_result(self):
        """While a homing runs: "homed" when the drive reports it attained
        (the position is the homed one now), "error" when it failed, else
        None. Only after the profile has been seen homing (stat-homed from
        an earlier homing stays set until the next starts). The caller
        disables the drive."""
        if not self.homing:
            return None
        pins = self.run.pins("%s." % self.name)

        def on(name):
            p = pins.get("%s.%s" % (self.name, name))
            return p is not None and p.value == "TRUE"
        if on("stat-homing"):
            self.home_seen = True
        result = ("error" if on("home-error") else
                  "homed" if self.home_seen and on("stat-homed") and not on("stat-homing") else None)
        if result:
            self.homing = False
        return result

    def start_follow_check(self):
        """After a homing in CSP, before the drive is disabled: does it
        follow its target? Some drives ignore it after (some kinds of)
        homing until they are enabled again (an ECT60 after torque homing).
        The test's travel moves with the new coordinates (the same place),
        the limit3 is brought to where the drive stands (the profile holds
        the drive until its command is there, so this does not move it),
        then the target is moved FOLLOW_STEP one way and, if the drive did
        not get there (it may stand against a stop), the other way.
        follow_step() gives the answer. False when there is nothing to
        check (not CSP)."""
        if self.mode != "csp" or not self.limit3:
            return False
        s = self.settings
        travel = abs(s["travel"])
        pos = float(self.pin("pos-fb"))
        self.start = self.target = pos
        huge = repr(1e12)
        self.run.setp_many({"%s.maxv" % self.limit3: huge, "%s.maxa" % self.limit3: huge,
                            "%s.min" % self.limit3: repr(pos - travel),
                            "%s.max" % self.limit3: repr(pos + travel),
                            "%s.in1" % self.sel: repr(pos)})
        self.check = {"stage": "align", "t": time.monotonic(), "pos": pos,
                      "step": min(FOLLOW_STEP, travel / 4) or FOLLOW_STEP}
        return True

    def follow_step(self):
        """Called while the check runs: None until it is done, then
        "follows" or "does not follow"."""
        c = self.check
        if c is None:
            return None
        s = self.settings
        now = time.monotonic()
        if c["stage"] == "align":
            out = self.run.pins("%s.out" % self.limit3).get("%s.out" % self.limit3)
            there = out is not None and abs(float(out.value) - c["pos"]) <= c["step"] * 0.01
            if not there and now - c["t"] < 0.5:
                return None
            self.run.setp_many({"%s.maxv" % self.limit3: repr(float(abs(s["max-velocity"]))),
                                "%s.maxa" % self.limit3: repr(float(abs(s["max-acceleration"])))})
            c.update(stage="+", t=now, goal=c["pos"] + c["step"])
            self.target = c["goal"]
            self.run.setp_many({"%s.in1" % self.sel: repr(c["goal"])})
            return None
        fb = float(self.pin("pos-fb"))
        if abs(fb - c["goal"]) <= c["step"] * 0.25:
            self.check = None
            return "follows"
        v, a = abs(s["max-velocity"]) or 1.0, abs(s["max-acceleration"]) or 1.0
        if now - c["t"] < 1.0 + c["step"] / v + 2 * v / a:
            return None
        if c["stage"] == "+":
            c.update(stage="-", t=now, goal=c["pos"] - c["step"])
            self.target = c["goal"]
            self.run.setp_many({"%s.in1" % self.sel: repr(c["goal"])})
            return None
        self.check = None
        self.target = fb
        self.run.setp_many({"%s.in1" % self.sel: repr(fb)})
        return "does not follow"

    def fault_reset(self, on):
        self.run.setp_many({"%s.fault-reset" % self.name: "TRUE" if on else "FALSE"})

    def restore(self):
        """Disable the drive and put its own limits back. Returns the
        failures as readable strings."""
        failed = []
        try:
            values = {"%s.enable" % self.name: "FALSE"}
            if self.mode == "csp":
                values["%s.ferror-max" % self.name] = "0"
            if self.limit3:
                values["%s.maxv" % self.limit3] = "0"
            if self.mode == "pv":
                values["%s.velocity-cmd" % self.name] = "0"
            if self.opmode:
                values["%s.opmode-cmd" % self.name] = "0"
            self.pending = None
            self.run.setp_many(values)
        except (testmode.TestError, OSError):
            pass
        entries = pending_restores()
        for lim in self.limits:
            try:
                tool.download(self.position, lim.index, lim.subindex, str(lim.original), lim.dtype)
                entries = [e for e in entries if not (
                    e.get("position") == self.position and e.get("index") == lim.index
                    and e.get("subindex") == lim.subindex)]
            except tool.ToolError as e:
                failed.append(tr("0x%04X:%02X back to %d: %s") % (lim.index, lim.subindex,
                                                             lim.original, e))
        if entries:
            _save_restores(entries)
        elif os.path.exists(RESTORE_FILE):
            os.remove(RESTORE_FILE)
        self.prepared = False
        return failed


def hal_scale(hal_dir, name):
    """<name>.pos-scale as set in a configuration's HAL files, or None."""
    try:
        files = [os.path.join(hal_dir, f) for f in os.listdir(hal_dir) if f.endswith(".hal")]
    except OSError:
        return None
    for path in files:
        try:
            with open(path, errors="replace") as f:
                for line in f:
                    p = line.split("#")[0].split()
                    if len(p) == 3 and p[0] == "setp" and p[1] == "%s.pos-scale" % name:
                        try:
                            return float(p[2])
                        except ValueError:
                            pass
        except OSError:
            pass
    return None


