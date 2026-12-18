"""A LinuxCNC configuration to try the bus in: AXIS, trivkins, one joint
per CSP drive in bus order, careful limits, home where the joint stands,
the e-stop only in the program. Everything in it that the bus cannot say
is a guess (the axis order, the scale, the direction), made to be seen
in AXIS and put right afterwards (the Joints card, [JOINT_n]SCALE).

make() gives the plan: the template's files (INI file, machine.hal,
tool table) and the configuration with its joints. write() writes them
into a new folder and then ecat's own files the way Write into LinuxCNC
does (integrate.plan and apply), so that the folder is an ordinary
configuration the window changes later like any other. No Qt here."""

import copy
import os
from dataclasses import dataclass, field

from . import config, halwiring, iniconfig, integrate
from .i18n import tr

NAME = "ecat-try"
MACHINE_HAL = "machine.hal"
TOOL_TABLE = "tool.tbl"
LETTERS = "XYZABCUVW"          # trivkins' coordinates, one joint each
PERIOD_NS = 1000000            # works with every drive tried; shorter from the Timing tab

# the guess of a joint's scale: a plain guess, the same for every axis
# (the user's choice 2026-12-14); the bus does not say the mechanics
COUNTS_PER_UNIT = 100.0

# careful limits: slow, and a short way around where the joint was homed
MAX_VELOCITY = 5.0             # units/s
MAX_ACCELERATION = 50.0        # units/s^2
TRAVEL = 50.0                  # soft limits at +-TRAVEL around home
FERROR = 5.0
MIN_FERROR = 1.0


@dataclass
class TryPlan:
    directory: str
    cfg: dict                                   # the configuration with its joints
    files: dict = field(default_factory=dict)   # name -> text, the template's own files
    letters: str = ""
    simulated: list = field(default_factory=list)   # joints without a drive (looped back)
    guessed: list = field(default_factory=list)     # joints whose scale is the guess
    in_bus_order: bool = False                      # the drives put on the joints here
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    ini_name: str = NAME + ".ini"                   # the INI file's name in the folder


def configs_dir():
    return os.path.join(os.path.expanduser("~"), "linuxcnc", "configs")


def free_folder(parent=None, name=NAME):
    """parent/name, or parent/name-2, -3 ... : the first that does not exist."""
    parent = parent or configs_dir()
    path, n = os.path.join(parent, name), 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(parent, "%s-%d" % (name, n))
    return path


def angular(letter):
    return letter in "ABC"


def guess_scale(letter):
    return COUNTS_PER_UNIT


def with_joints(cfg):
    """(a copy of cfg with its joints, the joints whose scale was guessed,
    whether the drives were put on the joints here, in bus order).
    Joints the configuration already has stay as they are; without any,
    each CSP drive gets a joint, in bus order, the scale guessed."""
    out = copy.deepcopy(cfg)
    lc = out.get("linuxcnc") or {}
    if lc:
        out["linuxcnc"] = {"joints": lc["joints"]} if lc.get("joints") else {}
        if not out["linuxcnc"]:
            out.pop("linuxcnc")
    if integrate.joints(out):
        guessed = [j["joint"] for j in integrate.joints(out)
                   if float(j.get("scale") or 1.0) == 1.0]
        for j in integrate.joints(out):
            if j["joint"] in guessed and j["joint"] < len(LETTERS):
                j["scale"] = guess_scale(LETTERS[j["joint"]])
        return out, guessed, False
    names = list(integrate.drives(out))[:len(LETTERS)]
    for n, name in enumerate(names):
        integrate.set_joint(out, n, name, guess_scale(LETTERS[n]))
    return out, list(range(len(names))), True


def guess_text(letter):
    return "%g counts per %s, a plain guess" % (COUNTS_PER_UNIT, "degree" if angular(letter) else "mm")


