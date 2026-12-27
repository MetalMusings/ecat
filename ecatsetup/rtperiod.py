"""The servo period for this computer: measured beside a running LinuxCNC.

A frame is lost when it comes back after the next cycle's read: when the
time the servo thread sends it (ecat's send-offset, from the nominal start
of the cycle) plus its round trip is more than the period. Where SYNC0 sits
does not change that. The send time grows when LinuxCNC has work (a program
running: motion's planner) and when the computer's memory is busy (a browser,
the screen): an isolated CPU still shares the caches and the memory
controller (docs/design.md "A late frame").

So the measurement runs beside the user's own LinuxCNC, best with a program
running, and adds load in steps: none, memory (stress-ng's
stream stressor on the CPUs that are not isolated), memory and graphics
(glxgears full screen). Per step it takes ecat's send-offset-max (reset to 0
at the start of the step: the pin is made for it), the cycles with a wrong
working counter and how much of the time the machine moved.

The verdict is the lost cycles at the period LinuxCNC runs now, per step
(2026-12-05, the user's word: the sum of the latest send time and the longest
round trip, with a quarter free, was too harsh; at 125 us it asked for
214 us with no added load, where no cycle was lost in three minutes). The
period suits when no cycle is lost with no added load: for a computer that
only runs LinuxCNC while the machine works. The load steps say what other
programs would do; where cycles are lost, and to try a shorter period, the
need with a quarter free gives an estimate to measure again at. The user
chooses the period and puts it into the INI.

A guard stops a step's load at the first lost cycle (a single one is held:
the single-miss rule), so that the load does not stop a machine that moves.
"""

import math
import os
import shutil
import subprocess
import time

from . import i18n, rtcheck
from .i18n import tr, N_

FREE_SHARE = 0.25        # the share of the period left free over the need
RTT_ASSUMED_US = 40.0    # the round trip when the master cannot measure it
POLL_S = 0.5
STEPS = ("rest", "memory", "graphics")
# shown with tr() (the window's tooltips: gui.TimingPage.show_period_run)
STEP_TEXT = {"rest": N_("no added load"), "memory": N_("memory load (stress-ng stream)"),
             "graphics": N_("memory and graphics load (stress-ng stream, glxgears)")}
STEP_SHORT = {"rest": N_("None"), "memory": N_("Memory"), "graphics": N_("Memory + graphics")}
TABLE_HEAD = (N_("Load"), N_("Lost cycles"), N_("Max send time"), N_("Motion"), N_("Est. cycle need"),
              N_("Min. period (25 % margin)"))
MOVING_ENOUGH = 0.5      # a step measured with the machine moving less is weak


