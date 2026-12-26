"""Writing an ecat configuration into a LinuxCNC configuration: the HAL
files, the INI changes, and the joints connected to drives.

Two HAL files are written next to the INI file:

- ecatsetup-load.hal, the first HALFILE, loads the component, so that the
  slaves' pins exist for the user's own HAL files;
- ecatsetup.hal, the last HALFILE, adds the component's functions to the
  servo thread (which exists only once motmod is loaded, in the user's
  files) and connects the joints to their drives.

A file is ecat's own when it carries HEADER, whatever its name (own_files).
Up to 0.27.1 the files were ethercat-load.hal and ethercat.hal (OLD_NAMES),
a name lcec configurations use for files of their own: Apply moves ecat's
own old files to the new names (the old ones kept as .bak), and a file of
the user's is never renamed. When a new name is taken by a file of the
user's, ecat's takes the next free one (ecatsetup-2.hal); the INI names it.

EtherCAT Setup writes only its own two files, and writes them again each
time; the user's files are changed only where the plan shows it, and what
the user writes there applies before the window. Lines of the user's are
commented out (COMMENT in front) only when they stand in for hardware:
lcec's (loading it, its functions; a line with an lcec pin is rewritten in
place, below the old one commented out) and the simulation's, where the
window connects a real pin in its place (stand_in in plan()). Their signal
names are kept in ecatsetup.hal, so that other lines using them still work.
Every other line stays: the window's pins join its signal in ecatsetup.hal,
or the window's connection is left out (and named) when the signal has a
writer already; a setp of the user's applies, since ecatsetup-load.hal sets
the configuration's values (scales, parameters, hal-value) right after
loadrt, before the user's files. A line a change would break (a pin the
configuration no longer has) is named before anything is written. Every
changed file is kept as .bak.

The joints' scales are kept in the INI file, [JOINT_n]SCALE (since 0.30;
the YAML had them before): ecatsetup-load.hal sets pos-scale from there, so
the number is in one place only. A YAML that still has them gives them to
the INI file at the next write.

Nothing here uses Qt; plan() shows what apply() would write.
"""

import copy
import functools
import os
import re
import shutil
from dataclasses import dataclass, field

from . import config, halwiring, iniconfig, lcnc_env
from .i18n import T_, N_, casual_keeps, ntr, tr

LOAD_FILE = "ecatsetup-load.hal"
MAIN_FILE = "ecatsetup.hal"
OLD_NAMES = {"load": "ethercat-load.hal", "main": "ethercat.hal"}   # up to 0.27.1
COMMENT = "#ecatsetup: "
HEADER = ("# Written by EtherCAT Setup; it is rewritten when the program writes the\n"
          "# configuration again. Change the joints and drives in the program.\n")
# the same first line (written_by_us looks for it): with the configuration in the
# INI file (branch ini-config) the HAL files are read back, a hand edit applies
HEADER_INI = (HEADER.splitlines(keepends=True)[0] +
              "# configuration again, from what this file says: a line changed here\n"
              "# by hand applies (lines it cannot make again are named before it writes).\n")
ARROWS = {"=>", "<=", "<=>"}

# a joint's pin, the drive's pin, and which way the value goes
CONNECTIONS = [
    ("motor-pos-cmd", "pos-cmd", "=>", "pos-cmd"),
    ("motor-pos-fb", "pos-fb", "<=", "pos-fb"),
    ("amp-enable-out", "enable", "=>", "enable"),
    ("amp-fault-in", "drv-fault", "<=", "amp-fault"),
]
HOMING = ("index-enable", "index-enable", "<=>", "index-enable")

# Homing through the homing module cia402_homecomp (a test, beside
# index-enable; linuxcnc.joints[].homing: homecomp): the module sits
# between the joint and the drive. As (joint pin, other pin, arrow,
# suffix) like CONNECTIONS, "J." a pin of the joint, "D." one of the
# drive. A row whose first pin is already on a signal of this joint
# adds the other pin to that signal (the module reads the command too).
HOMECOMP = "cia402_homecomp"
HOMECOMP_CONNECTIONS = [
    ("J.motor-pos-cmd", "D.pos-cmd", "=>", "pos-cmd"),
    ("J.motor-pos-cmd", "J.cia-pos-cmd", "=>", "pos-cmd"),
    ("J.motor-pos-fb", "J.cia-pos-fb-out", "<=", "pos-fb"),
    ("J.cia-pos-fb-in", "D.pos-fb", "<=", "pos-actual"),
    ("J.cia-velocity-fb-in", "D.velocity-fb", "<=", "vel-actual"),
    ("J.amp-enable-out", "J.cia-enable-in", "=>", "enable"),
    ("J.cia-enable-out", "D.enable", "=>", "drive-enable"),
    ("J.amp-fault-in", "D.drv-fault", "<=", "amp-fault"),
    ("J.cia-stat-fault", "D.drv-fault", "<=", "amp-fault"),
    ("J.cia-home", "D.home", "=>", "home"),
    ("J.cia-stat-homed", "D.stat-homed", "<=", "homed"),
    ("J.cia-stat-homing", "D.stat-homing", "<=", "homing"),
    ("J.cia-stat-homing-error", "D.home-error", "<=", "home-error"),
    ("J.cia-stat-op-enabled", "D.stat-op-enabled", "<=", "op-enabled"),
    ("J.cia-opmode-display", "D.opmode-display", "<=", "opmode"),
]


# -- the INI file

EXPANDED = ".expanded"


def include_path(ini_path, name):
    """The file an #INCLUDE line names, as the linuxcnc script finds it:
    ~ and $VARIABLES expanded, relative to the INI file's folder."""
    name = os.path.expandvars(os.path.expanduser(name))
    return os.path.join(os.path.dirname(os.path.abspath(ini_path)), name)


def ini_lines(path):
    """[(file, line)] of an INI file with its #INCLUDEs in place, as the
    linuxcnc script expands them before anything reads the file: only the
    main file's "#INCLUDE <file>" lines count (an included file is copied
    as it is), and a file that cannot be read is left out. The #INCLUDE
    line itself stays, as a comment of the main file."""
    out = []
    for line in read_text(path).splitlines(keepends=True):
        out.append((path, line))
        f = line.split()
        if len(f) >= 2 and f[0] == "#INCLUDE":
            inc = include_path(path, line.strip()[len("#INCLUDE"):].strip())
            try:
                text = read_text(inc)
            except OSError:
                continue
            if text and not text.endswith("\n"):
                text += "\n"
            out += [(inc, x) for x in text.splitlines(keepends=True)]
    return out


def ini_includes(path):
    """The files the INI file's #INCLUDE lines name that exist."""
    return list(dict.fromkeys(f for f, _ in ini_lines(path) if f != path))


def expanded_source(path):
    """For the file LinuxCNC writes from an INI file with #INCLUDEs
    (<name>.ini.expanded, written again at every start), the INI file it is
    made from; None for any other file."""
    if path.endswith(EXPANDED):
        src = path[:-len(EXPANDED)]
        return src if os.path.exists(src) else None
    return None


def _sections(lines):
    """Each line's section, and whether it is in the first section of that
    name: LinuxCNC's INI reader looks a key up in the first [SECTION] only."""
    out, current, first, seen = [], None, False, set()
    for line in lines:
        t = line.strip()
        if t.startswith("[") and "]" in t:
            current = t[1:t.index("]")].strip()
            first = current not in seen
            seen.add(current)
        out.append((current, first))
    return out


def read_ini(path):
    """[(section, key, value)] in file order, as LinuxCNC reads them:
    #INCLUDEs expanded, and only the first section of each name."""
    out = []
    lines = [x for _, x in ini_lines(path)]
    for line, (section, first) in zip(lines, _sections(lines)):
        s = line.strip()
        if section and first and "=" in s and not s.startswith(("#", ";", "[")):
            k, v = s.split("=", 1)
            out.append((section, k.strip(), v.split("#")[0].strip()))
    return out


def ini_config(ini):
    """The configuration file the INI file names ([ETHERCAT]CONFIG, beside
    the INI file), the INI file itself when its [ETHERCAT] holds the
    configuration (branch ini-config), or None when it names none or the INI
    cannot be read."""
    if ini_holds_config(ini):
        return os.path.abspath(ini)
    try:
        name = ini_get(read_ini(ini), "ETHERCAT", "CONFIG")
    except OSError:
        return None
    return os.path.join(os.path.dirname(os.path.abspath(ini)), name) if name else None


def ini_holds_config(ini):
    """Whether the INI file's [ETHERCAT] section is the configuration itself."""
    try:
        with open(ini) as f:
            return iniconfig.has_config(f.read())
    except (OSError, iniconfig.IniConfigError, UnicodeDecodeError):
        return False


def in_ini(ini_path, yaml_name):
    """Whether the configuration is written into the INI file's [ETHERCAT]
    (its name is the INI file's) instead of a file of its own."""
    return iniconfig.is_ini(yaml_name)


def ini_get(entries, section, key, default=None):
    for s, k, v in entries:
        if s == section and k == key:
            return v
    return default


def ini_all(entries, section, key):
    return [v for s, k, v in entries if s == section and k == key]


def ini_twopass(ini_path):
    """Whether LinuxCNC reads the configuration's HAL files with twopass ([HAL]TWOPASS
    set to anything but empty, as linuxcnc's script tests it)."""
    try:
        return bool((ini_get(read_ini(ini_path), "HAL", "TWOPASS", "") or "").strip())
    except OSError:
        return False


def ini_joints(ini_path):
    """[(joint number, axis letter or "", joint type)] from the INI file."""
    e = read_ini(ini_path)
    try:
        n = int(ini_get(e, "KINS", "JOINTS") or 0)
    except ValueError:
        n = 0
    letters = ""
    kins = ini_get(e, "KINS", "KINEMATICS") or ""
    m = re.search(r"coordinates=([A-Za-z]+)", kins)
    if m:
        letters = m.group(1).upper()
    else:
        letters = (ini_get(e, "KINS", "COORDINATES") or ini_get(e, "TRAJ", "COORDINATES")
                   or "").replace(" ", "").upper()
    return [(j, letters[j] if len(letters) == n else "",
             ini_get(e, "JOINT_%d" % j, "TYPE", "LINEAR")) for j in range(n)]


HALLIB = os.environ.get("HALLIB_DIR") or lcnc_env.hallib()


def find_hal_file(d, name):
    """Where LinuxCNC finds a HALFILE: the configuration folder, then its
    library (HALLIB_PATH is .:HALLIB_DIR); LIB: names only the library."""
    if name.startswith("LIB:"):
        return os.path.join(HALLIB, name[4:])
    path = os.path.join(d, name)
    if os.path.exists(path):
        return path
    lib = os.path.join(HALLIB, name)
    return lib if os.path.exists(lib) else path


def user_hal_files(ini_path, postgui=None):
    """The INI's HAL files other than ecat's own, as paths. postgui True
    gives only the POSTGUI_HALFILEs, False only the HALFILEs."""
    d = os.path.dirname(os.path.abspath(ini_path))
    e = read_ini(ini_path)
    files = []
    for key in ("HALFILE", "POSTGUI_HALFILE"):
        if postgui is not None and postgui != (key == "POSTGUI_HALFILE"):
            continue
        for v in ini_all(e, "HAL", key):
            name = v.split()[0] if v.split() else ""
            if not name or is_ours(d, name):
                continue
            files.append(find_hal_file(d, name))
    return files


_ROLE = [("load", re.compile(r"(ecatsetup-load(-\d+)?|ethercat-load)\.hal")),
         ("main", re.compile(r"(ecatsetup(-\d+)?|ethercat)\.hal"))]


def role_of(name):
    """"load" or "main" for a name ecat's own files have or had, else None."""
    return next((r for r, pat in _ROLE if pat.fullmatch(name or "")), None)


def written_by_us(path):
    """Whether the file at path carries HEADER (False when it cannot be read)."""
    try:
        return HEADER.splitlines()[0] in read_text(path)[:400]
    except OSError:
        return False


def is_ours(d, name):
    """Whether the INI's HAL file `name` (in folder d) is one of ecat's own:
    a name ecat's files have or had, and written by EtherCAT Setup or not
    written yet. A file of the user's with such a name (lcec configurations
    often have an ethercat.hal) is the user's."""
    if role_of(name) is None:
        return False
    path = os.path.join(d, name)
    return not os.path.exists(path) or written_by_us(path)


def own_files(ini_path):
    """{"load": path, "main": path}: ecat's own files of this configuration
    as they are now: those the INI names (an old name too), else the default
    names when such a file exists and is ecat's, else None."""
    d = os.path.dirname(os.path.abspath(ini_path))
    out = {"load": None, "main": None}
    try:
        values = [v.split()[0] for v in ini_all(read_ini(ini_path), "HAL", "HALFILE") if v.split()]
    except OSError:
        values = []
    for name in values:
        role = role_of(name)
        if role and out[role] is None and is_ours(d, name):
            out[role] = os.path.join(d, name)
    for role, name in (("load", LOAD_FILE), ("main", MAIN_FILE)):
        path = os.path.join(d, name)
        if out[role] is None and os.path.exists(path) and written_by_us(path):
            out[role] = path
    return out


def own_names(ini_path):
    """The file names (basenames) of ecat's own files, now and as Apply writes
    them: for telling them from the user's."""
    names = {LOAD_FILE, MAIN_FILE}
    names |= {os.path.basename(x) for x in own_files(ini_path).values() if x}
    names |= set(target_names(ini_path).values())
    return names


def target_names(ini_path):
    """{"load": name, "main": name}: the names Apply writes ecat's files under:
    a new-style name the INI already gives one, else the default, else the
    next free one when a file of the user's has it (ecatsetup-2.hal)."""
    d = os.path.dirname(os.path.abspath(ini_path))
    now = own_files(ini_path)
    out = {}
    for role, default in (("load", LOAD_FILE), ("main", MAIN_FILE)):
        cur = now[role] and os.path.basename(now[role])
        if cur and cur != OLD_NAMES[role]:
            out[role] = cur
            continue
        stem, ext = os.path.splitext(default)
        name, n = default, 2
        while os.path.exists(os.path.join(d, name)) and not written_by_us(os.path.join(d, name)):
            name, n = "%s-%d%s" % (stem, n, ext), n + 1
        out[role] = name
    return out


def hal_entries(ini_path):
    """[(INI value, path, postgui)] of the INI's HAL files other than ecat's."""
    d = os.path.dirname(os.path.abspath(ini_path))
    out = []
    for key in ("HALFILE", "POSTGUI_HALFILE"):
        for v in ini_all(read_ini(ini_path), "HAL", key):
            name = v.split()[0] if v.split() else ""
            if not name or is_ours(d, name):
                continue
            out.append((v, find_hal_file(d, name), key == "POSTGUI_HALFILE"))
    return out


