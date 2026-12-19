"""Tests of the drive test (drivetest.py) against the fake halrun and
halcmd of test_testmode and a fake drive's SDOs.

Run with: python3 -m unittest discover -s tests
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
# the tests are written for 2.10 unless they say otherwise (lcnc_env.series)
os.environ.setdefault("ECATSETUP_LINUXCNC_SERIES", "2.10")
# quirk files: only those that come with the program
os.environ["ECATSETUP_DEVICES"] = os.path.join(os.path.dirname(__file__), "no-such-dir")
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
# state (test lock, drive limits): never the user's own
if "ECATSETUP_TEST_STATE" not in os.environ:
    # one folder for the whole run: the state, and every temporary file of the
    # tests and of what they start (TMPDIR); removed when the run ends
    os.environ["ECATSETUP_TEST_STATE"] = os.environ["XDG_STATE_HOME"] = os.environ["TMPDIR"] = \
        __import__("tempfile").tempdir = __import__("tempfile").mkdtemp(prefix="ecatsetup-test-state-")
    __import__("atexit").register(__import__("shutil").rmtree, os.environ["ECATSETUP_TEST_STATE"], True)
sys.path.insert(0, os.path.dirname(__file__))

from ecatsetup import drivetest, testmode, tool  # noqa: E402
from test_testmode import PINS, TestTestMode, cfg  # noqa: E402

ECT60 = {"name": "x", "position": 0, "profile": "cia402", "cia402": {"mode": "csp"},
         "identity": {"vendor": "0x00000A88", "product": "0x0A880002"}}
OTHER = dict(ECT60, identity={"vendor": "0x00000002", "product": "0x00001234"})


class FakeDrive:
    """SDOs of a drive: (index, subindex) -> value."""

    def __init__(self, sdos):
        self.sdos = dict(sdos)
        self.writes = []
        self.refuse = set()

    def upload(self, pos, index, sub, dtype):
        return self.sdos.get((index, sub))

    def download(self, pos, index, sub, value, dtype=None):
        if (index, sub) in self.refuse:
            raise tool.ToolError("SDO abort")
        self.writes.append((index, sub, int(value)))
        self.sdos[(index, sub)] = int(value)


class TestPlan(unittest.TestCase):
    def test_ect60(self):
        s = dict(drivetest.DEFAULTS, scale=100.0)
        limits, notes = drivetest.plan_limits(ECT60, lambda i, sub: (i, sub) in {
            (0x607D, 1), (0x607D, 2), (0x2022, 0)}, 100.0, 5000, s)
        # 0x607D as on any drive (the ECT60 ignores it in CSP, its notes say: HAL limits the
        # travel too); its following-error window (0x2022) is not written: the workbench
        # checks itself
        self.assertEqual([lim.index for lim in limits], [0x607D, 0x607D])
        self.assertTrue(any("following error over 2 mm stops the drive" in n for n in notes))
        self.assertTrue(any("limit3" in n for n in notes))

    def test_travel_in_the_drive(self):
        other = dict(ECT60, identity={"vendor": "0x00000002", "product": "0x00001234"})
        s = dict(drivetest.DEFAULTS, scale=100.0)
        limits, _ = drivetest.plan_limits(other, lambda i, sub: (i, sub) in {
            (0x607D, 1), (0x607D, 2)}, 100.0, 5000, s)
        got = {lim.name: lim.value for lim in limits}
        self.assertEqual(got, {"travel-min": 5000 - 2000, "travel-max": 5000 + 2000})

    def test_standard_drive(self):
        other = dict(ECT60, identity={"vendor": "0x00000002", "product": "0x00001234"})
        s = dict(drivetest.DEFAULTS, scale=10.0)
        limits, _ = drivetest.plan_limits(other, lambda i, sub: True, 10.0, 0, s)
        # neither the following-error window (0x6065) nor the torque limit (0x6072)
        # is written: left as in LinuxCNC
        self.assertEqual(sorted(lim.name for lim in limits), ["travel-max", "travel-min"])

    def test_second_axis(self):
        s = dict(drivetest.DEFAULTS, scale=10.0)
        other = dict(OTHER, cia402={"mode": "csp", "axes": ["a", "b"]})
        has = {(0x687D, 1), (0x687D, 2), (0x6865, 0), (0x6872, 0), (0x2022, 0)}
        limits, _ = drivetest.plan_limits(other, lambda i, sub: (i, sub) in has, 10.0, 0, s, axis=1)
        got = {lim.name: (lim.index, lim.subindex) for lim in limits}
        self.assertEqual(got, {"travel-min": (0x687D, 1), "travel-max": (0x687D, 2)})

    def test_no_limits_in_drive(self):
        _, notes = drivetest.plan_limits(ECT60, lambda i, sub: False, 1.0, 0, drivetest.DEFAULTS)
        self.assertTrue(any("0x607D" in n for n in notes))
        self.assertTrue(any("following error over" in n for n in notes))


class TestDriveTest(TestTestMode):
    """Runs on TestTestMode's fake HAL; its own tests run there too."""

    def setUp(self):
        super().setUp()
        pins = dict(PINS, **{"x.pos-fb": ["real", "OUT", "50"],
                             "x.drv-actual-position": ["sint", "OUT", "5000"]})
        p = mock.patch.dict(os.environ, {"FAKE_HAL_PINS": json.dumps(pins)})
        p.start()
        self.addCleanup(p.stop)
        self.drive = FakeDrive({(0x607D, 1): -1, (0x607D, 2): -1, (0x2022, 0): 4000})
        for name in ("upload", "download"):
            p = mock.patch.object(tool, name, getattr(self.drive, name))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(drivetest, "RESTORE_FILE", os.path.join(self.dir.name, "restore.json"))
        p.start()
        self.addCleanup(p.stop)

    def coe(self):
        c = mock.Mock()
        c.objects = {0x607D: "", 0x2022: ""}
        c.entries = {(0x607D, 1): 1, (0x607D, 2): 1, (0x2022, 0): 1}
        return c

    def set_fake_pin(self, name, value):
        with open(self.state) as f:
            pins = json.load(f)
        pins[name][2] = value
        with open(self.state, "w") as f:
            json.dump(pins, f)

    def add_fake_pin(self, name, type_="real", dir_="IN", value="0"):
        with open(self.state) as f:
            pins = json.load(f)
        pins[name] = [type_, dir_, value]
        with open(self.state, "w") as f:
            json.dump(pins, f)

    def setp_log(self):
        with open(self.state + ".setp") as f:
            return f.read().splitlines()

    def test_prepare_jog_restore(self):
        run = self.started()
        dt = drivetest.DriveTest(run, ECT60, self.coe(), {"scale": 100.0})
        dt.prepare()
        # the travel in 0x607D, kept to be put back; its following-error window (0x2022)
        # is not touched nor spoken of
        self.assertEqual([e["index"] for e in drivetest.pending_restores()], [0x607D, 0x607D])
        self.assertEqual(self.drive.sdos[(0x607D, 1)], 5000 - 2000)
        self.assertEqual(self.drive.sdos[(0x2022, 0)], 4000)
        self.assertFalse(any("window" in n for n in dt.notes))
        log = self.setp_log()
        self.assertIn("x.ferror-max 2.0", log)     # the workbench's own check
        self.assertIn("x.enable FALSE", log)
        self.assertIn("ecatjog0.maxv 5.0", log)
        self.assertIn("x.velo-scale 100.0", log)   # velocity-fb, and 0x60B1 in counts/s
        self.assertIn("ecatjog0.min 30.0", log)    # pos-fb 50 - 20 mm
        self.assertIn("ecatjog0.max 70.0", log)
        self.assertEqual(dt.start, 50.0)

        # the drive has settled a little since: enabling starts from there,
        # so that it does not move
        self.set_fake_pin("x.pos-fb", "50.5")
        dt.enable(True)
        self.assertEqual(self.setp_log()[-2:], ["ecatsel0.in1 50.5", "x.enable TRUE"])
        self.assertEqual(dt.jog(1.0), 51.5)
        self.assertEqual(dt.jog(100.0), 70.0)      # never past the travel
        dt.enable(False)
        self.assertEqual(self.setp_log()[-1], "x.enable FALSE")

        self.assertEqual(dt.restore(), [])
        self.assertEqual(self.drive.sdos[(0x2022, 0)], 4000)
        self.assertEqual(self.drive.sdos[(0x607D, 1)], -1)        # put back
        self.assertEqual(drivetest.pending_restores(), [])
        self.assertIn("ecatjog0.maxv 0", self.setp_log())
        self.assertIn("x.ferror-max 0", self.setp_log())

    def test_moved_by_hand_outside_the_travel(self):
        """2026-12-19: X moved by hand beyond the travel; X+ was clamped to the
        travel's edge below it and moved the other way, into the end stop."""
        run = self.started()
        dt = drivetest.DriveTest(run, ECT60, self.coe(), {"scale": 100.0})
        dt.prepare()                            # travel 30..70
        self.set_fake_pin("x.pos-fb", "95.5")
        before = len(self.setp_log())
        with self.assertRaises(testmode.TestError) as e:
            dt.enable(True)
        self.assertIn("outside the test's travel", str(e.exception))
        with self.assertRaises(testmode.TestError):
            dt.enable(True)
            dt.jog(1.0)
        self.assertFalse(any("enable TRUE" in x or "in1" in x for x in self.setp_log()[before:]))
        # disabling always works
        dt.enable(False)
        self.assertEqual(self.setp_log()[-1], "x.enable FALSE")
        # just beyond the edge, more than two counts: not enabled
        self.set_fake_pin("x.pos-fb", "70.03")
        with self.assertRaises(testmode.TestError):
            dt.enable(True)
        # at the edge (two counts): enabled; X+ stays, X- moves in
        self.set_fake_pin("x.pos-fb", "70.01")
        dt.enable(True)
        self.assertEqual(dt.jog(1.0), 70.01)
        self.assertEqual(dt.jog(-1.0), 69.01)

    def test_a_jog_never_moves_against_its_direction(self):
        self.assertEqual(drivetest.DriveTest._onward(80.0, 70.0, 1.0), 80.0)
        self.assertEqual(drivetest.DriveTest._onward(20.0, 30.0, -1.0), 20.0)
        self.assertEqual(drivetest.DriveTest._onward(50.0, 51.0, 1.0), 51.0)
        self.assertEqual(drivetest.DriveTest._onward(50.0, 49.0, -1.0), 49.0)

    def test_nothing_moves_before_prepare(self):
        run = self.started()
        dt = drivetest.DriveTest(run, ECT60, self.coe())
        with self.assertRaises(testmode.TestError):
            dt.enable(True)
        with self.assertRaises(testmode.TestError):
            dt.jog(1.0)

    def test_limits_without_the_dictionary(self):
        # the tool refuses an upload of another size than the object's: without the
        # dictionary each size is tried, so 0x607D (32 bit) is found
        sizes = {(0x6065, 0): "uint32", (0x6072, 0): "uint16", (0x607D, 1): "int32",
                 (0x607D, 2): "int32"}
        self.drive.sdos.update({(0x6065, 0): 100000, (0x6072, 0): 3000})

        def strict(pos, index, sub, dtype):
            want = sizes.get((index, sub))
            if want is not None and want[-2:] != dtype[-2:] and not (want[-1] == "8" and dtype[-1] == "8"):
                return None
            return self.drive.sdos.get((index, sub))
        with mock.patch.object(tool, "upload", strict):
            run = self.started()
            dt = drivetest.DriveTest(run, dict(ECT60, identity=OTHER["identity"]), None,
                                     {"scale": 1000.0, "following-error": 2.0})
            dt.prepare()
        self.assertEqual(sorted(lim.name for lim in dt.limits), ["travel-max", "travel-min"])
        self.assertEqual(self.drive.sdos[(0x6065, 0)], 100000)     # not touched
        self.assertEqual(self.drive.sdos[(0x6072, 0)], 3000)

    def test_refused_limit_puts_the_others_back(self):
        run = self.started()
        other = dict(ECT60, identity={"vendor": "0x00000002", "product": "0x00001234"})
        self.drive.refuse.add((0x607D, 2))
        dt = drivetest.DriveTest(run, other, self.coe(), {"scale": 100.0})
        with self.assertRaises(testmode.TestError):
            dt.prepare()
        # 0x607D:01 was written before the refusal, and is back
        self.assertEqual(self.drive.sdos[(0x607D, 1)], -1)
        self.assertEqual(self.drive.sdos[(0x607D, 2)], -1)
        self.assertFalse(dt.prepared)

    def test_restore_after_a_crash(self):
        run = self.started()
        dt = drivetest.DriveTest(run, OTHER, self.coe(), {"scale": 100.0})
        dt.prepare()
        # the program dies here; the next one finds the file
        done, failed = drivetest.restore_pending()
        self.assertEqual((len(done), failed), (2, []))
        self.assertEqual(self.drive.sdos[(0x607D, 1)], -1)
        self.assertFalse(os.path.exists(drivetest.RESTORE_FILE))

    def test_no_restore_while_another_window_runs_a_test(self):
        run = self.started()
        dt = drivetest.DriveTest(run, OTHER, self.coe(), {"scale": 100.0})
        dt.prepare()
        written = dict(self.drive.sdos)
        with mock.patch.object(drivetest.testmode, "test_holder", lambda: 4242):
            with self.assertRaisesRegex(drivetest.testmode.TestError, "process 4242"):
                drivetest.restore_pending()
        # the drive keeps the test's values, and the file its entries
        self.assertEqual(self.drive.sdos, written)
        self.assertTrue(drivetest.pending_restores())

    def test_values_written_as_they_were_are_not_offered_back(self):
        # a homing test left its method and speeds, each as the drive had them
        # (2026-11-28): nothing to put back, the file goes
        same = {"position": 0, "index": 0x6098, "subindex": 0, "dtype": "int8", "value": 21, "original": 21}
        other = dict(same, index=0x6099, subindex=1, dtype="uint32", value=3000, original=100)
        drivetest._save_restores([same])
        self.assertEqual(drivetest.drop_unchanged(), [])
        self.assertFalse(os.path.exists(drivetest.RESTORE_FILE))
        drivetest._save_restores([same, other])
        self.assertEqual(drivetest.drop_unchanged(), [other])
        self.assertEqual(drivetest.pending_restores(), [other])

    def test_only_cia402_drives_in_a_mode_it_can_move(self):
        run = self.started()
        with self.assertRaises(testmode.TestError):
            drivetest.DriveTest(run, dict(ECT60, name="io", profile="generic"))
        with self.assertRaises(testmode.TestError):
            drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csv"}))
        # CSV with homing can be homed, not moved
        dt = drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csv", "modes": ["hm"]}))
        self.assertFalse(dt.moves)
        self.assertTrue(dt.homes)

    def test_pp_without_a_velocity_pin_writes_0x6081(self):
        run = self.started()
        pp = dict(OTHER, cia402={"mode": "pp"})
        c = self.coe()
        c.entries = dict(c.entries); c.entries[(0x6081, 0)] = 1
        self.drive.sdos[(0x6081, 0)] = 10000
        dt = drivetest.DriveTest(run, pp, c, {"scale": 100.0})
        dt.prepare()                            # no pp-velocity pin: no error
        self.assertEqual(self.drive.sdos[(0x6081, 0)], 500)     # 5 mm/s at 100 counts/mm
        self.assertFalse(any("pp-velocity" in x for x in self.setp_log()))
        self.assertEqual(dt.restore(), [])
        self.assertEqual(self.drive.sdos[(0x6081, 0)], 10000)

    def test_a_csp_drive_moved_in_pp_switches_with_opmode_cmd(self):
        run = self.started()
        drive = dict(ECT60, cia402={"mode": "csp", "modes": ["pp", "pv"]})
        self.assertEqual(drivetest.move_modes(drive), ["csp", "pp", "pv"])
        self.assertEqual(drivetest.move_modes(dict(ECT60, cia402={"mode": "pp", "modes": ["csp"]})), ["pp"])
        with self.assertRaises(testmode.TestError):
            drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csp"}), mode="pp")
        self.add_fake_pin("x.opmode-cmd", "sint")
        dt = drivetest.DriveTest(run, drive, self.coe(), {"scale": 100.0}, mode="pp")
        self.assertEqual((dt.mode, dt.limit3), ("pp", None))
        dt.prepare()
        log = self.setp_log()
        self.assertIn("x.opmode-cmd 1", log)
        self.assertIn("x.pp-start FALSE", log)
        self.assertTrue(any("opmode-cmd 1" in n for n in dt.notes))
        self.assertFalse(any("limited in HAL" in n for n in dt.notes))    # PP's limits, not CSP's
        dt.enable(True)
        dt.jog(1.0)
        self.assertEqual(dt.tick(True), "move")
        self.assertEqual(dt.restore(), [])
        self.assertIn("x.opmode-cmd 0", self.setp_log())
        # in its Mode of operation: opmode-cmd 0, written in case it was left otherwise
        dt = drivetest.DriveTest(run, drive, self.coe(), {"scale": 100.0})
        self.assertEqual((dt.mode, dt.opmode), ("csp", 0))

    def test_pp_moves_once_enabled(self):
        run = self.started()
        pp = dict(OTHER, cia402={"mode": "pp"})
        c = self.coe()
        c.entries = dict(c.entries); c.entries[(0x607F, 0)] = 1
        self.drive.sdos[(0x607F, 0)] = 900000
        self.add_fake_pin("x.pp-velocity")      # 0x6081 is in the process data
        dt = drivetest.DriveTest(run, pp, c, {"scale": 100.0})
        dt.prepare()
        # travel and the maximum profile velocity in the drive
        self.assertEqual(self.drive.sdos[(0x607D, 1)], 5000 - 2000)
        self.assertEqual(self.drive.sdos[(0x607F, 0)], 500)
        log = self.setp_log()
        for line in ("x.velo-scale 100.0", "x.pp-start FALSE", "x.pp-velocity 5.0",
                     "x.pp-relative FALSE"):
            self.assertIn(line, log)
        self.assertFalse(any(x.startswith("ecatjog") for x in log))
        dt.enable(True)
        self.assertEqual(dt.jog(1.0), 51.0)
        # not yet enabled: the edge would be lost, so it waits
        self.assertIsNone(dt.tick(False))
        self.assertNotIn("x.pp-start TRUE", self.setp_log())
        self.assertEqual(dt.tick(True), "move")
        self.assertEqual(self.setp_log()[-2:], ["x.pp-target 51.0", "x.pp-start TRUE"])
        self.assertIsNone(dt.tick(True))         # once
        # from where the drive is, never past the travel
        self.set_fake_pin("x.pos-fb", "69.5")
        self.assertEqual(dt.jog(5.0), 70.0)
        dt.enable(False)
        self.assertEqual(self.setp_log()[-2:], ["x.pp-start FALSE", "x.enable FALSE"])
        self.assertIsNone(dt.tick(True))         # released before enabled: nothing pending
        with self.assertRaises(testmode.TestError):
            dt.run_velocity(1)
        self.assertEqual(dt.restore(), [])
        self.assertEqual(self.drive.sdos[(0x607F, 0)], 900000)

    def test_pv_runs_while_held(self):
        run = self.started()
        pv = dict(OTHER, cia402={"mode": "pv"})
        dt = drivetest.DriveTest(run, pv, self.coe(), {"scale": 10.0, "max-velocity": 2.0})
        dt.prepare()
        self.assertNotIn((0x607D, 1), [w[:2] for w in self.drive.writes])   # no travel in PV
        self.assertIn("x.velocity-cmd 0", self.setp_log())
        dt.enable(True)
        dt.run_velocity(-1)
        self.assertEqual(dt.tick(True), "run")
        self.assertEqual(self.setp_log()[-1], "x.velocity-cmd -2.0")
        dt.enable(False)
        self.assertEqual(self.setp_log()[-2:], ["x.velocity-cmd 0", "x.enable FALSE"])
        with self.assertRaises(testmode.TestError):
            dt.jog(1.0)

    def test_home_that_moves_needs_the_users_word(self):
        run = self.started()
        for method, ok in ((17, False), (None, False), (35, True), (36, False), (37, False)):
            if method is None:
                self.drive.sdos.pop((0x6098, 0), None)
            else:
                self.drive.sdos[(0x6098, 0)] = method
            dt = drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csp", "modes": ["hm"]}),
                                     self.coe(), {"scale": 100.0})
            dt.prepare()
            self.assertEqual(dt.homing_method, method)
            if ok:
                dt.home()
                continue
            with self.assertRaisesRegex(testmode.TestError, "would move the axis"):
                dt.home()
            self.assertIn("would move the axis", dt.home_refused())
            self.assertIsNone(dt.pending)
            dt.home_moves_ok = True
            self.assertIsNone(dt.home_refused())
            dt.home()
            self.assertEqual(dt.pending, ("home",))
            dt.restore()
        self.assertIn("MOVES the axis in the negative", drivetest.homing_text(17))
        self.assertIn("does not move", drivetest.homing_text(35))

    def test_homing_choice_is_written_for_the_test_and_put_back(self):
        run = self.started()
        self.drive.sdos[(0x6098, 0)] = 35
        self.drive.sdos[(0x6099, 1)] = 7
        slave = dict(ECT60, cia402={"mode": "csp", "modes": ["hm"]},
                     homing={"method": 17, "fast": 3000})
        coe = self.coe()
        coe.entries.update({(0x6098, 0): 1, (0x6099, 1): 1})
        dt = drivetest.DriveTest(run, slave, coe, {"scale": 100.0})
        dt.prepare()
        self.assertEqual(self.drive.sdos[(0x6098, 0)], 17)
        self.assertEqual(self.drive.sdos[(0x6099, 1)], 3000)
        self.assertEqual(dt.homing_method, 17)
        dt.restore()
        self.assertEqual(self.drive.sdos[(0x6098, 0)], 35)
        self.assertEqual(self.drive.sdos[(0x6099, 1)], 7)

    def test_home_result(self):
        run = self.started()
        self.drive.sdos[(0x6098, 0)] = 35
        for pin in ("stat-homed", "stat-homing", "home-error"):
            self.add_fake_pin("x." + pin, "bool", "OUT", "FALSE")
        dt = drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csp", "modes": ["hm"]}),
                                 self.coe(), {"scale": 100.0})
        dt.prepare()
        self.assertIsNone(dt.home_result())          # no homing started
        dt.enable(True)
        dt.home()
        dt.tick(True)
        self.assertTrue(dt.homing)
        # stat-homed left from an earlier homing does not count before the profile homes
        self.set_fake_pin("x.stat-homed", "TRUE")
        self.assertIsNone(dt.home_result())
        self.set_fake_pin("x.stat-homing", "TRUE")
        self.set_fake_pin("x.stat-homed", "FALSE")
        self.assertIsNone(dt.home_result())
        self.set_fake_pin("x.stat-homing", "FALSE")
        self.set_fake_pin("x.stat-homed", "TRUE")
        self.assertEqual(dt.home_result(), "homed")
        self.assertFalse(dt.homing)
        self.assertIsNone(dt.home_result())          # reported once
        # a failure
        dt.enable(True)
        dt.home()
        dt.tick(True)
        self.set_fake_pin("x.home-error", "TRUE")
        self.assertEqual(dt.home_result(), "error")
        dt.enable(False)
        self.assertFalse(dt.homing)

    def test_follow_check_after_homing(self):
        run = self.started()
        self.drive.sdos[(0x6098, 0)] = 36
        self.add_fake_pin("ecatjog0.out", "real", "OUT", "50")
        clock = [100.0]
        p = mock.patch.object(drivetest.time, "monotonic", lambda: clock[0])
        p.start()
        self.addCleanup(p.stop)
        for follows in (True, False):
            dt = drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csp", "modes": ["hm"]}),
                                     self.coe(), {"scale": 100.0})
            dt.prepare()
            dt.enable(True)
            # homed: the drive's position is 0 now, far from the old travel
            self.set_fake_pin("x.pos-fb", "0")
            self.assertTrue(dt.start_follow_check())
            log = self.setp_log()
            # the travel moves with the new coordinates; the limit3 jumps to
            # where the drive stands (the profile holds it until it is there)
            for line in ("ecatjog0.min -20.0", "ecatjog0.max 20.0", "ecatsel0.in1 0.0",
                         "ecatjog0.maxv 1000000000000.0"):
                self.assertIn(line, log)
            self.assertIsNone(dt.follow_step())      # the limit3 is not there yet
            self.set_fake_pin("ecatjog0.out", "0")
            self.assertIsNone(dt.follow_step())
            log = self.setp_log()
            self.assertEqual(log[-1], "ecatsel0.in1 0.5")
            self.assertIn("ecatjog0.maxv 5.0", log[-3:])   # the test's limits again
            if follows:
                self.set_fake_pin("x.pos-fb", "0.49")
                self.assertEqual(dt.follow_step(), "follows")
                self.assertIsNone(dt.check)
                continue
            clock[0] += 0.5
            self.assertIsNone(dt.follow_step())      # still waiting
            clock[0] += 5
            self.assertIsNone(dt.follow_step())      # the other way (a stop that way?)
            self.assertEqual(self.setp_log()[-1], "ecatsel0.in1 -0.5")
            clock[0] += 5
            self.assertEqual(dt.follow_step(), "does not follow")
            self.assertEqual(self.setp_log()[-1], "ecatsel0.in1 0.0")   # nothing pending
            # releasing the button ends a check
            dt.start_follow_check()
            dt.enable(False)
            self.assertIsNone(dt.check)
        # not in CSP: nothing to check
        dt.mode = "pp"
        self.assertFalse(dt.start_follow_check())

    def test_home(self):
        run = self.started()
        self.drive.sdos[(0x6098, 0)] = 35
        dt = drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csp", "modes": ["hm"]}),
                                 self.coe(), {"scale": 100.0})
        dt.prepare()
        self.assertIn("x.home FALSE", self.setp_log())
        dt.enable(True)
        dt.home()
        self.assertEqual(dt.tick(True), "home")
        self.assertEqual(self.setp_log()[-1], "x.home TRUE")
        dt.enable(False)
        self.assertEqual(self.setp_log()[-2:], ["x.home FALSE", "x.enable FALSE"])
        no_hm = drivetest.DriveTest(run, ECT60, self.coe(), {"scale": 100.0})
        no_hm.prepare()
        with self.assertRaises(testmode.TestError):
            no_hm.home()
        self.assertIn("x.home-hold FALSE", self.setp_log())
        # a joint through cia402_homecomp: homes as there, home held
        held = drivetest.DriveTest(run, dict(ECT60, cia402={"mode": "csp", "modes": ["hm"]}),
                                   self.coe(), {"scale": 100.0}, home_hold=True)
        held.prepare()
        self.assertIn("x.home-hold TRUE", self.setp_log())