def shortest(need_us):
    """An estimate of the shortest servo period for a need (the latest send
    time plus the longest round trip): the need plus a quarter of the period
    free, in whole microseconds, rounded up. Only an estimate, to measure
    again at: the two longest seldom come in the same cycle."""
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
        self.cut = False             # stopped before its time (Stop)

    def verdict(self):
        """"skipped", "lost" (cycles were lost), "unfinished" or "holds"."""
        if self.skipped:
            return "skipped"
        if self.misses:
            return "lost"
        if self.cut or self.stopped or not self.seconds:
            return "unfinished"         # the load stopped early (before 2026-12-05 also with no loss)
        return "holds"

    def to_json(self):
        return dict(self.__dict__)

    @classmethod
    def from_json(cls, d):
        s = cls(d["name"])
        d = {k: v for k, v in d.items() if k in s.__dict__}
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

    def step(self, name):
        return next((s for s in self.steps if s.name == name), None)

    def need_us(self, step=None):
        """The latest send time (of a step, or of all) plus the longest round trip."""
        done = [s for s in ([step] if step else self.steps) if s is not None and s.send_max_us is not None]
        if not done:
            return None
        return max(s.send_max_us for s in done) + self.rtt_us()[0]

    def suits(self):
        """True when no cycle was lost with no added load, False when one was,
        None when that step did not run to its end."""
        v = self.step("rest").verdict() if self.step("rest") else None
        return {"holds": True, "lost": False}.get(v)

    def estimate(self, step=None):
        need = self.need_us(step)
        return None if need is None else shortest(need)

    def moving(self):
        done = [s for s in self.steps if s.seconds]
        return sum(s.moving * s.seconds for s in done) / sum(s.seconds for s in done) if done else 0.0

    def verdict_lines(self):
        """What the run says, in sentences (without the table of the steps)."""
        p = self.period_us
        out = []
        suits = self.suits()
        if suits:
            out.append(tr("%.0f \u00b5s: no lost cycles without added load.") % p)
        elif suits is False:
            out.append(tr("%.0f \u00b5s: cycles lost without added load. Estimated minimum: %d \u00b5s; verify by "
                          "measuring at that period.") % (p, self.estimate(self.step("rest"))))
        else:
            out.append(tr("Not decided: the step with no added load did not run to its end."))
        loaded = [s for s in self.steps if s.name != "rest" and s.verdict() in ("holds", "lost")]
        lost = [s for s in loaded if s.verdict() == "lost"]
        if lost:
            worst = max(lost, key=lambda s: s.send_max_us or 0)
            out.append(tr("With %s: cycles lost at %.0f \u00b5s. With such programs running beside the machine "
                          "(browser, video): estimated minimum %d \u00b5s; verify by measuring at that period.")
                       % (tr(STEP_TEXT[worst.name]), p, self.estimate(worst)))
        elif loaded and suits:
            if len(loaded) == 1:
                out.append(tr("No lost cycles with %s either.") % tr(STEP_TEXT[loaded[0].name]))
            else:
                out.append(tr("No lost cycles with %s or with %s either.") % (
                    tr(STEP_TEXT[loaded[0].name]), tr(STEP_TEXT[loaded[1].name])))
        if suits:
            e = self.estimate(self.step("rest"))
            if e is not None and e < p:
                out.append(tr("Estimated minimum: %d \u00b5s; verify by measuring at that period.") % e)
        out.append(tr("Set in [EMCMOT]SERVO_PERIOD (INI file)."))
        return out

    def rows(self):
        """One row per step: {"name", "load", "lost", "verdict", "send_us", "moving_pct", "need_us",
        "estimate_us", "note"}; the numbers None where not measured."""
        out = []
        for s in self.steps:
            v = s.verdict()
            row = {"name": s.name, "load": tr(STEP_SHORT[s.name]), "verdict": v, "send_us": s.send_max_us,
                   "moving_pct": round(100 * s.moving) if s.seconds else None,
                   "need_us": self.need_us(s) if v != "skipped" else None,
                   "estimate_us": self.estimate(s) if v != "skipped" else None, "note": ""}
            # s.skipped and s.stopped are saved in English
            if v == "skipped":
                row["lost"], row["note"] = tr("not measured"), tr(s.skipped)
            elif v == "unfinished":
                row["lost"] = tr("none (not to its end)")
            else:
                row["lost"] = str(s.misses) if s.misses else tr("none")
            if s.stopped:
                row["note"] = tr("load stopped %s") % tr(s.stopped)
            out.append(row)
        return out

    def notes_lines(self):
        """The lines under the table: the round trip and the estimate, standing still, notes."""
        rtt, measured = self.rtt_us()
        out = [(tr("Round trip max %.0f \u00b5s (all loads). Need = max send time + round trip; min. period = "
                   "need / 0.75.") if measured else
                tr("Round trip max %.0f \u00b5s (all loads; assumed: the master could not measure it). Need = max "
                   "send time + round trip; min. period = need / 0.75.")) % rtt]
        over = [s for s in self.steps if s.verdict() == "holds" and (self.estimate(s) or 0) > self.period_us]
        if over:
            out.append(tr("Estimates above %.0f \u00b5s without lost cycles: both maxima added as if in the same cycle, "
                          "which is rare; lost cycles decide. Longer runs show rarer delays.") % self.period_us)
        else:
            out.append(tr("Conservative: the two maxima rarely coincide; lost cycles decide."))
        if self.moving() < MOVING_ENOUGH:
            out.append(tr("Motion %d %%: send times too low; measure with a G-code program running.")
                       % round(100 * self.moving()))
        out += [tr("Note: %s") % tr(n) for n in self.notes]
        return out

    def table_lines(self):
        head = tuple(tr(h) for h in TABLE_HEAD) + ("",)
        rows = [tuple(cells) + (r["note"],) for r, cells in zip(self.rows(), self.table_cells())]
        widths = [max(len(x[c]) for x in [head] + rows) for c in range(len(head))]
        return ["  ".join(x[c].ljust(widths[c]) for c in range(len(head))).rstrip() for x in [head] + rows]

    def table_cells(self):
        """The rows as the table shows them (TABLE_HEAD's columns), text."""
        def us(v):
            return "-" if v is None else "%.0f \u00b5s" % v
        return [[r["load"], r["lost"], us(r["send_us"]), "-" if r["moving_pct"] is None else "%d %%" % r["moving_pct"],
                 us(r["need_us"]), us(r["estimate_us"])] for r in self.rows()]

    def text(self):
        if not any(s.seconds for s in self.steps):
            return tr("Nothing measured.")
        return "\n".join(self.verdict_lines() + [""] + self.table_lines() + [""] + self.notes_lines())

    def to_json(self):
        return {"period_us": self.period_us, "steps": [s.to_json() for s in self.steps], "rtt": self.rtt,
                "notes": self.notes, "started": self.started, "suits": self.suits(),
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
    with open(base + ".txt", "w") as f, i18n.english():
        f.write(run.text() + "\n")
    return base + ".json"


def latest(d=None):
    """The newest saved run and when it was made ("2026-12-05 19:34"), or None."""
    import json
    d = d or save_dir()
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return None
    for name in reversed(names):
        try:
            with open(os.path.join(d, name)) as f:
                run = PeriodRun.from_json(json.load(f))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        stamp = name[:-5]
        return run, "%s %s:%s" % (stamp[:10], stamp[11:13], stamp[13:15])
    return None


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
        return None, N_("stress-ng is not installed (sudo apt install stress-ng)")
    procs = [subprocess.Popen(["stress-ng", "--stream", str(len(cpus)), "--taskset", rtcheck.list_text(cpus),
                               "--timeout", "%ds" % (int(seconds) + 30)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]
    if step == "graphics":
        if shutil.which("glxgears") is None or not os.environ.get("DISPLAY"):
            stop_load(procs)
            return None, N_("glxgears or a screen is missing (package mesa-utils)")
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
        raise rtcheck.RtError(tr("LinuxCNC is not running: start it, best with a G-code program running"))
    period_ns = rtcheck.ecat_period(rtcheck.parse_threads(hal.text("show", "thread")))
    ms = masters(hal.text("show", "param", "ecat."))
    if not period_ns or not ms:
        raise rtcheck.RtError(tr("ecat with distributed clocks is not running in this HAL: the send time "
                                 "(ecat.N.send-offset-max) is not there"))
    run = PeriodRun(period_ns / 1000.0)
    cpus = free_cpus()
    rt_on = False
    from . import masterkind
    if roundtrip and masterkind.is_kernel():
        run.rtt = {"error": N_("IgH's kernel master cannot measure it")}
    elif roundtrip:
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
                        st.cut = True
                        break
                    smax, misses = send_max(), bad() - bad0
                    v = hal.get("motion.current-vel")
                    samples += 1
                    moving += 1 if v and abs(v) > 1e-9 else 0
                    if smax is not None:
                        st.send_max_us = smax
                    st.misses = misses
                    if procs and st.stopped is None and misses:
                        st.stopped = N_("at the first lost cycle")
                        stop_load(procs)
                        procs = []
                    progress(tr("%s: %.0f of %d s, max send time %s \u00b5s, %d lost cycles%s") % (
                        tr(STEP_TEXT[name]), min(clock() - t0, seconds), seconds,
                        "%.0f" % smax if smax is not None else "-", misses,
                        tr("; glxgears covers the screen and closes by itself") if name == "graphics" and procs
                        else ""))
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
        run.notes.append(N_("stopped before the end"))
    return run
