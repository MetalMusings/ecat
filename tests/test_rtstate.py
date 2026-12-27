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


class TestCells(unittest.TestCase):
    def kinds(self, s, wb=None):
        return [(c.kind, c.text, c.action) for c in rtstate.cells(s, wb)]

    def test_nothing_runs(self):
        self.assertEqual(self.kinds(rtstate.State()), [
            ("always", "Always", None), ("button", "Start master\n(idle)", "start-master"),
            ("button", "Start master\n(cyclic)", "start-workbench")])

    def test_free_master(self):
        k = self.kinds(rtstate.State(free_master=True))
        self.assertEqual(k[1], ("ok", "Master (idle)", None))
        self.assertEqual(k[2][2], "start-workbench")

    def test_workbench_and_linuxcnc(self):
        wb = rtstate.State(hal=True, ecat=True, workbench=True, all_op=True)
        self.assertEqual(self.kinds(wb)[1:], [("ok", "OK", None), ("ok", "Master (cyclic) · configuration", None)])
        lc = rtstate.State(hal=True, ecat=True, linuxcnc="Turner", all_op=True)
        self.assertEqual(self.kinds(lc)[2], ("ok", "Master (cyclic) · LinuxCNC", None))
        lc.all_op = False
        self.assertEqual(rtstate.cells(lc)[2].kind, "warn")

    def test_linuxcnc_is_never_started(self):
        for s in (rtstate.State(), rtstate.State(free_master=True), rtstate.State(hal=True, linuxcnc="Mill"),
                  rtstate.State(kernel_master=True)):
            for c in rtstate.cells(s, "not while LinuxCNC runs"):
                self.assertIn(c.action, (None, "start-master", "start-workbench"))

    def test_a_hal_without_ecat_is_named_not_stopped(self):
        c = rtstate.cells(rtstate.State(hal=True, linuxcnc="Mill", free_master=True))[2]
        self.assertEqual((c.kind, c.text, c.action), ("warn", "Mill without ecat", None))
        # the master is not started beside LinuxCNC
        c = rtstate.cells(rtstate.State(hal=True, linuxcnc="Mill"))[1]
        self.assertFalse(c.enabled)

    def test_the_kernel_master_in_use_is_its_idle_master(self):
        c = rtstate.cells(rtstate.State(kernel_master=True, kernel_in_use=True))[1]
        self.assertEqual((c.kind, c.text), ("ok", "Master (idle)"))
        self.assertIn("kernel master", c.tip)
        with tempfile.NamedTemporaryFile() as dev:
            s = rtstate.detect(free_master=0, linuxcnc="", run=halcmd(), kernel_device=dev.name, kernel_in_use=True)
        self.assertTrue(s.kernel_in_use)

    def test_kernel_master_is_named(self):
        c = rtstate.cells(rtstate.State(kernel_master=True))[1]
        self.assertEqual((c.kind, c.action), ("warn", None))
        self.assertIn("ethercat.service", c.tip)

    def test_workbench_not_possible(self):
        c = rtstate.cells(rtstate.State(free_master=True), "no configuration")[2]
        self.assertFalse(c.enabled)
        self.assertIn("start LinuxCNC", c.tip)


class TestBlocked(unittest.TestCase):
    def test_blocked(self):
        nic = rtstate.State(free_master=True)
        self.assertIsNone(rtstate.blocked(nic, rtstate.NIC))
        self.assertIn("baseline measured as Master, slaves in OP", rtstate.blocked(nic, rtstate.CYCLE))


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
