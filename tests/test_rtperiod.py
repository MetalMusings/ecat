"""The servo period for this computer (ecatsetup/rtperiod.py): the verdict, and
the measurement against a fake HAL, fake loads and a fake clock."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ecatsetup import rtcheck, rtperiod  # noqa: E402
os.environ.setdefault("ECATSETUP_TERMS", "master")    # the command line takes the terms of the setting

THREADS = """\
Realtime Threads:
     Period  FP     Name               (     Time [s], Max-Time [s] )
     125000  YES          servo-thread (  0.000010000,  0.000090000 )
                  1 ecat.read-all
                  2 motion-controller
                  3 ecat.write-all
"""

PARAMS = """\
Parameters:
Owner   Type  Dir         Value  Name
    34  s32   RW          93074  ecat.0.send-offset-max
    34  u32   RW         125000  ecat.0.shift-time
"""


class FakeHal:
    """The running HAL as the measurement sees it: per load step, the send
    time the thread reaches and the cycles lost."""

    run = None

    def __init__(self, send_us, lose=None, vel=1.0):
        self.send_us = send_us          # step -> latest send time (us)
        self.lose = lose or {}          # step -> cycles lost during it
        self.vel = vel
        self.step = None
        self.max = 0
        self.bad = 0
        self.sets = []
        self.load_on = True

    def text(self, *args):
        if args[:2] == ("show", "thread"):
            return THREADS
        if args[:2] == ("show", "param"):
            return PARAMS
        return ""

    def get(self, pin):
        if pin.endswith("send-offset-max"):
            # the send time grows with the load while it runs
            target = self.send_us[self.step] if self.load_on else self.send_us["rest"]
            self.max = max(self.max, target * 1000)
            return float(self.max)
        if pin.endswith("wc-bad-cycles"):
            return float(self.bad)
        if pin == "motion.current-vel":
            return self.vel
        return None

    def set(self, pin, value):
        self.sets.append((pin, value))
        if pin.endswith("send-offset-max"):
            self.max = value


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def run_measure(hal, seconds=4, steps=rtperiod.STEPS, skip=(), cancel_after=None):
    clock = Clock()
    stopped = []

    def load(step, secs, cpus):
        hal.step = step
        hal.load_on = True
        if step in skip:
            return None, "stress-ng is not installed"
        return ([] if step == "rest" else ["proc-" + step]), None

    def stop(procs):
        if procs:
            stopped.append((hal.step, clock.t))
            hal.load_on = False

    def wait(s):
        clock.t += s
        # the lost cycles come during the step
        if hal.step in hal.lose and clock.t > 0:
            hal.bad += hal.lose.pop(hal.step)
        if cancel_after is not None and clock.t >= cancel_after:
            return True
        return False

    with mock.patch.object(rtcheck, "hal_running", return_value=True), \
            mock.patch.object(rtperiod, "stop_load", side_effect=stop), \
            mock.patch.object(rtcheck, "roundtrip_start", side_effect=rtcheck.RoundtripError("no master")) as rt:
        run = rtperiod.measure(seconds, progress=lambda t: None, hal=hal, load=load, clock=clock, wait=wait,
                               steps=steps)
    run.roundtrip_asked = rt.called
    return run, stopped


class TestVerdict(unittest.TestCase):

    def run_of(self, period, **steps):
        """steps: name -> (send_max_us, misses), 60 s each, the machine moving."""
        run = rtperiod.PeriodRun(period)
        for name in rtperiod.STEPS:
            if name in steps:
                st = rtperiod.Step(name)
                st.send_max_us, st.misses = steps[name]
                st.seconds, st.moving = 60, 0.6
                run.steps.append(st)
        return run

    def test_shortest(self):
        # an estimate: the need and a quarter of the period free, whole us rounded up
        self.assertEqual(rtperiod.shortest(158.25), 211)
        self.assertEqual(rtperiod.shortest(150), 200)
        self.assertEqual(rtperiod.shortest(138), 184)
        self.assertEqual(rtperiod.shortest(75), 100)
        self.assertEqual(rtperiod.shortest(100), 134)   # 133.3: up, never less free than a quarter

    def test_the_lost_cycles_decide_not_the_sum(self):
        # the N100 at 125 us, 2026-12-05: sent up to 71/73/91 us, round trip 89 us, no cycle lost.
        # The sum (160 us, 214 with a quarter free) is over the period, but the period held.
        run = self.run_of(125, rest=(71, 0), memory=(73, 0), graphics=(91, 0))
        run.rtt = {"sent": 1000, "period_us": 125, "computer": [[20, 999], [88, 1]], "wire": None, "over": [0, 0]}
        self.assertIs(run.suits(), True)
        text = run.text()
        self.assertTrue(text.startswith("125 µs: no lost cycles without added load."), text)
        self.assertIn("No lost cycles with memory load (stress-ng stream) or with memory and graphics load", text)
        self.assertNotIn("cycles lost", text)
        self.assertNotIn("shorter period may suit", text)     # 71 + 89 with a quarter free is over 125
        # the estimates are on the safe side: 214 us with no added load, where 125 held
        self.assertEqual([(r["need_us"], r["estimate_us"]) for r in run.rows()], [(160, 214), (162, 216), (180, 240)])
        self.assertIn("Estimates above 125 µs without lost cycles: both maxima added as if in the same cycle", text)
        self.assertIn("Estimates above", run.notes_lines()[1])      # under the table, not in the verdict
        self.assertNotIn("Estimates above", "\n".join(run.verdict_lines()))
        # where the estimate is under the period, nothing to explain
        self.assertNotIn("Why the table", self.run_of(1000, rest=(60, 0)).text())
        self.assertIn("lost cycles decide", self.run_of(1000, rest=(60, 0)).text())

    def test_a_browser_loses_cycles(self):
        run = self.run_of(125, rest=(71, 0), memory=(73, 0), graphics=(118, 2))
        self.assertIs(run.suits(), True)
        text = run.text()
        self.assertIn("125 µs: no lost cycles without added load.", text)
        # the estimate for the loaded case: 118 + 40 assumed, a quarter free
        self.assertIn("With memory and graphics load (stress-ng stream, glxgears): cycles lost at 125 µs. "
                      "With such programs running beside the machine (browser, video): estimated minimum "
                      "211 µs", text)
        self.assertEqual([r["lost"] for r in run.rows()], ["none", "none", "2"])
        self.assertNotIn("No lost cycles with", text)

    def test_too_short_with_no_load(self):
        run = self.run_of(125, rest=(110, 1), memory=(115, 3))
        self.assertIs(run.suits(), False)
        text = run.text()
        self.assertIn("125 µs: cycles lost without added load. Estimated minimum: 200 µs", text)                  # 110 + 40, a quarter free
        self.assertEqual(run.rows()[0]["lost"], "1")

    def test_a_shorter_period_may_suit(self):
        run = self.run_of(1000, rest=(60, 0))
        self.assertIs(run.suits(), True)
        self.assertIn("Estimated minimum: 134 µs; verify by measuring at that period.", run.text())   # 60 + 40

    def test_not_decided(self):
        run = self.run_of(125, rest=(60, 0))
        run.steps[0].cut = True
        self.assertIsNone(run.suits())
        self.assertIn("Not decided: the step with no added load did not run to its end.", run.text())
        self.assertEqual(run.rows()[0]["lost"], "none (not to its end)")
        run.steps[0].cut = False
        run.steps[0].skipped = "x"
        self.assertIsNone(run.suits())

    def test_an_old_saved_run_still_reads(self):
        d = self.run_of(125, rest=(60, 0)).to_json()
        del d["steps"][0]["cut"]
        d["steps"][0]["old_field"] = 1
        d["proposal"] = 184
        self.assertIs(rtperiod.PeriodRun.from_json(d).suits(), True)
        # before 2026-12-05 the guard also stopped a load with no cycle lost: that step proves nothing
        run = self.run_of(125, rest=(71, 0), graphics=(91, 0))
        run.steps[1].stopped = "only -6 us left"
        self.assertEqual(run.steps[1].verdict(), "unfinished")
        self.assertNotIn("It holds with", run.text())

    def test_masters_and_free_cpus(self):
        self.assertEqual(rtperiod.masters(PARAMS), ["0"])
        self.assertEqual(rtperiod.masters("Parameters:\n"), [])
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("online", "0-3\n"), ("isolated", "3\n")):
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
            self.assertEqual(rtperiod.free_cpus(d), [0, 1, 2])
            with open(os.path.join(d, "isolated"), "w") as f:
                f.write("\n")
            self.assertEqual(rtperiod.free_cpus(d), [0, 1, 2, 3])


class TestMeasure(unittest.TestCase):

    def test_the_kernel_master_is_not_asked_for_the_round_trip(self):
        hal = FakeHal({"rest": 70, "memory": 98, "graphics": 95})
        with mock.patch.dict(os.environ, {"ECAT_MASTER": "kernel"}):
            run, _ = run_measure(hal, steps=("rest",))
        self.assertFalse(run.roundtrip_asked)
        self.assertIn("kernel master", run.rtt["error"])

    def test_the_n100_case(self):
        # as on the plasma cutter at 125 us: sent at 70 us at rest, 98 us under memory load, no cycle lost
        hal = FakeHal({"rest": 70, "memory": 98, "graphics": 95})
        run, stopped = run_measure(hal)
        self.assertEqual([s.name for s in run.steps], ["rest", "memory", "graphics"])
        self.assertEqual([s.send_max_us for s in run.steps], [70, 98, 95])
        # the round trip could not be measured: assumed
        self.assertEqual(run.rtt_us(), (rtperiod.RTT_ASSUMED_US, False))
        self.assertEqual(run.need_us(), 138)
        # no lost cycle: the loads ran their whole steps, the guard did not stop them
        self.assertTrue(all(s.stopped is None for s in run.steps))
        self.assertEqual(stopped, [("memory", 8.0), ("graphics", 12.0)])
        self.assertIs(run.suits(), True)
        # each step started from a reset maximum
        self.assertEqual(hal.sets.count(("ecat.0.send-offset-max", 0)), 3)
        text = run.text()
        self.assertIn("125 µs: no lost cycles without added load.", text)
        self.assertIn("Round trip max 40 µs (all loads; assumed: the master could not measure it)", text)
        # a row per load, with the need (sent + 40 us) and the period with a quarter free
        self.assertIn("Load               Lost cycles  Max send time  Motion  Est. cycle need  Min. period (25 % margin)\n"
                      "None               none         70 µs          100 %   110 µs           147 µs\n"
                      "Memory             none         98 µs          100 %   138 µs           184 µs\n"
                      "Memory + graphics  none         95 µs          100 %   135 µs           180 µs", text)
        self.assertIn("Set in [EMCMOT]SERVO_PERIOD (INI file).", text)
        self.assertNotIn("send times too low", text)
        back = rtperiod.PeriodRun.from_json(run.to_json())
        self.assertEqual(back.text(), text)
        with tempfile.TemporaryDirectory() as d:
            path = rtperiod.save(run, d)
            with open(path) as f:
                import json
                self.assertEqual(rtperiod.PeriodRun.from_json(json.load(f)).text(), text)
            with open(path.replace(".json", ".txt")) as f:
                self.assertEqual(f.read(), text + "\n")

    def test_a_lost_cycle_stops_the_load(self):
        hal = FakeHal({"rest": 30, "memory": 50, "graphics": 50}, lose={"memory": 1})
        run, stopped = run_measure(hal)
        self.assertEqual(run.steps[1].misses, 1)
        self.assertEqual(run.steps[1].stopped, "at the first lost cycle")
        self.assertIn(("memory", 4.5), stopped)      # the first poll of the step (it starts at 4 s)
        self.assertEqual(run.rows()[1]["lost"], "1")
        self.assertEqual(run.rows()[1]["note"], "load stopped at the first lost cycle")
        self.assertIn("With memory load (stress-ng stream): cycles lost at 125 µs", run.text())
        self.assertIsNone(run.steps[0].stopped)      # at rest there is no load to stop

    def test_a_fast_computer(self):
        hal = FakeHal({"rest": 20, "memory": 30, "graphics": 35})
        run, stopped = run_measure(hal)
        self.assertEqual(stopped, [("memory", 8.0), ("graphics", 12.0)])   # only at the end of the steps
        self.assertTrue(all(s.stopped is None for s in run.steps))
        self.assertIs(run.suits(), True)
        self.assertIn("Estimated minimum: 80 µs", run.text())   # 20 + 40, a quarter free

    def test_standing_still_and_a_skipped_step(self):
        hal = FakeHal({"rest": 20, "memory": 30, "graphics": 35}, vel=0.0)
        run, _ = run_measure(hal, skip=("graphics",))
        self.assertEqual(run.steps[2].skipped, "stress-ng is not installed")
        text = run.text()
        self.assertEqual((run.rows()[2]["lost"], run.rows()[2]["note"], run.rows()[2]["estimate_us"]),
                         ("not measured", "stress-ng is not installed", None))
        self.assertIn("Memory + graphics  not measured  -", text)
        self.assertIn("Motion 0 %: send times too low", text)

    def test_stopped(self):
        hal = FakeHal({"rest": 20, "memory": 30, "graphics": 35})
        import threading
        cancel = threading.Event()
        cancel.set()
        with mock.patch.object(rtcheck, "hal_running", return_value=True), \
                mock.patch.object(rtcheck, "roundtrip_start", side_effect=rtcheck.RoundtripError("x")):
            run = rtperiod.measure(4, progress=lambda t: None, cancel=cancel, hal=hal,
                                   load=lambda *a: ([], None), wait=lambda s: True)
        self.assertEqual(run.steps, [])
        self.assertIn("stopped before the end", run.notes)
        self.assertEqual(run.text(), "Nothing measured.")

    def test_latest(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(rtperiod.latest(d))
            self.assertIsNone(rtperiod.latest(os.path.join(d, "none")))
            for t, period in ((1000, 250), (2000, 125)):
                run = rtperiod.PeriodRun(period)
                run.started = t
                rtperiod.save(run, d)
            with open(os.path.join(d, "9999-12-31_235959.json"), "w") as f:
                f.write("not json")          # a broken newest file: the one before it
            run, when = rtperiod.latest(d)
            self.assertEqual(run.period_us, 125)
            self.assertRegex(when, r"^19\d\d-\d\d-\d\d \d\d:\d\d$")

    def test_stopped_during_a_step(self):
        hal = FakeHal({"rest": 20, "memory": 30, "graphics": 35})
        run, _ = run_measure(hal, cancel_after=2.0, steps=("rest",))
        self.assertTrue(run.steps[0].cut)
        self.assertEqual(run.steps[0].verdict(), "unfinished")
        self.assertIn("Not decided", run.text())

    def test_measured_round_trip(self):
        run = rtperiod.PeriodRun(125)
        st = rtperiod.Step("rest")
        st.send_max_us, st.seconds, st.moving = 60, 10, 1.0
        run.steps.append(st)
        # one frame in 100001 at 70 us: under the 99.99 %, but it is what loses a cycle
        run.rtt = {"sent": 100001, "period_us": 125, "computer": [[20, 90000], [23, 10000], [70, 1]], "wire": None,
                   "over": [0, 0]}
        self.assertEqual(run.rtt_us(), (71.0, True))      # the bin's upper edge
        self.assertEqual(run.need_us(), 131)
        self.assertIn("Round trip max 71 µs (all loads).", run.text())
        self.assertEqual(run.rows()[0]["need_us"], 131)

    def test_without_ecat(self):
        hal = FakeHal({"rest": 20})
        hal.text = lambda *a: THREADS if a[:2] == ("show", "thread") else ""
        with mock.patch.object(rtcheck, "hal_running", return_value=True):
            with self.assertRaises(rtcheck.RtError) as e:
                rtperiod.measure(4, progress=lambda t: None, hal=hal)
        self.assertIn("send-offset-max", str(e.exception))
        with mock.patch.object(rtcheck, "hal_running", return_value=False):
            with self.assertRaises(rtcheck.RtError):
                rtperiod.measure(4, progress=lambda t: None, hal=hal)


class TestCommandLine(unittest.TestCase):

    def test_fastest_period(self):
        import io
        from contextlib import redirect_stdout
        from ecatsetup import __main__ as cli
        run = rtperiod.PeriodRun(125)
        st = rtperiod.Step("memory")
        st.send_max_us, st.seconds, st.moving = 98, 60, 1.0
        run.steps.append(st)
        args = mock.Mock(rt_seconds=30.0, no_memory_load=False, no_graphics_load=True)
        out = io.StringIO()
        with mock.patch.object(rtperiod, "measure", return_value=run) as m, redirect_stdout(out), \
                mock.patch.object(rtperiod, "save", return_value="/x/r.json"):
            self.assertEqual(cli.fastest_period(args), 0)
        self.assertEqual(m.call_args[0][0], 30)
        self.assertEqual(m.call_args[1]["steps"], ("rest", "memory"))
        self.assertNotIn("glxgears covers", out.getvalue())
        self.assertIn("Not decided: the step with no added load did not run to its end.", out.getvalue())
        self.assertIn("Saved in /x/r.txt", out.getvalue())
        out = io.StringIO()
        with mock.patch.object(rtperiod, "measure", side_effect=rtcheck.RtError("LinuxCNC is not running")), \
                redirect_stdout(out):
            self.assertEqual(cli.fastest_period(args), 1)
        self.assertIn("Cannot measure: LinuxCNC is not running", out.getvalue())


if __name__ == "__main__":
    unittest.main()
