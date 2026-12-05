"""The fastest suitable servo period, measured beside a running LinuxCNC.

A frame is lost when it comes back after the next cycle's read: when the
time the servo thread sends it (ecat's send-offset, from the nominal start
of the cycle) plus its round trip is more than the period. Where SYNC0 sits
does not change that. The send time grows when LinuxCNC has work (a program
running: motion's planner) and when the computer's memory is busy (a browser,
the screen): an isolated CPU still shares the caches and the memory
controller (docs/development.md "A late frame").

So the measurement runs beside the user's own LinuxCNC, best with a program
running and the tool off, and adds load in steps: none, memory (stress-ng's
stream stressor on the CPUs that are not isolated), memory and graphics
(glxgears full screen). Per step it takes ecat's send-offset-max (reset to 0
at the start of the step: the pin is made for it), the cycles with a wrong
working counter and how much of the time the machine moved. The need is the
latest send time of all steps plus the round trip; the answer is the
shortest recommended period, the need with a quarter of the period free
(e.g. 211 us). The user chooses the period and puts it into the INI.

A guard stops a step's load at once when the margin left gets small or a
cycle is lost, so that the load does not stop a machine that moves.
"""

import math
import os
import shutil
import subprocess
import time

from . import rtcheck

FREE_SHARE = 0.25        # the share of the period left free over the need
GUARD_US = 10.0          # a step's load is stopped when less than this is left
RTT_ASSUMED_US = 40.0    # the round trip when the master cannot measure it
POLL_S = 0.5
STEPS = ("rest", "memory", "graphics")
STEP_TEXT = {"rest": "no added load", "memory": "memory load (stress-ng stream)",
             "graphics": "memory and graphics load (stress-ng stream, glxgears)"}


def shortest(need_us):
    """The shortest recommended servo period for a need: the need plus a
    quarter of the period free (the memory's delays can be longer than in a
    test), in whole microseconds, rounded up."""
    return int(math.ceil(need_us / (1.0 - FREE_SHARE) - 1e-9))


def masters(pins_text):
    """The ecat masters that give send-offset-max (a parameter; DC with the
    PLL), from halcmd's show param (or pin) text: ["0", ...]."""
    out = []
    for line in (pins_text or "").splitlines():
        f = line.split()
        if len(f) >= 5 and f[4].startswith("ecat.") and f[4].endswith(".send-offset-max"):
            out.append(f[4].split(".")[1])
    return sorted(set(out))


def free_cpus(root="/sys/devices/system/cpu"):
    """The online CPUs that are not isolated (for the load)."""
    def read(name):
        try:
            with open(os.path.join(root, name)) as f:
                return rtcheck.cpu_list(f.read().strip())
        except OSError:
            return []
    online = read("online")
    iso = set(read("isolated"))
    return [c for c in online if c not in iso] or online


class Step:
    def __init__(self, name):
        self.name = name
        self.seconds = 0.0
        self.send_max_us = None      # latest send time, us from the nominal cycle start
        self.misses = 0              # cycles with a wrong working counter
        self.moving = 0.0            # share of the time the machine moved
        self.stopped = None          # why the guard stopped the load
        self.skipped = None          # why the step was not run

    def to_json(self):
        return dict(self.__dict__)

    @classmethod
    def from_json(cls, d):
        s = cls(d["name"])
        s.__dict__.update(d)
        return s


