"""Starting LinuxCNC from the window with the machine's INI file (a
configuration to try the bus in, or the machine's own): the window hands the bus over (the workbench stopped
first), starts `linuxcnc <ini>` with LinuxCNC's environment, and watches it
read only once ecat is loaded. LinuxCNC is stopped the usual way, by closing
its GUI; the window notices and the workbench can start again. No Qt here.

Nothing moves by starting it: the drives are enabled only when the machine
is switched on in its GUI (F2 in AXIS)."""

import os
import subprocess
import time

from . import lcnc_env, masterstart, testmode

LOG_NAME = "linuxcnc.log"


def log_path():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                        "ecatsetup", LOG_NAME)


def why_not(ini):
    """Why LinuxCNC cannot be started with ini now, or None."""
    if not ini or not os.path.exists(ini):
        return "there is no INI file"
    if masterstart.linuxcnc_running():
        return "LinuxCNC runs already"
    if testmode.hal_running():
        return "a HAL session runs already (the workbench, or halrun in another window)"
    return None


def command(ini):
    return [lcnc_env.program("linuxcnc"), os.path.abspath(ini)]


class Started:
    """A LinuxCNC this window started: its process and its log."""

    def __init__(self, ini, popen=subprocess.Popen):
        self.ini = os.path.abspath(ini)
        self.log = log_path()
        os.makedirs(os.path.dirname(self.log), exist_ok=True)
        self.since = time.monotonic()
        with open(self.log, "w") as f:
            f.write("# %s\n" % " ".join(command(ini)))
            f.flush()
            # its own session: LinuxCNC goes on when the window is closed
            self.proc = popen(command(ini), cwd=os.path.dirname(self.ini), env=lcnc_env.env(),
                              stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                              start_new_session=True)

    def exited(self):
        """None while it runs, else its exit code."""
        return self.proc.poll()

    def tail(self, lines=15):
        """The last lines LinuxCNC wrote here, or "". Without a terminal its
        start script sends its own messages to temporary files instead,
        shows them in a window of its own when it fails, and removes them:
        often only the command line is here."""
        try:
            with open(self.log, errors="replace") as f:
                got = [x for x in f.readlines() if not x.startswith("# ")]
        except OSError:
            return ""
        return "".join(got[-lines:])


def ecat_loaded():
    """Whether a running HAL has the ecat component (LinuxCNC far enough to watch)."""
    if not testmode.hal_running():
        return False
    try:
        out = testmode.halcmd("-s", "show", "pin", "ecat.0.all-op", check=False)
    except OSError:
        return False
    return "ecat.0.all-op" in out