def ini_text(cfg, letters, guessed, simulated, period_ns=PERIOD_NS, yaml_name="ethercat.yaml",
             in_bus_order=True):
    out = [
        "# A configuration to try the EtherCAT bus in, made by EtherCAT Setup.",
        "#",
        "# What the bus cannot say is guessed here: which drive is which axis, the",
        "# scale and the direction. Jog each axis in AXIS and see. Put the order right",
        "# in EtherCAT Setup (LinuxCNC page, Joints card, then Write) and the scales",
        "# in the [JOINT_n] sections below (a negative SCALE turns the direction).",
        "#",
        "# The limits are careful: slow, and +-%g around where each joint is homed." % TRAVEL,
        "# Homing does not move: Home All takes the position where the joint stands.",
        "#",
        "# THE E-STOP IS ONLY IN THE PROGRAM (F1, and machine off with F2 drops the",
        "# drives' enable). No input of the machine stops it. Have the drives' power",
        "# switch within reach.",
        "",
        "[EMC]",
        "VERSION = 1.1",
        "MACHINE = %s" % NAME,
        "DEBUG = 0",
        "",
        "[DISPLAY]",
        "DISPLAY = axis",
        "CYCLE_TIME = 0.100",
        "POSITION_OFFSET = RELATIVE",
        "POSITION_FEEDBACK = ACTUAL",
        "MAX_FEED_OVERRIDE = 1.2",
        "MAX_LINEAR_VELOCITY = %g" % MAX_VELOCITY,
        "DEFAULT_LINEAR_VELOCITY = %g" % (MAX_VELOCITY / 2),
        "INCREMENTS = 10mm, 1mm, .1mm, .01mm",
        "",
        "[TASK]",
        "TASK = milltask",
        "CYCLE_TIME = 0.010",
        "",
        "[RS274NGC]",
        "PARAMETER_FILE = linuxcnc.var",
        "",
        "[EMCMOT]",
        "EMCMOT = motmod",
        "COMM_TIMEOUT = %g" % integrate.MIN_COMM_TIMEOUT,
        "SERVO_PERIOD = %d" % period_ns,
        "",
        "[EMCIO]",
        "EMCIO = io",
        "CYCLE_TIME = 0.100",
        "TOOL_TABLE = %s" % TOOL_TABLE,
        "",
        "[HAL]",
        "HALFILE = %s" % integrate.LOAD_FILE,
        "HALFILE = %s" % MACHINE_HAL,
        "HALFILE = %s" % integrate.MAIN_FILE,
        "",
        "[TRAJ]",
        "COORDINATES = %s" % " ".join(letters),
        "LINEAR_UNITS = mm",
        "ANGULAR_UNITS = degree",
        "DEFAULT_LINEAR_VELOCITY = %g" % (MAX_VELOCITY / 2),
        "MAX_LINEAR_VELOCITY = %g" % MAX_VELOCITY,
        "DEFAULT_LINEAR_ACCELERATION = %g" % MAX_ACCELERATION,
        "MAX_LINEAR_ACCELERATION = %g" % MAX_ACCELERATION,
        "",
        "[KINS]",
        "KINEMATICS = trivkins coordinates=%s" % letters,
        "JOINTS = %d" % len(letters),
        "",
    ]
    by_joint = {j["joint"]: j.get("slave") for j in integrate.joints(cfg)}
    scales = integrate.scales_of(cfg)
    for n, x in enumerate(letters):
        out += ["[AXIS_%s]" % x,
                "MAX_VELOCITY = %g" % MAX_VELOCITY,
                "MAX_ACCELERATION = %g" % MAX_ACCELERATION,
                "MIN_LIMIT = %g" % -TRAVEL,
                "MAX_LIMIT = %g" % TRAVEL,
                ""]
    for n, x in enumerate(letters):
        if n in simulated:
            what = "# no drive: simulated (motor-pos-cmd looped back to motor-pos-fb)"
        else:
            what = "# when made: %s (%s), SCALE %s (%s)" % (
                by_joint.get(n), "guessed, bus order" if in_bus_order else "kept",
                integrate.scale_text(scales[n]),
                "guessed: " + guess_text(x) if n in guessed else "kept")
        out += ["[JOINT_%d]" % n,
                what] + (["SCALE = %s" % integrate.scale_text(scales[n])] if n in scales else []) + [
                "TYPE = %s" % ("ANGULAR" if angular(x) else "LINEAR"),
                "MAX_VELOCITY = %g" % MAX_VELOCITY,
                "MAX_ACCELERATION = %g" % MAX_ACCELERATION,
                "FERROR = %g" % FERROR,
                "MIN_FERROR = %g" % MIN_FERROR,
                "MIN_LIMIT = %g" % -TRAVEL,
                "MAX_LIMIT = %g" % TRAVEL,
                "HOME = 0",
                "HOME_OFFSET = 0",
                "HOME_SEARCH_VEL = 0",
                "HOME_LATCH_VEL = 0",
                "HOME_SEQUENCE = 0",
                ""]
    # what was made here, for the Joints card to tell guessed from changed (joint_status)
    out += ["[ECATSETUP]",
            "# what EtherCAT Setup put on each joint when it made this configuration:",
            "# drive and how (guessed in bus order, kept from the configuration, simulated),",
            "# scale and how (guessed, kept), the drive's bus position (it may be renamed);",
            "# LinuxCNC does not read this section",
            "TRY_CONFIG = 1"]
    positions = {sl.get("name"): sl.get("position") for sl in cfg.get("slaves") or []}
    for n, x in enumerate(letters):
        if n in simulated:
            out.append("JOINT_%d = - simulated - - -" % n)
        else:
            pos = positions.get(by_joint.get(n))
            out.append("JOINT_%d = %s %s %s %s %s" % (
                n, by_joint.get(n), "guessed" if in_bus_order else "kept",
                integrate.scale_text(scales[n]), "guessed" if n in guessed else "kept",
                "-" if pos is None else pos))
    # last, as Write puts it (iniconfig.section_text): long, and seldom changed by hand
    out += ["", "[ETHERCAT]"] + (
        # the configuration itself, or the file it is in
        iniconfig.lines(halwiring.without_wiring(integrate.without_scales(cfg)))
        if iniconfig.is_ini(yaml_name)
        else ["CONFIG = %s" % yaml_name])
    out.append("")
    return "\n".join(out)