try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication
    from ecatsetup import gui, session
except ImportError:     # pragma: no cover
    gui = None


@unittest.skipIf(gui is None, "no PyQt5")
class TestMoveCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # the fake HAL of TestTestMode, without running its tests again
        self.helper = TestTestMode("test_says_so_when_ecat_does_not_load")
        self.helper.setUp()
        self.addCleanup(self.helper.doCleanups)
        self.started = self.helper.started

    def test_buttons_by_mode(self):
        s = session.Session()
        w = gui.MainWindow(s)
        self.addCleanup(w.close)
        w.test = self.started()
        card = w.test_page.move
        shown = lambda b: not b.isHidden()  # noqa: E731
        card.show_drive(dict(OTHER, cia402={"mode": "pp", "modes": ["hm"]}))
        self.assertTrue(shown(card.setup))
        self.assertEqual((shown(card.jog_row), shown(card.run_row), shown(card.home_button)),
                         (True, False, True))
        self.assertIn("plans the step itself", card.jog_plus.toolTip())
        # the Home button says how a homing went, until the next one
        class Done:
            name = "x"
        done = Done()
        card.test = lambda: done
        card.home_finished(done, "homed")
        self.assertEqual(card.home_button.objectName(), "home-ok")
        self.assertTrue(card.home_button.text().startswith("✓"))
        card.home_finished(done, "error")
        self.assertEqual(card.home_button.objectName(), "home-failed")
        card.home_state("", "Home (hold)")
        self.assertEqual(card.home_button.text(), "Home (hold)")
        del card.test
        self.assertFalse(shown(card.mode_row))      # one mode: no choice
        # a CSP drive that can also switch to PP and PV: the mode to move it in
        card.show_drive(dict(OTHER, cia402={"mode": "csp", "modes": ["pp", "pv", "hm"]}))
        self.assertTrue(shown(card.mode_row))
        self.assertEqual([card.mode.itemData(i) for i in range(card.mode.count())], ["csp", "pp", "pv"])
        card.mode.setCurrentIndex(2)
        self.assertEqual((shown(card.jog_row), shown(card.run_row)), (False, True))
        card.mode.setCurrentIndex(1)
        self.assertEqual((shown(card.jog_row), shown(card.run_row)), (True, False))
        self.assertIn("plans the step itself", card.jog_plus.toolTip())
        # with the limits written: still shown, and another mode writes them again for it
        drive = dict(OTHER, cia402={"mode": "csp", "modes": ["pp", "pv"]})
        card.mode.setCurrentIndex(0)
        old = mock.Mock(prepared=True, mode="csp", homes=False, settings={"scale": 100.0}, axis=0,
                        home_hold=False, slave=drive, coe=None, run=w.test, limits=[], notes=[])
        old.name = "x"
        old.restore.return_value = []
        w.drive_tests["x"] = old
        card.show_drive(drive)
        self.assertTrue(shown(card.mode_row))
        self.assertFalse(shown(card.setup))
        new = mock.Mock(prepared=True, mode="pp", homes=False, limits=[], notes=[])
        new.name = "x"
        with mock.patch.object(drivetest, "DriveTest", return_value=new) as made:
            card.mode.setCurrentIndex(1)
        old.restore.assert_called_once()
        self.assertEqual(made.call_args.kwargs["mode"], "pp")
        new.prepare.assert_called_once()
        self.assertIs(w.drive_tests["x"], new)
        del w.drive_tests["x"]
        card.show_drive(dict(OTHER, cia402={"mode": "pv"}))
        self.assertEqual((shown(card.jog_row), shown(card.run_row), shown(card.home_button)),
                         (False, True, False))
        two = dict(OTHER, cia402={"mode": "csp", "axes": ["a", "b"]})
        card.show_drive(two)
        self.assertTrue(shown(card.axis))
        self.assertEqual(card.axis_name(), "a")
        card.axis.setCurrentIndex(1)
        self.assertEqual(card.axis_name(), "b")
        card.show_drive(dict(OTHER, cia402={"mode": "csv"}))
        self.assertFalse(shown(card.axis))
        self.assertFalse(shown(card.setup))
        self.assertIn("Only cia402 drives", card.unsupported.text())
        w.test = None


