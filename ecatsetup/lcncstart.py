"""Starting LinuxCNC from the window with the machine's INI file (a
configuration to try the bus in, or the machine's own): the window hands the bus over (the workbench stopped
first), starts `linuxcnc <ini>` with LinuxCNC's environment, and watches it
read only once ecat runs in the servo thread. LinuxCNC is stopped the usual way, by closing
its GUI; the window notices and the workbench can start again. No Qt here.

Nothing moves by starting it: the drives are enabled only when the machine
is switched on in its GUI (F2 in AXIS)."""

import os
import re
import subprocess
import time

from . import events, lcnc_env, masterstart, testmode
from .i18n import tr

# the start script's own files when it has no terminal (scripts/linuxcnc: stdout to
# PRINT_FILE, stderr to DEBUG_FILE, removed when LinuxCNC ends); held open here, they
# can be read to the end after that
SCRIPT_FILES = re.compile(r"^/tmp/linuxcnc\.(print|debug)\.[^/]+$")
# a line about EtherCAT: the component, the master, ecat's HAL files, the slaves
ECAT_LINE = re.compile(r"ecat|ethercat|\bec_|\blcec|\bslave\b|\bsubdevice\b|\bmaindevice\b|\bAL status\b", re.I)
ERROR_LINE = re.compile(r"\b(error|errors|fail|failed|fails|failure|cannot|can't|could not|"
                        r"not found|refused|timed out|timeout)\b", re.I)
# LinuxCNC's script names every HAL file it finds: not a message about EtherCAT
NOT_ECAT = re.compile(r"^Found file\b")
WARN_LINE = re.compile(r"\bwarn(ing)?s?\b", re.I)
SOURCE = "LinuxCNC"


def about_ecat(line):
    return bool(ECAT_LINE.search(line)) and not NOT_ECAT.match(line)


def fd_target(pid, fd):
    return os.readlink("/proc/%d/fd/%d" % (pid, fd))

LOG_NAME = "linuxcnc.log"


def log_path():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                        "ecatsetup", LOG_NAME)


def why_not(ini):
    """Why LinuxCNC cannot be started with ini now, or None."""
    if not ini or not os.path.exists(ini):
        return tr("there is no INI file")
    if masterstart.linuxcnc_running():
        return tr("LinuxCNC runs already")
    if testmode.hal_running():
        return tr("a HAL session runs already (the workbench, or halrun in another window)")
    return None


def command(ini):
    return [lcnc_env.program("linuxcnc"), os.path.abspath(ini)]


class Started:
    """A LinuxCNC this window started: its process and its log."""

    def __init__(self, ini, popen=subprocess.Popen, target=fd_target):
        self.ini = os.path.abspath(ini)
        self.log = log_path()
        os.makedirs(os.path.dirname(self.log), exist_ok=True)
        self.since = time.monotonic()
        self.target = target
        self.files = {}         # "print" / "debug": the start script's files, held open
        self.partial = {}       # the last line of each, not ended yet
        self.lines = []         # [(time, "print" | "debug", line)] as LinuxCNC wrote them
        with open(self.log, "w") as f:
            f.write("# %s\n" % " ".join(command(ini)))
            f.flush()
            # its own session: LinuxCNC goes on when the window is closed
            self.proc = popen(command(ini), cwd=os.path.dirname(self.ini), env=lcnc_env.env(),
                              stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                              start_new_session=True)

    def exited(self):
        """None while it runs, else its exit code (what LinuxCNC wrote is
        read to the end first, and kept in the log)."""
        code = self.proc.poll()
        if code is not None and self.files:
            self.read()
            self.keep()
        return code

    def capture(self):
        """Open the start script's two files once it has redirected to them (a
        moment after the start). Held open, they stay readable after the
        script removes them when LinuxCNC ends."""
        pid = getattr(self.proc, "pid", None)
        if pid is None or len(self.files) == 2:
            return
        for fd in (1, 2):
            try:
                path = self.target(pid, fd)
            except OSError:
                continue
            m = SCRIPT_FILES.match(path)
            if m and m.group(1) not in self.files:
                try:
                    self.files[m.group(1)] = open(path, errors="replace")
                except OSError:
                    pass

    def read(self):
        """The lines written since the last call: [(time, stream, line)]."""
        self.capture()
        new = []
        now = time.time()
        for name, f in self.files.items():
            try:
                text = self.partial.pop(name, "") + f.read()
            except (OSError, ValueError):
                continue
            parts = text.split("\n")
            if parts[-1]:
                self.partial[name] = parts[-1]
            new += [(now, name, x) for x in parts[:-1] if x.strip()]
        self.lines += new
        return new

    def keep(self):
        """Put what LinuxCNC wrote into the log (it is gone from /tmp then)."""
        for f in self.files.values():
            f.close()
        self.files = {}
        try:
            with open(self.log, "a") as f:
                for name in ("debug", "print"):
                    got = [x for _, n, x in self.lines if n == name]
                    if got:
                        f.write("# LinuxCNC's %s\n%s\n" % (
                            "messages (stderr)" if name == "debug" else "output (stdout)",
                            "\n".join(got)))
        except OSError:
            pass

    def ecat_lines(self):
        """What LinuxCNC said about EtherCAT (the component, the master,
        ecat's HAL files)."""
        return [x for _, _, x in self.lines if about_ecat(x)]

    def tail(self, lines=15):
        """What to show when LinuxCNC stopped with an error, or "": the lines
        about EtherCAT first, then its last messages. Without the start
        script's files (not caught) the log's own lines."""
        if self.lines:
            ecat = self.ecat_lines()[-20:]
            last = [x for _, n, x in self.lines if n == "debug"][-lines:] or \
                [x for _, _, x in self.lines][-lines:]
            out = ""
            if ecat:
                out += tr("About EtherCAT:") + "\n" + "\n".join(ecat) + "\n\n"
            rest = [x for x in last if x not in ecat]
            if rest:
                out += (tr("Its last messages:") + "\n" if ecat else "") + "\n".join(rest) + "\n"
            return out
        try:
            with open(self.log, errors="replace") as f:
                got = [x for x in f.readlines() if not x.startswith("# ")]
        except OSError:
            return ""
        return "".join(got[-lines:])


def texts(lines, first_index=0):
    """The errors and warnings about EtherCAT among LinuxCNC's lines, as the
    event log's messages (events.Text, source LinuxCNC)."""
    out = []
    for when, _name, line in lines:
        if not about_ecat(line):
            continue
        level = 3 if ERROR_LINE.search(line) else 4 if WARN_LINE.search(line) else None
        if level is not None:
            out.append(events.Text(first_index + len(out), when, level, line.strip(), SOURCE))
    return out


def ecat_loaded():
    """Whether LinuxCNC is far enough to watch: ecat.read-all has run in the
    servo thread. ecat is loaded first of all, and the rest of the HAL files are
    read after it; halcmd calls from the window meanwhile delay HAL's start, and
    task's first command to motion then times out ("USRMOT: ERROR: command 33
    timeout", [EMCMOT]COMM_TIMEOUT). The threads run only after the last file."""
    if not testmode.hal_running():
        return False
    try:
        # a pin in 2.10, a parameter in 2.9: getp reads both; 0 until the function ran
        out = testmode.halcmd("-s", "getp", "ecat.read-all.tmax", check=False)
    except OSError:
        return False
    try:
        return float(out.split()[0]) > 0
    except (IndexError, ValueError):
        return False