# LinuxCNC's simulated configurations (configs/sim): files that simulate
SIM_FILES = {
    "simulated_home.hal": N_("home switches"), "simulated_home_lathe.hal": N_("home switches"),
    "simulated-gantry-home.hal": N_("home switches"), "simulated-xyyz-home.hal": N_("home switches"),
    "simulated_limits.hal": N_("limit switches"), "sim_spindle_encoder.hal": N_("the spindle"),
    "spindle_sim.hal": N_("the spindle"), "gantrysim.hal": N_("a gantry's joints"),
}
_SWITCH = re.compile(r"joint\.\d+\.(home-sw-in|pos-lim-sw-in|neg-lim-sw-in)$")
BASIC_SIM = "basic_sim.tcl"

# outputs of components, by HAL's naming: a pin that writes its signal
_WRITER = re.compile(r"\.(out|out-not|out-invert|home-sw|position-fb|velocity-fb)$")


def basic_sim_file(ini_path):
    """The HAL file LIB:basic_sim.tcl saved when the configuration last ran
    (<ini name>_cmds.hal in its folder), or None."""
    d = os.path.dirname(os.path.abspath(ini_path))
    path = os.path.join(d, os.path.splitext(os.path.basename(ini_path))[0] + "_cmds.hal")
    return path if os.path.exists(path) else None


# [EMCMOT]COMM_TIMEOUT (s) written at least: LinuxCNC starts task before it reads the
# HAL files, and task's first command to motion waits only this long (1 s when not
# set) for the servo thread, which runs once every HAL file is read; ecat's load
# scans the bus (0.75 s with 4 slaves here, more with a larger bus or when the idle
# master is stopped first). Too short: "USRMOT: ERROR: command 33 timeout",
# "emcTrajInit failed", and LinuxCNC runs without its trajectory settings
# (2026-12-15, QtPlasma).
MIN_COMM_TIMEOUT = 3.0


def comm_timeout(ini_path):
    """[EMCMOT]COMM_TIMEOUT as LinuxCNC takes it (1.0 when not set), or None
    when it is no number."""
    v = ini_get(read_ini(ini_path), "EMCMOT", "COMM_TIMEOUT")
    return 1.0 if v is None else _number(v)


def _number(text):
    try:
        return float(str(text).strip())
    except ValueError:
        return None


def ini_texts(ini_path, yaml_name, replace=None, homemod=None, names=None, scales=None, cfg=None):
    """{file: new text} of the INI file and the files it includes, with
    [ETHERCAT]CONFIG and the two HALFILEs; replace: {HALFILE value: new
    value} (a file copied into the folder). The HALFILEs go into the first
    [HAL] section, in the file that holds it (an #INCLUDEd one too), since
    LinuxCNC reads only that one; a new [ETHERCAT] goes just before it.
    homemod: [EMCMOT]HOMEMOD is set to it; without it a HOMEMOD of
    cia402_homecomp (which only ecatsetup puts there) is taken out. names:
    target_names()'s, the HAL files ecat's own are written under. scales:
    {joint: scale}, written as [JOINT_n]SCALE (ecatsetup.hal reads them).
    cfg: with yaml_name the INI file's own name, the configuration written
    into its [ETHERCAT] section instead of CONFIG (branch ini-config)."""
    nl = "\n"
    names = names or target_names(ini_path)
    d = os.path.dirname(os.path.abspath(ini_path))
    tagged = [list(x) for x in ini_lines(ini_path)]   # [file, line]
    for x in tagged:
        t = x[1].strip()
        if replace and "=" in t and t.split("=", 1)[0].strip() in ("HALFILE", "POSTGUI_HALFILE"):
            v = t.split("=", 1)[1].split("#")[0].strip()
            if v in replace:
                x[1] = "%s = %s%s" % (t.split("=", 1)[0].strip(), replace[v], nl)

    def key_of(line):
        t = line.strip()
        if "=" not in t or t.startswith(("#", ";", "[")):
            return None
        return t.split("=", 1)[0].strip()

    def in_first(name):
        secs = _sections([x[1] for x in tagged])
        return [i for i, (s, first) in enumerate(secs) if s == name and first]

    # [HAL]: ours out (from every [HAL]), then in again where they belong
    secs = _sections([x[1] for x in tagged])
    tagged = [x for x, (s, _) in zip(tagged, secs)
              if not (s == "HAL" and key_of(x[1]) == "HALFILE"
                      and is_ours(d, (x[1].split("=", 1)[1].split("#")[0].split() or [""])[0]))]
    hal = in_first("HAL")
    if not hal:
        mine = [x for x in tagged if x[0] == ini_path]
        if mine and not mine[-1][1].endswith("\n"):
            mine[-1][1] += nl
        tagged += [[ini_path, nl], [ini_path, "[HAL]" + nl]]
        hal = [len(tagged) - 1]
    hal_file = tagged[hal[0]][0]
    halfiles = [i for i in hal if key_of(tagged[i][1]) == "HALFILE"]
    first = halfiles[0] if halfiles else hal[0] + 1
    last = (halfiles[-1] + 1) if halfiles else hal[0] + 1
    tagged.insert(last, [hal_file, "HALFILE = %s%s" % (names["main"], nl)])
    tagged.insert(first, [hal_file, "HALFILE = %s%s" % (names["load"], nl)])

    # [EMCMOT]HOMEMOD: the homing module, cia402_homecomp's only
    secs = _sections([x[1] for x in tagged])
    tagged = [x for x, (sec, _) in zip(tagged, secs)
              if not (sec == "EMCMOT" and key_of(x[1]) == "HOMEMOD" and not homemod
                      and x[1].split("=", 1)[1].split("#")[0].strip() == HOMECOMP)]
    if homemod:
        emc = in_first("EMCMOT")
        line = "HOMEMOD = %s%s" % (homemod, nl)
        keys = [i for i in emc if key_of(tagged[i][1]) == "HOMEMOD"]
        if keys:
            tagged[keys[0]][1] = line
        elif emc:
            tagged.insert(emc[0] + 1, [tagged[emc[0]][0], line])
        else:
            at = in_first("HAL")[0]
            tagged[at:at] = [[hal_file, "[EMCMOT]" + nl], [hal_file, line], [hal_file, nl]]

    # [EMCMOT]COMM_TIMEOUT: at least MIN_COMM_TIMEOUT (see there); a longer one stays
    emc = in_first("EMCMOT")
    if emc:
        keys = [i for i in emc if key_of(tagged[i][1]) == "COMM_TIMEOUT"]
        if not keys:
            # after the section's last line that is not empty
            at = max(i for i in emc if tagged[i][1].strip() or i == emc[0])
            if not tagged[at][1].endswith(nl):
                tagged[at][1] += nl
            tagged.insert(at + 1, [tagged[emc[0]][0], "COMM_TIMEOUT = %s%s" % (MIN_COMM_TIMEOUT, nl)])
        elif _number(tagged[keys[0]][1].split("=", 1)[1].split("#")[0]) is not None and \
                _number(tagged[keys[0]][1].split("=", 1)[1].split("#")[0]) < MIN_COMM_TIMEOUT:
            # only the number: the line's spacing and comment stay
            tagged[keys[0]][1] = re.sub(r"(=\s*)[^\s#;]+", lambda m: m.group(1) + str(MIN_COMM_TIMEOUT),
                                        tagged[keys[0]][1], count=1)

    # [ETHERCAT]CONFIG, in the first [ETHERCAT], or a new one before [HAL]
    eth = in_first("ETHERCAT")
    if in_ini(ini_path, yaml_name):
        # the configuration itself in [ETHERCAT] (iniconfig.section_text, below)
        eth = []
    else:
        _set_config(tagged, eth, yaml_name, in_first, hal_file, key_of)

    if scales:
        tagged = _set_scales(tagged, scales, ini_path)

    out = {}
    for f, line in tagged:
        out[f] = out.get(f, "") + line
    if in_ini(ini_path, yaml_name) and cfg is not None:
        # the wiring is the HAL files' (halwiring), the scales [JOINT_n]'s
        out[ini_path] = iniconfig.section_text(out.get(ini_path, ""),
                                               halwiring.without_wiring(without_scales(cfg)))
    return out


def _set_config(tagged, eth, yaml_name, in_first, hal_file, key_of):
    nl = "\n"
    cfg_line = "CONFIG = %s%s" % (yaml_name, nl)
    keys = [i for i in eth if key_of(tagged[i][1]) == "CONFIG"]
    if keys:
        tagged[keys[0]][1] = cfg_line
    elif eth:
        tagged.insert(eth[0] + 1, [tagged[eth[0]][0], cfg_line])
    else:
        at = in_first("HAL")[0]
        tagged[at:at] = [[hal_file, "[ETHERCAT]" + nl], [hal_file, cfg_line], [hal_file, nl]]


def ini_text(ini_path, yaml_name, replace=None, homemod=None):
    """The main INI file's new text (see ini_texts)."""
    return ini_texts(ini_path, yaml_name, replace, homemod).get(ini_path, "")


# -- the user's HAL files

def read_text(path):
    with open(path, errors="replace") as f:
        return f.read()


def is_tcl(path):
    return path.endswith(".tcl")


def read_hal(path, ini_path=None):
    """A HAL file's text; a .tcl one as the plain HAL it gives with the INI
    file's values (haltcl.py). Raises OSError."""
    if is_tcl(path):
        from . import haltcl
        return haltcl.expand(path, ini_path).text
    return read_text(path)


# panels that only simulate the machine's inputs (QtPlasmaC's): Apply takes them out
SIM_PANELS = ("qtplasmac_sim",)


def _panel_pin(x):
    return x.split(".", 1)[0] in SIM_PANELS


ADDED = "  " + COMMENT + "added"    # the end of a line an earlier plan put in


def original(text):
    """A HAL file's text as the user wrote it: lines commented out by an
    earlier plan are back, and lines it added are gone, so that every plan
    starts from the same text. A plan puts its lines right after the
    commented-out lines they replace; an added line that no longer follows
    one (the user removed the commented lines) is the user's now and stays,
    or the next plan would drop it without putting anything back."""
    out = []
    follows_comment = False
    for line in text.splitlines(keepends=True):
        if line.rstrip("\n").endswith(ADDED):
            if follows_comment:
                continue
            out.append(line)
            continue
        follows_comment = line.startswith(COMMENT)
        out.append(line[len(COMMENT):] if follows_comment else line)
    return "".join(out)

def statements(text):
    """(first line index, last line index, tokens) of each HAL statement,
    with comments left out and backslash continuations joined."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        start, parts = i, []
        while True:
            body = lines[i].split("#", 1)[0].rstrip()
            if body.endswith("\\"):
                parts.append(body[:-1])
                if i + 1 < len(lines):
                    i += 1
                    continue
            else:
                parts.append(body)
            break
        tokens = " ".join(parts).split()
        if tokens:
            yield start, i, tokens
        i += 1


def net_pins(tokens):
    """A net statement's signal and pins."""
    rest = [t for t in tokens[2:] if t not in ARROWS]
    return tokens[1], rest


def signals(paths, ini_path=None):
    """signal -> set of pins, over HAL files (.tcl ones with ini_path's
    values)."""
    sig = {}
    for path in paths:
        try:
            text = original(read_hal(path, ini_path))
        except OSError:
            continue
        for _, _, t in statements(text):
            if t[0] == "net" and len(t) > 1:
                name, pins = net_pins(t)
                sig.setdefault(name, set()).update(pins)
    return sig


def setp_values(paths, ini_path=None):
    """pin or parameter -> the value it is set to, over HAL files."""
    out = {}
    for path in paths:
        try:
            text = original(read_hal(path, ini_path))
        except OSError:
            continue
        for _, _, t in statements(text):
            if t[0] == "setp" and len(t) == 3:
                out[t[1]] = t[2]
            elif len(t) == 3 and t[1] == "=" and "." in t[0]:
                out[t[0]] = t[2]
    return out


def setp_where(paths, ini_path=None):
    """pin or parameter -> (value, file name, line) of the last line that sets it."""
    out = {}
    for path in paths:
        try:
            text = original(read_hal(path, ini_path))
        except OSError:
            continue
        for a, _, t in statements(text):
            if t[0] == "setp" and len(t) == 3:
                out[t[1]] = (t[2], os.path.basename(path), a + 1)
            elif len(t) == 3 and t[1] == "=" and "." in t[0]:
                out[t[0]] = (t[2], os.path.basename(path), a + 1)
    return out


def resolve(value, ini_entries):
    """A HAL value, with [SECTION]KEY taken from the INI file."""
    m = re.fullmatch(r"\[([^\]]+)\](\S+)", value or "")
    if m:
        return ini_get(ini_entries, m.group(1), m.group(2))
    return value


def drives(cfg):
    """{name: slave} of the drives a joint can be connected to: the pin
    prefix of each CSP axis (the slave's name, or its cia402.axes)."""
    out = {}
    for s in (cfg or {}).get("slaves") or []:
        if s.get("profile") == "cia402" and (s.get("cia402") or {}).get("mode") == "csp":
            for a in config.axes(s):
                out[a] = s
    return out


# the pins a drive in PP or PV is used by (docs/ecatsetup.md "PP, PV and homing")
OPEN_NET_PINS = {
    "pp": ("enable", "pp-target", "pp-start", "pp-done", "pp-halt", "pp-relative", "pp-velocity",
           "pos-fb", "drv-fault", "fault-reset"),
    "pv": ("enable", "velocity-cmd", "velocity-fb", "at-speed", "zero-speed", "drv-fault",
           "fault-reset"),
}


def open_net_pins(cfg):
    """[(axis, mode, [pin])] of the drives in PP or PV (their main mode): the pins
    ecatsetup.hal puts on signals of their own with nothing else on them, for the
    user to connect (the user, 2026-12-17: how such a drive is used is not known)."""
    from . import halpins
    have = halpins.pins(cfg, settings=False)
    out = []
    for sl in (cfg or {}).get("slaves") or []:
        if sl.get("profile") != "cia402" or sl.get("unused") is True:
            continue
        mode = (sl.get("cia402") or {}).get("mode")
        if mode not in OPEN_NET_PINS:
            continue
        for a in config.axes(sl):
            out.append((a, mode, ["%s.%s" % (a, x) for x in OPEN_NET_PINS[mode] if "%s.%s" % (a, x) in have]))
    return out


def drop_joints_of(cfg, slave):
    """Take a slave's axes off linuxcnc.joints (a mode other than CSP: a joint needs
    CSP); returns the joint numbers taken off."""
    axes = set(config.axes(slave)) | {slave.get("name")}
    lc = (cfg or {}).get("linuxcnc")
    if not isinstance(lc, dict) or not isinstance(lc.get("joints"), list):
        return []
    gone = [j.get("joint") for j in lc["joints"] if isinstance(j, dict) and j.get("slave") in axes]
    if gone:
        lc["joints"] = [j for j in lc["joints"] if not (isinstance(j, dict) and j.get("slave") in axes)]
        if not lc["joints"]:
            lc.pop("joints")
    return gone


