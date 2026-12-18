"""Handing a drive to an external tuning program, and taking the bus back.

Some drives have a tuning program of their own, made for them (DJR A6
Autotune for the StepperOnline A6-EC). Such a program is its own EtherCAT
master: it needs the network card, so nothing else may run the bus while it
does. The Response card offers it for a drive it knows:

1. the workbench is stopped (the window does that first), so that neither
   halrun nor the idle master holds the card;
2. the program is started (`<command> serve`, its own window) and given the
   drive's axis (`PUT /api/setup`): slave position, scale, velocity,
   acceleration, travel and cycle, from the workbench and the INI file;
3. the user tunes in the program and closes it; the program keeps the
   result in the drive (the A6 stores every SDO write in its EEPROM);
4. the idle master is started again, and the workbench can measure the
   drive once more.

ethercat.yaml settings of the objects the program tunes are named: ecat
writes them at every start, over the tuned values.

Nothing of the program is changed or imported: it is run as installed.
"""

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request

from . import config, testmode
from .i18n import tr

PORT = 8765
HOST = "127.0.0.1"
START_TIMEOUT = 30.0     # s for the program's web server to answer


class Tuner:
    def __init__(self, name, command, url, match, writes, venvs=()):
        self.name = name
        self.command = command      # the program's command
        self.url = url              # where to get it
        self.match = match          # [(vendor, product)] of the drives it tunes
        self.writes = writes        # [(index, subindexes or None for all)] it tunes
        self.venvs = venvs          # other places it is often installed (a venv's bin)

    def tunes(self, index, subindex):
        return any(index == i and (subs is None or subindex in subs) for i, subs in self.writes)


TUNERS = [
    Tuner("DJR A6 Autotune", "djr_a6_autotune", "https://github.com/jayem1427/djr_a6_autotune",
          [(0x00400000, 0x00000715)],
          # stiffness mode, level and inertia ratio (C00.04-06); the gain group C01
          [(0x2000, (5, 6, 7)), (0x2001, None)],
          # its docs/PERMISSIONS.md: a venv of its own, with a copied interpreter
          ("~/djr_a6_autotune-venv/bin", "~/src/djr_a6_autotune-venv/bin")),
]


def _int(text):
    try:
        return int(str(text), 0)
    except (TypeError, ValueError):
        return None


def tuner_for(slave):
    """The Tuner that knows this slave (by its identity), or None."""
    ident = (slave or {}).get("identity") or {}
    key = (_int(ident.get("vendor")), _int(ident.get("product")))
    return next((t for t in TUNERS if key in t.match), None)


def find_program(tuner, which=shutil.which):
    """The program's path, or None when it is not installed."""
    path = which(tuner.command)
    if path:
        return path
    for d in tuner.venvs:
        p = os.path.join(os.path.expanduser(d), tuner.command)
        if os.access(p, os.X_OK):
            return p
    return None


def axis_name(cfg, slave_name, ini):
    """The name the program shows: LinuxCNC's joint (J0) when the drive is
    one, else the drive's own name."""
    if ini and ini.get("joint") is not None:
        return "J%d" % ini["joint"]
    return slave_name


def setup(cfg, slave, settings, ini=None, period=None, axis=0):
    """The program's MachineSetup (its JSON) for this one drive. settings are
    the drive test's (scale in counts per mm, max-velocity, max-acceleration,
    travel, following-error); ini the joint's values (response.ini_values),
    which win over the drive test's where given."""
    ini = ini or {}
    names = config.axes(slave)
    name = names[axis] if axis < len(names) else slave.get("name")
    master = (cfg or {}).get("master") or {}
    scale = abs(float(settings["scale"]))
    vmax = float(ini.get("MAX_VELOCITY") or settings["max-velocity"])
    amax = float(ini.get("MAX_ACCELERATION") or settings["max-acceleration"])
    travel = abs(float(settings["travel"]))
    ferror = float(ini.get("FERROR") or settings["following-error"])
    return {
        "name": "ecat: %s" % name,
        "interface": str(master.get("interface") or ""),
        "cycle_us": int(round((period or 1000000) / 1000.0)),
        "axes": [{
            "name": axis_name(cfg, name, ini),
            "slave": int(slave["position"]),
            "unit": "mm",
            "counts_per_unit": scale,
            "direction": -1 if float(settings["scale"]) < 0 else 1,
            "travel_neg": travel, "travel_pos": travel,
            "max_vel": abs(vmax), "max_accel": abs(amax),
            # the program's own default jerk, at least the acceleration in 25 ms
            "max_jerk": max(50000.0, abs(amax) * 40.0),
            "ferr_trip": abs(ferror),
        }],
        "source": "manual",
    }