@unittest.skipIf(gui is None, "no PyQt5")
class TestHomeGate(unittest.TestCase):
    """The Home button is greyed until a homing that moves the axis is
    allowed, and a refused press never enables the drive."""
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_greyed_until_ticked_and_never_enabled_in_vain(self):
        w = gui.MainWindow(session.Session())
        self.addCleanup(w.close)
        card = w.test_page.move

        class Fake:
            name = "x"
            prepared = homes = True
            homing_method = 21
            home_moves_ok = False
            pending = None

            def __init__(self):
                self.enabled = []

            def home_refused(self):
                return None if self.home_moves_ok else "would move the axis"

            def home(self):
                if self.home_refused():
                    raise testmode.TestError(self.home_refused())
                self.pending = ("home",)

            def enable(self, on):
                self.enabled.append(on)
        dt = Fake()
        card.test = lambda: dt
        card.home_gate(dt)
        self.assertFalse(card.home_button.isEnabled())
        self.assertIn("Tick", card.home_button.toolTip())
        card.home()                       # a press that gets through anyway
        self.assertEqual(dt.enabled, [])  # the drive was not enabled
        card.home_allowed(True)
        self.assertTrue(dt.home_moves_ok)
        self.assertTrue(card.home_button.isEnabled())
        card.home()
        self.assertEqual((dt.enabled, dt.pending), ([True], ("home",)))
        card.home_allowed(False)
        self.assertFalse(card.home_button.isEnabled())
        dt.homing_method, dt.home_moves_ok = 35, True   # a method that stays
        card.home_gate(dt)
        self.assertTrue(card.home_button.isEnabled())
        card.home_gate(None)              # no drive prepared: nothing to refuse
        self.assertTrue(card.home_button.isEnabled())


class TestHalScale(unittest.TestCase):
    def test_from_hal_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "m.hal"), "w") as f:
                f.write("setp lcec.0.X.pos-scale 100.0  # counts/mm\nsetp lcec.0.Y.pos-scale x\n")
            self.assertEqual(drivetest.hal_scale(d, "lcec.0.X"), 100.0)
            self.assertIsNone(drivetest.hal_scale(d, "lcec.0.Y"))
            self.assertIsNone(drivetest.hal_scale(d, "lcec.0.Z"))


if __name__ == "__main__":
    unittest.main()