def scale_from(counts_per_rev, units_per_rev, gear=1.0):
    """A joint's pos-scale (counts per machine unit) from the drive's counts
    per motor revolution, the machine units per revolution of the screw or
    pulley (its lead), and the gear between motor and screw (motor turns
    per screw turn)."""
    if not counts_per_rev or not units_per_rev or not gear:
        raise ValueError(tr("counts per revolution, units per revolution and the gear must not be 0"))
    return float(counts_per_rev) * float(gear) / float(units_per_rev)


def joint_checks(ini_path, cfg, max_counts=None):
    """Notes on the INI file's joints against their drives: limits that
    are missing or more than a drive can do. max_counts: {drive: its
    maximum velocity in counts per second (0x607F)}, where read."""
    out = []
    e = read_ini(ini_path)
    if ini_get(e, "EMCMOT", "SERVO_PERIOD") is None:
        out.append(tr("[EMCMOT]SERVO_PERIOD is not set: the servo thread runs at LinuxCNC's "
                   "default, 1 ms, which is also the EtherCAT cycle"))
    for j in joints(cfg):
        sec = "JOINT_%d" % j["joint"]
        for key in ("FERROR", "MIN_FERROR"):
            if ini_get(e, sec, key) is None:
                out.append(tr("[%s]%s is not set: LinuxCNC's default is used; set it for the "
                           "machine (in machine units)") % (sec, key))
        if homes_by_drive(cfg, j.get("slave")) and j.get("homing") == "homecomp":
            use = str(resolve(ini_get(e, sec, "HOME_USE_INDEX", "NO"), e) or "NO").strip().upper()
            if use in ("YES", "TRUE", "1"):
                out.append(tr("[%s]HOME_USE_INDEX is YES: the joint homes through cia402_homecomp, "
                           "which does not use the index; set it to NO") % sec)
        elif homes_by_drive(cfg, j.get("slave")):
            use = str(resolve(ini_get(e, sec, "HOME_USE_INDEX", "NO"), e) or "NO").strip().upper()
            if use not in ("YES", "TRUE", "1"):
                out.append(tr("[%s]HOME_USE_INDEX is not YES: %s homes the joint through its "
                           "index-enable handshake, which motion only uses when the joint homes "
                           "on an index (HOME_USE_INDEX = YES, HOME_SEARCH_VEL = 0)")
                           % (sec, j.get("slave")))
        try:
            v = float(resolve(ini_get(e, sec, "MAX_VELOCITY"), e))
        except (TypeError, ValueError):
            continue
        limit = (max_counts or {}).get(j.get("slave"))
        counts = abs(v * float(j.get("scale") or 1.0))
        if limit and counts > limit:
            out.append(tr("[%s]MAX_VELOCITY %g units/s is %d counts/s, more than %s's maximum "
                       "profile velocity (0x607F) of %d counts/s") % (sec, v, counts,
                                                                     j.get("slave"), limit))
    return out


# ecatsetup.hal's line when linuxcnc.ready-to-motion is false (halwiring reads it back)
READY_OFF = "# linuxcnc.ready-to-motion: false (ecat.0.ready not connected to motion.enable)"


def ready_to_motion(cfg):
    """linuxcnc.ready-to-motion: ecat.0.ready drives motion.enable (the default;
    false leaves it out)."""
    return ((cfg or {}).get("linuxcnc") or {}).get("ready-to-motion", True) is not False


def check_at_start(cfg):
    """linuxcnc.check-hal-at-start: run the HAL check when LinuxCNC starts."""
    return ((cfg or {}).get("linuxcnc") or {}).get("check-hal-at-start") is True


def joints(cfg):
    """The configuration's joint list: [{"joint", "slave", "scale"}]."""
    return ((cfg or {}).get("linuxcnc") or {}).get("joints") or []


def joint_homing(cfg, joint):
    """How a joint homes by its drive: "homecomp" (the homing module
    cia402_homecomp) or "index" (index-enable, the default)."""
    for j in joints(cfg):
        if j.get("joint") == joint:
            return "homecomp" if j.get("homing") == "homecomp" else "index"
    return "index"


def set_joint_homing(cfg, joint, way):
    """Home a joint through index-enable ("index") or cia402_homecomp ("homecomp")."""
    for j in joints(cfg):
        if j.get("joint") == joint:
            if way == "homecomp":
                j["homing"] = "homecomp"
            else:
                j.pop("homing", None)


def uses_homecomp(cfg):
    """Whether a joint of the configuration homes through cia402_homecomp."""
    return any(j.get("homing") == "homecomp" for j in joints(cfg))


def set_joint(cfg, joint, slave=None, scale=None):
    """Connect a joint to a drive, or (slave None) to nothing. The joint's
    homing choice stays while it keeps its drive."""
    lc = cfg.setdefault("linuxcnc", {})
    old = {j.get("joint"): j for j in lc.get("joints") or []}.get(joint) or {}
    js = [j for j in lc.get("joints") or [] if j.get("joint") != joint]
    if slave:
        js.append({"joint": joint, "slave": slave, "scale": float(scale or 1.0)})
        if old.get("slave") == slave and old.get("homing"):
            js[-1]["homing"] = old["homing"]
    js.sort(key=lambda j: j["joint"])
    if js:
        lc["joints"] = js
    else:
        lc.pop("joints", None)
        if not lc:
            cfg.pop("linuxcnc", None)


def rename_slave(cfg, old, new):
    """A slave renamed from old to new: its joints and nets follow, and so
    do its axes named after it (old-1, old-2 become new-1, new-2)."""
    renamed = {old: new}
    for s in (cfg or {}).get("slaves") or []:
        ax = (s.get("cia402") or {}).get("axes") if s.get("name") == new else None
        if isinstance(ax, list):
            for i, a in enumerate(ax):
                if isinstance(a, str) and a.startswith(old + "-"):
                    ax[i] = renamed[a] = new + a[len(old):]
    for j in joints(cfg):
        if j.get("slave") in renamed:
            j["slave"] = renamed[j["slave"]]
    def follow(p):
        prefix = next((o for o in renamed if p.startswith(o + ".")), None)
        return renamed[prefix] + p[len(prefix):] if prefix else p
    for n in nets(cfg):
        n["pins"] = [follow(p) for p in n.get("pins") or []]
    for e in ((cfg or {}).get("linuxcnc") or {}).get("old-pins") or []:
        if isinstance(e, dict) and isinstance(e.get("new"), str):
            e["new"] = follow(e["new"])
    return renamed


def rename_in_hal(ini_path, renamed):
    """What renaming pin prefixes ({old: new}, from rename_slave) changes in
    the user's HAL files in the configuration folder: a Plan of FileChanges
    and how many pins each file has. Comments are left alone, and so are
    ecatsetup's own files (written again) and LinuxCNC's hallib."""
    p = Plan()
    d = os.path.dirname(os.path.abspath(ini_path))
    pats = [(re.compile(r"(?<!\S)" + re.escape(old + ".")), new + ".")
            for old, new in sorted(renamed.items(), key=lambda kv: -len(kv[0])) if old != new]
    if not pats:
        return p
    for path in user_hal_files(ini_path):
        if not path.endswith(".hal") or os.path.dirname(os.path.abspath(path)) != d:
            continue
        try:
            text = read_text(path)
        except OSError:
            continue
        count, lines = 0, []
        for line in text.splitlines(keepends=True):
            body, hash_, comment = line.partition("#")
            for pat, new in pats:
                body, n = pat.subn(new, body)
                count += n
            lines.append(body + hash_ + comment)
        new_text = "".join(lines)
        if new_text != text:
            p.changes.append(FileChange(path, "change", text, new_text,
                                        ntr("%d pin renamed", "%d pins renamed", count) % count))
    return p


# -- inputs and outputs: nets between the slaves' pins and LinuxCNC's

# LinuxCNC pins a slave's pin is often connected to: (pattern, HAL type,
# direction seen from HAL: "in" is read by LinuxCNC, "out" written by it,
# "io" both: a handshake such as index-enable)
KNOWN_PINS = [
    (r"iocontrol\.0\.emc-enable-in", "bool", "in"),
    (r"iocontrol\.0\.user-enable-out", "bool", "out"),
    (r"iocontrol\.0\.user-request-enable", "bool", "out"),
    (r"iocontrol\.0\.(coolant-flood|coolant-mist)", "bool", "out"),
    (r"motion\.digital-in-\d\d", "bool", "in"),
    (r"motion\.digital-out-\d\d", "bool", "out"),
    (r"motion\.analog-in-\d\d", "real", "in"),
    (r"motion\.analog-out-\d\d", "real", "out"),
    (r"motion\.probe-input", "bool", "in"),
    (r"motion\.feed-hold", "bool", "in"),
    (r"motion\.enable", "bool", "in"),
    (r"joint\.\d+\.(home-sw-in|pos-lim-sw-in|neg-lim-sw-in|amp-fault-in)", "bool", "in"),
    (r"joint\.\d+\.amp-enable-out", "bool", "out"),
    (r"joint\.\d+\.motor-pos-cmd", "real", "out"),
    (r"joint\.\d+\.motor-pos-fb", "real", "in"),
    (r"spindle\.\d+\.(on|forward|reverse|brake)", "bool", "out"),
    (r"spindle\.\d+\.(speed-out|speed-out-abs|speed-out-rps|speed-out-rps-abs)",
     "real", "out"),
    (r"spindle\.\d+\.(at-speed|is-oriented)", "bool", "in"),
    (r"spindle\.\d+\.orient-fault", "sint", "in"),
    (r"spindle\.\d+\.(speed-in|revs)", "real", "in"),
    (r"(joint|spindle)\.\d+\.index-enable", "bool", "io"),
    (r"halui\.(machine|mist|flood)\.(on|off)", "bool", "in"),
    (r"halui\.estop\.(activate|reset)", "bool", "in"),
    (r"halui\.program\.(run|pause|resume|step|stop)", "bool", "in"),
    (r"halui\.(machine|mist|flood)\.is-on", "bool", "out"),
    (r"halui\.estop\.is-activated", "bool", "out"),
    (r"halui\.program\.is-(running|paused|idle)", "bool", "out"),
    # plasmac (QtPlasmaC's component): the torch and its sensors
    (r"plasmac\.(arc-ok-in|float-switch|ohmic-probe|breakaway|move-up|move-down)", "bool", "in"),
    (r"plasmac\.arc-voltage-in", "real", "in"),
    (r"plasmac\.(torch-on|ohmic-enable|scribe-arm|scribe-on)", "bool", "out"),
]

# suggestions offered in the window, by HAL type and direction there
SUGGESTIONS = [
    "iocontrol.0.emc-enable-in", "iocontrol.0.user-enable-out",
    "iocontrol.0.user-request-enable", "iocontrol.0.coolant-flood",
    "iocontrol.0.coolant-mist", "motion.probe-input", "motion.feed-hold",
] + ["motion.digital-in-%02d" % i for i in range(4)] + \
    ["motion.digital-out-%02d" % i for i in range(4)] + \
    ["motion.analog-in-%02d" % i for i in range(4)] + \
    ["motion.analog-out-%02d" % i for i in range(4)] + [
    "spindle.0.on", "spindle.0.forward", "spindle.0.reverse", "spindle.0.speed-out",
    "spindle.0.speed-out-abs", "spindle.0.at-speed", "spindle.0.speed-in",
    "halui.machine.on", "halui.machine.off", "halui.estop.activate", "halui.estop.reset",
    "halui.program.run", "halui.program.pause", "halui.program.resume",
    "halui.program.stop", "halui.machine.is-on", "halui.estop.is-activated",
]

# HAL takes any name without blanks; '#' would start a comment in a HAL file
SIGNAL_RE = re.compile(r"[^\s#<=>][^\s#]{0,46}")
PIN_RE = SIGNAL_RE


_KNOWN_RE = []


@functools.lru_cache(maxsize=8192)
def known_pin(pin):
    """(HAL type, direction) of a LinuxCNC pin in KNOWN_PINS, or None."""
    if not _KNOWN_RE:
        _KNOWN_RE.extend((re.compile(pattern), t, d) for pattern, t, d in KNOWN_PINS)
    for pattern, t, d in _KNOWN_RE:
        if pattern.fullmatch(pin):
            return t, d
    return None


def suggestions(ini_path=None):
    """LinuxCNC pins to offer, with the INI file's joints' switches."""
    out = list(SUGGESTIONS)
    if ini_path:
        try:
            for j, _, _ in ini_joints(ini_path):
                out += ["joint.%d.%s" % (j, x) for x in ("home-sw-in", "pos-lim-sw-in",
                                                         "neg-lim-sw-in")]
        except OSError:
            pass
    return out


def slave_pins(cfg):
    """{pin: (HAL type, direction)} of the pins of the slaves that can be connected:
    the process data pins, and those the component makes beyond them (an encoder
    channel's pos, index-enable ..., a drive's status pins, the slave's state). Not
    parameters, the master's pins, or those a joint's connection takes. Direction as
    seen from HAL: an input of the slave is an "out" pin; "io" is a handshake pin
    (index-enable) that both sides read and write."""
    from . import halpins
    out = {}
    taken = joint_pins(cfg)
    for pin, (htype, d) in halpins.pins(cfg).items():
        if d in ("in", "out", "io") and not pin.startswith("ecat.") and pin not in taken:
            out[pin] = (htype, d)
    return out


def _bit_entry(cfg, pin):
    """(entry, bit name or None) of a slave's bool or bit pin "<slave>.<pin>", or None."""
    for s in (cfg or {}).get("slaves") or []:
        for kind in ("outputs", "inputs"):
            for pdo in (s.get("process-data") or {}).get(kind) or []:
                for e in pdo.get("entries") or []:
                    if "pin" in e and e.get("hal-type") == "bool" and \
                            pin == "%s.%s" % (s.get("name"), e["pin"]):
                        return e, None
                    for p in e.get("split") or []:
                        if p and pin == "%s.%s" % (s.get("name"), p):
                            return e, p
    return None


def pin_inverted(cfg, pin):
    """True or False for a slave's bit pin (a bool pin, or one bit of a bit field):
    is it the opposite of the bit? None for any other pin."""
    found = _bit_entry(cfg, pin)
    if found is None:
        return None
    e, bit = found
    inv = e.get("invert")
    if bit is None:
        return bool(inv)
    return isinstance(inv, list) and bit in inv


def set_pin_inverted(cfg, pin, on):
    """Make a slave's bit pin the opposite of its bit (or not): `invert` in the entry.
    Returns False when the pin is not a bit pin."""
    found = _bit_entry(cfg, pin)
    if found is None:
        return False
    e, bit = found
    if bit is None:
        if on:
            e["invert"] = True
        else:
            e.pop("invert", None)
        return True
    names = [n for n in e.get("invert") or [] if n != bit] if isinstance(e.get("invert"), list) \
        else []
    if on:
        names = [p for p in e["split"] if p and (p in names or p == bit)]   # in bit order
    if names:
        e["invert"] = names
    else:
        e.pop("invert", None)
    return True