class PeriodRun:
    def __init__(self, period_us):
        self.period_us = period_us
        self.steps = []
        self.rtt = None              # rtcheck.roundtrip_stop(), or {"error": ...}
        self.notes = []
        self.started = time.time()

    def rtt_us(self):
        """The round trip to the computer, the longest of the run (a lost
        cycle every few minutes is one in millions: a percentile misses it),
        and whether it was measured."""
        if self.rtt and not self.rtt.get("error"):
            st = (rtcheck.roundtrip_summary(self.rtt) or {}).get("computer")
            if st and st.get("frames"):
                v = st.get("max_us")
                if v:
                    return float(v), True
        return RTT_ASSUMED_US, False

    def worst(self):
        done = [s for s in self.steps if s.send_max_us is not None]
        return max(done, key=lambda s: s.send_max_us) if done else None

    def need_us(self):
        w = self.worst()
        return None if w is None else w.send_max_us + self.rtt_us()[0]

    def proposal(self):
        need = self.need_us()
        return None if need is None else shortest(need)

    def moving(self):
        done = [s for s in self.steps if s.seconds]
        return sum(s.moving * s.seconds for s in done) / sum(s.seconds for s in done) if done else 0.0

    def text(self):
        need = self.need_us()
        if need is None:
            return "Nothing measured."
        rtt, measured = self.rtt_us()
        w = self.worst()
        p = self.proposal()
        out = ["Fastest suitable servo period: %d us (what is needed, %.0f us, and %d %% of the period free). "
               "Set [EMCMOT]SERVO_PERIOD yourself, to this or longer." % (p, need, round(100 * FREE_SHARE))]
        out.append("Need: %.0f us (frames sent up to %.0f us into the cycle with %s, round trip %.0f us%s)" % (
            need, w.send_max_us, STEP_TEXT[w.name], rtt,
            ", the longest" if measured else ", assumed: the master could not measure it"))
        out.append("Now %.0f us: %s" % (self.period_us, "long enough (%.0f %% free)" % (
            100 * (self.period_us - need) / self.period_us) if self.period_us >= p else
            "too short (the need is %.0f us; with %d %% free, %d us)" % (need, round(100 * FREE_SHARE), p)))
        for s in self.steps:
            if s.skipped:
                out.append("  %s: not measured: %s" % (STEP_TEXT[s.name], s.skipped))
                continue
            out.append("  %s, %.0f s: sent at most %s us, %s, the machine moving %.0f %% of the time%s" % (
                STEP_TEXT[s.name], s.seconds, "%.0f" % s.send_max_us if s.send_max_us is not None else "-",
                "%d lost cycles" % s.misses if s.misses else "no lost cycle", 100 * s.moving,
                "; the load was stopped early: %s" % s.stopped if s.stopped else ""))
        if self.moving() < 0.5:
            out.append("Measured mostly standing still: LinuxCNC's planner had little to do, so the need is "
                       "too low. Measure again with a program running (tool off).")
        for n in self.notes:
            out.append("Note: " + n)
        return "\n".join(out)

    def to_json(self):
        return {"period_us": self.period_us, "steps": [s.to_json() for s in self.steps], "rtt": self.rtt,
                "notes": self.notes, "started": self.started, "proposal": self.proposal(),
                "need_us": self.need_us()}

    @classmethod
    def from_json(cls, d):
        r = cls(d["period_us"])
        r.steps = [Step.from_json(s) for s in d.get("steps", [])]
        r.rtt, r.notes, r.started = d.get("rtt"), d.get("notes", []), d.get("started")
        return r


def save_dir():
    return os.path.join(os.path.dirname(rtcheck.state_dir()), "period-runs")


def save(run, d=None):
    """Keep a run: <time>.json and the same as text beside it; the json's path."""
    import json
    d = d or save_dir()
    os.makedirs(d, exist_ok=True)
    base = os.path.join(d, time.strftime("%Y-%m-%d_%H%M%S", time.localtime(run.started)))
    with open(base + ".json", "w") as f:
        json.dump(run.to_json(), f, indent=1)
    with open(base + ".txt", "w") as f:
        f.write(run.text() + "\n")
    return base + ".json"


class Hal:
    """What the measurement reads and sets in the running HAL (halcmd)."""

    def __init__(self, run=None):
        self.run = run

    def text(self, *args):
        return rtcheck.halcmd(*args, check=False, run=self.run) or ""

    def get(self, pin):
        v = self.text("-s", "getp", pin).strip()
        try:
            return float(int(v, 0)) if v.lstrip("-").startswith("0x") or v.lstrip("-").isdigit() else float(v)
        except ValueError:
            if v.upper() in ("TRUE", "FALSE"):
                return 1.0 if v.upper() == "TRUE" else 0.0
            return None

    def set(self, pin, value):
        self.text("-s", "setp", pin, value)


