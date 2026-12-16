"""What a Write changes in a LinuxCNC that runs with the configuration: the
HAL files' and the INI file's changes made in its HAL too, so that a switch
or a value is tried without stopping LinuxCNC, changing and starting it
again (the user, 2026-12-14). The files are written as always; this only
says which of their changes can be made in the running HAL now, which only
with the machine off (scales, the drives' and joints' motor connections:
the axis order), and which take a restart (a component loaded, a function
added, a key LinuxCNC reads only at its start).

No Qt; the commands are run by run() with halcmd."""

import re
from dataclasses import dataclass, field

from . import integrate
from .i18n import tr

# [SECTION]KEY in a HAL line, as halcmd substitutes it from the INI file
INI_REF = re.compile(r"\[([^\]\s]+)\]([A-Za-z0-9_]+)")

# INI keys LinuxCNC takes while it runs: task's ini.* pins (emc/ini/inihal.cc)
JOINT_KEYS = {"BACKLASH": "backlash", "FERROR": "ferror", "MIN_FERROR": "min_ferror",
              "MIN_LIMIT": "min_limit", "MAX_LIMIT": "max_limit", "MAX_VELOCITY": "max_velocity",
              "MAX_ACCELERATION": "max_acceleration", "HOME": "home", "HOME_OFFSET": "home_offset",
              "HOME_SEQUENCE": "home_sequence"}
AXIS_KEYS = {"MIN_LIMIT": "min_limit", "MAX_LIMIT": "max_limit", "MAX_VELOCITY": "max_velocity",
             "MAX_ACCELERATION": "max_acceleration"}
TRAJ_KEYS = {"DEFAULT_LINEAR_VELOCITY": "traj_default_velocity",
             "MAX_LINEAR_VELOCITY": "traj_max_velocity",
             "DEFAULT_LINEAR_ACCELERATION": "traj_default_acceleration",
             "MAX_LINEAR_ACCELERATION": "traj_max_acceleration"}

# pins whose connection or value moves an axis when changed with the machine on
MOTOR_PIN = re.compile(r"^joint\.\d+\.(motor-|amp-|pos-cmd|pos-fb)")
MOTOR_PARAM = re.compile(r"\.(pos-scale|velo-scale)$")


@dataclass
class Change:
    text: str                       # what it is, for the user
    commands: list = field(default_factory=list)    # halcmd lines
    machine_off: bool = False       # only with the machine off


@dataclass
class Live:
    now: list = field(default_factory=list)         # [Change]
    restart: list = field(default_factory=list)     # [text]: at the next start only

    @property
    def machine_off(self):
        return [c for c in self.now if c.machine_off]

    def __bool__(self):
        return bool(self.now or self.restart)


def hal_lines(text):
    """The HAL commands of a .hal file's text: comments and blank lines left
    out, continuation lines joined, words split."""
    out, cont = [], ""
    for raw in (text or "").splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if line.endswith("\\"):
            cont += line[:-1] + " "
            continue
        line = (cont + line).strip()
        cont = ""
        if line:
            out.append(tuple(line.split()))
    return out


def ini_values(text):
    """{(section, key): value} of an INI file's text (the first section of a name)."""
    lines = (text or "").splitlines()
    out = {}
    for line, (section, first) in zip(lines, integrate._sections(lines)):
        s = line.strip()
        if section and first and "=" in s and not s.startswith(("#", ";", "[")):
            k, v = s.split("=", 1)
            out.setdefault((section, k.strip()), v.split("#")[0].strip())
    return out


def substitute(words, ini):
    """A HAL line's words with [SECTION]KEY replaced by the INI's values; None
    when one of them is not in the INI."""
    out = []
    for w in words:
        missing = []

        def value(m):
            v = ini.get((m.group(1), m.group(2)))
            if v is None:
                missing.append(m.group(0))
                return m.group(0)
            return v
        out.append(INI_REF.sub(value, w))
        if missing:
            return None
    return tuple(out)


def net_pins(words):
    """(signal, [pins]) of a net line (arrows left out)."""
    rest = [w for w in words[2:] if w not in ("=>", "<=", "<=>")]
    return words[1], rest