def own_prefixes(cfg):
    """The pin prefixes of the configuration's slaves and axes: "<name>."."""
    out = []
    for s in (cfg or {}).get("slaves") or []:
        out += [x + "." for x in [s.get("name")] + config.axes(s) if x]
    return list(dict.fromkeys(out))


def is_own(cfg, pin):
    return any(pin.startswith(p) for p in own_prefixes(cfg))


def nets(cfg):
    """The configuration's nets: [{"signal", "pins"}]."""
    return ((cfg or {}).get("linuxcnc") or {}).get("nets") or []


def net_of(cfg, pin):
    return next((n for n in nets(cfg) if pin in (n.get("pins") or [])), None)


def default_signal(pin):
    return pin.replace(".", "-")


def set_net(cfg, pin, others, signal=None):
    """Connect a slave's pin to other pins (others empty: to nothing). Its
    net keeps its signal name unless one is given."""
    others = [p for p in dict.fromkeys(others or []) if p and p != pin]
    lc = cfg.setdefault("linuxcnc", {})
    ns = [n for n in lc.get("nets") or []]
    old = next((n for n in ns if pin in (n.get("pins") or [])), None)
    if old is not None:
        ns.remove(old)
    if others:
        ns.append({"signal": signal or (old or {}).get("signal") or default_signal(pin),
                   "pins": [pin] + others})
    ns.sort(key=lambda n: n.get("signal") or "")
    if ns:
        lc["nets"] = ns
    else:
        lc.pop("nets", None)
        if not lc:
            cfg.pop("linuxcnc", None)


def setting_hal_values(cfg):
    """[(parameter, value)]: the settings with param: and hal-value:, whose parameter
    ecatsetup-load.hal sets (setp <slave>.<param> <hal-value>, HAL's syntax: a number, or
    [SECTION]KEY of the INI file)."""
    out = []
    for s in (cfg or {}).get("slaves") or []:
        if not isinstance(s, dict) or s.get("unused") is True:
            continue
        for name, st in config.setting_params(s):
            hv = st.get("hal-value")
            if hv is not None and not isinstance(hv, bool) and str(hv).strip():
                out.append(("%s.%s" % (s.get("name"), name), str(hv).strip()))
    return out


def params(cfg):
    """The configuration's parameter values: [{"pin", "value"}]."""
    return ((cfg or {}).get("linuxcnc") or {}).get("params") or []


def set_param(cfg, pin, value):
    """Give a slave's parameter a value (None: back to the component's default)."""
    lc = cfg.setdefault("linuxcnc", {})
    ps = [e for e in lc.get("params") or [] if e.get("pin") != pin]
    if value is not None:
        ps.append({"pin": pin, "value": value})
    ps.sort(key=lambda e: e.get("pin") or "")
    if ps:
        lc["params"] = ps
    else:
        lc.pop("params", None)
        if not lc:
            cfg.pop("linuxcnc", None)


def param_text(value):
    """A parameter value as HAL's setp takes it."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return repr(float(value)) if isinstance(value, float) else str(value)


def joint_pins(cfg):
    """{pin: joint} of the pins a joint's connection takes."""
    out = {}
    for n, _, _, conns in _managed(cfg):
        for c in conns:
            out[c[0]] = out[c[1]] = n
    return out


def propose_nets(ini_path, cfg):
    """{signal: [pins]} as the user's HAL files (not the POSTGUI ones)
    connect the slaves' pins, for signals the configuration does not have
    and that no joint uses."""
    files = user_hal_files(ini_path, postgui=False)
    taken = set(joint_pins(cfg))
    # a CSP drive's joint pins belong to the Joints, connected or not
    taken |= {"%s.%s" % (name, c[1]) for name in drives(cfg) for c in CONNECTIONS + [HOMING]}
    have = {p for n in nets(cfg) for p in n.get("pins") or []}
    have_sig = {n.get("signal") for n in nets(cfg)}
    # the pins from files in the configuration folder, which can change;
    # lines elsewhere (LinuxCNC's hallib) keep using the signal's name
    d = os.path.dirname(os.path.abspath(ini_path))
    sig = signals([f for f in files if os.path.dirname(os.path.abspath(f)) == d], ini_path)
    found = {name: pins for name, pins in sig.items() if any(is_own(cfg, x) for x in pins)}
    out = {}
    for name, pins in found.items():
        pins = sorted(pins, key=lambda x: (not is_own(cfg, x), x))
        if name in have_sig or not any(is_own(cfg, p) for p in pins) or len(pins) < 2:
            continue
        if taken & set(pins) or have & set(pins) or any(p.startswith("joint.") and
                                                         "-sw-in" not in p for p in pins):
            continue
        out[name] = pins
    return out


# -- the joints' scales, kept in the INI file

def ini_scales(ini_path):
    """{joint: [JOINT_n]SCALE} where the INI file sets it to a number."""
    out = {}
    try:
        e = read_ini(ini_path)
    except OSError:
        return out
    for s, k, v in e:
        m = re.match(r"JOINT_(\d+)$", s or "")
        if m and k == "SCALE" and int(m.group(1)) not in out:
            try:
                out[int(m.group(1))] = float(resolve(v, e))
            except (TypeError, ValueError):
                pass
    return out


def belongs(ini_path, yaml_path):
    """Whether yaml_path is the configuration the INI file names: then the
    joints' scales live in the INI file ([JOINT_n]SCALE), not in the YAML."""
    if not ini_path or not yaml_path or not os.path.exists(ini_path):
        return False
    if iniconfig.is_ini(yaml_path):
        return os.path.abspath(yaml_path) == os.path.abspath(ini_path)
    cfg_path = ini_config(ini_path)
    return bool(cfg_path) and os.path.abspath(cfg_path) == os.path.abspath(yaml_path)


def fill_scales(ini_path, cfg):
    """A joint without a scale takes the INI file's [JOINT_n]SCALE (1.0
    where it has none). Since 0.30 the scale is kept there only; a joint
    of an older file has one and keeps it (Apply moves it to the INI).
    In place; returns cfg."""
    have = ini_scales(ini_path) if ini_path else {}
    for j in joints(cfg):
        if isinstance(j, dict) and "scale" not in j:
            j["scale"] = have.get(j.get("joint"), 1.0)
    return cfg


def without_scales(cfg):
    """A copy of cfg as the YAML file holds it beside an INI file: the
    joints' scales are in the INI file."""
    out = copy.deepcopy(cfg)
    for j in joints(out):
        if isinstance(j, dict):
            j.pop("scale", None)
    return out


def scale_text(v):
    return repr(float(v))


def _set_scales(tagged, scales, ini_path):
    """Set [JOINT_n]SCALE in tagged ([file, line] of the INI file and its
    includes), in the first [JOINT_n]; a line that already holds the same
    number stays as it is. A missing section is added at the end of the
    INI file."""
    nl = "\n"
    for n, v in sorted(scales.items()):
        sec = "JOINT_%d" % n
        secs = _sections([x[1] for x in tagged])
        idx = [i for i, (sname, first) in enumerate(secs) if sname == sec and first]
        line = "SCALE = %s%s" % (scale_text(v), nl)
        keys = [i for i in idx if "=" in tagged[i][1] and not tagged[i][1].strip().startswith(("#", ";", "["))
                and tagged[i][1].split("=", 1)[0].strip() == "SCALE"]
        if keys:
            old = tagged[keys[0]][1].split("=", 1)[1].split("#")[0].strip()
            try:
                same = float(old) == float(v)
            except ValueError:
                same = False
            if not same:
                tagged[keys[0]][1] = line
        elif idx:
            tagged.insert(idx[0] + 1, [tagged[idx[0]][0], line])
        else:
            mine = [x for x in tagged if x[0] == ini_path]
            if mine and not mine[-1][1].endswith(nl):
                mine[-1][1] += nl
            tagged += [[ini_path, nl], [ini_path, "[%s]%s" % (sec, nl)], [ini_path, line]]
    return tagged


def scale_texts(ini_path, scales):
    """{file: new text} of the INI file (and the files it includes) whose
    [JOINT_n]SCALE change; only the files that change."""
    tagged = [list(x) for x in ini_lines(ini_path)]
    before = {}
    for f, line in tagged:
        before[f] = before.get(f, "") + line
    tagged = _set_scales(tagged, scales, ini_path)
    after = {}
    for f, line in tagged:
        after[f] = after.get(f, "") + line
    return {f: t for f, t in after.items() if t != before.get(f)}


def write_scales(ini_path, scales):
    """Write the joints' scales into the INI file; a changed file is kept
    as .bak first. Returns the files written."""
    written = []
    for path, text in scale_texts(ini_path, scales).items():
        shutil.copyfile(path, path + ".bak")
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            f.write(text)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
        written.append(path)
    return written


def scales_of(cfg):
    """{joint: scale} of the configuration's joints."""
    return {j["joint"]: float(j.get("scale") or 1.0) for j in joints(cfg)
            if isinstance(j, dict) and isinstance(j.get("joint"), int)}


def propose_joints(ini_path, cfg):
    """{joint: (slave name, scale)} as the user's HAL files connect them,
    for joints the configuration does not connect yet."""
    files = user_hal_files(ini_path)
    sig = signals(files, ini_path)
    setp = setp_values(files, ini_path)
    e = read_ini(ini_path)
    have = {j["joint"] for j in joints(cfg)}
    out = {}
    for j, _, _ in ini_joints(ini_path):
        if j in have:
            continue
        pin = "joint.%d.motor-pos-cmd" % j
        for pins in sig.values():
            if pin not in pins:
                continue
            for name in drives(cfg):
                if "%s.pos-cmd" % name in pins:
                    try:
                        scale = float(resolve(setp.get("%s.pos-scale" % name), e) or 1.0)
                    except ValueError:
                        scale = 1.0
                    out[j] = (name, scale)
    # the cia402 component of an lcec configuration, replaced by the profile
    from . import fromlcec
    f = fromlcec.find(ini_path)
    if f is not None:
        for j, v in fromlcec.propose_joints(f, cfg).items():
            if j not in have and j not in out and j in {n for n, _, _ in ini_joints(ini_path)}:
                out[j] = v
    return out


# -- HAL lines from device files

_PLACE = re.compile(r"\{(name|pin|signal)(?::([0-9A-Fa-fx]+:[0-9A-Fa-fx]+))?\}")


def _slave_objects(slave):
    """{(index, subindex): (pin, HAL direction)} of a slave's pins."""
    out = {}
    for kind in ("outputs", "inputs"):
        for pdo in (slave.get("process-data") or {}).get(kind) or []:
            for e in pdo.get("entries") or []:
                if "pin" in e:
                    try:
                        out[config.parse_obj(e.get("object"))] = (
                            "%s.%s" % (slave["name"], e["pin"]), "in" if kind == "outputs" else "out")
                    except ValueError:
                        pass
    return out


def quirk_hal(cfg, pin_sig, user_loaded, p):
    """The HAL lines device files give the configuration's slaves:
    ({component: [instances]}, [functions], [lines]). pin_sig: pin ->
    signal, as the files will connect them. Notes and refusals go to the
    plan p."""
    from . import quirks
    loads, addf, lines = {}, [], []
    for s in (cfg or {}).get("slaves") or []:
        q = quirks.of(s)
        hal = q.get("hal")
        if not hal:
            continue
        name, objs = s.get("name"), _slave_objects(s)
        made, why = [], None

        def fill(text):
            def one(m):
                nonlocal why
                kind, o = m.group(1), m.group(2)
                if kind == "name":
                    return name
                obj = config.parse_obj(o)
                if obj not in objs:
                    why = why or tr("%s has no pin") % o
                    return m.group(0)
                pin, way = objs[obj]
                if kind == "pin":
                    if pin in pin_sig:
                        why = why or tr("%s is connected in the machine's HAL files") % pin
                    return pin
                if pin in pin_sig:
                    return pin_sig[pin]
                if way == "in":
                    why = why or tr("nothing drives %s") % pin
                    return m.group(0)
                sig = default_signal(pin)
                if sig not in {x for x in pin_sig.values()}:
                    made.append("net %s %s" % (sig, pin))
                pin_sig[pin] = sig
                return sig
            return _PLACE.sub(one, text)

        text = [fill(x) for x in hal["lines"]]
        funcs = [fill(x) for x in hal["addf"]]
        insts = {c: [fill(x) for x in v] for c, v in hal["load"].items()}
        clash = sorted(set(insts) & user_loaded)
        if clash:
            why = why or tr("the machine's HAL files load %s, which HAL loads only once") % ", ".join(clash)
        if why:
            p.notes.append(tr("%s: the HAL lines of the device file %s are left out: %s")
                           % (name, os.path.basename(q["path"]), why))
            continue
        for c, v in insts.items():
            loads.setdefault(c, []).extend(v)
        addf += funcs
        lines += ["# %s: from the device file %s" % (name, os.path.basename(q["path"]))] + \
            made + text
        p.notes.append(tr("%s: HAL lines from the device file %s") % (name, os.path.basename(q["path"])))
    return loads, addf, lines


# -- the plan

@dataclass
class FileChange:
    path: str
    kind: str           # "new", "change" or "remove" (kept as .bak)
    old: str
    new: str
    what: str = ""      # a short description

    @property
    def name(self):
        return os.path.basename(self.path)


def linuxcnc_tree(path):
    """What LinuxCNC's own files this path is in: its source tree of a run-in-place build
    ("run-in-place source tree") or a package's sample configurations; else None. A
    configuration to change belongs in the user's own folder (~/linuxcnc/configs)."""
    real = os.path.realpath(path)
    parent = os.path.dirname(real)
    while parent and parent != os.path.dirname(parent):
        if os.path.exists(os.path.join(parent, "scripts", "rip-environment")):
            return tr("run-in-place source tree %s") % parent
        parent = os.path.dirname(parent)
    for prefix in ("/usr/share/doc/linuxcnc/examples", "/usr/share/linuxcnc"):
        if real.startswith(prefix + os.sep):
            return tr("installed sample configurations (%s)") % prefix
    return None


@dataclass
class Plan:
    changes: list = field(default_factory=list)     # [FileChange]
    commented: list = field(default_factory=list)   # [(file name, line number, text)]
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)    # written anyway, after the user confirms
    notes: list = field(default_factory=list)
    edited: list = field(default_factory=list)      # ecatsetup's files changed by hand
    lost: list = field(default_factory=list)        # the notes on lines Write cannot make again


def feedforward_velo(cfg, name):
    """Whether drive `name` feeds velocity forward (cia402.feedforward), so
    that its velo-scale must turn machine units/s into the drive's velocity
    unit (counts/s, the same as pos-scale): ecatsetup-load.hal sets it with the
    pos-scale. Without it 0x60B1 gets machine units/s, pos-scale times too
    little."""
    s = drives(cfg).get(name) or {}
    ff = (s.get("cia402") or {}).get("feedforward")
    return isinstance(ff, dict) and bool(ff.get("velocity"))


def homes_by_drive(cfg, name):
    """Whether drive `name` may home by its own method (cia402.modes has hm)."""
    return "hm" in (((drives(cfg).get(name) or {}).get("cia402") or {}).get("modes") or [])


