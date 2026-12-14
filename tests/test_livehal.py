"""livehal: a Write's changes made in a LinuxCNC that runs (the user, 2026-12-14)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ecatsetup import livehal  # noqa: E402
from ecatsetup.integrate import FileChange, Plan  # noqa: E402

INI_OLD = """[EMC]
MACHINE = m
[TRAJ]
MAX_LINEAR_VELOCITY = 5
[JOINT_0]
SCALE = 100
MAX_LIMIT = 50
HOME_SEARCH_VEL = 0
[AXIS_X]
MAX_LIMIT = 50
"""
CFG = {"slaves": [{"name": "x", "profile": "cia402", "cia402": {"mode": "csp"}},
                  {"name": "io"}]}


def plan(*changes):
    return Plan(changes=list(changes))


def hal(old, new, name="ecatsetup.hal"):
    return FileChange("/c/" + name, "change", old, new)


class TestChanges(unittest.TestCase):
    def test_a_switch_connected_and_moved(self):
        old = "net home-x io.in-1 => joint.0.home-sw-in\nnet lim io.in-2 => joint.0.neg-lim-sw-in\n"
        new = ("# a comment\nnet home-x io.in-3 => joint.0.home-sw-in\n"
               "net lim io.in-2 => joint.0.neg-lim-sw-in\nnet pos io.in-4 => joint.0.pos-lim-sw-in\n")
        live = livehal.changes(plan(hal(old, new)), CFG)
        cmds = [c.commands for c in live.now]
        self.assertIn(["unlinkp io.in-1"], cmds)                 # the old switch off the signal
        self.assertIn(["net home-x io.in-3"], cmds)              # the new one on it
        self.assertIn(["net pos io.in-4", "net pos joint.0.pos-lim-sw-in"], cmds)
        self.assertNotIn(["net lim io.in-2"], cmds)              # unchanged
        self.assertFalse(live.machine_off)
        self.assertEqual(live.restart, [])

    def test_a_user_line_commented_is_unlinked(self):
        old = "net estop iocontrol.0.user-enable-out => iocontrol.0.emc-enable-in\n"
        new = "#ecatsetup: net estop iocontrol.0.user-enable-out => iocontrol.0.emc-enable-in\n"
        live = livehal.changes(plan(hal(old, new, "machine.hal")), CFG)
        self.assertEqual([c.commands for c in live.now],
                         [["unlinkp iocontrol.0.user-enable-out", "unlinkp iocontrol.0.emc-enable-in"]])

    def test_axis_order_and_scale_need_the_machine_off(self):
        old = "net j0-cmd joint.0.motor-pos-cmd => x.pos-cmd\nsetp x.pos-scale [JOINT_0]SCALE\n"
        new = "net j0-cmd joint.1.motor-pos-cmd => x.pos-cmd\nsetp x.pos-scale [JOINT_0]SCALE\n"
        ini_new = INI_OLD.replace("SCALE = 100", "SCALE = -100")
        live = livehal.changes(plan(hal(old, new, "ecatsetup-load.hal"),
                                    FileChange("/c/m.ini", "change", INI_OLD, ini_new)), CFG)
        by = {tuple(c.commands): c.machine_off for c in live.now}
        self.assertTrue(by[("unlinkp joint.0.motor-pos-cmd",)])
        self.assertTrue(by[("net j0-cmd joint.1.motor-pos-cmd",)])
        self.assertTrue(by[("setp x.pos-scale -100",)])         # the unchanged line, a new value
        self.assertEqual(len(live.machine_off), 3)
        self.assertEqual(live.restart, [])                      # SCALE is taken by the setp

    def test_ini_values_through_task_pins(self):
        new = INI_OLD.replace("MAX_LIMIT = 50\nHOME", "MAX_LIMIT = 80\nHOME").replace(
            "MAX_LINEAR_VELOCITY = 5", "MAX_LINEAR_VELOCITY = 8").replace(
            "[AXIS_X]\nMAX_LIMIT = 50", "[AXIS_X]\nMAX_LIMIT = 80").replace(
            "HOME_SEARCH_VEL = 0", "HOME_SEARCH_VEL = 2")
        live = livehal.changes(plan(FileChange("/c/m.ini", "change", INI_OLD, new)), CFG)
        self.assertEqual(sorted(c.commands[0] for c in live.now),
                         ["setp ini.0.max_limit 80", "setp ini.traj_max_velocity 8",
                          "setp ini.x.max_limit 80"])
        self.assertFalse(live.machine_off)
        self.assertEqual(live.restart, ["[JOINT_0]HOME_SEARCH_VEL = 2"])

    def test_what_takes_a_restart(self):
        old = "loadrt and2\naddf and2.0 servo-thread\nsetp io.level 2\n"
        new = "loadrt and2\nloadrt or2\naddf or2.0 servo-thread\nnet a [NOPE]KEY or2.0.in0\n"
        live = livehal.changes(plan(hal(old, new, "machine.hal"),
                                    FileChange("/c/ethercat.yaml", "change", "a", "b"),
                                    FileChange("/c/custom.tcl", "change", "a", "b", "tcl")), CFG)
        self.assertEqual(live.now, [])
        text = "\n".join(live.restart)
        for part in ("loadrt or2", "addf or2.0", "addf and2.0 servo-thread (removed)",
                     "setp io.level 2 (removed: the value stays", "[NOPE]KEY", "custom.tcl"):
            self.assertIn(part, text)
        self.assertNotIn("ethercat.yaml", text)     # ecat reads it at its start: not a HAL file

    def test_new_file(self):
        live = livehal.changes(plan(FileChange("/c/ecatsetup.hal", "new", "", "net s io.in-1 => motion.digital-in-00\n")), CFG)
        self.assertEqual([c.commands for c in live.now],
                         [["net s io.in-1", "net s motion.digital-in-00"]])


class TestRun(unittest.TestCase):
    def test_unlinks_first_and_machine_off_held(self):
        live = livehal.Live(now=[livehal.Change("n", ["net s a"]),
                                 livehal.Change("u", ["unlinkp b"]),
                                 livehal.Change("m", ["setp x.pos-scale 5"], machine_off=True)])
        ran = []

        def halcmd_file(text):
            ran.append(text)
            return (text != "net s a\n", "pin a is linked to t")
        done, failed = livehal.run(live, halcmd_file, machine_is_on=True)
        self.assertEqual(ran, ["unlinkp b\n", "net s a\n"])
        self.assertEqual([c.text for c in done], ["u"])
        self.assertEqual([(c.text, why) for c, why in failed],
                         [("n", "pin a is linked to t"), ("m", "the machine is on")])
        done, failed = livehal.run(live, lambda t: (True, ""), machine_is_on=False)
        self.assertEqual(len(done), 3)

    def test_machine_on(self):
        on = lambda *a: "motmod bool OUT TRUE motion.motion-enabled\n"      # noqa: E731
        off = lambda *a: "motmod bool OUT FALSE motion.motion-enabled\n"    # noqa: E731
        self.assertTrue(livehal.machine_on(on))
        self.assertFalse(livehal.machine_on(off))
        self.assertFalse(livehal.machine_on(lambda *a: ""))


class TestDrift(unittest.TestCase):
    def test_what_the_running_hal_lacks(self):
        import tempfile
        from ecatsetup.testmode import Pin
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "ecatsetup-load.hal"), "w") as f:
                f.write("loadrt ecat\nsetp x.pos-scale [JOINT_0]SCALE\nsetp io.level 2.5\n")
            with open(os.path.join(d, "ecatsetup.hal"), "w") as f:
                f.write("net home-x io.in-1 => joint.0.home-sw-in\nnet out io.out-1 <= motion.digital-out-00\n"
                        "net gone io.in-9 => motion.digital-in-09\n")
            pins = {"io.in-1": Pin("io.in-1", "bool", "OUT", "TRUE", "home-x"),
                    "joint.0.home-sw-in": Pin("joint.0.home-sw-in", "bool", "IN", "TRUE", "home-x"),
                    "io.out-1": Pin("io.out-1", "bool", "IN", "FALSE", None),
                    "motion.digital-out-00": Pin("motion.digital-out-00", "bool", "OUT", "FALSE", "o"),
                    "motion.digital-in-09": Pin("motion.digital-in-09", "bool", "IN", "FALSE", "gone"),
                    "io.level": Pin("io.level", "real", "IN", "2.5000", None)}
            params = {"x.pos-scale": Pin("x.pos-scale", "real", "RW", "100", None)}
            ini = {("JOINT_0", "SCALE"): "-100"}
            out = livehal.drift(d, ini, pins, params)
        self.assertEqual(out, [
            "ecatsetup-load.hal: x.pos-scale is 100, the file has -100",
            "ecatsetup.hal: io.out-1 is on no signal, the file has out",
            "ecatsetup.hal: motion.digital-out-00 is on o, the file has out",
            "ecatsetup.hal: io.in-9 is not in the running HAL (at the next start)"])

    def test_values_compared_as_numbers(self):
        self.assertTrue(livehal._same_value("100.000000", "100"))
        self.assertTrue(livehal._same_value("TRUE", "1"))
        self.assertTrue(livehal._same_value("0x0000000A", "10"))
        self.assertFalse(livehal._same_value("1.5", "2"))


if __name__ == "__main__":
    unittest.main()