def drive_prefixes(cfg):
    from . import config
    return tuple("%s." % a for s in (cfg or {}).get("slaves") or []
                 if s.get("profile") == "cia402" for a in config.axes(s))


def _moves(pins, drives):
    return any(MOTOR_PIN.match(p) or p.startswith(drives) for p in pins)


def changes(plan, cfg=None):
    """Live of a plan (integrate.plan): what of its changes can be made in the
    HAL of a LinuxCNC that runs with the configuration."""
    live = Live()
    drives = drive_prefixes(cfg)
    ini_old, ini_new = {}, {}
    for c in plan.changes:
        if c.path.endswith(".ini"):
            ini_old, ini_new = ini_values(c.old), ini_values(c.new)
    # the INI file: ini.* pins for what LinuxCNC takes while running
    changed_keys = {k for k in set(ini_old) | set(ini_new) if ini_old.get(k) != ini_new.get(k)}
    for section, key in sorted(changed_keys):
        new = ini_new.get((section, key))
        m = re.match(r"^(JOINT|AXIS)_(\w+)$", section)
        pin = None
        if m and m.group(1) == "JOINT" and key in JOINT_KEYS and m.group(2).isdigit():
            pin = "ini.%s.%s" % (m.group(2), JOINT_KEYS[key])
        elif m and m.group(1) == "AXIS" and key in AXIS_KEYS and len(m.group(2)) == 1:
            pin = "ini.%s.%s" % (m.group(2).lower(), AXIS_KEYS[key])
        elif section == "TRAJ" and key in TRAJ_KEYS:
            pin = "ini.%s" % TRAJ_KEYS[key]
        if pin and new is not None:
            live.now.append(Change("[%s]%s = %s" % (section, key, new), ["setp %s %s" % (pin, new)]))
        elif not _used_in_hal(plan, section, key):
            live.restart.append("[%s]%s = %s" % (section, key, new if new is not None else tr("(removed)")))
    for c in plan.changes:
        if not c.path.endswith(".hal"):
            if not c.path.endswith((".ini", ".yaml")):
                live.restart.append("%s (%s)" % (c.name, c.what or c.kind))
            continue
        old = hal_lines(c.old if c.kind != "new" else "")
        new = hal_lines(c.new if c.kind != "remove" else "")
        old_set, new_set = set(old), set(new)
        removed = [w for w in old if w not in new_set]
        added = [w for w in new if w not in old_set]
        # the signals of the nets that stay: a pin that only moves within them is unchanged
        kept = {}
        for w in new:
            if w[0] == "net":
                sig, pins = net_pins(w)
                kept.setdefault(sig, set()).update(pins)
        before = {}
        for w in old:
            if w[0] == "net":
                sig, pins = net_pins(w)
                before.setdefault(sig, set()).update(pins)
        for w in removed:
            if w[0] == "net":
                sig, pins = net_pins(w)
                gone = [p for p in pins if p not in kept.get(sig, set())]
                if gone:
                    live.now.append(Change(tr("%s: %s no longer on %s") % (c.name, ", ".join(gone), sig),
                                           ["unlinkp %s" % p for p in gone], _moves(gone, drives)))
            elif w[0] == "setp":
                live.restart.append(tr("%s: %s (removed: the value stays until LinuxCNC restarts)")
                                    % (c.name, " ".join(w)))
            else:           # loadrt, addf, ...: what LinuxCNC set up at its start
                live.restart.append(tr("%s: %s (removed)") % (c.name, " ".join(w)))
        for w in added:
            words = substitute(w, ini_new)
            if words is None:
                live.restart.append(tr("%s: %s (an INI value it needs is missing)") % (c.name, " ".join(w)))
                continue
            if words[0] == "net":
                sig, pins = net_pins(words)
                new_pins = [p for p in pins if p not in before.get(sig, set())]
                if new_pins:
                    live.now.append(Change(tr("%s: %s on %s") % (c.name, ", ".join(new_pins), sig),
                                           ["net %s %s" % (sig, p) for p in new_pins],
                                           _moves(new_pins, drives)))
            elif words[0] == "setp" and len(words) == 3:
                live.now.append(Change("%s: %s = %s" % (c.name, words[1], words[2]),
                                       ["setp %s %s" % (words[1], words[2])],
                                       bool(MOTOR_PARAM.search(words[1])) or
                                       words[1].startswith(drives)))
            else:
                live.restart.append("%s: %s" % (c.name, " ".join(w)))
    # a HAL line unchanged that takes an INI value that changed (a joint's SCALE)
    for c in plan.changes:
        if c.path.endswith(".hal") and c.kind != "remove":
            new = hal_lines(c.new)
            old_set = set(hal_lines(c.old if c.kind != "new" else ""))
            for w in new:
                if w in old_set and w[0] == "setp" and len(w) == 3 and any(
                        (m.group(1), m.group(2)) in changed_keys for m in INI_REF.finditer(w[2])):
                    words = substitute(w, ini_new)
                    if words:
                        live.now.append(Change("%s = %s (%s)" % (words[1], words[2], w[2]),
                                               ["setp %s %s" % (words[1], words[2])],
                                               bool(MOTOR_PARAM.search(words[1])) or
                                               words[1].startswith(drives)))
    return live