def start_load(step, seconds, cpus):
    """The load of a step, or (None, why not)."""
    if step == "rest":
        return [], None
    if shutil.which("stress-ng") is None:
        return None, "stress-ng is not installed (sudo apt install stress-ng)"
    procs = [subprocess.Popen(["stress-ng", "--stream", str(len(cpus)), "--taskset", rtcheck.list_text(cpus),
                               "--timeout", "%ds" % (int(seconds) + 30)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    if step == "graphics":
        if shutil.which("glxgears") is None or not os.environ.get("DISPLAY"):
            stop_load(procs)
            return None, "glxgears or a screen is missing (package mesa-utils)"
        procs.append(subprocess.Popen(["taskset", "-c", rtcheck.list_text(cpus), "glxgears", "-fullscreen"],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    return procs, None


def stop_load(procs):
    for p in procs or []:
        rtcheck.stop_load(p)


def measure(seconds=60, progress=print, cancel=None, steps=STEPS, hal=None, load=start_load, roundtrip=True,
            clock=time.monotonic, wait=None):
    """Measure each step for `seconds` beside the running HAL: a PeriodRun."""
    hal = hal or Hal()
    if not rtcheck.hal_running(hal.run):
        raise rtcheck.RtError("LinuxCNC is not running: start it, best with a program running (tool off)")
    period_ns = rtcheck.ecat_period(rtcheck.parse_threads(hal.text("show", "thread")))
    ms = masters(hal.text("show", "param", "ecat."))
    if not period_ns or not ms:
        raise rtcheck.RtError("ecat with distributed clocks is not running in this HAL: the send time "
                              "(ecat.N.send-offset-max) is not there")
    run = PeriodRun(period_ns / 1000.0)
    cpus = free_cpus()
    rt_on = False
    if roundtrip:
        try:
            rtcheck.roundtrip_start()
            rt_on = True
        except rtcheck.RoundtripError as e:
            run.rtt = {"error": str(e)}
    if wait is None:
        wait = cancel.wait if cancel is not None else time.sleep

    def bad():
        vals = [hal.get("ecat.%s.wc-bad-cycles" % m) for m in ms]
        return sum(int(v) for v in vals if v is not None)

    def send_max():
        vals = [hal.get("ecat.%s.send-offset-max" % m) for m in ms]
        vals = [v for v in vals if v is not None]
        return max(vals) / 1000.0 if vals else None

    try:
        for name in steps:
            if cancel is not None and cancel.is_set():
                break
            st = Step(name)
            run.steps.append(st)
            procs, why = load(name, seconds, cpus)
            if procs is None:
                st.skipped = why
                continue
            for m in ms:
                hal.set("ecat.%s.send-offset-max" % m, 0)
            bad0 = bad()
            t0 = clock()
            samples = moving = 0
            try:
                while clock() - t0 < seconds:
                    if wait(POLL_S) is True:
                        break
                    smax, misses = send_max(), bad() - bad0
                    v = hal.get("motion.current-vel")
                    samples += 1
                    moving += 1 if v and abs(v) > 1e-9 else 0
                    if smax is not None:
                        st.send_max_us = smax
                    st.misses = misses
                    if procs and st.stopped is None:
                        left = run.period_us - ((smax or 0) + RTT_ASSUMED_US)
                        if misses:
                            st.stopped = "a cycle was lost"
                        elif left < GUARD_US:
                            st.stopped = "only %.0f us left" % left
                        if st.stopped:
                            stop_load(procs)
                            procs = []
                    progress("%s: %.0f of %d s, sent at most %s us, %d lost cycles" % (
                        STEP_TEXT[name], min(clock() - t0, seconds), seconds,
                        "%.0f" % smax if smax is not None else "-", misses))
            finally:
                stop_load(procs)
            st.seconds = min(clock() - t0, seconds)
            st.moving = moving / samples if samples else 0.0
    finally:
        if rt_on:
            try:
                run.rtt = rtcheck.roundtrip_stop(period_ns)
            except rtcheck.RoundtripError as e:
                run.rtt = {"error": str(e)}
    if cancel is not None and cancel.is_set():
        run.notes.append("stopped before the end")
    return run