def _managed(cfg):
    """[(joint, drive name, scale, [(joint pin, drive pin, arrow, suffix)])].
    With cia402_homecomp the second pin may be one of the module's joint pins."""
    out = []
    for j in joints(cfg):
        name = j.get("slave")
        n = j["joint"]
        if homes_by_drive(cfg, name) and j.get("homing") == "homecomp":
            def full(x):
                return ("joint.%d." % n if x[0] == "J" else name + ".") + x[2:]
            out.append((n, name, j.get("scale", 1.0),
                        [(full(a), full(b), arrow, suffix)
                         for a, b, arrow, suffix in HOMECOMP_CONNECTIONS]))
            continue
        conns = list(CONNECTIONS)
        if homes_by_drive(cfg, name):
            conns.append(HOMING)
        out.append((n, name, j.get("scale", 1.0),
                    [("joint.%d.%s" % (n, a), "%s.%s" % (name, b), arrow, suffix)
                     for a, b, arrow, suffix in conns]))
    return out


# LinuxCNC's own pins, there before any HAL file's components
CORE_PREFIXES = {"motion", "iocontrol", "joint", "axis", "spindle"}


def _arrow_writers(t):
    """The pins a net statement writes its signal with, by its arrows."""
    rest = t[2:]
    for i, x in enumerate(rest):
        if x == "=>":
            return rest[:i]
        if x == "<=":
            return [y for y in rest[i + 1:] if y not in ARROWS]
    return []


def _loaded_names(t):
    from . import wiring
    return wiring._loaded(t)


SIM_NAME = re.compile(r"(^sim[-_.]|^sim$|[-_]sim($|[-_.]))", re.I)


def sim_components(paths, ini_path=None):
    """{instance: True if the simulation's} of what the HAL files load: named
    so (sim-torch, J0_switch of type sim_home_switch), or loaded in a file of
    the simulation (simulated_home.hal, sim.hal, sim_postgui.hal)."""
    from . import wiring
    out = {}
    for path in paths:
        try:
            text = original(read_hal(path, ini_path))
        except OSError:
            continue
        f = os.path.basename(path)
        in_sim = f in SIM_FILES or bool(SIM_NAME.search(os.path.splitext(f)[0]))
        for _, _, t in statements(text):
            for inst, typ in wiring._loaded(t):
                out[inst] = bool(in_sim or SIM_NAME.search(inst) or (typ and SIM_NAME.search(typ)))
    return out


def is_sim_pin(sims, pin):
    """Whether a pin is of a component of the simulation (sim_components)."""
    best = None
    for inst in sims:
        if pin.startswith(inst + ".") and (best is None or len(inst) > len(best)):
            best = inst
    if best is None:
        return bool(SIM_NAME.search(pin.split(".", 1)[0]))
    return sims[best]


def _is_ecat_line(t):
    """A statement that loads lcec or ecat, or adds their functions to a thread."""
    if t[0] == "loadusr" and any("lcec_conf" in x for x in t[1:]):
        return True
    if t[0] == "loadrt" and len(t) > 1 and t[1] in ("lcec", "lcec_uspace", "ecat"):
        return True
    # initf (LinuxCNC 2.10): lcec's lcec.activate, run once at start
    if t[0] in ("addf", "initf") and len(t) > 1 and t[1].split(".")[0] in ("lcec", "ecat"):
        return True
    return False