def _used_in_hal(plan, section, key):
    """Whether one of the plan's HAL files takes [section]key (a setp it makes live)."""
    ref = "[%s]%s" % (section, key)
    return any(c.path.endswith(".hal") and ref in (c.new or "") for c in plan.changes)


def machine_on(halcmd):
    """Whether the machine is switched on (motion enabled) in the running HAL;
    halcmd(*args) -> its output."""
    out = halcmd("-s", "show", "pin", "motion.motion-enabled")
    return any(f[3:5] == ["TRUE", "motion.motion-enabled"] for f in (l.split() for l in out.splitlines()))


def run(live, halcmd_file, machine_is_on):
    """Make the changes in the running HAL: those that need the machine off only
    when it is off. halcmd_file(text) runs halcmd lines and returns (ok, message).
    Returns ([done Change], [(Change, why)])."""
    done, failed = [], []
    # unlinks first: a pin moved from one signal to another
    order = sorted(live.now, key=lambda c: 0 if c.commands and c.commands[0].startswith("unlinkp")
                   else 1)
    for c in order:
        if c.machine_off and machine_is_on:
            failed.append((c, tr("the machine is on")))
            continue
        ok, message = halcmd_file("\n".join(c.commands) + "\n")
        (done.append(c) if ok else failed.append((c, message)))
    return done, failed


def drift(folder, ini, pins, params):
    """What of ecat's own HAL files (ecatsetup-load.hal, ecatsetup.hal in the INI file's
    folder) the running HAL does not have: [text]. ini: {(section, key): value}; pins,
    params: {name: testmode.Pin} of the running HAL. A change made by hand with halcmd,
    or one Write could not make while LinuxCNC ran, shows here."""
    import os
    out = []
    for name in (integrate.LOAD_FILE, integrate.MAIN_FILE):
        try:
            with open(os.path.join(folder, name), errors="replace") as f:
                lines = hal_lines(f.read())
        except OSError:
            continue
        for w in lines:
            words = substitute(w, ini)
            if words is None:
                continue
            if words[0] == "net":
                sig, names = net_pins(words)
                for p in names:
                    have = pins.get(p)
                    if have is None:
                        out.append(tr("%s: %s is not in the running HAL (at the next start)") % (name, p))
                    elif have.signal != sig:
                        out.append(tr("%s: %s is on %s, the file has %s") % (
                            name, p, have.signal or tr("no signal"), sig))
            elif words[0] == "setp" and len(words) == 3:
                have = params.get(words[1]) or pins.get(words[1])
                if have is None:
                    out.append(tr("%s: %s is not in the running HAL") % (name, words[1]))
                elif not _same_value(have.value, words[2]):
                    out.append(tr("%s: %s is %s, the file has %s") % (name, words[1], have.value,
                                                                 words[2]))
    return out


def _same_value(running, written):
    a, b = running.upper(), written.upper()
    bools = {"TRUE": 1.0, "FALSE": 0.0}
    try:
        x = bools[a] if a in bools else float(int(a, 0) if a[:2] == "0X" else a)
        y = bools[b] if b in bools else float(int(b, 0) if b[:2] == "0X" else b)
    except ValueError:
        return a == b
    return abs(x - y) <= 1e-9 * max(1.0, abs(x), abs(y))