def conflicts(slave, tuner):
    """ethercat.yaml settings of this slave the program tunes, as text: ecat
    writes them at every start, over what the program stored in the drive."""
    out = []
    for st in (slave or {}).get("settings") or []:
        try:
            index, sub = config.parse_obj(st.get("object"))
        except (TypeError, ValueError):
            continue
        if tuner.tunes(index, sub):
            value = st.get("value")
            if value is None and (st.get("param") or st.get("hal-value")):
                value = tr("a HAL parameter")
            out.append("%s = %s" % (st.get("object"), value))
    return out


class Handover:
    """One session of the program: start it, give it the drive, wait until it
    is closed. The window has stopped the workbench first; the idle master
    is started again by the caller after `ended`."""

    def __init__(self, tuner, program, machine, clock=time.monotonic,
                 popen=subprocess.Popen, urlopen=urllib.request.urlopen,
                 hal_running=testmode.hal_running, master_running=None):
        self.tuner, self.program, self.machine = tuner, program, machine
        self.clock, self.popen, self.urlopen = clock, popen, urlopen
        self.hal_running = hal_running
        self.master_running = master_running or _master_running
        self.proc = None
        self.state = "idle"     # idle, starting, running, ended, failed
        self.error = None
        self.warnings = []
        self.since = 0.0

    def start(self):
        if self.hal_running():
            raise testmode.TestError(tr("A HAL session (LinuxCNC or the workbench) runs: it holds the "
                                        "network card. Stop it first."))
        if self.master_running():
            raise testmode.TestError(tr("The idle MainDevice runs: %s needs the network card for "
                                        "itself. Stop it first (sudo ethercat-uspace stop).") % self.tuner.name)
        self.proc = self.popen([self.program, "serve", "--host", HOST, "--port", str(PORT)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True)
        self.state, self.since = "starting", self.clock()

    def _request(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request("http://%s:%d%s" % (HOST, PORT, path), data=data,
                                     method=method, headers={"Content-Type": "application/json"})
        with self.urlopen(req, timeout=2) as r:
            return json.loads(r.read().decode() or "null")

    def step(self):
        """Advance; returns the state."""
        if self.state in ("starting", "running") and self.proc.poll() is not None:
            if self.state == "starting":
                return self._fail(tr("%s ended before it was ready (exit %s)")
                                  % (self.tuner.name, self.proc.returncode))
            self.state = "ended"
            return self.state
        if self.state == "starting":
            try:
                self._request("GET", "/api/status")
            except (urllib.error.URLError, OSError, ValueError):
                if self.clock() - self.since > START_TIMEOUT:
                    self.stop()
                    return self._fail(tr("%s did not answer on port %d") % (self.tuner.name, PORT))
                return self.state
            try:
                answer = self._request("PUT", "/api/setup", self.machine)
            except urllib.error.HTTPError as e:
                self.stop()
                return self._fail(tr("%s refused the drive's setup: %s")
                                  % (self.tuner.name, _http_text(e)))
            except (urllib.error.URLError, OSError, ValueError) as e:
                self.stop()
                return self._fail(tr("%s: the setup was not taken: %s") % (self.tuner.name, e))
            self.warnings = list((answer or {}).get("warnings") or [])
            self.state = "running"
        return self.state

    def _fail(self, why):
        self.state, self.error = "failed", why
        return self.state

    def busy(self):
        """Why the program should not be ended now (an axis armed or enabled,
        a tuning running), or None. Asked before close()."""
        try:
            st = self._request("GET", "/api/status") or {}
        except (urllib.error.URLError, OSError, ValueError):
            return None         # not answering: nothing it does can be spoiled
        if (st.get("tune") or {}).get("running"):
            return tr("%s is tuning") % self.tuner.name
        moving = [a.get("name") for a in st.get("axes") or [] if a.get("armed") or a.get("enabled")]
        if moving:
            return tr("%s has %s armed") % (self.tuner.name, ", ".join(str(n) for n in moving))
        return None

    def close(self):
        """Give the bus back: the program leaves the bus, then it is ended.
        Without its own window (no pywebview) its page is in the browser, and
        closing the page leaves the program running; this ends it."""
        if self.proc is None or self.proc.poll() is not None:
            return
        try:
            self._request("POST", "/api/disconnect", {})
        except (urllib.error.URLError, OSError, ValueError):
            pass
        self.stop()

    def stop(self):
        """End the program (the window closes while it runs)."""
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(2)


def _http_text(e):
    try:
        return (json.loads(e.read().decode()) or {}).get("error") or str(e)
    except (ValueError, OSError, AttributeError):
        return str(e)


def _master_running():
    from . import tool
    try:
        return tool.master_mac() is not None
    except tool.ToolError:
        return False
