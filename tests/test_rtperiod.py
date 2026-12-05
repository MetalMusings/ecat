"""The fastest suitable servo period (ecatsetup/rtperiod.py): the verdict, and
the measurement against a fake HAL, fake loads and a fake clock."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ecatsetup import rtcheck, rtperiod  # noqa: E402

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
            mock.patch.object(rtcheck, "roundtrip_start", side_effect=rtcheck.RoundtripError("no master")):
        run = rtperiod.measure(seconds, progress=lambda t: None, hal=hal, load=load, clock=clock, wait=wait,
                               steps=steps)
    return run, stopped


class TestVerdict(unittest.TestCase):

    def test_shortest(self):
        # the need and a quarter of the period free, whole us rounded up
        self.assertEqual(rtperiod.shortest(158.25), 211)
        self.assertEqual(rtperiod.shortest(150), 200)
        self.assertEqual(rtperiod.shortest(138), 184)
        self.assertEqual(rtperiod.shortest(75), 100)
        self.assertEqual(rtperiod.shortest(100), 134)   # 133.3: up, never less free than a quarter
        # a period over the need but with less than a quarter free is too short
        run = rtperiod.PeriodRun(125)
        st = rtperiod.Step("rest")
        st.send_max_us, st.seconds, st.moving = 60, 10, 1.0
        run.steps.append(st)
        self.assertEqual(run.need_us(), 100)               # 60 + 40 assumed
        self.assertIn("Now 125 us: too short (the need is 100 us; with 25 % free, 134 us)", run.text())
        run.period_us = 134
        self.assertIn("Now 134 us: long enough (25 % free)", run.text())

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

    def test_the_n100_case(self):
        # as on the plasma cutter at 125 us: sent at 70 us at rest, 98 us under memory load
        hal = FakeHal({"rest": 70, "memory": 98, "graphics": 95})
        run, stopped = run_measure(hal)
        self.assertEqual([s.name for s in run.steps], ["rest", "memory", "graphics"])
        self.assertEqual([s.send_max_us for s in run.steps], [70, 98, 95])
        # the round trip could not be measured: assumed
        self.assertEqual(run.rtt_us(), (rtperiod.RTT_ASSUMED_US, False))
        self.assertEqual(run.need_us(), 138)
        self.assertEqual(run.proposal(), 184)
        # the guard: 125 - (98 + 40) is less than 10 us left: the memory load was stopped
        self.assertEqual(run.steps[1].stopped, "only -13 us left")
        self.assertIn(("memory", 4.5), stopped)      # the first poll of the step (it starts at 4 s)
        # each step started from a reset maximum
        self.assertEqual(hal.sets.count(("ecat.0.send-offset-max", 0)), 3)
        text = run.text()
        self.assertIn("Fastest suitable servo period: 184 us (what is needed, 138 us, and 25 % of the period "
                      "free). Set [EMCMOT]SERVO_PERIOD yourself, to this or longer.", text)
        self.assertIn("Need: 138 us (frames sent up to 98 us into the cycle with memory load", text)
        self.assertIn("assumed: the master could not measure it", text)
        self.assertIn("Now 125 us: too short (the need is 138 us; with 25 % free, 184 us)", text)
        self.assertNotIn("standing still", text)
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
        self.assertEqual(run.steps[1].stopped, "a cycle was lost")
        self.assertIn("1 lost cycles", run.text())
        self.assertIsNone(run.steps[0].stopped)      # at rest there is no load to stop

    def test_a_fast_computer(self):
        hal = FakeHal({"rest": 20, "memory": 30, "graphics": 35})
        run, stopped = run_measure(hal)
        self.assertEqual(stopped, [("memory", 8.0), ("graphics", 12.0)])   # only at the end of the steps
        self.assertTrue(all(s.stopped is None for s in run.steps))
        self.assertEqual(run.proposal(), 100)        # 35 + 40 = 75 us, and a quarter free
        self.assertIn("Now 125 us: long enough (40 % free)", run.text())

    def test_standing_still_and_a_skipped_step(self):
        hal = FakeHal({"rest": 20, "memory": 30, "graphics": 35}, vel=0.0)
        run, _ = run_measure(hal, skip=("graphics",))
        self.assertEqual(run.steps[2].skipped, "stress-ng is not installed")
        text = run.text()
        self.assertIn("not measured: stress-ng is not installed", text)
        self.assertIn("Measured mostly standing still", text)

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
        self.assertIn("round trip 71 us, the longest", run.text())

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
        args = mock.Mock(rt_seconds=30.0)
        out = io.StringIO()
        with mock.patch.object(rtperiod, "measure", return_value=run) as m, redirect_stdout(out), \
                mock.patch.object(rtperiod, "save", return_value="/x/r.json"):
            self.assertEqual(cli.fastest_period(args), 0)
        self.assertEqual(m.call_args[0][0], 30)
        self.assertIn("Fastest suitable servo period: 184 us", out.getvalue())
        self.assertIn("Saved in /x/r.txt", out.getvalue())
        out = io.StringIO()
        with mock.patch.object(rtperiod, "measure", side_effect=rtcheck.RtError("LinuxCNC is not running")), \
                redirect_stdout(out):
            self.assertEqual(cli.fastest_period(args), 1)
        self.assertIn("Cannot measure: LinuxCNC is not running", out.getvalue())


if __name__ == "__main__":
    unittest.main()