def plan(ini_path, cfg, yaml_name=None, max_counts=None, lost=True):
    """What writing the configuration into the INI file's [ETHERCAT] would
    change. Nothing is written. yaml_name: the INI file's own name (None);
    a file of its own (ethercat.yaml) is not written since 1.0. max_counts:
    see joint_checks()."""
    p = Plan()
    yaml_name = yaml_name or os.path.basename(ini_path)
    if not iniconfig.is_ini(yaml_name) and yaml_name != os.path.basename(ini_path):
        p.errors.append(tr("%s is not written since 1.0: the configuration goes into the INI file's [ETHERCAT]")
                        % yaml_name)
        return p
    # the joints' scales: the INI file's [JOINT_n]SCALE, or (a file older than
    # 0.30) the YAML's, which this writes into the INI file
    cfg = fill_scales(ini_path, copy.deepcopy(cfg))
    if lcnc_env.unsupported():
        p.warnings.append(lcnc_env.unsupported())
    d = os.path.dirname(os.path.abspath(ini_path))
    if not os.path.exists(ini_path):
        p.errors.append(tr("%s does not exist") % ini_path)
        return p
    if in_ini(ini_path, yaml_name) and yaml_name != os.path.basename(ini_path):
        p.errors.append(tr("the configuration goes into the INI file's [ETHERCAT], not into %s")
                        % yaml_name)
        return p
    if ini_path.endswith(EXPANDED):
        src = expanded_source(ini_path)
        p.errors.append(tr("%s is the file LinuxCNC writes from %s at every start, with its "
                        "#INCLUDEs in place: what is written here is lost. Choose %s instead")
                        % (os.path.basename(ini_path),
                           os.path.basename(src) if src else tr("the INI file"),
                           os.path.basename(src) if src else tr("that INI file")))
        return p
    tree = linuxcnc_tree(ini_path)
    if tree:
        p.warnings.append(
            tr("%s is in LinuxCNC's own files, the %s: writing here changes LinuxCNC's sample "
            "configuration, not a copy of the user's own. Copy the folder to ~/linuxcnc/configs first "
            "(start LinuxCNC with debug_pickconfig=1 to be asked to copy a sample configuration, "
            "which a run-in-place build otherwise runs where it is), and write there") % (
                os.path.basename(ini_path), tree))
    ini_e = read_ini(ini_path)
    njoints = len(ini_joints(ini_path))
    p.errors += joint_errors(cfg, njoints)
    if uses_homecomp(cfg):
        if not lcnc_env.has_module(HOMECOMP):
            p.warnings.append(
                tr("a joint homes through %s, but LinuxCNC has no such module (%s): LinuxCNC will "
                "not start until it is installed. Choose index-enable on the homing card, or "
                "install the module") % (HOMECOMP, lcnc_env.module_dir()))
        p.notes.append(tr("homing through %s is a test: the module comes from linuxcnc-ethercat "
                       "and is not released yet; [EMCMOT]HOMEMOD is set") % HOMECOMP)
    managed = _managed(cfg)
    managed_pins = {pin for _, _, _, conns in managed for c in conns for pin in c[:2]}
    joint_side = set(managed_pins)       # the joints' connections: ecatsetup.hal's own
    io = [n for n in nets(cfg) if isinstance(n, dict) and len(n.get("pins") or []) >= 2]
    managed_pins |= {pin for n in io for pin in n["pins"]}
    # a PP or PV drive's pins: a line of the user's that connects one stays (and
    # ecatsetup.hal leaves its open net out)
    managed_pins |= {pin for _, _, pins in open_net_pins(cfg) for pin in pins}
    io_of = {}                           # pin -> index in io
    for i, n in enumerate(io):
        for pin in n["pins"]:
            io_of.setdefault(pin, i)
    # a net of the user's that already makes a connection of linuxcnc.nets
    # (all its pins on the line) stays where it is, and ecatsetup.hal leaves
    # that connection out: the user's file keeps what belongs together
    covered = set()

    def covers(t):
        """The indexes in io a net statement makes whole, or None."""
        pins = set(net_pins(t)[1])
        mine = {io_of[x] for x in pins if x in io_of}
        if not mine or joint_side & pins or not all(set(io[i]["pins"]) <= pins for i in mine):
            return None
        return mine
    postgui = set(user_hal_files(ini_path, postgui=True))

    # Apply replaces only what stands in for hardware: the simulation's lines
    # and lcec's. A line of the user's that connects a pin the window connects
    # stays as it is; ecatsetup.hal puts the window's other pins on its signal,
    # or leaves its connection out when the signal has a writer already
    own_way = slave_pins(cfg)
    sim_graph = []           # once: {instance: whether it is the simulation's}
    sim_files = set()        # files that are the simulation, all of them (below)

    def writes(x, arrows):
        """Whether pin x writes its signal: by its direction where it is known,
        else by the line's arrows or its name (an .out pin)."""
        way = (own_way.get(x) or known_pin(x) or (None, None))[1]
        if way is not None:
            return way == "out"
        return x in arrows or bool(_WRITER.search(x))

    def stand_in(t, path=None):
        """A net line that stands in for hardware: what writes its signal is the
        simulation's (a simulated switch, QtPlasmaC's panel), or LinuxCNC's own
        output looped back to a pin the window gives a real writer now
        (motor-pos-cmd to motor-pos-fb, user-enable-out to emc-enable-in).
        Never a line with a slave's pin. A line not known to be one is the
        user's: the harmless way to be wrong."""
        if not sim_graph:
            sim_graph.append(sim_components(files, ini_path))
        pins = net_pins(t)[1]
        if any(is_own(cfg, x) for x in pins):
            return False
        if path is not None and path in sim_files:
            return True         # a file of the simulation: all of it stands in

        def core(x):
            return x.split(".", 1)[0] in CORE_PREFIXES
        arrows = _arrow_writers(t)
        w = [x for x in pins if writes(x, arrows)]
        if not w or not all(core(x) or _panel_pin(x) or is_sim_pin(sim_graph[0], x) for x in w):
            return False
        if not all(core(x) for x in w):
            return True
        return any(x in managed_pins and x not in w for x in pins)

    yours_pins = {}          # signal -> the pins the user's lines put on it
    yours_writers = {}       # signal -> the pins that write it there
    yours_where = {}         # signal -> (file name, line) of the user's line

    def yours(t, where):
        name, pins = net_pins(t)
        arrows = _arrow_writers(t)
        yours_pins.setdefault(name, set()).update(pins)
        yours_writers.setdefault(name, set()).update(x for x in pins if writes(x, arrows))
        yours_where.setdefault(name, where)
        for pin in pins:
            if pin in managed_pins:
                sig_of_pin.setdefault(pin, name)

    sig_of_pin = {}          # managed pin -> the signal the user's file put it on
    scale_pins ={"%s.pos-scale" % name for _, name, _, _ in managed}
    scale_pins |= {"%s.velo-scale" % name for _, name, _, _ in managed if feedforward_velo(cfg, name)}

    # an lcec configuration: its old pins are replaced by the ones chosen
    # (fromlcec.py), and the cia402 component by the profile
    from . import fromlcec
    lcec = fromlcec.find(ini_path)

    def sub(t):
        return t
    if lcec is not None:
        p.errors += lcec.problems
        p.notes += lcec.notes + fromlcec.glue_notes(lcec, cfg)
        lrows = fromlcec.rows(lcec, cfg)
        undecided = [r for r in lrows if not r.decided]
        if undecided:
            p.errors.append(ntr("%d pin of the lcec configuration has no new pin chosen (the card "
                                "From lcec): %s",
                                "%d pins of the lcec configuration have no new pin chosen (the card "
                                "From lcec): %s", len(undecided)) % (
                                len(undecided),
                                ", ".join("%s (%s:%d)" % ((r.pin,) + r.uses[0]) for r in undecided)))
        lmap = {r.pin: r.new for r in lrows if r.decided}
        lgone = set(fromlcec.replaced(lcec, cfg))

        def sub(t):
            return fromlcec.substitute(t, lmap, lgone)

    # LIB:basic_sim.tcl builds the simulation when LinuxCNC starts; the file it
    # saved then is static HAL, and takes its place
    ini_replace = {}
    files = []
    for value, path, _ in hal_entries(ini_path):
        if os.path.basename(path) == BASIC_SIM:
            saved = basic_sim_file(ini_path)
            if saved is None:
                p.errors.append(tr("%s builds the simulation when LinuxCNC starts, and saves it as "
                                "%s_cmds.hal: start this configuration once in the simulator, "
                                "then write again") % (value, os.path.splitext(
                                    os.path.basename(ini_path))[0]))
                continue
            ini_replace[value] = os.path.basename(saved)
            sim_files.add(saved)
            p.notes.append(tr("%s is replaced by %s, the HAL it built when the configuration ran in "
                           "the simulator") % (value, os.path.basename(saved)))
            files.append(saved)
        else:
            files.append(path)
    for path in files:
        if not path.endswith(".hal") and not is_tcl(path):
            p.notes.append(tr("%s is not a HAL file; it is not checked for lcec or ecat lines")
                           % os.path.basename(path))
    hal_files = [f for f in files if f.endswith(".hal") and os.path.exists(f)]
    sim_files.update(f for f in files if os.path.basename(f) in SIM_FILES
                     or SIM_NAME.search(os.path.splitext(os.path.basename(f))[0]))
    tcl_files = [f for f in files if is_tcl(f) and os.path.exists(f)]
    # cia402_homecomp's pins exist only for a joint that homes through it: a
    # line of the user's that uses them for another joint stops LinuxCNC
    # (such as a cia-timeout-ms left after switching back to index-enable)
    comp_joints = {j.get("joint") for j in joints(cfg) if j.get("homing") == "homecomp"}
    for f in hal_files:
        try:
            text = read_text(f)
        except OSError:
            continue
        for no, line in enumerate(text.splitlines(), 1):
            code = line.split("#", 1)[0]
            for m in re.finditer(r"\bjoint\.(\d+)\.(cia-[\w-]+|request-custom-homing|is-custom-homing)\b", code):
                if int(m.group(1)) not in comp_joints:
                    p.warnings.append(
                        tr("%s line %d uses %s, a pin of %s, but joint %s does not home through it: "
                        "LinuxCNC will not start with that line; take it out (or choose %s on "
                        "the homing card)") % (os.path.basename(f), no, m.group(0), HOMECOMP,
                                              m.group(1), HOMECOMP))
    for f in files:
        if (f.endswith(".hal") or is_tcl(f)) and not os.path.exists(f):
            # not a reason to stop writing: ecat's own files do not need it, but
            # LinuxCNC will not start until it is there (or out of the INI file)
            p.warnings.append(tr("%s is in the INI file but does not exist: LinuxCNC will not start "
                              "until it is there, or out of the INI file") % os.path.basename(f))

    # a .tcl file is read as the HAL it gives, but never changed. One with a
    # line that would be commented out is converted: the HAL it gives is
    # written as a .hal file of its own (the INI points to it), and the
    # lines are commented out there
    virtual = {}             # new .hal path -> its text, for a converted .tcl file
    virtual_from = {}        # new .hal path -> (the .tcl path, its line of each text line)
    for path in tcl_files:
        from . import haltcl
        try:
            x = haltcl.expand(path, ini_path)
        except OSError as e:
            p.notes.append(tr("%s could not be read as HAL (%s); it is not checked") % (
                os.path.basename(path), e))
            continue
        p.notes += x.problems
        clash = []          # (Tcl line, what)
        tcl_yours = []      # the user's lines, recorded once it is known the file stays
        for a, _, t in statements(x.text):
            pins = []
            if _is_ecat_line(t) or sub(t) is not t:
                pins = [" ".join(t)]
            elif t[0] == "net" and len(t) > 1 and path not in postgui and covers(t):
                covered.update(covers(t))
            elif t[0] == "net" and len(t) > 1:
                pins = [pin for pin in net_pins(t)[1] if pin in managed_pins]
                if pins and not stand_in(t, path):
                    tcl_yours.append((t, (os.path.basename(path),
                                          x.lines[a] if a < len(x.lines) else 0)))
                    pins = []
            if pins:
                clash.append((x.lines[a] if a < len(x.lines) else 0, pins))
        if not clash:
            # the file stays as it is: its lines of the user's are read here
            for t, where in tcl_yours:
                yours(t, where)
        if clash:
            lines = sorted({n for n, _ in clash})
            what = sorted({pin for _, ps in clash for pin in ps})
            target = os.path.join(d, os.path.splitext(os.path.basename(path))[0] + ".hal")
            entry = next((v for v, pth, _ in hal_entries(ini_path) if pth == path), None)
            if x.problems or entry is None:
                p.errors.append(ntr("%s (line %s) connects %s, which ecatsetup.hal connects now. "
                                    "EtherCAT Setup does not change .tcl files and cannot turn this "
                                    "one into HAL (%s): take those lines out there, or the file out "
                                    "of the INI file",
                                    "%s (lines %s) connects %s, which ecatsetup.hal connects now. "
                                    "EtherCAT Setup does not change .tcl files and cannot turn this "
                                    "one into HAL (%s): take those lines out there, or the file out "
                                    "of the INI file", len(lines)) % (
                                    os.path.basename(path),
                                    ", ".join(str(n) for n in lines), ", ".join(what),
                                    "; ".join(x.problems) or tr("it is not a HALFILE")))
                continue
            if os.path.exists(target):
                p.errors.append(tr("%s has lines that ecatsetup.hal replaces, and would be turned into "
                                "%s, which exists: rename one") % (
                                    os.path.basename(path), os.path.basename(target)))
                continue
            header = ("# Made by EtherCAT Setup from %s: the Tcl file run once with the INI "
                      "file's values\n# (%d joint%s), as plain HAL. The INI file reads this file "
                      "now, not the .tcl one.\n# Lines that ecatsetup.hal replaces are commented "
                      "out with %s\n\n" % (
                          os.path.basename(path), njoints, "" if njoints == 1 else "s",
                          COMMENT.strip()))
            virtual[target] = header + x.text
            if path in sim_files:
                sim_files.add(target)
            virtual_from[target] = (path, x.lines)
            ini_replace[entry] = os.path.basename(target)
            if path in postgui:
                postgui.add(target)
            p.notes.append(ntr("%s is turned into %s: the Tcl run once with the INI file's values, "
                               "as HAL (the .tcl file stays as it is); the lines that clashed "
                               "(.tcl line %s) are commented out there",
                               "%s is turned into %s: the Tcl run once with the INI file's values, "
                               "as HAL (the .tcl file stays as it is); the lines that clashed "
                               "(.tcl lines %s) are commented out there", len(lines)) % (
                               os.path.basename(path), os.path.basename(target),
                               ", ".join(str(n) for n in lines)))

    # what the user's files connect, before any change (a converted .tcl file by its .tcl)
    old_sig = signals(hal_files + tcl_files, ini_path)
    hal_files = hal_files + list(virtual)

    def text_of(path):
        return virtual[path] if path in virtual else read_text(path)
    # lines to comment out, and the signals they used
    kept = {}                # signal -> pins of commented lines that are not managed
    line_writers = set()     # pins that wrote their signal in a commented line (arrows)
    # what exists before the GUI: what the HALFILEs load, LinuxCNC's own pins
    early = set()
    for path in hal_files + tcl_files:
        if path in postgui:
            continue
        try:
            text = read_hal(path, ini_path)
        except OSError:
            continue
        for _, _, t in statements(original(text)):
            early.update(inst for inst, _ in _loaded_names(t))

    def exists_early(pin):
        return (is_own(cfg, pin) or pin.split(".", 1)[0] in CORE_PREFIXES
                or any(pin.startswith(inst + ".") for inst in early))

    panel_gone = False
    hits = {}                # path -> the line indexes this plan comments out there
    for path in hal_files:
        current = text_of(path)
        text = original(current)
        lines = text.splitlines(keepends=True)
        hit = set()
        hits[path] = hit
        mine = {}            # this file's kept pins
        after = {}           # last line of a statement -> the line that replaces it
        dropped = []         # writers of a POSTGUI line that a real pin replaces
        for a, b, t in statements(text):
            why = None
            # a line with old pins (lcec's) goes, or comes back with the new ones
            t2 = sub(t)
            renewed = t2 is not t
            if t2 is None:
                hit.update(range(a, b + 1))
                continue
            t = t2
            if _is_ecat_line(t):
                why = True
            elif renewed and t[0] == "setp" and len(t) == 3 and t[1] in scale_pins:
                # lcec's scale (the cia402 component's) is the INI file's now
                why = True
            elif renewed and len(t) == 3 and t[1] == "=" and t[0] in scale_pins:
                why = True
            elif t[0] in ("loadusr", "loadrt") and any(x in SIM_PANELS for x in t[1:]):
                why = True
                panel_gone = True
            elif t[0] == "net" and len(t) > 1 and not (managed_pins & set(net_pins(t)[1])) \
                    and any(_panel_pin(x) for x in net_pins(t)[1]):
                # the simulation panel is taken out: what else is on the signal stays
                why = True
                panel_gone = True
                keep = [x for x in t if not _panel_pin(x)]
                while keep and keep[-1] in ARROWS:
                    keep.pop()
                if len(keep) > 2:
                    after[b] = " ".join(keep) + ADDED + "\n"
            elif t[0] == "net" and len(t) > 1 and path not in postgui and covers(t):
                covered.update(covers(t))
            elif t[0] == "net" and len(t) > 1:
                name, pins = net_pins(t)
                if managed_pins & set(pins) and not renewed and not stand_in(t, path):
                    # the user's own connection: it stays, and applies
                    yours(t, (os.path.basename(path), a + 1))
                elif managed_pins & set(pins):
                    why = True
                    wrote = _arrow_writers(t)
                    line_writers.update(wrote)
                    for pin in pins:
                        if pin in managed_pins:
                            sig_of_pin.setdefault(pin, name)
                        elif path not in postgui:
                            mine.setdefault(name, []).append(pin)
                    if path in postgui:
                        # the GUI's own readers stay on the signal, after the GUI
                        # is up; a writer gives way to the real pin
                        rest = [x for x in pins if x not in managed_pins and x not in wrote
                                and not _panel_pin(x)]
                        panel_gone = panel_gone or any(_panel_pin(x) for x in pins)
                        dropped += [x for x in wrote if x not in managed_pins
                                    and not _panel_pin(x)]
                        if rest:
                            # the signal ecatsetup.hal connects the pin to
                            ours = [x for x in pins if x in managed_pins]
                            sig = sig_of_pin.get(ours[0], name) if ours else name
                            after[b] = "net %s => %s%s\n" % (sig, " ".join(rest), ADDED)
            if renewed and not why:
                why = True
                after.setdefault(b, " ".join(t) + ADDED + "\n")
            if why:
                hit.update(range(a, b + 1))
        if hit and path in postgui:
            moved = sorted({pin for a, b, t0 in statements(text) if a in hit
                            for t in [sub(t0)] if t and t[0] == "net"
                            for pin in net_pins(t)[1] if pin in managed_pins})
            late = [x for x in moved if not exists_early(x)]
            if late:
                p.errors.append(tr("%s (a POSTGUI file, read after ecatsetup.hal) connects %s: "
                                "connect the net there, not the pin, or connect it by hand")
                                % (os.path.basename(path), ", ".join(late)))
                continue
            if dropped:
                p.notes.append(tr("%s: %s no longer connected (a real input or output takes "
                               "its place)") % (os.path.basename(path), ", ".join(dropped)))
        for name, pins in mine.items():
            kept.setdefault(name, []).extend(pins)
        copy_to = None
        if hit and os.path.dirname(os.path.abspath(path)) != d and text == current:
            # LinuxCNC's own file (hallib) is never changed: a copy in the folder
            # takes its place (HALLIB_PATH finds the folder's first)
            copy_to = os.path.join(d, os.path.basename(path))
            if os.path.exists(copy_to):
                p.errors.append(tr("%s is in the folder and in %s: rename one") % (
                    os.path.basename(path), os.path.dirname(path)))
                continue
            for value, epath, _ in hal_entries(ini_path):
                if epath == path and value.startswith("LIB:"):
                    ini_replace[value] = value[4:]
        new = []
        for i, line in enumerate(lines):
            if i in hit:
                p.commented.append((os.path.basename(path), i + 1, line.rstrip("\n")))
                new.append(COMMENT + line)
                if i in after:
                    new.append(after[i])
            else:
                new.append(line)
        new = "".join(new)
        if copy_to is not None:
            p.changes.append(FileChange(copy_to, "new", "", new, ntr(
                "copied from LinuxCNC's %s, %d line commented out",
                "copied from LinuxCNC's %s, %d lines commented out", len(hit))
                % (os.path.dirname(path), len(hit))))
            p.notes.append(tr("%s is copied into the configuration folder and changed there; "
                           "LinuxCNC's own file is not") % os.path.basename(path))
            continue
        if path in virtual:
            tcl, tcl_lines = virtual_from[path]
            n = len(hit)
            p.changes.append(FileChange(path, "new", "", new, ntr(
                "%s as HAL, %d line commented out", "%s as HAL, %d lines commented out", n)
                % (os.path.basename(tcl), n)))
        elif new != current:
            before = {i for i, x in enumerate(current.splitlines()) if x.startswith(COMMENT)}
            back = len(before - hit)
            parts = []
            if hit:
                parts.append(ntr("%d line commented out", "%d lines commented out", len(hit)) % len(hit))
            if back:
                parts.append(tr("%d back as originally written") % back)
            p.changes.append(FileChange(path, "change", current, new, ", ".join(parts)))

    if panel_gone:
        p.notes.append(tr("The simulation panel (%s) is taken out: its lines are commented out "
                       "with %s, what else was on its nets stays") % (
                           ", ".join(SIM_PANELS), COMMENT.strip()))

    # signal names: the user's where there was one, else the one ecatsetup.hal
    # gave the pin before (other files may read that signal: custom_postgui.hal's
    # "net x-enable delay-x-ferror.in" must stay on the joint's enable)
    before = {}
    own_now = own_files(ini_path)
    names = target_names(ini_path)
    main_now = own_now["main"]
    for _, _, t in statements(original(read_text(main_now))
                              if main_now and os.path.exists(main_now) else ""):
        if t[0] == "net" and len(t) > 1:
            name, pins = net_pins(t)
            for pin in pins:
                before[pin] = name
    ctx = Context()
    ctx.in_ini = in_ini(ini_path, yaml_name)
    ctx.ini_name = os.path.basename(ini_path) if ini_twopass(ini_path) else None
    ctx.letters = {j: letter for j, letter, _ in ini_joints(ini_path)}
    ctx.before = before
    ctx.used = set(old_sig)
    ctx.old_sig = old_sig
    ctx.sig_of_pin = sig_of_pin
    ctx.yours_pins, ctx.yours_writers, ctx.yours_where = yours_pins, yours_writers, yours_where
    ctx.covered = covered
    ctx.user_setp = setp_where(hal_files + tcl_files, ini_path)
    try:
        ctx.ini_entries = read_ini(ini_path)
    except OSError:
        ctx.ini_entries = []
    for path in hal_files:
        for _, _, t in statements(original(text_of(path))):
            if t[0] == "loadrt" and len(t) > 1:
                ctx.user_loaded.add(t[1])

    def more(driven, io_signals):
        body = []
        # a signal ecatsetup.hal drives now loses the writers of the lines commented
        # out: a simulated home switch, the simulation's E-stop loop-back
        for s_name in list(kept):
            if s_name in driven:
                gone = [x for x in kept[s_name] if (known_pin(x) or (None, None))[1] == "out"
                        or _WRITER.search(x) or x in line_writers]
                if gone:
                    kept[s_name] = [x for x in kept[s_name] if x not in gone]
                    p.notes.append(tr("net %s: %s no longer writes it (a real input does now)")
                                   % (s_name, ", ".join(dict.fromkeys(gone))))
                    # a simulated switch shared by joints (X and Z on one or2) is
                    # not the other joint's real switch: each is connected on its own
                    shared = [x for x in kept[s_name] if _SWITCH.match(x)]
                    if shared:
                        kept[s_name] = [x for x in kept[s_name] if x not in shared]
                        p.notes.append(tr("net %s: %s left unconnected; the simulation shared the "
                                       "switch, a machine has one each: connect its own input")
                                       % (s_name, ", ".join(shared)))
        # a handshake pin (index-enable) of a real encoder replaces the simulated one: two
        # encoders on one index-enable would answer each other
        if io_signals and any(kept.get(x) for x in io_signals):
            from . import wiring
            g = wiring.graph(ini_path, cfg)
            for s_name in sorted(io_signals):
                gone = [x for x in kept.get(s_name, []) if wiring.is_sim(g, x)]
                if gone:
                    kept[s_name] = [x for x in kept[s_name] if x not in gone]
                    p.notes.append(tr("net %s: %s no longer on it (a real pin takes its place)")
                                   % (s_name, ", ".join(dict.fromkeys(gone))))
        extra = [(s, pins) for s, pins in kept.items() if pins]
        if extra:
            body.append("# other pins of lines commented out in the machine's HAL files")
            for s, pins in extra:
                body.append("net %s %s" % (s, " ".join(dict.fromkeys(pins))))
            body.append("")
        return body
    ctx.more = more
    load, main = ecat_hal(cfg, ctx, p)
    prm = params(cfg)
    from . import halcheck
    moved = ctx.in_ini and not ini_holds_config(ini_path)
    unknown = halwiring.unknown_lines(ini_path) if ctx.in_ini and lost and not moved else {}
    def name_lost(role, old, text, name, renamed=False):
        # read back as the configuration (halwiring): only lines it cannot make again are lost;
        # moved from a file of its own, or from its old name: what the old file has that
        # Write does not make
        gone = (unknown.get(role) if moved is False and not renamed
                else halwiring.lost_lines(old, text)) or []
        if gone:
            p.edited.append(name)
            p.lost.append(ntr("%s has a line EtherCAT Setup cannot make again, which Write "
                              "takes out: %s (move it into a HAL file of the machine's own)",
                              "%s has lines EtherCAT Setup cannot make again, which Write "
                              "takes out: %s (move them into a HAL file of the machine's own)",
                              len(gone)) % (name, "; ".join(gone)))
            p.notes.append(p.lost[-1])

    for role, text, what in (("load", load, tr("loads ecat")), ("main", main, tr("functions and joints"))):
        if not ctx.in_ini:
            text = halcheck.with_checksum(text)
        path = os.path.join(d, names[role])
        old = read_text(path) if os.path.exists(path) else ""
        was = own_now[role]
        if was and os.path.exists(was) and os.path.abspath(was) != os.path.abspath(path):
            # moved from its old name (ethercat.hal up to 0.27.1): the old file goes
            gone = read_text(was)
            if ctx.in_ini:
                name_lost(role, gone, text, os.path.basename(was), renamed=True)
            elif halcheck.edited(gone):
                p.edited.append(os.path.basename(was))
            p.changes.append(FileChange(was, "remove", gone, "", tr("now %s (kept as %s.bak)")
                                        % (names[role], os.path.basename(was))))
            if not old:
                what += tr(", was %s") % os.path.basename(was)
        elif old and ctx.in_ini:
            name_lost(role, old, text, names[role])
        elif old and halcheck.edited(old):
            p.edited.append(names[role])
        if old != text:
            p.changes.append(FileChange(path, "change" if old else "new", old, text, what))
        if names[role] != {"load": LOAD_FILE, "main": MAIN_FILE}[role]:
            p.notes.append(tr("%s is a file of the machine's own, so EtherCAT Setup writes %s instead (the INI "
                           "file names it)") % ({"load": LOAD_FILE, "main": MAIN_FILE}[role],
                                               names[role]))
    homemod = HOMECOMP if uses_homecomp(cfg) else None
    ct = comm_timeout(ini_path)
    if ct is not None and ct < MIN_COMM_TIMEOUT and any(
            s == "EMCMOT" for s, _ in _sections([x[1] for x in ini_lines(ini_path)])):
        p.notes.append(tr("[EMCMOT]COMM_TIMEOUT: %g s becomes %g s: task's first command to motion "
                       "waits that long while the HAL files load, ecat's with a bus scan; shorter "
                       "gives \"USRMOT: ERROR: command 33 timeout\" at the start") % (ct, MIN_COMM_TIMEOUT))
    scales = scales_of(cfg)
    had = ini_scales(ini_path)
    for n, v in sorted(scales.items()):
        if n not in had:
            p.notes.append(tr("[JOINT_%d]SCALE = %s is written into the INI file: the joint's "
                           "scale lives there (ecatsetup-load.hal reads it)") % (n, scale_text(v)))
        elif had[n] != v:
            p.notes.append(tr("[JOINT_%d]SCALE: %s in the INI file becomes %s, the joint's scale")
                           % (n, scale_text(had[n]), scale_text(v)))
    # another line of the user's that reads [JOINT_n]SCALE gets the joint's scale too
    for path in hal_files:
        try:
            text = original(text_of(path))
        except OSError:
            continue
        for no, line in enumerate(text.splitlines(), 1):
            code = line.split("#", 1)[0]
            for m in re.finditer(r"\[JOINT_(\d+)\]SCALE", code):
                t = code.split()
                if int(m.group(1)) in scales and not (len(t) == 3 and t[0] == "setp" and t[1] in scale_pins):
                    p.notes.append(tr("%s line %d reads [JOINT_%s]SCALE, which is the drive's scale "
                                   "now (counts per unit)") % (os.path.basename(path), no, m.group(1)))
    for path, new_ini in ini_texts(ini_path, yaml_name, ini_replace, homemod, names, scales,
                                   cfg).items():
        old_ini = read_text(path)
        if new_ini != old_ini:
            first = tr("[ETHERCAT] (the bus)") if in_ini(ini_path, yaml_name) else "[ETHERCAT]CONFIG"
            what = tr("%s, the HAL files and the joints' SCALE") % first if scales \
                else tr("%s and the HAL files") % first
            p.changes.append(FileChange(path, "change", old_ini, new_ini,
                                        what if path == ini_path
                                        else tr("%s (#INCLUDEd by %s)") % (what, os.path.basename(ini_path))))
    p.notes += joint_checks(ini_path, cfg, max_counts)
    for path in hal_files:
        what = SIM_FILES.get(os.path.basename(path))
        if what:
            p.notes.append(casual_keeps("%s still simulates %s: connect the real ones (Joints, Common "
                                        "LinuxCNC pins), then take it out of the INI file",
                                        "%s still simulates %s: connect the real ones (Joints, Inputs and "
                                        "outputs), then take it out of the INI file") % (
                               os.path.basename(path), tr(what)))
    if not managed and not io and not prm:
        p.notes.append(tr("no joint or pin is connected here: ecatsetup.hal only adds the "
                       "component's functions; the machine's HAL files keep their connections"))
    for j, _, _ in ini_joints(ini_path) if managed else []:
        if j not in {m[0] for m in managed}:
            p.notes.append(tr("joint %d is not connected here (it is connected in the machine's HAL files, "
                           "or not on EtherCAT)") % j)
    for v in ini_all(ini_e, "HAL", "POSTGUI_HALFILE"):
        path = find_hal_file(d, v.split()[0]) if v.split() else ""
        try:
            late = [t[1] for _, _, t in statements(original(read_text(path)))
                    if t[0] == "addf" and len(t) > 2 and t[2] == "servo-thread"]
        except OSError:
            late = []
        if late:
            p.notes.append(tr("%s adds %s to the servo thread after ecat.write-all: their outputs "
                           "reach the slaves a cycle later") % (os.path.basename(path),
                                                               ", ".join(late)))
    broken_lines(p, ini_path, ini_e, cfg, hal_files, hits, text_of)
    late_settings(p, cfg, [f for f in hal_files if f in postgui], text_of)
    return p



