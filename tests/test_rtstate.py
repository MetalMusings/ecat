"""The Real-time tab's measuring state (ecatsetup/rtstate.py): what runs, the
three rows, what each offers to start, and the state a run records."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecatsetup import rtcheck, rtstate          # noqa: E402

NO_DEVICE = "/nonexistent/EtherCAT0"


def halcmd(comps=(), pins=None):
    """A fake halcmd runner: `show comp` lists comps, `getp` reads pins."""
    pins = pins or {}

    def run(argv):
        args = argv[1:]
        if args[:3] == ["-s", "show", "comp"]:
            return "".join("%d  User  %s  1234  ready\n" % (i, c) for i, c in enumerate(comps))
        if args[:2] == ["-s", "getp"]:
            return pins.get(args[2], "") + "\n"
        return ""
    return run


class TestDetect(unittest.TestCase):
    def test_nothing_runs(self):
        s = rtstate.detect(free_master=0, linuxcnc="", run=halcmd(), kernel_device=NO_DEVICE)
        self.assertEqual(s.level, rtstate.NONE)
        self.assertEqual(s.way, "threads")

    def test_free_master(self):
        s = rtstate.detect(free_master=1234, linuxcnc="", run=halcmd(), kernel_device=NO_DEVICE)
        self.assertEqual(s.level, rtstate.NIC)
        self.assertEqual(s.way, "threads")

    def test_kernel_master(self):
        with tempfile.NamedTemporaryFile() as dev:
            s = rtstate.detect(free_master=0, linuxcnc="", run=halcmd(), kernel_device=dev.name)
        self.assertEqual(s.level, rtstate.NIC)
        self.assertIn("kernel master", rtstate.held_text(s))

    def test_ecat_in_linuxcnc(self):
        s = rtstate.detect(free_master=0, linuxcnc="Turner", kernel_device=NO_DEVICE, run=halcmd(
            ("halcmd1234", "motmod", "ecat"), {"ecat.all-op": "TRUE", "ecat.slaves-responding": "6"}))
        self.assertEqual(s.level, rtstate.CYCLE)
        self.assertEqual(s.way, "attach")
        self.assertEqual((s.all_op, s.slaves), (True, 6))
        self.assertEqual(rtstate.held_text(s), "ecat in Turner, 6 slaves in OP")

    def test_a_hal_without_ecat_is_measured_beside(self):
        s = rtstate.detect(free_master=0, linuxcnc="Mill", run=halcmd(("motmod", "hm2_eth")),
                           kernel_device=NO_DEVICE)
        self.assertEqual(s.level, rtstate.NONE)
        self.assertEqual(s.way, "attach")
        self.assertIn("beside Mill, no ecat", rtstate.held_text(s))

    def test_halcmd_itself_is_no_hal(self):
        s = rtstate.detect(free_master=0, linuxcnc="", run=halcmd(("halcmd4321",)), kernel_device=NO_DEVICE)
        self.assertFalse(s.hal)


def by_level(rows):
    return {r.level: r for r in rows}


class TestRows(unittest.TestCase):
    def test_no_master_offers_the_master(self):
        r = by_level(rtstate.rows(rtstate.State(), rtstate.NIC))
        self.assertTrue(r[rtstate.NONE].holds)
        self.assertEqual(r[rtstate.NIC].action, "start-master")
        # the servo cycle: the master first
        self.assertEqual(r[rtstate.CYCLE].action, "start-master")
        self.assertTrue(all(x.selectable for x in r.values()))

    def test_master_offers_the_workbench(self):
        r = by_level(rtstate.rows(rtstate.State(free_master=True), rtstate.CYCLE))
        self.assertEqual(r[rtstate.CYCLE].action, "start-workbench")
        self.assertIn("LinuxCNC", r[rtstate.CYCLE].detail)
        self.assertFalse(r[rtstate.NONE].selectable)

    def test_linuxcnc_is_never_started(self):
        for s, wb in ((rtstate.State(free_master=True), "not while LinuxCNC runs"),
                      (rtstate.State(hal=True, linuxcnc="Mill"), None)):
            row = by_level(rtstate.rows(s, rtstate.CYCLE, wb))[rtstate.CYCLE]
            self.assertNotEqual(row.action, "start-linuxcnc")
            self.assertIn(row.action, (None, "start-workbench", "start-master"))
        row = by_level(rtstate.rows(rtstate.State(free_master=True), rtstate.CYCLE, "x"))[rtstate.CYCLE]
        self.assertIsNone(row.action)
        self.assertIn("start LinuxCNC", row.detail)

    def test_a_hal_without_ecat_is_named_not_stopped(self):
        row = by_level(rtstate.rows(rtstate.State(hal=True, linuxcnc="Mill", free_master=True),
                                    rtstate.CYCLE))[rtstate.CYCLE]
        self.assertIsNone(row.action)
        self.assertIn("Mill runs without ecat", row.detail)

    def test_kernel_master_is_named(self):
        row = by_level(rtstate.rows(rtstate.State(kernel_master=True), rtstate.CYCLE))[rtstate.CYCLE]
        self.assertIsNone(row.action)
        self.assertIn("ethercat.service", row.detail)

    def test_cycle_holds_lower_rows_say_so(self):
        s = rtstate.State(hal=True, ecat=True, linuxcnc="Turner", all_op=False, slaves=6)
        r = by_level(rtstate.rows(s, rtstate.CYCLE))
        self.assertTrue(r[rtstate.CYCLE].holds)
        self.assertIn("not all slaves in OP", r[rtstate.CYCLE].warn)
        for lv in (rtstate.NONE, rtstate.NIC):
            self.assertFalse(r[lv].selectable)
            self.assertEqual(r[lv].detail, "included in what runs")


class TestBlocked(unittest.TestCase):
    def test_blocked(self):
        nic = rtstate.State(free_master=True)
        self.assertIsNone(rtstate.blocked(nic, rtstate.NIC))
        self.assertIn("does not hold", rtstate.blocked(nic, rtstate.CYCLE))
        self.assertIn("measured as Master + NIC", rtstate.blocked(nic, rtstate.NONE))


class TestRunState(unittest.TestCase):
    def test_saved_and_shown(self):
        r = rtcheck.Run("threads", "rest", 60)
        r.state = rtstate.NIC
        back = rtcheck.Run.from_json(r.to_json())
        self.assertEqual(back.state, rtstate.NIC)
        self.assertIn("(Master + NIC)", back.text().splitlines()[0])
        old = r.to_json()
        del old["state"]
        self.assertIsNone(rtcheck.Run.from_json(old).state)


if __name__ == "__main__":
    unittest.main()