def is_try(ini):
    """Whether ini is a configuration to try the bus in, made here."""
    try:
        return integrate.ini_get(integrate.read_ini(ini), "ECATSETUP", "TRY_CONFIG") == "1"
    except OSError:
        return False


def made(ini):
    """{joint: (drive or None, how, scale or None, how, bus position or None)} as the
    configuration was made (records without the position: None)."""
    out = {}
    try:
        e = integrate.read_ini(ini)
    except OSError:
        return out
    for k, v in ((k, integrate.ini_get(e, "ECATSETUP", k)) for k in
                 ("JOINT_%d" % n for n in range(len(LETTERS)))):
        t = str(v or "").split()
        if len(t) == 4:
            t.append("-")       # made before the position was recorded
        if len(t) != 5:
            continue
        try:
            scale = None if t[2] == "-" else float(t[2])
            pos = None if t[4] == "-" else int(t[4])
        except ValueError:
            continue
        out[int(k[len("JOINT_"):])] = (None if t[0] == "-" else t[0], t[1], scale, t[3], pos)
    return out


def joint_status(ini, cfg, joint):
    """What the Joints card says of a joint of a configuration to try: the
    drive and the scale as they were made (guessed, kept) or changed by
    the user since. Only what the program did is said; whether it is the
    right axis, the right way and the right distance it cannot see."""
    m = made(ini).get(joint)
    if m is None:
        return ""
    drive, how, scale, scale_how, pos = m
    now = {j.get("joint"): j for j in integrate.joints(cfg)}.get(joint)
    slave = now.get("slave") if now else None
    if pos is not None and slave is not None:
        # the same drive when it is at the same bus position, renamed or not
        at = {sl.get("name"): sl.get("position") for sl in cfg.get("slaves") or []}
        if at.get(slave) == pos:
            drive = slave
    if how == "simulated":
        d = tr("simulated when made") if slave is None else tr("drive chosen by you")
    elif slave == drive:
        d = tr("drive guessed (bus order)") if how == "guessed" else tr("drive as it was")
    else:
        d = tr("drive chosen by you") if slave else tr("drive taken off by you")
    if slave is None:
        return d
    v = float(now.get("scale") or 1.0)
    if scale is not None and slave == drive and abs(v - scale) <= 1e-9 * max(1.0, abs(scale)):
        sc = tr("scale guessed") if scale_how == "guessed" else tr("scale as it was")
    elif scale is not None and abs(v + scale) <= 1e-9 * max(1.0, abs(scale)):
        sc = tr("direction turned by you")
    else:
        sc = tr("scale set by you")
    return "%s · %s" % (d, sc)


