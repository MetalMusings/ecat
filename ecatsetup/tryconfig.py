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

from . import config, integrate

NAME = "ecat-try"
MACHINE_HAL = "machine.hal"
TOOL_TABLE = "tool.tbl"
LETTERS = "XYZABCUVW"          # trivkins' coordinates, one joint each
PERIOD_NS = 1000000            # works with every drive tried; shorter from the Timing tab

# the guess of a joint's scale, as the Joints card's Calculate... starts:
# 10000 counts per motor revolution, 5 mm per revolution (360 degrees for A, B, C)
COUNTS_PER_REV = 10000
LEAD_MM = 5.0
LEAD_DEG = 360.0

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
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)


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
    return integrate.scale_from(COUNTS_PER_REV, LEAD_DEG if angular(letter) else LEAD_MM)


def with_joints(cfg):
    """(a copy of cfg with its joints, the joints whose scale was guessed).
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
        return out, guessed
    names = list(integrate.drives(out))[:len(LETTERS)]
    for n, name in enumerate(names):
        integrate.set_joint(out, n, name, guess_scale(LETTERS[n]))
    return out, list(range(len(names)))


def ini_text(cfg, letters, guessed, simulated, period_ns=PERIOD_NS, yaml_name="ethercat.yaml"):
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
        "COMM_TIMEOUT = 1.0",
        "SERVO_PERIOD = %d" % period_ns,
        "",
        "[EMCIO]",
        "EMCIO = io",
        "CYCLE_TIME = 0.100",
        "TOOL_TABLE = %s" % TOOL_TABLE,
        "",
        "[ETHERCAT]",
        "CONFIG = %s" % yaml_name,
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
        elif n in guessed:
            what = ("# %s. SCALE is a guess: %d counts per motor revolution, %g %s per "
                    "revolution" % (by_joint.get(n), COUNTS_PER_REV,
                                    LEAD_DEG if angular(x) else LEAD_MM,
                                    "degrees" if angular(x) else "mm"))
        else:
            what = "# %s" % by_joint.get(n)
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
    return "\n".join(out)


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


def make(cfg, directory=None, period_ns=PERIOD_NS, yaml_name="ethercat.yaml"):
    """The plan of a configuration to try the bus in, in directory (default:
    the first free ~/linuxcnc/configs/ecat-try[-n]). Nothing is written."""
    directory = directory or free_folder()
    p = TryPlan(directory=directory, cfg={})
    if cfg is None:
        p.errors.append("there is no configuration: read the bus first")
        return p
    p.cfg, p.guessed = with_joints(cfg)
    lc = cfg.get("linuxcnc") or {}
    dropped = [k for k in lc if k != "joints" and lc[k]]
    if dropped:
        p.notes.append("left out: linuxcnc.%s (connections to another machine's "
                       "configuration)" % ", linuxcnc.".join(sorted(dropped)))
    used = {j["joint"] for j in integrate.joints(p.cfg)}
    n = max(used) + 1 if used else 1
    if n > len(LETTERS):
        p.errors.append("joint %d: a configuration to try has at most %d joints (%s)"
                        % (n - 1, len(LETTERS), LETTERS))
        return p
    p.letters = LETTERS[:n]
    p.simulated = [j for j in range(n) if j not in used]
    if os.path.exists(directory) and os.listdir(directory):
        p.errors.append("%s is there already and is not empty: a configuration to try is "
                        "made in a new folder only" % directory)
    p.errors += config.check(p.cfg)
    if not used:
        p.notes.append("no drive runs in CSP: joint 0 (X) is simulated, the slaves' I/O can "
                       "be tried in AXIS and with halshow")
    left = [d for d in integrate.drives(p.cfg)
            if d not in {j.get("slave") for j in integrate.joints(p.cfg)}]
    if left:
        p.notes.append("not on a joint (more drives than %d): %s" % (len(LETTERS), ", ".join(left)))
    p.files = {
        NAME + ".ini": ini_text(p.cfg, p.letters, p.guessed, p.simulated, period_ns, yaml_name),
        MACHINE_HAL: machine_hal(p.letters, p.simulated),
        TOOL_TABLE: "T1 P1 D0 ;the only tool, of no size\n",
    }
    return p


def write(p, yaml_name="ethercat.yaml"):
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
    ini = os.path.join(p.directory, NAME + ".ini")
    plan = integrate.plan(ini, p.cfg, yaml_name)
    if plan.errors:
        raise ValueError("\n".join(plan.errors))
    yaml_path = os.path.join(p.directory, yaml_name)
    config.write(integrate.without_scales(p.cfg), yaml_path)
    written.append(yaml_path)
    # the template has what Write puts into the INI file: the plan writes only
    # ecat's two HAL files, and nothing is kept as .bak in the new folder
    written += [x for x in integrate.apply(plan) if x not in written]
    return ini, written