class Context:
    """What a LinuxCNC configuration's own files say, for ecat_hal(): the
    signals its lines put the slaves' and joints' pins on, the names in use,
    its setp lines. plan() fills it from the INI file and the HAL files; left
    empty it is a configuration with nothing of its own (export_hal)."""

    def __init__(self):
        self.ini_name = None     # the INI file's name, for config= when twopass reads the HAL files
        self.letters = {}        # joint -> its axis letter ([KINS]/[TRAJ]COORDINATES)
        self.before = {}         # pin -> its signal in ecatsetup.hal as it is now
        self.used = set()        # signal names the user's files use
        self.old_sig = {}        # signal -> pins, in the user's files before any change
        self.sig_of_pin = {}     # managed pin -> the signal the user's file put it on
        self.yours_pins = {}     # signal -> the pins the user's lines put on it
        self.yours_writers = {}  # signal -> the pins that write it there
        self.yours_where = {}    # signal -> (file name, line) of the user's line
        self.covered = set()     # indexes of linuxcnc.nets the user's lines make whole
        self.user_setp = {}      # pin -> (value, file, line) of the user's setp
        self.user_loaded = set() # components the user's files load
        self.ini_entries = None  # the INI file's entries; None: there is no INI file
        self.more = None         # callable(driven, io_signals) -> lines after the I/O
        self.in_ini = False      # the configuration is the INI file's [ETHERCAT] (branch ini-config)


def ecat_hal(cfg, ctx, p):
    """The texts of ecatsetup-load.hal and ecatsetup.hal (no checksum yet)
    for the configuration, in a LinuxCNC configuration described by ctx
    (a Context). Notes and errors go to p (a Plan)."""
    managed = _managed(cfg)
    io = [n for n in nets(cfg) if isinstance(n, dict) and len(n.get("pins") or []) >= 2]
    covered = ctx.covered
    sig_of_pin = ctx.sig_of_pin
    yours_pins, yours_writers, yours_where = ctx.yours_pins, ctx.yours_writers, ctx.yours_where
    before = ctx.before
    letters = ctx.letters
    count = {}
    for letter in letters.values():
        count[letter] = count.get(letter, 0) + 1
    used = set(ctx.used)
    driven = set()           # signals ecatsetup.hal gives a writer
    io_signals = set()       # signals ecatsetup.hal gives a handshake pin (index-enable)

    def pin_yours(pin):
        """The signal a line of the user's puts pin on, or None."""
        return next((sig for sig, pins in yours_pins.items() if pin in pins), None)

    def left_out(sig, pins, writer):
        f, line = yours_where.get(sig, ("?", 0))
        p.notes.append(tr("%s: not connected here: net %s (%s line %d) is written by %s "
                       "already, and that line applies; take it out there to use the window's "
                       "connection") % (", ".join(pins), sig, f, line,
                                       ", ".join(sorted(yours_writers.get(sig) or ())) or "something"))
    body = ["addf ecat.read-all  servo-thread 1", "addf ecat.write-all servo-thread", ""]
    # values: in ecatsetup-load.hal, before the user's HAL files, so that a line
    # of the user's that sets one comes later and applies
    first = []
    user_setp = ctx.user_setp

    def set_by_user(pin, value_set, what=None):
        if pin in user_setp and user_setp[pin][0] != value_set:
            what = what or value_set
            value, f, line = user_setp[pin]
            p.notes.append(tr("%s is set in %s line %d too (to %s): that line applies in LinuxCNC, "
                           "not %s") % (pin, f, line, value, what))
    for n, name, scale, conns in managed:
        letter = letters.get(n, "")
        base = letter.lower() if letter and count.get(letter) == 1 else \
            ("%s%d" % (letter.lower(), n) if letter else "j%d" % n)
        body.append("# joint %d%s: %s" % (n, " (%s)" % letter if letter else "", name))
        first.append("setp %s.pos-scale [JOINT_%d]SCALE" % (name, n))
        if feedforward_velo(cfg, name):
            # 0x60B1 is in the drive's velocity unit, counts/s like pos-scale's counts
            first.append("setp %s.velo-scale [JOINT_%d]SCALE" % (name, n))
        this = {}            # pin -> its signal in this joint's lines
        for jpin, dpin, arrow, suffix in conns:
            if jpin in this or dpin in this:
                # one more pin on a signal of this joint (cia402_homecomp's)
                sig = this.get(jpin) or this.get(dpin)
                body.append("net %s %s" % (sig, dpin if jpin in this else jpin))
                this[jpin] = this[dpin] = sig
                continue
            a, b = sig_of_pin.get(jpin), sig_of_pin.get(dpin)
            cmd_sig = sig_of_pin.get("joint.%d.motor-pos-cmd" % n)
            if suffix == "pos-fb" and a is not None and a == cmd_sig:
                # a simulation looped the command back as feedback (core_sim.hal):
                # the feedback is the drive's now, on a signal of its own
                p.notes.append(tr("joint %d: the simulation looped motor-pos-cmd back to "
                               "motor-pos-fb (net %s); the feedback comes from %s now")
                               % (n, a, name))
                a = None
            if a and b and a != b and (a in yours_pins or b in yours_pins):
                p.notes.append(tr("%s and %s: not connected here: the machine's HAL files put them on "
                               "different nets (%s, %s); those lines apply") % (jpin, dpin, a, b))
                this[jpin] = this[dpin] = a
                continue
            if a and b and a != b:
                p.errors.append(tr("%s and %s are on different nets in the machine's HAL files (%s, %s): "
                                "something sits between the joint and the drive; connect them "
                                "by hand") % (jpin, dpin, a, b))
            sig = a or b or before.get(jpin) or before.get(dpin)
            if sig is not None and sig in this.values():
                # with the module between them, the joint's old signal
                # (motor-pos-fb, amp-enable-out) is not the drive's any more
                sig = None
            if sig is None:
                sig = "%s-%s" % (base, suffix)
                if sig in used:
                    sig = "ecat-" + sig
            used.add(sig)
            driven.add(sig)
            this[jpin] = this[dpin] = sig
            other = [x for x in (jpin, dpin) if pin_yours(x) not in (None, sig)]
            if other:
                # a pin the user's lines put on another signal: theirs applies
                f, line = yours_where.get(pin_yours(other[0]), ("?", 0))
                p.notes.append(tr("%s => %s: not connected here: %s is on net %s (%s line %d), "
                               "and that line applies") % (jpin, dpin, other[0], pin_yours(other[0]),
                                                          f, line))
                continue
            if sig in yours_pins:
                # a line of the user's has the signal: the window's pins join it
                rest = [x for x in (jpin, dpin) if x not in yours_pins[sig]]
                writer = dpin if arrow == "<=" else jpin if arrow == "=>" else None
                if writer in rest and yours_writers[sig] - {writer}:
                    left_out(sig, rest, writer)
                elif rest:
                    body.append("net %s %s" % (sig, " ".join(rest)))
                continue
            if arrow == "<=":
                body.append("net %s %s => %s" % (sig, dpin, jpin))
            elif arrow == "<=>":
                body.append("net %s %s <=> %s" % (sig, jpin, dpin))
            else:
                body.append("net %s %s => %s" % (sig, jpin, dpin))
        if any(c[1] == "joint.%d.cia-pos-fb-out" % n for c in conns):
            body.append("setp joint.%d.request-custom-homing 1" % n)
            body.append("setp %s.home-hold 1" % name)
        body.append("")
    for x in first:
        set_by_user(x.split()[1], x.split()[2])
    if first:
        first = ["# the joints' scales"] + first + [""]
    prm = params(cfg)
    if prm:
        first.append("# parameters")
        for e in prm:
            first.append("setp %s %s" % (e["pin"], param_text(e["value"])))
            set_by_user(e["pin"], param_text(e["value"]), tr("the window's %s") % param_text(e["value"]))
        first.append("")
    hal_values = setting_hal_values(cfg)
    if hal_values:
        first.append("# settings written at start from HAL parameters (hal-value in the configuration)")
        entries = ctx.ini_entries
        for pin, value in hal_values:
            first.append("setp %s %s" % (pin, value))
            m = re.fullmatch(r"\[([^\]]+)\](\S+)", value)
            if m and entries is not None and ini_get(entries, m.group(1), m.group(2)) is None:
                p.notes.append(tr("ecatsetup-load.hal sets %s from %s, which is not in the INI file: "
                               "LinuxCNC stops at that line until it is there") % (pin, value))
            set_by_user(pin, value)
        first.append("")
    if len(covered) < len(io):
        body.append("# inputs and outputs")
    own = slave_pins(cfg)
    if covered:
        p.notes.append(ntr("%d connection of the configuration is in the machine's HAL files "
                           "already, and stays there",
                           "%d connections of the configuration are in the machine's HAL files "
                           "already, and stay there", len(covered)) % len(covered))
    for i, n in enumerate(io):
        if i in covered:
            continue
        pins = list(dict.fromkeys(n["pins"]))
        theirs = [sig_of_pin[x] for x in pins if x in sig_of_pin]
        sig = n.get("signal") or default_signal(pins[0])
        if theirs and len(set(theirs)) > 1 and any(x in yours_pins for x in theirs):
            p.notes.append(tr("%s: not connected here: the machine's HAL files put them on different "
                           "nets (%s); those lines apply") % (
                               ", ".join(x for x in pins if x in sig_of_pin),
                               ", ".join(sorted(set(theirs)))))
            continue
        if theirs:
            if len(set(theirs)) > 1:
                p.errors.append(tr("%s are on different nets in the machine's HAL files (%s): connect "
                                "them by hand") % (", ".join(x for x in pins if x in sig_of_pin),
                                                  ", ".join(sorted(set(theirs)))))
            if theirs[0] != sig:
                p.notes.append(tr("net %s is called %s in the machine's HAL files; that name is kept")
                               % (sig, theirs[0]))
            sig = theirs[0]
        elif sig in used:
            p.errors.append(tr("net %s is used in the machine's HAL files already: choose another name "
                            "or connect it there") % sig)
        used.add(sig)

        def way(x):
            return (own.get(x) or known_pin(x) or (None, None))[1]
        writers = [x for x in pins if way(x) == "out"]
        if sig in yours_pins:
            # a line of the user's has the signal: the window's pins join it
            rest = [x for x in pins if x not in yours_pins[sig]]
            new_writers = [x for x in rest if x in writers]
            if new_writers and yours_writers[sig] - set(new_writers):
                left_out(sig, rest, new_writers[0])
            elif rest:
                body.append("net %s %s" % (sig, " ".join(rest)))
            continue
        if writers:
            driven.add(sig)
        if any(way(x) == "io" for x in pins):
            io_signals.add(sig)
        if not writers and len(pins) == 2 and all(way(x) == "io" for x in pins):
            body.append("net %s %s <=> %s" % (sig, pins[0], pins[1]))
        elif len(writers) == 1:
            rest = [x for x in pins if x != writers[0]]
            body.append("net %s %s => %s" % (sig, writers[0], " ".join(rest)))
        else:
            body.append("net %s %s" % (sig, " ".join(pins)))
    if len(covered) < len(io):
        body.append("")
    # drives in PP or PV: their pins on signals of their own, for the machine's HAL
    # files to connect (net <signal> motion.analog-out-00 there); a pin that a line of
    # the user's or a net of the configuration connects already is left as it is
    in_nets = {x for n in io for x in n.get("pins") or []}
    open_lines = []
    for axis, mode, pins in open_net_pins(cfg):
        lines = []
        for pin in pins:
            if pin in in_nets or pin_yours(pin) is not None:
                continue
            sig = default_signal(pin).lower()
            if sig in used:
                sig = "ecat-" + sig
            used.add(sig)
            lines.append("net %s %s" % (sig, pin))
        if lines:
            open_lines += ["# %s (%s): to connect in the machine's HAL files, as net <signal> <pin>"
                           % (axis, mode.upper())] + lines + [""]
    body += open_lines
    if ctx.more is not None:
        body += ctx.more(driven, io_signals)
    # HAL lines from device files, with the signals as they are now
    pin_sig = {}
    for sig_name, sig_pins in ctx.old_sig.items():
        for pin in sig_pins:
            pin_sig.setdefault(pin, sig_name)
    for line in body:
        t = line.split("#", 1)[0].split()
        if t and t[0] == "net" and len(t) > 2:
            for pin in net_pins(t)[1]:
                pin_sig[pin] = t[1]
    # the bus as the machine needs it: motion switches the machine off while ecat.0.ready
    # is false, and does not switch it on (a line of the machine's on motion.enable applies)
    if ready_to_motion(cfg):
        theirs = next((sig for sig, pins in ctx.old_sig.items() if "motion.enable" in pins), None)
        if theirs:
            p.notes.append(tr("ecat.0.ready not connected: motion.enable is on net %s of the "
                              "machine's HAL files") % theirs)
        else:
            body += [T_("# ecat.0.ready: every slave in OP, the process data valid; false switches the machine off"),
                     "net ecat-ready ecat.0.ready => motion.enable", ""]
    else:
        body += [READY_OFF, ""]
    user_loaded = ctx.user_loaded
    q_loads, q_addf, q_lines = quirk_hal(cfg, pin_sig, user_loaded, p)
    if q_addf:
        # after ecat.read-all, before ecat.write-all
        body[1:1] = ["addf %s servo-thread" % f for f in q_addf]
    if q_lines:
        body += q_lines + [""]
    if q_loads:
        body[0:0] = ["loadrt %s names=%s" % (comp, ",".join(names))
                     for comp, names in sorted(q_loads.items())]

    hdr = HEADER_INI if getattr(ctx, "in_ini", False) else HEADER
    load = hdr + T_("\n# Loads the component before the other HAL files, so that the slaves'\n" \
        "# pins exist for them.\n")
    if check_at_start(cfg):
        load += "\n# linuxcnc.check-hal-at-start: the HAL files against the configuration, before\n" \
            "# anything is loaded (ecatsetup --check-hal reads INI_FILE_NAME)\n" \
            "loadusr -w ecatsetup --check-hal\n"
    # twopass ([HAL]TWOPASS) reads the HAL files as Tcl, where $(INI_FILE_NAME) is no
    # variable: the INI file's own name then, relative like [ETHERCAT]CONFIG
    load += "loadrt ecat config=%s\n" % (
        (getattr(ctx, "ini_name", None) or "$(INI_FILE_NAME)") if getattr(ctx, "in_ini", False)
        else "[ETHERCAT]CONFIG")
    if first:
        load += "\n# Values from the configuration, set here before the machine's HAL files: a\n" \
            "# line there that sets one of them comes later and applies.\n" + "\n".join(first).rstrip() + "\n"
    main = hdr + "\n# The last HALFILE: the servo thread exists now. ecat.read-all goes first\n" \
        "# in the thread, ecat.write-all last.\n" + "\n".join(body).rstrip() + "\n"
    return load, main