def machine_hal(letters, simulated):
    out = ["# The machine without its drives, made by EtherCAT Setup: motion, the",
           "# e-stop and tool change looped back (no inputs). ecatsetup-load.hal",
           "# (before this file) loads ecat, ecatsetup.hal (after it) connects the drives.",
           "",
           "loadrt [KINS]KINEMATICS",
           "loadrt [EMCMOT]EMCMOT servo_period_nsec=[EMCMOT]SERVO_PERIOD num_joints=[KINS]JOINTS",
           "addf motion-command-handler servo-thread",
           "addf motion-controller servo-thread",
           "",
           "# the e-stop only in the program: AXIS's F1",
           "net estop-loop iocontrol.0.user-enable-out => iocontrol.0.emc-enable-in",
           "net tool-prep-loop iocontrol.0.tool-prepare => iocontrol.0.tool-prepared",
           "net tool-change-loop iocontrol.0.tool-change => iocontrol.0.tool-changed",
           ""]
    for n in simulated:
        out += ["# joint %d (%s) has no drive: simulated" % (n, letters[n]),
                "net j%d-sim joint.%d.motor-pos-cmd => joint.%d.motor-pos-fb" % (n, n, n), ""]
    return "\n".join(out)


def make(cfg, directory=None, period_ns=PERIOD_NS, yaml_name=None, ini_name=None):
    """The plan of a configuration to try the bus in, in directory (default:
    the first free ~/linuxcnc/configs/ecat-try[-n]), its INI file named
    ini_name (default ecat-try.ini; the window lets the user choose both).
    Nothing is written."""
    directory = directory or free_folder()
    ini_name = ini_name or NAME + ".ini"
    # the configuration in the INI file's [ETHERCAT] (branch ini-config)
    yaml_name = yaml_name or ini_name
    p = TryPlan(directory=directory, cfg={}, ini_name=ini_name)
    if cfg is None:
        p.errors.append(tr("there is no configuration: read the bus first"))
        return p
    p.cfg, p.guessed, p.in_bus_order = with_joints(cfg)
    lc = cfg.get("linuxcnc") or {}
    dropped = [k for k in lc if k != "joints" and lc[k]]
    if dropped:
        p.notes.append(tr("left out: linuxcnc.%s (connections to another machine's "
                          "configuration)") % ", linuxcnc.".join(sorted(dropped)))
    used = {j["joint"] for j in integrate.joints(p.cfg)}
    n = max(used) + 1 if used else 1
    if n > len(LETTERS):
        p.errors.append(tr("joint %d: a configuration to try has at most %d joints (%s)")
                        % (n - 1, len(LETTERS), LETTERS))
        return p
    p.letters = LETTERS[:n]
    p.simulated = [j for j in range(n) if j not in used]
    if os.path.exists(directory) and os.listdir(directory):
        p.errors.append(tr("%s is there already and is not empty: a configuration to try is "
                           "made in a new or empty folder only") % directory)
    p.errors += config.check(p.cfg)
    if not used:
        p.notes.append(tr("no drive runs in CSP: joint 0 (X) is simulated, the SubDevices' I/O can "
                          "be tried in AXIS and with halshow"))
    left = [d for d in integrate.drives(p.cfg)
            if d not in {j.get("slave") for j in integrate.joints(p.cfg)}]
    if left:
        p.notes.append(tr("not on a joint (more drives than %d): %s") % (len(LETTERS), ", ".join(left)))
    p.files = {
        ini_name: ini_text(p.cfg, p.letters, p.guessed, p.simulated, period_ns, yaml_name,
                                 p.in_bus_order),
        MACHINE_HAL: machine_hal(p.letters, p.simulated),
        TOOL_TABLE: "T1 P1 D0 ;the only tool, of no size\n",
    }
    return p


def write(p, yaml_name=None):
    """Write the plan: the template's files into the new folder, then the
    configuration and ecat's HAL files as Write into LinuxCNC writes them.
    Returns (INI file, [files written]). Raises ValueError on an error."""
    if p.errors:
        raise ValueError("\n".join(p.errors))
    os.makedirs(p.directory, exist_ok=True)
    written = []
    for name, text in p.files.items():
        path = os.path.join(p.directory, name)
        with open(path, "w") as f:
            f.write(text)
        written.append(path)
    ini = os.path.join(p.directory, p.ini_name)
    yaml_name = yaml_name or p.ini_name
    plan = integrate.plan(ini, p.cfg, yaml_name)
    if plan.errors:
        raise ValueError("\n".join(plan.errors))
    if not iniconfig.is_ini(yaml_name):
        yaml_path = os.path.join(p.directory, yaml_name)
        config.write(integrate.without_scales(p.cfg), yaml_path)
        written.append(yaml_path)
    # the template has what Write puts into the INI file: the plan writes only
    # ecat's two HAL files, and nothing is kept as .bak in the new folder
    written += [x for x in integrate.apply(plan) if x not in written]
    return ini, written