def joint_errors(cfg, njoints=None):
    """What is wrong with the configuration's joints: a joint number the INI
    file does not have (njoints: its number of joints; None: not checked), a
    slave that is not a CSP drive, a drive on two joints."""
    out = []
    ds = drives(cfg)
    seen = set()
    for j in joints(cfg):
        n = j.get("joint")
        if njoints is not None and (not isinstance(n, int) or not 0 <= n < njoints):
            out.append(tr("joint %r: the INI file has %d joints") % (n, njoints))
        elif njoints is None and (not isinstance(n, int) or n < 0):
            out.append(tr("joint %r is not a joint number") % (n,))
        if j.get("slave") not in ds:
            out.append(tr("joint %s: %r is not a CSP drive in the configuration") % (n, j.get("slave")))
        if j.get("slave") in seen:
            out.append(tr("%s is connected to two joints") % j.get("slave"))
        seen.add(j.get("slave"))
    return out


INI_SNIPPET = "ecatsetup-ini.txt"


def ini_snippet(cfg):
    """What an INI file needs for exported HAL files (export_hal): the bus in
    [ETHERCAT], the two HALFILEs in their places, the homing module, the
    joints' scales, and the INI values the HAL files read."""
    out = ["# What the INI file needs for the HAL files beside this one, written by",
           "# EtherCAT Setup. Put each line into the section of that name.", "",
           "[ETHERCAT]"] + iniconfig.lines(halwiring.without_wiring(without_scales(cfg))) + [
           "",
           "[HAL]",
           "# first, before the configuration's own HAL files (it loads ecat):",
           "HALFILE = %s" % LOAD_FILE,
           "# ... the configuration's own HALFILEs ...",
           "# last (it adds ecat's functions to the servo thread):",
           "HALFILE = %s" % MAIN_FILE, ""]
    if uses_homecomp(cfg):
        out += ["[EMCMOT]", "HOMEMOD = %s" % HOMECOMP, ""]
    scales = scales_of(cfg)
    reads = sorted({v for _, v in setting_hal_values(cfg) if re.fullmatch(r"\[[^\]]+\]\S+", v)})
    for n in sorted({m[0] for m in _managed(cfg)} | set(scales)):
        out += ["[JOINT_%d]" % n, "SCALE = %s" % (scale_text(scales[n]) if n in scales else
                                                   "<counts per machine unit>"), ""]
    if reads:
        out += ["# %s also reads these; LinuxCNC stops at that line until they are there:"
                % LOAD_FILE] + ["#   %s" % v for v in reads] + [""]
    return "\n".join(out)


def export_hal(cfg, directory):
    """A plan for ecat's HAL files as they are in a LinuxCNC configuration of
    their own, without one: ecatsetup-load.hal, ecatsetup.hal and
    ecatsetup-ini.txt, what the INI file needs (the bus in [ETHERCAT] too),
    in directory (None: only the texts, as new files). The same texts Write
    puts where nothing of the machine's own connects the pins (ecat_hal with
    an empty Context): every connection to LinuxCNC has its signal on ecat's
    side only, the joints' as j<n>-...; the scales are read from
    [JOINT_n]SCALE. Nothing is written (apply())."""
    p = Plan()
    p.errors += config.check(cfg) + joint_errors(cfg)
    if uses_homecomp(cfg):
        p.notes.append(tr("a joint homes through %s: [EMCMOT]HOMEMOD in %s") % (HOMECOMP, INI_SNIPPET))
    ctx = Context()
    ctx.in_ini = True
    load, main = ecat_hal(cfg, ctx, p)
    texts = [(LOAD_FILE, load, tr("loads ecat")),
             (MAIN_FILE, main, tr("functions and joints")),
             (INI_SNIPPET, ini_snippet(cfg) + "\n", tr("what the INI file needs, the bus too"))]
    for name, text, what in texts:
        path = os.path.join(directory, name) if directory else name
        old = read_text(path) if directory and os.path.exists(path) else ""
        if name in (LOAD_FILE, MAIN_FILE) and old and halwiring.lost_lines(old, text):
            p.edited.append(name)       # lines changed there by hand that this does not make
        if old != text:
            p.changes.append(FileChange(path, "change" if old else "new", old, text, what))
    if joints(cfg):
        p.notes.append(tr("the bus goes into the INI file's [ETHERCAT], the joints' scales into "
                       "[JOINT_n]SCALE: %s has the lines for the INI file") % INI_SNIPPET)
    return p

def broken_lines(p, ini_path, ini_e, cfg, hal_files, hits, text_of):
    """A line of the user's that uses a pin of ecat the configuration no
    longer has (a slave renamed or removed, another PDO chosen) stops LinuxCNC
    there: the plan says so before anything is written. Lines this plan
    comments out do not count."""
    from . import halcheck, halpins
    have = halpins.pins(cfg, both=True)
    prefixes = set(own_prefixes(cfg)) | {"ecat."}
    renamed = {}             # old prefix -> new, by the slave's position on the bus
    old_path = ini_config(ini_path)
    if old_path:
        try:
            old = config.load(old_path, wiring=False)
        except Exception:       # a file that does not read: only this configuration's names
            old = None
        if old:
            prefixes |= set(own_prefixes(old))
            now = {s.get("position"): s for s in cfg.get("slaves") or []}
            for s in old.get("slaves") or []:
                n = now.get(s.get("position"))
                if n and n.get("name") and s.get("name") and n.get("name") != s.get("name"):
                    renamed.update(zip([x + "." for x in [s["name"]] + config.axes(s)],
                                       [x + "." for x in [n["name"]] + config.axes(n)]))
    prefixes = tuple(sorted(prefixes))

    def meant(x):
        for a, b in renamed.items():
            if x.startswith(a) and b + x[len(a):] in have:
                return b + x[len(a):]
        return halcheck.suggest(x, have)
    for path in hal_files:
        try:
            text = original(text_of(path))
        except OSError:
            continue
        gone = hits.get(path, set())
        for a, b, t in statements(text):
            if a in gone:
                continue
            for x in t[1:]:
                if "." in x and x.startswith(prefixes) and x not in have and not x.startswith("["):
                    close = meant(x)
                    p.warnings.append(
                        tr("%s line %d uses %s, which the configuration does not have (the nearest "
                           "pin is %s): LinuxCNC stops at that line; change it there (renaming a "
                           "slave in the window offers to rename its pins in the machine's files)")
                        % (os.path.basename(path), a + 1, x, close) if close else
                        tr("%s line %d uses %s, which the configuration does not have: LinuxCNC "
                           "stops at that line; change it there (renaming a slave in the window "
                           "offers to rename its pins in the machine's files)")
                        % (os.path.basename(path), a + 1, x))


def late_settings(p, cfg, postgui_files, text_of):
    """A setting's parameter (param:) set in a POSTGUI file: the master has
    started by then, so the drive gets the start value first and this one a
    moment later, as a change while LinuxCNC runs."""
    names = {"%s.%s" % (s.get("name"), name)
             for s in (cfg or {}).get("slaves") or [] if s.get("name")
             for name, _ in config.setting_params(s)}
    for path in postgui_files:
        try:
            text = original(text_of(path))
        except OSError:
            continue
        for a, _, t in statements(text):
            pin = t[1] if t[0] == "setp" and len(t) == 3 else \
                t[0] if len(t) == 3 and t[1] == "=" else None
            if pin in names:
                p.notes.append(
                    tr("%s line %d sets %s in a POSTGUI file, read after the master has started: "
                    "the drive gets the start value first and this one a moment later. Set it "
                    "in a HALFILE (or with hal-value in the window) for the drive to start with "
                    "it") % (os.path.basename(path), a + 1, pin))


def apply(p, overwrite_edited=False):
    """Write a plan's files; each existing file is kept as .bak first.
    Returns the paths written. A file of ecatsetup's own that was changed
    by hand is replaced only with overwrite_edited."""
    if p.errors:
        raise ValueError(tr("not written:") + "\n  " + "\n  ".join(p.errors))
    if p.edited and not overwrite_edited:
        raise ValueError(tr("not written: %s changed by hand since EtherCAT Setup wrote it; move "
                         "the change into a HAL file of the machine's own, or write anyway")
                         % ", ".join(p.edited))
    written = []
    for c in p.changes:
        if c.kind == "remove":
            if os.path.exists(c.path):
                shutil.copyfile(c.path, c.path + ".bak")
                os.remove(c.path)
            written.append(c.path)
            continue
        if os.path.exists(c.path):
            shutil.copyfile(c.path, c.path + ".bak")
        tmp = c.path + ".tmp"
        with open(tmp, "w") as f:
            f.write(c.new)
        shutil.copymode(c.path, tmp) if os.path.exists(c.path) else None
        os.replace(tmp, c.path)
        written.append(c.path)
    return written


def describe(p, out=print):
    """A plan as text: the files, then each change as a diff."""
    import difflib
    for c in p.changes:
        out("%s %s (%s)" % ({"new": "new   ", "remove": "remove"}.get(c.kind, "change"),
                              c.path, c.what))
    for c in p.changes:
        out("")
        if c.kind == "remove":
            out("--- %s (removed, kept as %s.bak)" % (c.name, c.name))
            continue
        if c.kind == "new":
            out("--- %s (new)" % c.name)
            out(c.new.rstrip())
        else:
            out("".join(difflib.unified_diff(c.old.splitlines(keepends=True),
                                             c.new.splitlines(keepends=True),
                                             c.name + ".bak", c.name, n=1)).rstrip())
    for n in p.notes:
        out(tr("note: %s") % n)
    for w in p.warnings:
        out(tr("warning: %s") % w)
    for f in p.edited:
        out(tr("warning: %s was changed by hand since EtherCAT Setup wrote it; writing replaces "
            "the change (the diff above shows it as removed)") % f)
    for e in p.errors:
        out(tr("error: %s") % e)
