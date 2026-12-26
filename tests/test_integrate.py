"""Tests of writing a configuration into a LinuxCNC configuration
(integrate.py), on a made-up configuration folder.

Run with: python3 -m unittest discover -s tests
"""

import copy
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

from ecatsetup import config, halcheck, haltcl, integrate  # noqa: E402
from test_testmode import cfg as base_cfg  # noqa: E402

INI = """\
[EMCMOT]
SERVO_PERIOD = 1000000

[KINS]
JOINTS = 3
KINEMATICS = trivkins coordinates=XYZ

[HAL]
TWOPASS = true
HALUI = halui
HALFILE = machine.hal
HALFILE = LIB:basic.hal
POSTGUI_HALFILE = postgui.hal

[JOINT_0]
TYPE = LINEAR
SCALE = 100
"""

MACHINE = """\
loadrt [KINS]KINEMATICS
loadrt [EMCMOT]EMCMOT servo_period_nsec=[EMCMOT]SERVO_PERIOD num_joints=[KINS]JOINTS
loadusr -W lcec_conf ethercat-conf.xml
loadrt lcec
addf lcec.read-all servo-thread
addf motion-command-handler servo-thread
net x-pos-cmd    <= joint.0.motor-pos-cmd
net x-pos-cmd    => x.pos-cmd
net x-pos-fb     x.pos-fb => joint.0.motor-pos-fb ddt.0.in
net x-enable     joint.0.amp-enable-out \\
                 => x.enable
setp x.pos-scale [JOINT_0]SCALE
net x-fault      x.drv-fault => joint.0.amp-fault-in
net io-out       io.out-1 <= motion.digital-out-00
addf lcec.write-all servo-thread
"""

POSTGUI = "net x-enable => pyvcp.x-led\n"


def cfg():
    c = base_cfg()
    y = copy.deepcopy(c["slaves"][0])
    y.update(position=2, name="y")
    c["slaves"].append(y)
    return c


class Folder(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.lib = tempfile.TemporaryDirectory()
        self.addCleanup(self.lib.cleanup)
        p = mock.patch.object(integrate, "HALLIB", self.lib.name)
        p.start()
        self.addCleanup(p.stop)
        self.write("machine.ini", INI)
        self.write("machine.hal", MACHINE)
        self.write("postgui.hal", POSTGUI)
        with open(os.path.join(self.lib.name, "basic.hal"), "w") as f:
            f.write("net estop iocontrol.0.user-enable-out => iocontrol.0.emc-enable-in\n")
        self.ini = os.path.join(self.dir.name, "machine.ini")

    def write(self, name, text):
        with open(os.path.join(self.dir.name, name), "w") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.dir.name, name)) as f:
            return f.read()


class TestIni(Folder):
    def test_joints(self):
        self.assertEqual(integrate.ini_joints(self.ini),
                         [(0, "X", "LINEAR"), (1, "Y", "LINEAR"), (2, "Z", "LINEAR")])

    def test_hal_files_from_the_folder_and_the_library(self):
        self.assertEqual(integrate.user_hal_files(self.ini), [
            os.path.join(self.dir.name, "machine.hal"), os.path.join(self.lib.name, "basic.hal"),
            os.path.join(self.dir.name, "postgui.hal")])

    def test_ini_text(self):
        text = integrate.ini_text(self.ini, "machine.ini")
        hal = text[text.index("[HAL]"):text.index("[JOINT_0]")].split("\n")
        # ecatsetup-load.hal first, ecatsetup.hal after the last HALFILE,
        # before POSTGUI_HALFILE
        self.assertEqual([x for x in hal if x.startswith("HALFILE") or x.startswith("POSTGUI")], [
            "HALFILE = ecatsetup-load.hal", "HALFILE = machine.hal", "HALFILE = LIB:basic.hal",
            "HALFILE = ecatsetup.hal", "POSTGUI_HALFILE = postgui.hal"])
        # no CONFIG line since 1.0; without a configuration no [ETHERCAT] either
        self.assertNotIn("CONFIG", text)
        self.assertNotIn("[ETHERCAT]", text)
        # once is enough
        self.write("machine.ini", text)
        self.assertEqual(integrate.ini_text(self.ini, "machine.ini"), text)


class TestIniInclude(Folder):
    """An INI file that #INCLUDEs the rest, as QtPlasmaC's do: the main file
    has [DISPLAY] and the #INCLUDE line, the included file everything else."""

    def setUp(self):
        super().setUp()
        self.write("machine.inc", INI)
        self.main = "[DISPLAY]\nDISPLAY = axis\n#INCLUDE machine.inc\n"
        self.write("machine.ini", self.main)

    def test_read_through_the_include(self):
        self.assertEqual(integrate.ini_joints(self.ini),
                         [(0, "X", "LINEAR"), (1, "Y", "LINEAR"), (2, "Z", "LINEAR")])
        self.assertEqual(integrate.user_hal_files(self.ini), [
            os.path.join(self.dir.name, "machine.hal"), os.path.join(self.lib.name, "basic.hal"),
            os.path.join(self.dir.name, "postgui.hal")])
        from ecatsetup.session import servo_period
        self.assertEqual(servo_period(self.ini), 1000000)
        self.assertEqual(integrate.ini_includes(self.ini), [os.path.join(self.dir.name, "machine.inc")])

    def test_include_path_with_home_and_variables(self):
        with mock.patch.dict(os.environ, {"MYCFG": self.dir.name}):
            self.write("machine.ini", "[DISPLAY]\n#INCLUDE $MYCFG/machine.inc\n")
            self.assertEqual(len(integrate.ini_joints(self.ini)), 3)

    def test_a_missing_include_is_left_out(self):
        self.write("machine.ini", self.main.replace("machine.inc", "gone.inc"))
        self.assertEqual(integrate.ini_joints(self.ini), [])

    def test_only_the_main_files_includes_count(self):
        # LinuxCNC copies an included file as it is
        self.write("other.inc", "[KINS]\nJOINTS = 5\n")
        self.write("machine.inc", "#INCLUDE other.inc\n" + INI)
        self.assertEqual(len(integrate.ini_joints(self.ini)), 3)

    def test_only_the_first_section_of_a_name_counts(self):
        self.write("machine.ini", self.main + "\n[HAL]\nHALFILE = extra.hal\n")
        self.assertNotIn(os.path.join(self.dir.name, "extra.hal"), integrate.user_hal_files(self.ini))

    def test_the_halfiles_go_into_the_included_file(self):
        texts = integrate.ini_texts(self.ini, "machine.ini")
        inc = os.path.join(self.dir.name, "machine.inc")
        # the main file has no [HAL]: it stays as it was
        self.assertEqual(texts[self.ini], self.main)
        text = texts[inc]
        hal = text[text.index("[HAL]"):text.index("[JOINT_0]")].split("\n")
        self.assertEqual([x for x in hal if x.startswith("HALFILE") or x.startswith("POSTGUI")], [
            "HALFILE = ecatsetup-load.hal", "HALFILE = machine.hal", "HALFILE = LIB:basic.hal",
            "HALFILE = ecatsetup.hal", "POSTGUI_HALFILE = postgui.hal"])
        self.assertNotIn("[ETHERCAT]", text)
        # once is enough
        self.write("machine.inc", text)
        self.assertEqual(integrate.ini_texts(self.ini, "machine.ini")[inc], text)

    def test_ethercat_section_in_the_main_file_is_used(self):
        # the configuration goes into the main file's [ETHERCAT], its CONFIG line out
        self.write("machine.ini", "[ETHERCAT]\nCONFIG = old.yaml\n\n" + self.main)
        texts = integrate.ini_texts(self.ini, "machine.ini", cfg=cfg())
        self.assertIn("[ETHERCAT]\n", texts[self.ini])
        self.assertIn("FORMAT = 1", texts[self.ini])
        self.assertNotIn("CONFIG = old.yaml", texts[self.ini])
        self.assertNotIn("[ETHERCAT]", texts[os.path.join(self.dir.name, "machine.inc")])

    def test_plan_and_apply_change_the_included_file(self):
        p = integrate.plan(self.ini, cfg())
        self.assertEqual(p.errors, [])
        inc = os.path.join(self.dir.name, "machine.inc")
        self.assertIn(inc, [c.path for c in p.changes])
        integrate.apply(p)
        self.assertIn("HALFILE = ecatsetup-load.hal", self.read("machine.inc"))
        # the main file gets the configuration, and keeps its #INCLUDE
        main = self.read("machine.ini")
        self.assertIn("\nSLAVE = 0 x ", main.split("[ETHERCAT]")[1])
        self.assertIn("#INCLUDE machine.inc", main)
        self.assertNotIn("[ETHERCAT]", self.read("machine.inc"))

    def test_the_expanded_file_is_refused(self):
        exp = self.ini + ".expanded"
        self.write("machine.ini.expanded", INI)
        self.assertEqual(integrate.expanded_source(exp), self.ini)
        self.assertIsNone(integrate.expanded_source(self.ini))
        p = integrate.plan(exp, cfg())
        self.assertTrue(any("machine.ini instead" in e for e in p.errors), p.errors)
        self.assertEqual(p.changes, [])


class TestPlan(Folder):
    def test_proposed_from_the_hal_files(self):
        c = cfg()
        self.assertEqual(integrate.propose_joints(self.ini, c), {0: ("x", 100.0)})
        integrate.set_joint(c, 0, "x", 100.0)
        self.assertEqual(integrate.propose_joints(self.ini, c), {})

    def test_feedforward_sets_velo_scale(self):
        # 0x60B1 is in counts/s: with feedforward the drive's velo-scale is set with
        # its pos-scale, before the user's files; a user's own velo-scale line stays
        # and applies
        self.write("machine.hal", MACHINE + "setp x.velo-scale 1\n")
        c = cfg()
        c["slaves"][0]["cia402"]["feedforward"] = {"velocity": 1.0}
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.set_joint(c, 1, "y", 50.0)
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        integrate.apply(p)
        load = self.read("ecatsetup-load.hal")
        self.assertIn("setp x.pos-scale [JOINT_0]SCALE\nsetp x.velo-scale [JOINT_0]SCALE\n", load)
        self.assertNotIn("y.velo-scale", load)       # y has no feedforward
        self.assertIn("\nsetp x.velo-scale 1\n", self.read("machine.hal"))
        self.assertTrue(any("x.velo-scale is set in machine.hal line 16" in n
                            and "that line applies" in n for n in p.notes), p.notes)

    def test_plan_and_apply(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.set_joint(c, 1, "y", 50.0)
        self.assertEqual(config.check(c), [])
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertEqual([(ch.name, ch.kind) for ch in p.changes], [
            ("machine.hal", "change"), ("ecatsetup-load.hal", "new"), ("ecatsetup.hal", "new"),
            ("machine.ini", "change")])
        integrate.apply(p)
        machine = self.read("machine.hal").splitlines()
        commented = [x[len(integrate.COMMENT):] for x in machine
                     if x.startswith(integrate.COMMENT)]
        # lcec's lines only: the user's own connections of joint 0 stay where they
        # are and apply (they make the connections already), and so does the scale
        self.assertEqual(commented, [
            "loadusr -W lcec_conf ethercat-conf.xml", "loadrt lcec",
            "addf lcec.read-all servo-thread", "addf lcec.write-all servo-thread"])
        for line in ("net x-pos-cmd    => x.pos-cmd", "setp x.pos-scale [JOINT_0]SCALE",
                     "net io-out       io.out-1 <= motion.digital-out-00"):
            self.assertIn(line, machine)
        main = self.read("ecatsetup.hal")
        for line in ("addf ecat.read-all  servo-thread 1", "addf ecat.write-all servo-thread",
                     # joint 1 had no connections: new names
                     "net y-pos-cmd joint.1.motor-pos-cmd => y.pos-cmd",
                     "net y-amp-fault y.drv-fault => joint.1.amp-fault-in"):
            self.assertIn(line + "\n", main)
        self.assertNotIn("x.pos-cmd", main)
        self.assertNotIn("setp", main)
        # the scales come first, before the user's files: a line of the user's applies
        load = self.read("ecatsetup-load.hal")
        self.assertLess(load.index("loadrt ecat config=machine.ini"),
                        load.index("setp x.pos-scale [JOINT_0]SCALE\nsetp y.pos-scale [JOINT_1]SCALE\n"))
        self.assertIn("loadrt ecat config=machine.ini", self.read("ecatsetup-load.hal"))
        # the scales are in the INI file only: joint 0's was 100 there already
        # (the same number, the line stays), joint 1 gets its 50
        self.assertEqual(integrate.ini_scales(self.ini), {0: 100.0, 1: 50.0})
        self.assertIn("\nSCALE = 100\n", self.read("machine.ini"))
        self.assertEqual(self.read("machine.hal.bak"), MACHINE)
        self.assertEqual(self.read("postgui.hal"), POSTGUI)
        # done once: nothing more to change, the signal names stay
        again = integrate.plan(self.ini, c)
        self.assertEqual((again.changes, again.errors), ([], []))

    def test_joint_taken_back(self):
        # the user's own connections were never moved: taking the joint back
        # changes nothing in their file
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.apply(integrate.plan(self.ini, c))
        integrate.set_joint(c, 0, None)
        p = integrate.plan(self.ini, c)
        self.assertEqual([ch.name for ch in p.changes if ch.name == "machine.hal"], [])
        integrate.apply(p)
        self.assertNotIn("joint.0", self.read("ecatsetup.hal"))
        self.assertIn("\nnet x-pos-cmd    <= joint.0.motor-pos-cmd\n", self.read("machine.hal"))

    def test_feedback_of_the_users_stays(self):
        # the user's own encoder writes the joint's feedback: the drive's
        # pos-fb is not made a second writer of that signal
        self.write("machine.hal", "net x-pos-fb hm2_7i96.0.encoder.00.position => "
                                  "joint.0.motor-pos-fb\n")
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertIn("x.pos-fb: not connected here: net x-pos-fb (machine.hal line 1) is "
                      "written by hm2_7i96.0.encoder.00.position already, and that line applies; "
                      "take it out there to use the window's connection", p.notes)
        main = next(ch.new for ch in p.changes if ch.name == integrate.MAIN_FILE)
        self.assertNotIn("x.pos-fb", main)
        self.assertIn("net x-pos-cmd joint.0.motor-pos-cmd => x.pos-cmd\n", main)

    def test_the_forum_users_case(self):
        # a forum user (2026-12-06): the scale in two places, and Apply split his
        # nets (oper-sum, probes) between his file and ecat's. His lines with the
        # slaves' pins and his logic, which the configuration took over too, and
        # his own corrected scale
        machine = MACHINE.replace("net io-out       io.out-1 <= motion.digital-out-00\n", "")
        own = ("net oper-x     io.slave-oper => and2.oper.in0\n"
               "net oper-sum   and2.oper.out => motion.digital-in-00\n"
               "net probes     motion.digital-out-01 => io.out-1 or2.probe.in0\n"
               "setp x.pos-scale 101\n")
        self.write("machine.hal", machine + own)
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.set_net(c, "io.slave-oper", ["and2.oper.in0"], "oper-x")
        integrate.set_net(c, "io.out-1", ["motion.digital-out-01"], "probes")
        p = integrate.plan(self.ini, c)
        self.assertEqual((p.errors, p.warnings), ([], []))
        integrate.apply(p)
        # his lines are all where he wrote them; only lcec's are commented out
        text = self.read("machine.hal")
        self.assertIn(own, text)
        self.assertEqual([x for x in text.splitlines() if x.startswith(integrate.COMMENT)
                          and "lcec" not in x], [])
        # ecat's file makes nothing of his again, and his scale applies
        main = self.read("ecatsetup.hal")
        for pin in ("io.slave-oper", "io.out-1", "and2", "or2", "x.pos-cmd", "pos-scale"):
            self.assertNotIn(pin, main)
        self.assertIn("x.pos-scale is set in machine.hal line 18 too (to 101): that line applies "
                      "in LinuxCNC, not [JOINT_0]SCALE", p.notes)
        self.assertEqual([f for f in halcheck.check(self.ini, c) if f.severity == "error"], [])
        again = integrate.plan(self.ini, c)
        self.assertEqual((again.changes, again.errors), ([], []))

    def test_lines_an_older_version_moved_come_back(self):
        # up to 0.29 Apply commented out the user's own connections and wrote them
        # into its file: they are the user's, and come back where they were
        moved = ("net x-pos-cmd", "net x-pos-fb", "net x-enable", "                 => x.enable",
                 "setp x.pos-scale", "net x-fault", "loadusr -W lcec", "loadrt lcec",
                 "addf lcec.")
        self.write("machine.hal", "".join(integrate.COMMENT + x if x.startswith(moved) else x
                                          for x in MACHINE.splitlines(keepends=True)))
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        p = integrate.plan(self.ini, c)
        self.assertEqual([ch.what for ch in p.changes if ch.name == "machine.hal"],
                         ["4 lines commented out, 7 back as originally written"])
        integrate.apply(p)
        machine = self.read("machine.hal")
        self.assertIn("\nnet x-pos-cmd    <= joint.0.motor-pos-cmd\n", machine)
        self.assertIn("\nsetp x.pos-scale [JOINT_0]SCALE\n", machine)
        self.assertIn(integrate.COMMENT + "loadrt lcec\n", machine)

    def test_ready_to_motion_enable(self):
        # ecat.0.ready switches the machine off: on motion.enable unless the
        # machine's files use it, or linuxcnc.ready-to-motion is false
        p = integrate.plan(self.ini, cfg())
        integrate.apply(p)
        self.assertIn("\nnet ecat-ready ecat.0.ready => motion.enable\n", self.read("ecatsetup.hal"))
        c = cfg()
        c["linuxcnc"] = {"ready-to-motion": False}
        p = integrate.plan(self.ini, c)
        main = next(ch.new for ch in p.changes if ch.name == integrate.MAIN_FILE)
        self.assertNotIn("motion.enable", main.replace(integrate.READY_OFF, ""))
        self.assertIn(integrate.READY_OFF + "\n", main)
        with open(os.path.join(self.dir.name, "machine.hal"), "a") as f:
            f.write("net my-enable and2.0.out => motion.enable\n")
        p = integrate.plan(self.ini, cfg())
        main = next(ch.new for ch in p.changes if ch.name == integrate.MAIN_FILE)
        self.assertNotIn("ecat-ready", main)
        self.assertTrue(any("motion.enable is on net my-enable" in n for n in p.notes), p.notes)

    def test_without_joints(self):
        p = integrate.plan(self.ini, cfg())
        self.assertEqual(p.errors, [])
        integrate.apply(p)
        main = self.read("ecatsetup.hal")
        self.assertEqual([x for x in main.splitlines() if x.startswith("net ")],
                         ["net ecat-ready ecat.0.ready => motion.enable"])
        # the joints' connections in the user's file stay as they were
        self.assertIn("\nnet x-pos-cmd    <= joint.0.motor-pos-cmd\n", self.read("machine.hal"))

    def test_a_component_between_joint_and_drive(self):
        self.write("machine.hal", "net a joint.0.motor-pos-cmd => filter.in\n"
                                  "net b filter.out => x.pos-cmd\n")
        c = cfg()
        integrate.set_joint(c, 0, "x", 1.0)
        p = integrate.plan(self.ini, c)
        # the user's filter applies: the window leaves that connection to them
        self.assertEqual(p.errors, [])
        self.assertTrue(any("joint.0.motor-pos-cmd and x.pos-cmd: not connected here" in n
                            and "those lines apply" in n for n in p.notes), p.notes)
        integrate.apply(p)
        self.assertNotIn("x.pos-cmd", self.read("ecatsetup.hal"))
        self.assertEqual(self.read("machine.hal"), "net a joint.0.motor-pos-cmd => filter.in\n"
                                                   "net b filter.out => x.pos-cmd\n")

    def test_library_file_is_copied_not_changed(self):
        lib = os.path.join(self.lib.name, "basic.hal")
        loop = "net estop-loop iocontrol.0.user-enable-out => iocontrol.0.emc-enable-in\n"
        with open(lib, "w") as f:
            f.write(loop)
        c = cfg()
        integrate.set_net(c, "io.in-1", ["iocontrol.0.emc-enable-in"])
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        copy = next(ch for ch in p.changes if ch.name == "basic.hal")
        self.assertEqual((copy.kind, os.path.dirname(copy.path)), ("new", self.dir.name))
        self.assertIn(integrate.COMMENT + "net estop-loop", copy.new)
        integrate.apply(p)
        # LIB:basic.hal now names the copy; LinuxCNC's file is as it was
        self.assertIn("HALFILE = basic.hal\n", self.read("machine.ini"))
        self.assertNotIn("LIB:basic.hal", self.read("machine.ini"))
        with open(lib) as f:
            self.assertEqual(f.read(), loop)
        again = integrate.plan(self.ini, c)
        self.assertEqual((again.changes, again.errors), ([], []))

    def test_missing_hal_file(self):
        self.write("machine.ini", INI.replace("HALFILE = machine.hal", "HALFILE = gone.hal"))
        p = integrate.plan(self.ini, cfg())
        # a warning, not a reason to stop writing (the user, 2026-12-01)
        self.assertTrue(any("gone.hal" in w and "LinuxCNC will not start" in w for w in p.warnings))
        self.assertFalse(any("gone.hal" in e for e in p.errors))

    def test_joint_checks(self):
        c = cfg()
        integrate.set_joint(c, 0, "io", 1.0)
        self.assertTrue(any("not a cia402 drive" in e for e in config.check(c)))
        c = cfg()
        c["linuxcnc"] = {"joints": [{"joint": 0, "slave": "x"}, {"joint": 1, "slave": "x"}]}
        self.assertTrue(any("another joint" in e for e in config.check(c)))
        c["linuxcnc"] = {"joints": [{"joint": 7, "slave": "x", "scale": 1.0}]}
        self.assertEqual(config.check(c), [])
        self.assertTrue(any("3 joints" in e for e in integrate.plan(self.ini, c).errors))

    def test_rename(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 2.0)
        integrate.rename_slave(c, "x", "lcec.0.X")
        self.assertEqual(integrate.joints(c), [{"joint": 0, "slave": "lcec.0.X", "scale": 2.0}])
        integrate.set_joint(c, 0, None)
        self.assertNotIn("linuxcnc", c)

    def test_yaml_round_trip(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        self.assertIn("  - {joint: 0, slave: x, scale: 100.0}\n", config.dumps(c))


if __name__ == "__main__":
    unittest.main()


try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from ecatsetup import gui, session
except ImportError:     # pragma: no cover
    gui = None


@unittest.skipIf(gui is None, "no PyQt5")
class TestHalPage(Folder):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_take_over_and_write(self):
        s = session.Session(ini_path=self.ini)
        s.cfg, s.path = cfg(), os.path.join(self.dir.name, "ethercat.yaml")
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        w.tabs.setCurrentWidget(w.hal_page)
        page = w.hal_page
        page.refresh()
        self.assertEqual([r.joint for r in page.rows], [0, 1, 2])
        self.assertFalse(page.take_over.isHidden())
        page.do_take_over()
        self.assertEqual(integrate.joints(s.cfg), [{"joint": 0, "slave": "x", "scale": 100.0}])
        self.assertEqual(page.rows[0].drive.currentData(), "x")
        # a drive chosen in the window
        row = page.rows[1]
        row.drive.setCurrentIndex(row.drive.findData("y"))
        self.assertEqual(integrate.joints(s.cfg)[1]["slave"], "y")
        self.assertTrue(page.write_button.isEnabled())
        # joint 0's connections are the user's own lines, which stay: ecatsetup.hal
        # does not make them again; joint 1's are the window's
        self.assertNotIn("x.pos-cmd", page.code.toPlainText())
        self.assertIn("net y-pos-cmd joint.1.motor-pos-cmd => y.pos-cmd", page.code.toPlainText())
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page.write()
        # into the INI file; the joint taken over (its lines in machine.hal) read back too
        self.assertEqual(s.path, self.ini)
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "ethercat.yaml")))
        self.assertEqual([(j["joint"], j["slave"]) for j in config.load(s.path)["linuxcnc"]["joints"]],
                         [(0, "x"), (1, "y")])
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, "ecatsetup.hal")))
        self.assertIn("HALFILE = ecatsetup-load.hal", self.read("machine.ini"))
        self.assertFalse(s.dirty)
        # written: nothing more to change
        self.assertEqual(page.plan.changes, [])
        # something stops Write: the bar says so, Start is not the next step (it said
        # "Written ... Start LinuxCNC", 2026-12-17)
        with mock.patch.object(w, "can_start_linuxcnc", return_value=True):
            s.cfg["linuxcnc"]["joints"].append({"joint": 2, "slave": "nosuch"})
            page.refresh()
            self.assertFalse(page.write_button.isEnabled())
            self.assertIn("to settle before writing", page.bar_text.text())
            self.assertNotEqual(page.start_button.objectName(), "primary")
            s.cfg["linuxcnc"]["joints"].pop()
            page.refresh()
            self.assertIn("Written: machine.ini", page.bar_text.text())
            self.assertEqual(page.start_button.objectName(), "primary")

    def test_a_machine_ini_on_the_command_line_chooses_the_machine(self):
        # ecatsetup --gui machine.ini: as Open the INI file... (it was read as the
        # configuration only, and the LinuxCNC page asked for an INI file, 2026-12-17)
        seen = {}

        def made(session):
            w = real(session)
            seen["w"] = w
            return w
        real = gui.MainWindow
        with mock.patch.object(gui, "MainWindow", side_effect=made), \
                mock.patch.object(gui.QApplication, "exec_", return_value=0), \
                mock.patch.object(gui.QTimer, "singleShot"), \
                mock.patch.object(gui.QMessageBox, "exec_", return_value=gui.QMessageBox.No), \
                mock.patch.object(gui.QMessageBox, "question", return_value=gui.QMessageBox.No), \
                mock.patch.object(gui.QMessageBox, "warning"), \
                mock.patch.object(gui.QMessageBox, "information"):
            # (no dialog waits for an answer, also with the code broken on purpose)
            self.assertEqual(gui.main(self.ini, read_bus=False), 0)
        w = seen["w"]
        self.addCleanup(lambda: (w.session.__setattr__("saved", w.session.cfg), w.close()))
        self.assertEqual(w.session.ini_path, os.path.abspath(self.ini))
        w.tabs.setCurrentWidget(w.hal_page)
        w.hal_page.refresh()
        self.assertTrue(w.hal_page.no_ini.isHidden())

    def test_scale_calculator(self):
        s = session.Session(ini_path=self.ini)
        s.cfg, s.path = cfg(), os.path.join(self.dir.name, "ethercat.yaml")
        integrate.set_joint(s.cfg, 0, "x", 1.0)
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        w.tabs.setCurrentWidget(w.hal_page)
        w.hal_page.refresh()
        row = w.hal_page.rows[0]
        # the defaults: 10000 counts per revolution, 5 units per revolution
        with mock.patch.object(gui.QDialog, "exec_", return_value=gui.QDialog.Accepted):
            row.calculate()
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 2000.0)

    def test_scale_field_keeps_every_digit_and_takes_a_point(self):
        s = session.Session(ini_path=self.ini)
        s.cfg, s.path = cfg(), os.path.join(self.dir.name, "ethercat.yaml")
        integrate.set_joint(s.cfg, 0, "x", 66.6666666666666)
        gui.QLocale.setDefault(gui.QLocale(gui.QLocale.Swedish))   # a decimal comma
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        w.tabs.setCurrentWidget(w.hal_page)
        w.hal_page.refresh()
        row = w.hal_page.rows[0]
        self.assertEqual(row.scale.text(), "66.6666666666666")
        # typed and left: taken as typed
        row.scale.setText("212.206591")
        row.scale.editingFinished.emit()
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 212.206591)
        row = w.hal_page.rows[0]
        self.assertEqual(row.scale.text(), "212.206591")
        # a comma is not a decimal point here, whatever the language
        row.scale.setText("12,5")
        row.scale.editingFinished.emit()
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 212.206591)
        self.assertEqual(row.scale.text(), "212.206591")
        self.assertEqual(gui.QLocale().decimalPoint(), ".")
        box = gui.QDoubleSpinBox()
        box.setDecimals(2)
        box.setRange(0, 1e6)
        box.setValue(1234.5)
        self.assertEqual(box.text(), "1234.50")

    def test_connect_pins(self):
        s = session.Session(ini_path=self.ini)
        s.cfg, s.path = cfg(), os.path.join(self.dir.name, "ethercat.yaml")
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        w.set_expert(True, save=False)        # the connections are changed in the advanced view
        w.tabs.setCurrentWidget(w.hal_page)
        page = w.hal_page
        page.refresh()
        self.assertFalse(page.take_over_io.isHidden())
        self.assertIn("io-out (io.out-1)", page.take_over_io_text.text())
        page.do_take_over_io()
        self.assertEqual(integrate.nets(s.cfg), [
            {"signal": "io-out", "pins": ["io.out-1", "motion.digital-out-00"]}])
        self.assertTrue(page.take_over_io.isHidden())
        r = next(r for r in range(page.pins.rowCount()) if page.pins.item(r, 2).text() == "io.out-1")
        box = gui.cell_widget(page.pins, r, 5)
        self.assertEqual(box.currentText(), "motion.digital-out-00")
        # only bit pins LinuxCNC writes are offered for a slave's output
        offered = [box.itemText(i) for i in range(box.count())]
        self.assertIn("iocontrol.0.user-enable-out", offered)
        self.assertNotIn("motion.digital-in-00", offered)
        self.assertNotIn("motion.analog-out-00", offered)
        box.setEditText("spindle.0.on")
        page.pin_edited("io.out-1", box)
        self.app.processEvents()
        self.assertEqual(integrate.nets(s.cfg), [
            {"signal": "io-out", "pins": ["io.out-1", "spindle.0.on"]}])
        # the user's line (io.out-1 <= motion.digital-out-00) applies: the window
        # says so rather than writing a second writer
        self.assertNotIn("spindle.0.on", page.code.toPlainText())
        self.assertTrue(any(n.startswith("spindle.0.on: not connected here: net io-out")
                            for n in page.plan.notes), page.plan.notes)
        self.assertTrue(s.dirty)


class TestNets(Folder):
    def test_proposed_from_the_hal_files(self):
        c = cfg()
        # io.out-1 in machine.hal; basic.hal's estop has no slave pin
        self.assertEqual(integrate.propose_nets(self.ini, c),
                         {"io-out": ["io.out-1", "motion.digital-out-00"]})
        integrate.set_net(c, "io.out-1", ["motion.digital-out-00"], "io-out")
        self.assertEqual(integrate.propose_nets(self.ini, c), {})

    def test_not_proposed_when_a_joint_has_it(self):
        self.write("machine.hal", "net x-enable joint.0.amp-enable-out => x.enable io.out-1\n")
        c = cfg()
        integrate.set_joint(c, 0, "x", 1.0)
        self.assertEqual(integrate.propose_nets(self.ini, c), {})

    def test_set_net(self):
        c = cfg()
        integrate.set_net(c, "io.out-1", ["motion.digital-out-00", "motion.digital-out-00"])
        self.assertEqual(integrate.nets(c), [
            {"signal": "io-out-1", "pins": ["io.out-1", "motion.digital-out-00"]}])
        # another pin keeps the signal name
        integrate.set_net(c, "io.out-1", ["iocontrol.0.user-enable-out"])
        self.assertEqual(integrate.nets(c), [
            {"signal": "io-out-1", "pins": ["io.out-1", "iocontrol.0.user-enable-out"]}])
        integrate.set_net(c, "io.out-1", [])
        self.assertNotIn("linuxcnc", c)

    def test_rename_follows(self):
        c = cfg()
        integrate.set_net(c, "io.out-1", ["motion.digital-out-00"])
        integrate.rename_slave(c, "io", "board")
        self.assertEqual(integrate.nets(c)[0]["pins"], ["board.out-1", "motion.digital-out-00"])

    def test_a_users_net_that_makes_the_connection_stays(self):
        # machine.hal has "net io-out io.out-1 <= motion.digital-out-00": the
        # connection the configuration makes, under the user's own name. The
        # line stays where the user wrote it; ecatsetup.hal leaves it out
        c = cfg()
        integrate.set_net(c, "io.out-1", ["motion.digital-out-00"], "my-name")
        self.assertEqual(config.check(c), [])
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertIn("1 connection of the configuration is in the machine's HAL files already, and stays "
                      "there", p.notes)
        integrate.apply(p)
        # (lcec's lines go; the user's net stays as it was)
        self.assertIn("\nnet io-out       io.out-1 <= motion.digital-out-00\n", self.read("machine.hal"))
        self.assertNotIn(integrate.COMMENT + "net io-out", self.read("machine.hal"))
        self.assertNotIn("io.out-1", self.read("ecatsetup.hal"))
        self.assertNotIn("# inputs and outputs", self.read("ecatsetup.hal"))
        again = integrate.plan(self.ini, c)
        self.assertEqual((again.changes, again.errors), ([], []))
        # taken out of the configuration: the user's line is still there
        integrate.set_net(c, "io.out-1", [])
        integrate.apply(integrate.plan(self.ini, c))
        self.assertIn("\nnet io-out       io.out-1 <= motion.digital-out-00\n",
                      self.read("machine.hal"))

    def test_lines_moved_before_come_back(self):
        # a file written by an older EtherCAT Setup: the user's line commented
        # out and the connection in ecatsetup.hal. Now the line comes back where
        # it was, and ecatsetup.hal no longer has it
        machine = MACHINE.replace("net io-out       io.out-1 <= motion.digital-out-00",
                                  integrate.COMMENT + "net io-out       io.out-1 <= motion.digital-out-00")
        self.assertNotEqual(machine, MACHINE)
        self.write("machine.hal", machine)
        c = cfg()
        integrate.set_net(c, "io.out-1", ["motion.digital-out-00"], "io-out")
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        what = [ch.what for ch in p.changes if ch.name == "machine.hal"]
        self.assertEqual(what, ["4 lines commented out, 1 back as originally written"])  # 4: lcec's
        integrate.apply(p)
        self.assertIn("\nnet io-out       io.out-1 <= motion.digital-out-00\n", self.read("machine.hal"))
        self.assertNotIn("io.out-1", self.read("ecatsetup.hal"))

    def test_a_net_that_makes_only_part_of_it_joins_the_users_signal(self):
        # the configuration puts a second reader on the slave's pin: the user's
        # line stays as it is, and ecatsetup.hal puts the other reader on its signal
        c = cfg()
        integrate.set_net(c, "io.out-1", ["motion.digital-out-00", "io.out-2"], "my-name")
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertIn("net my-name is called io-out in the machine's HAL files; that name is kept",
                      p.notes)
        integrate.apply(p)
        self.assertIn("\nnet io-out       io.out-1 <= motion.digital-out-00\n", self.read("machine.hal"))
        self.assertIn("\nnet io-out io.out-2\n", self.read("ecatsetup.hal"))

    def test_a_writer_of_the_users_stays_and_the_windows_is_left_out(self):
        # the user's line writes the signal (motion.digital-out-00): the window's
        # other writer is not put on it, and the plan says where the line is
        c = cfg()
        integrate.set_net(c, "io.out-1", ["spindle.0.on"])
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertIn("spindle.0.on: not connected here: net io-out (machine.hal line 14) is "
                      "written by motion.digital-out-00 already, and that line applies; take it "
                      "out there to use the window's connection", p.notes)
        integrate.apply(p)
        self.assertNotIn("spindle.0.on", self.read("ecatsetup.hal"))
        self.assertIn("\nnet io-out       io.out-1 <= motion.digital-out-00\n", self.read("machine.hal"))

    def test_older_files_keep_their_signals(self):
        # an older version had moved the joint's connections into its own file and
        # the user deleted the commented lines: a new Apply keeps the signal names
        # (postgui.hal still reads x-enable)
        self.write("machine.hal", "".join(
            x for x in MACHINE.splitlines(keepends=True)
            if not x.startswith(("net x-", "                 => x.enable", "setp x.pos-scale"))))
        self.write(integrate.MAIN_FILE, integrate.HEADER + "net x-fault x.drv-fault => joint.0.amp-fault-in\n"
                   "net x-enable joint.0.amp-enable-out => x.enable\n")
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        again = integrate.plan(self.ini, c)
        self.assertEqual(again.errors, [])
        main = next(ch.new for ch in again.changes if ch.name == integrate.MAIN_FILE)
        for line in ("net x-pos-cmd joint.0.motor-pos-cmd => x.pos-cmd",
                     "net x-pos-fb x.pos-fb => joint.0.motor-pos-fb",
                     "net x-enable joint.0.amp-enable-out => x.enable",
                     "net x-fault x.drv-fault => joint.0.amp-fault-in"):
            self.assertIn(line + "\n", main)
        self.assertNotIn("ecat-", main.replace("net ecat-ready ", ""))

    def test_an_added_line_without_its_source_stays(self):
        added = "net home-x <= io.in-1" + integrate.ADDED + "\n"
        # right after the commented line it replaces: the plan's own, it goes
        self.assertEqual(integrate.original(
            integrate.COMMENT + "net home-x <= lcec.0.io.in-1\n" + added + added),
            "net home-x <= lcec.0.io.in-1\n")
        # its commented line is gone: the user's line now, it stays
        text = "# --- HOME-X ---\n" + added + added
        self.assertEqual(integrate.original(text), text)

    def test_new_signal_name_in_use(self):
        self.write("machine.hal", "net x-enable joint.0.amp-enable-out => x.enable\n")
        c = cfg()
        integrate.set_net(c, "io.out-1", ["motion.digital-out-01"], "x-enable")
        p = integrate.plan(self.ini, c)
        self.assertIn("net x-enable is used in the machine's HAL files already: choose another name "
                      "or connect it there", p.errors)

    def test_a_postgui_reader_stays_on_the_signal(self):
        # the user's POSTGUI line stays: ecatsetup.hal, read before it, puts the
        # window's writer on its signal, and the GUI's LED goes on reading it
        self.write("machine.hal", MACHINE.replace("net io-out       io.out-1 <= motion.digital-out-00\n", ""))
        self.write("postgui.hal", "net led io.out-1 => pyvcp.led\n")
        c = cfg()
        integrate.set_net(c, "io.out-1", ["motion.digital-out-01"], "led")
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertNotIn("postgui.hal", [ch.name for ch in p.changes])
        main = next(ch.new for ch in p.changes if ch.path.endswith(integrate.MAIN_FILE))
        self.assertIn("\nnet led motion.digital-out-01\n", main)
        self.assertNotIn("pyvcp", main)

    def test_the_users_e_stop_stays_and_the_simulations_goes(self):
        # E-stop from the user's own chain (a real input of another card): it
        # applies, and the window's E-stop input is left out (io.slave-oper stands
        # in for an input here: the test configuration's io slave has none)
        machine = MACHINE.replace("net io-out       io.out-1 <= motion.digital-out-00\n", "")
        self.write("machine.hal", machine + "net estop-ext hm2_7i96.0.gpio.010.in => "
                   "iocontrol.0.emc-enable-in\n")
        c = cfg()
        integrate.set_net(c, "io.slave-oper", ["iocontrol.0.emc-enable-in"])
        p = integrate.plan(self.ini, c)
        # (the library file's loop-back is the simulation's: it goes)
        self.assertEqual(p.errors, [])
        self.assertEqual([x for x in p.commented if x[0] == "machine.hal" and x[1] > 14], [])
        self.assertTrue(any(n.startswith("io.slave-oper: not connected here: net estop-ext "
                                         "(machine.hal line 15) is written by "
                                         "hm2_7i96.0.gpio.010.in") for n in p.notes), p.notes)
        main = next(ch.new for ch in p.changes if ch.name == integrate.MAIN_FILE)
        self.assertNotIn("io.slave-oper", main)
        # the simulation's loop instead (no arrows): it stands in for the
        # E-stop chain, and the real input takes its place
        self.write("machine.hal", machine + "net estop-loop iocontrol.0.user-enable-out "
                   "iocontrol.0.emc-enable-in\n")
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertIn(("machine.hal", 15, "net estop-loop iocontrol.0.user-enable-out "
                       "iocontrol.0.emc-enable-in"), p.commented)
        main = next(ch.new for ch in p.changes if ch.name == integrate.MAIN_FILE)
        self.assertIn("net estop-loop io.slave-oper => iocontrol.0.emc-enable-in\n", main)

    def test_a_line_that_a_change_breaks_is_said(self):
        # the slave renamed in the configuration but not in the user's files:
        # the plan names each line LinuxCNC would stop at, with the new name
        old = cfg()
        integrate.apply(integrate.plan(self.ini, old))
        c = cfg()
        c["slaves"][0]["name"] = "gantry"
        p = integrate.plan(self.ini, c)
        self.assertIn("machine.hal line 8 uses x.pos-cmd, which the configuration does not have "
                      "(the nearest pin is gantry.pos-cmd): LinuxCNC stops at that line; change it "
                      "there (renaming a slave in the window offers to rename its pins in the "
                      "machine's files)", p.warnings)
        self.assertTrue(any("line 12 uses x.pos-scale" in w for w in p.warnings), p.warnings)
        # as it is, nothing to say
        self.assertFalse([w for w in integrate.plan(self.ini, old).warnings if " uses " in w])

    def test_a_gui_pin_on_a_signal_of_the_users(self):
        # a pin only the GUI has is never named before the GUI: the user's
        # POSTGUI line puts it on its signal, and the slave's pin joins that
        self.write("machine.hal", MACHINE.replace("net io-out       io.out-1 <= motion.digital-out-00\n", ""))
        c = cfg()
        integrate.set_net(c, "io.out-1", ["pyvcp.led"])
        self.write("postgui.hal", "net led pyvcp.led => pyvcp.other\n")
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        main = next(ch.new for ch in p.changes if ch.path.endswith(integrate.MAIN_FILE))
        self.assertIn("\nnet led io.out-1\n", main)
        self.assertNotIn("pyvcp", main)

    def test_check(self):
        c = cfg()
        lc = c.setdefault("linuxcnc", {})
        lc["nets"] = [{"signal": "a b", "pins": ["io.out-1"]}]
        self.assertEqual(config.check(c), [
            "linuxcnc.nets: a b: net must be a HAL name (no blanks or #, at most 47 characters)",
            "linuxcnc.nets: a b: pins must be a list of at least two pin names"])
        lc["nets"] = [{"signal": "a", "pins": ["io.out-2", "motion.digital-in-00"]}]
        self.assertEqual(config.check(c), ["linuxcnc.nets: a: io.out-2 is not a pin of slave io"])
        lc["nets"] = [{"signal": "a", "pins": ["motion.digital-out-00", "halui.machine.on"]}]
        self.assertEqual(config.check(c), ["linuxcnc.nets: a: none of its pins is a slave's pin"])
        lc["nets"] = [{"signal": "a", "pins": ["io.out-1", "motion.analog-out-00"]}]
        self.assertEqual(config.check(c), ["linuxcnc.nets: a: pins of different HAL types "
                                           "(bool, real)"])
        lc["nets"] = [{"signal": "a", "pins": ["io.out-1", "motion.digital-out-00",
                                               "halui.machine.is-on"]}]
        self.assertEqual(config.check(c), ["linuxcnc.nets: a: more than one pin writes it "
                                           "(motion.digital-out-00, halui.machine.is-on)"])
        lc["nets"] = [{"signal": "a", "pins": ["io.out-1", "motion.digital-out-00"]},
                      {"signal": "b", "pins": ["io.out-1", "motion.digital-out-01"]}]
        self.assertEqual(config.check(c), ["linuxcnc.nets: b: io.out-1 is in net a too"])
        # a profile's pins are not known here; a joint's are taken
        integrate.set_joint(c, 0, "x", 1.0)
        lc["nets"] = [{"signal": "a", "pins": ["x.enable", "motion.digital-out-00"]},
                      {"signal": "b", "pins": ["x.drv-din-0", "motion.digital-in-00"]}]
        self.assertEqual(config.check(c), ["linuxcnc.nets: a: x.enable is connected by joint 0"])


class TestOpenNets(Folder):
    """A drive in PP or PV: its pins on signals of their own in ecatsetup.hal, nothing
    else on them (the user, 2026-12-17: how such a drive is used is not known)."""

    def pp_cfg(self):
        c = cfg()
        c["slaves"][2]["cia402"]["mode"] = "pp"
        return c

    def test_written_with_only_the_drives_pin(self):
        c = self.pp_cfg()
        integrate.set_joint(c, 0, "x", 1.0)
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        integrate.apply(p)
        hal = self.read("ecatsetup.hal")
        self.assertIn("# y (PP): to connect in the machine's HAL files", hal)
        for pin in ("enable", "pp-target", "pp-start", "pp-done", "pp-halt", "pos-fb", "drv-fault"):
            self.assertIn("\nnet y-%s y.%s\n" % (pin, pin), hal)
        self.assertNotIn("y.pp-velocity", hal)                 # 0x6081 not in the PDOs
        self.assertNotIn("net x-enable x.enable", hal)         # the joint's drive: not open
        # a net of the configuration, or a line of the machine's, takes the pin: not here
        integrate.set_net(c, "y.pp-start", ["motion.digital-out-01"], "start")
        self.write("machine.hal", MACHINE + "net my-target motion.analog-out-00 => y.pp-target\n")
        integrate.apply(integrate.plan(self.ini, c))
        hal = self.read("ecatsetup.hal")
        self.assertIn("net start motion.digital-out-01 => y.pp-start", hal)
        self.assertNotIn("net y-pp-start", hal)
        self.assertNotIn("y.pp-target", hal)
        self.assertIn("net my-target motion.analog-out-00 => y.pp-target", self.read("machine.hal"))
        self.assertIn("net y-pp-done y.pp-done", hal)

    def test_pv(self):
        c = cfg()
        c["slaves"][2]["cia402"]["mode"] = "pv"
        self.assertEqual(integrate.open_net_pins(c), [
            ("y", "pv", ["y.enable", "y.velocity-cmd", "y.velocity-fb", "y.at-speed", "y.zero-speed",
                         "y.drv-fault", "y.fault-reset"])])

    def test_a_joints_drive_set_to_pp_leaves_the_joint(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 1.0)
        integrate.set_joint(c, 1, "y", 1.0)
        c["slaves"][2]["cia402"]["mode"] = "pp"
        self.assertTrue(config.check_joints(c))                 # y is no CSP drive
        self.assertEqual(integrate.drop_joints_of(c, c["slaves"][2]), [1])
        self.assertEqual(config.check_joints(c), [])
        self.assertEqual([j["slave"] for j in c["linuxcnc"]["joints"]], ["x"])
        self.assertEqual(integrate.drop_joints_of(c, c["slaves"][2]), [])


class TestAxes(Folder):
    def cfg(self):
        c = cfg()
        x = c["slaves"][0]
        x["cia402"]["axes"] = ["x-1", "x-2"]
        for kind, objs in (("outputs", ("0x6840:00", "0x687A:00")), ("inputs", ("0x6841:00", "0x6864:00"))):
            x["process-data"][kind][0]["entries"] += [
                {"object": o, "bits": 16 if o.endswith("40:00") or o.endswith("41:00") else 32,
                 "type": "UINT" if o.endswith("40:00") or o.endswith("41:00") else "DINT",
                 "use": "profile"} for o in objs]
        x["settings"].append({"object": "0x6860:00", "type": "SINT", "value": 8})   # the second axis's mode
        return c

    def test_joints_on_axes(self):
        c = self.cfg()
        self.assertEqual(config.check(c), [])
        self.assertEqual(sorted(integrate.drives(c)), ["x-1", "x-2", "y"])
        integrate.set_joint(c, 0, "x-1", 100.0)
        integrate.set_joint(c, 1, "x-2", 50.0)
        self.assertEqual(config.check(c), [])
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        main = next(ch.new for ch in p.changes if ch.name == "ecatsetup.hal")
        self.assertIn("net y-pos-cmd joint.1.motor-pos-cmd => x-2.pos-cmd", main)
        load = next(ch.new for ch in p.changes if ch.name == "ecatsetup-load.hal")
        self.assertIn("setp x-1.pos-scale [JOINT_0]SCALE", load)
        # the slave renamed: its axes and their joints follow
        c["slaves"][0]["name"] = "gantry"
        integrate.rename_slave(c, "x", "gantry")
        self.assertEqual(c["slaves"][0]["cia402"]["axes"], ["gantry-1", "gantry-2"])
        self.assertEqual([j["slave"] for j in integrate.joints(c)], ["gantry-1", "gantry-2"])
        self.assertEqual(config.check(c), [])


CORE_SIM = """\
loadrt [KINS]KINEMATICS
loadrt [EMCMOT]EMCMOT servo_period_nsec=[EMCMOT]SERVO_PERIOD num_joints=[KINS]JOINTS
addf motion-command-handler servo-thread
addf motion-controller servo-thread
net Xpos joint.0.motor-pos-cmd => joint.0.motor-pos-fb ddt_x.in
net estop-loop iocontrol.0.user-enable-out iocontrol.0.emc-enable-in
"""
SIM_HOME = """\
loadrt or2 names=or2_0
net Xhomesw => or2_0.in0
net Zhomesw => or2_0.in1
net XZhomesw or2_0.out => joint.0.home-sw-in joint.2.home-sw-in
"""


class TestFromSimulation(Folder):
    def setUp(self):
        super().setUp()
        for name, text in (("core_sim.hal", CORE_SIM), ("simulated_home.hal", SIM_HOME)):
            with open(os.path.join(self.lib.name, name), "w") as f:
                f.write(text)
        self.write("machine.ini", INI.replace("HALFILE = machine.hal\n", "HALFILE = core_sim.hal\n"
                                              "HALFILE = simulated_home.hal\n")
                   .replace("HALFILE = LIB:basic.hal\n", "").replace("POSTGUI_HALFILE = postgui.hal\n", ""))

    def cfg(self):
        c = cfg()
        c["slaves"][1]["process-data"]["inputs"] = [{"pdo": "0x1A00", "sm": 3, "entries": [
            {"object": "0x6000:01", "bits": 1, "type": "BOOL", "pin": "in-1", "hal-type": "bool"},
            {"object": "0x6000:02", "bits": 1, "type": "BOOL", "pin": "in-2", "hal-type": "bool"}]}]
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.set_net(c, "io.in-1", ["joint.0.home-sw-in"])
        integrate.set_net(c, "io.in-2", ["iocontrol.0.emc-enable-in"])
        self.assertEqual(config.check(c), [])
        return c

    def test_simulation_replaced(self):
        p = integrate.plan(self.ini, self.cfg())
        self.assertEqual(p.errors, [])
        integrate.apply(p)
        main = self.read("ecatsetup.hal")
        # the loop-back's command signal keeps ddt; the feedback is the drive's
        self.assertIn("net Xpos joint.0.motor-pos-cmd => x.pos-cmd\n", main)
        self.assertIn("net x-pos-fb x.pos-fb => joint.0.motor-pos-fb\n", main)
        self.assertIn("net Xpos ddt_x.in\n", main)
        # real inputs instead of the simulation's writers, and Z's switch left alone
        self.assertIn("net estop-loop io.in-2 => iocontrol.0.emc-enable-in\n", main)
        self.assertIn("net XZhomesw io.in-1 => joint.0.home-sw-in\n", main)
        self.assertNotIn("user-enable-out", main)
        self.assertNotIn("or2_0.out", main)
        self.assertNotIn("joint.2.home-sw-in", main)
        notes = "\n".join(p.notes)
        self.assertIn("joint 0: the simulation looped motor-pos-cmd back", notes)
        self.assertIn("joint.2.home-sw-in left unconnected", notes)
        self.assertIn("simulated_home.hal still simulates home switches", notes)
        # copies in the folder; LinuxCNC's files unchanged
        self.assertIn(integrate.COMMENT + "net Xpos", self.read("core_sim.hal"))
        with open(os.path.join(self.lib.name, "core_sim.hal")) as f:
            self.assertEqual(f.read(), CORE_SIM)
        again = integrate.plan(self.ini, self.cfg())
        self.assertEqual((again.changes, again.errors), ([], []))

    def test_basic_sim(self):
        self.write("machine.ini", INI.replace("HALFILE = machine.hal\n",
                                              "HALFILE = LIB:basic_sim.tcl -no_sim_spindle\n"))
        p = integrate.plan(self.ini, self.cfg())
        self.assertTrue(any("start this configuration once in the simulator" in e
                            and "machine_cmds.hal" in e for e in p.errors), p.errors)
        # what basic_sim.tcl saved when it ran
        self.write("machine_cmds.hal", "net J0:pos-fb joint.0.motor-pos-cmd => joint.0.motor-pos-fb "
                                       "J0_switch.cur-pos\nnet J0:homesw J0_switch.home-sw => "
                                       "joint.0.home-sw-in\n")
        p = integrate.plan(self.ini, self.cfg())
        self.assertEqual(p.errors, [])
        integrate.apply(p)
        self.assertIn("HALFILE = machine_cmds.hal\n", self.read("machine.ini"))
        main = self.read("ecatsetup.hal")
        self.assertIn("net J0:pos-fb joint.0.motor-pos-cmd => x.pos-cmd\n", main)
        self.assertIn("net J0:homesw io.in-1 => joint.0.home-sw-in\n", main)
        self.assertNotIn("J0_switch.home-sw", main)
        self.assertIn("net J0:pos-fb J0_switch.cur-pos\n", main)


@unittest.skipIf(shutil.which(haltcl.TCLSH) is None, "tclsh is not installed")
class TestOwnFileNamedAsOurs(Folder):
    """An lcec configuration's own ethercat.hal (motmod, kinematics, lcec) is
    the user's file, not ecat's (a forum user's, 2026-11-28: Apply replaced
    it, and LinuxCNC lost motmod). Since 0.28 ecat's files are ecatsetup*.hal:
    the user's file keeps its name and is changed only where it clashes."""

    def setUp(self):
        super().setUp()
        self.write("machine.ini", INI.replace("HALFILE = machine.hal\nHALFILE = LIB:basic.hal\n",
                                              "HALFILE = ethercat.hal\n"))
        os.remove(os.path.join(self.dir.name, "machine.hal"))
        self.write("ethercat.hal", MACHINE + "initf lcec.activate servo-thread\n")

    def plan(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.set_joint(c, 1, "y", 50.0)
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        return c, p

    def halfiles(self):
        return [x.split("=", 1)[1].strip() for x in self.read("machine.ini").splitlines()
                if x.startswith("HALFILE")]

    def test_the_users_file_keeps_its_name(self):
        self.assertFalse(integrate.is_ours(self.dir.name, "ethercat.hal"))
        self.assertIn(os.path.join(self.dir.name, "ethercat.hal"), integrate.user_hal_files(self.ini))
        c, p = self.plan()
        self.assertEqual([(ch.name, ch.kind) for ch in p.changes], [
            ("ethercat.hal", "change"), ("ecatsetup-load.hal", "new"), ("ecatsetup.hal", "new"),
            ("machine.ini", "change")])
        integrate.apply(p)
        mine = self.read("ethercat.hal")
        # motion's lines stay, lcec's go (initf too: LinuxCNC 2.10's)
        self.assertIn("\nloadrt [EMCMOT]EMCMOT servo_period_nsec", mine)
        self.assertIn("\naddf motion-command-handler servo-thread", mine)
        self.assertIn(integrate.COMMENT + "loadrt lcec\n", mine)
        self.assertIn(integrate.COMMENT + "initf lcec.activate servo-thread\n", mine)
        self.assertTrue(self.read("ecatsetup.hal").startswith(integrate.HEADER_INI))
        self.assertEqual(self.halfiles(), ["ecatsetup-load.hal", "ethercat.hal", "ecatsetup.hal"])
        # written again: nothing changes
        _, p = self.plan()
        self.assertEqual(p.changes, [])


class TestOldNames(Folder):
    """A configuration written by 0.27.1 or before has ecat's files as
    ethercat-load.hal and ethercat.hal: Apply moves them to the new names,
    keeps the old ones as .bak, and the INI follows."""

    def setUp(self):
        super().setUp()
        self.c = cfg()
        integrate.set_joint(self.c, 0, "x", 100.0)
        p = integrate.plan(self.ini, self.c)
        integrate.apply(p)
        # as 0.27.1 left it: the same files under the old names
        for new, old in (("ecatsetup-load.hal", "ethercat-load.hal"), ("ecatsetup.hal", "ethercat.hal")):
            os.rename(os.path.join(self.dir.name, new), os.path.join(self.dir.name, old))
        self.write("machine.ini", self.read("machine.ini").replace("ecatsetup", "ethercat"))
        self.old_main = self.read("ethercat.hal")

    def halfiles(self):
        return [x.split("=", 1)[1].strip() for x in self.read("machine.ini").splitlines()
                if x.startswith("HALFILE")]

    def test_found_under_the_old_names(self):
        own = integrate.own_files(self.ini)
        self.assertEqual({k: os.path.basename(v) for k, v in own.items()},
                         {"load": "ethercat-load.hal", "main": "ethercat.hal"})
        self.assertNotIn(os.path.join(self.dir.name, "ethercat.hal"), integrate.user_hal_files(self.ini))
        self.assertEqual(integrate.target_names(self.ini),
                         {"load": "ecatsetup-load.hal", "main": "ecatsetup.hal"})

    def test_moved_to_the_new_names(self):
        p = integrate.plan(self.ini, self.c)
        self.assertEqual(p.errors, [])
        kinds = {ch.name: ch.kind for ch in p.changes}
        self.assertEqual(kinds["ethercat-load.hal"], "remove")
        self.assertEqual(kinds["ethercat.hal"], "remove")
        self.assertEqual(kinds["ecatsetup-load.hal"], "new")
        self.assertEqual(kinds["ecatsetup.hal"], "new")
        self.assertNotIn("machine.hal", kinds)          # the user's files are as they were
        integrate.apply(p)
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, "ethercat.hal")))
        self.assertEqual(self.read("ethercat.hal.bak"), self.old_main)
        self.assertEqual(self.read("ecatsetup.hal"), self.old_main)
        self.assertEqual(self.halfiles(), ["ecatsetup-load.hal", "machine.hal", "LIB:basic.hal",
                                           "ecatsetup.hal"])
        # written again: nothing changes
        self.assertEqual(integrate.plan(self.ini, self.c).changes, [])

    def test_a_hand_edit_of_an_old_file_is_said(self):
        self.write("ethercat.hal", self.old_main + "setp x.something 1\n")
        p = integrate.plan(self.ini, self.c)
        self.assertEqual(p.edited, ["ethercat.hal"])
        with self.assertRaises(ValueError):
            integrate.apply(p)


class TestNewNameTaken(Folder):
    """A file of the user's already named ecatsetup.hal (no header) is left
    alone: ecat's own file takes the next free name."""

    def setUp(self):
        super().setUp()
        self.write("ecatsetup.hal", "# mine\n")
        self.c = cfg()
        integrate.set_joint(self.c, 0, "x", 100.0)

    def test_next_free_name(self):
        self.assertEqual(integrate.target_names(self.ini)["main"], "ecatsetup-2.hal")
        p = integrate.plan(self.ini, self.c)
        self.assertIn(("ecatsetup-2.hal", "new"), [(ch.name, ch.kind) for ch in p.changes])
        self.assertTrue(any("ecatsetup.hal is a file of the machine's own" in n for n in p.notes), p.notes)
        integrate.apply(p)
        self.assertEqual(self.read("ecatsetup.hal"), "# mine\n")
        self.assertIn("HALFILE = ecatsetup-2.hal", self.read("machine.ini"))
        self.assertTrue(integrate.is_ours(self.dir.name, "ecatsetup-2.hal"))
        self.assertEqual(os.path.basename(integrate.own_files(self.ini)["main"]), "ecatsetup-2.hal")
        # written again: the name stays, nothing changes
        self.assertEqual(integrate.plan(self.ini, self.c).changes, [])


class TestTclConverted(Folder):
    """A .tcl HALFILE that connects pins ecatsetup.hal connects now is turned into a
    .hal file (the Tcl run once), and the lines are commented out there."""

    SIM = ("loadrt trivkins\n"
           "for {set j 0} {$j < $::KINS(JOINTS)} {incr j} {\n"
           "    net sim:j${j}.homesw sim-j.${j}.switch.home-sw => joint.${j}.home-sw-in\n"
           "    net sim:j${j}.other sim-j.${j}.pid.out => sim-j.${j}.mux.in\n"
           "}\n")

    def setUp(self):
        super().setUp()
        self.write("machine.ini", INI.replace("HALFILE = machine.hal\n", "HALFILE = sim.tcl\n")
                   .replace("HALFILE = LIB:basic.hal\n", "")
                   .replace("POSTGUI_HALFILE = postgui.hal\n", ""))
        self.write("sim.tcl", self.SIM)

    def cfg(self):
        c = cfg()
        c["slaves"][1]["process-data"]["inputs"] = [{"pdo": "0x1A00", "sm": 3, "entries": [
            {"object": "0x6000:01", "bits": 1, "type": "BOOL", "pin": "in-1", "hal-type": "bool"}]}]
        integrate.set_net(c, "io.in-1", ["joint.0.home-sw-in"])
        return c

    def test_converted_and_stable(self):
        p = integrate.plan(self.ini, self.cfg())
        self.assertEqual(p.errors, [])
        change = next(c for c in p.changes if c.name == "sim.hal")
        self.assertEqual(change.kind, "new")
        self.assertIn(integrate.COMMENT + "net sim:j0.homesw sim-j.0.switch.home-sw => "
                      "joint.0.home-sw-in\n", change.new)
        self.assertIn("net sim:j0.other sim-j.0.pid.out => sim-j.0.mux.in\n", change.new)
        self.assertIn("net sim:j1.homesw sim-j.1.switch.home-sw => joint.1.home-sw-in\n",
                      change.new)                       # joint 1 is not connected here: kept
        self.assertTrue(any("sim.tcl is turned into sim.hal" in n for n in p.notes), p.notes)
        integrate.apply(p)
        self.assertIn("HALFILE = sim.hal\n", self.read("machine.ini"))
        self.assertNotIn("HALFILE = sim.tcl", self.read("machine.ini"))
        self.assertEqual(self.read("sim.tcl"), self.SIM)        # the .tcl file is never changed
        again = integrate.plan(self.ini, self.cfg())
        self.assertEqual((again.changes, again.errors), ([], []))

    def test_not_over_an_existing_file(self):
        self.write("sim.hal", "# mine\n")
        p = integrate.plan(self.ini, self.cfg())
        self.assertTrue(any("sim.hal, which exists" in e for e in p.errors), p.errors)

    def test_not_when_nothing_clashes(self):
        c = self.cfg()
        integrate.set_net(c, "io.in-1", [])
        p = integrate.plan(self.ini, c)
        self.assertFalse(any(x.name == "sim.hal" for x in p.changes))
        self.assertIn("sim.tcl", self.read("machine.ini"))


class TestLinuxcncTree(Folder):
    """A configuration inside LinuxCNC's own files is written only after a warning."""

    def test_a_run_in_place_source_tree(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        os.makedirs(os.path.join(root.name, "scripts"))
        open(os.path.join(root.name, "scripts", "rip-environment"), "w").close()
        folder = os.path.join(root.name, "configs", "sim", "lathe")
        os.makedirs(folder)
        ini = os.path.join(folder, "lathe.ini")
        open(ini, "w").write(INI)
        for name in ("machine.hal", "postgui.hal"):
            open(os.path.join(folder, name), "w").close()
        self.assertIn("run-in-place source tree", integrate.linuxcnc_tree(ini))
        p = integrate.plan(ini, cfg())
        self.assertEqual(len(p.warnings), 1, p.warnings)
        self.assertIn("Copy the folder to ~/linuxcnc/configs", p.warnings[0])
        out = []
        integrate.describe(p, out.append)
        self.assertTrue(any(x.startswith("warning: lathe.ini is in LinuxCNC's own files")
                            for x in out))

    def test_the_users_own_folder_has_no_warning(self):
        self.assertIsNone(integrate.linuxcnc_tree(self.ini))
        self.assertEqual(integrate.plan(self.ini, cfg()).warnings, [])

    def test_installed_sample_configurations(self):
        self.assertIn("installed sample", integrate.linuxcnc_tree(
            "/usr/share/doc/linuxcnc/examples/sample-configs/sim/axis/axis.ini"))


class TestJointChecks(Folder):
    def test_scale_from(self):
        self.assertAlmostEqual(integrate.scale_from(10000, 5), 2000.0)
        self.assertAlmostEqual(integrate.scale_from(10000, 10, gear=3), 3000.0)
        with self.assertRaises(ValueError):
            integrate.scale_from(10000, 0)

    def test_joint_checks(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        self.write("machine.ini", INI + "MAX_VELOCITY = 50\nFERROR = 1\n")
        notes = integrate.joint_checks(self.ini, c)
        self.assertEqual(notes, ["[JOINT_0]MIN_FERROR is not set: LinuxCNC's default is used; set "
                                 "it for the machine (in machine units)"])
        # 50 mm/s at 100 counts/mm is 5000 counts/s
        notes = integrate.joint_checks(self.ini, c, {"x": 4000})
        self.assertIn("[JOINT_0]MAX_VELOCITY 50 units/s is 5000 counts/s, more than x's maximum "
                      "profile velocity (0x607F) of 4000 counts/s", notes)
        self.assertEqual(len(integrate.joint_checks(self.ini, c, {"x": 6000})), 1)
        self.write("machine.ini", INI.replace("SERVO_PERIOD = 1000000\n", ""))
        self.assertTrue(any("SERVO_PERIOD is not set" in n
                            for n in integrate.joint_checks(self.ini, c)))


class TestHomingIni(Folder):
    def test_drive_homing_needs_home_use_index(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        base = INI + "FERROR = 1\nMIN_FERROR = 1\n"
        self.write("machine.ini", base)
        self.assertEqual(integrate.joint_checks(self.ini, c), [])
        # a drive that homes the joint (modes: [hm]) needs the index homing
        c["slaves"][0]["cia402"]["modes"] = ["hm"]
        notes = integrate.joint_checks(self.ini, c)
        self.assertEqual(len(notes), 1)
        self.assertIn("[JOINT_0]HOME_USE_INDEX is not YES", notes[0])
        for value in ("YES", "yes", "1", "TRUE"):
            self.write("machine.ini", base + "HOME_USE_INDEX = %s\n" % value)
            self.assertEqual(integrate.joint_checks(self.ini, c), [], value)
        self.write("machine.ini", base + "HOME_USE_INDEX = NO\n")
        self.assertEqual(len(integrate.joint_checks(self.ini, c)), 1)


class TestHomecomp(Folder):
    """Homing through cia402_homecomp, chosen per joint beside index-enable."""

    def homecomp_cfg(self):
        c = cfg()
        c["slaves"][0]["cia402"]["modes"] = ["hm"]
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.set_joint_homing(c, 0, "homecomp")
        return c

    def test_choice_kept_and_checked(self):
        c = self.homecomp_cfg()
        self.assertEqual(integrate.joint_homing(c, 0), "homecomp")
        self.assertTrue(integrate.uses_homecomp(c))
        self.assertEqual([e for e in config.check(c) if "linuxcnc.joints" in e], [])
        integrate.set_joint(c, 0, "x", 50.0)          # a new scale keeps it
        self.assertEqual(integrate.joint_homing(c, 0), "homecomp")
        integrate.set_joint(c, 0, "y", 50.0)          # another drive does not
        self.assertEqual(integrate.joint_homing(c, 0), "index")
        c = self.homecomp_cfg()
        c["slaves"][0]["cia402"]["modes"] = []
        self.assertTrue(any("needs a drive that homes" in e for e in config.check(c)))
        c["linuxcnc"]["joints"][0]["homing"] = "index"
        self.assertTrue(any("homing must be homecomp" in e for e in config.check(c)))
        integrate.set_joint_homing(c, 0, "index")
        self.assertNotIn("homing", c["linuxcnc"]["joints"][0])

    def test_the_users_direct_lines_keep_the_module_out(self):
        # the user's own lines connect the joint straight to the drive: they
        # apply, and no pin of theirs is put on a second signal
        c = self.homecomp_cfg()
        with mock.patch.dict(os.environ, {"ECATSETUP_MODULE_DIR": self.lib.name}):
            open(os.path.join(self.lib.name, "cia402_homecomp.so"), "w").close()
            p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertTrue(any("joint.0.cia-pos-fb-in => x.pos-fb: not connected here: x.pos-fb is "
                            "on net x-pos-fb (machine.hal line 9)" in n for n in p.notes), p.notes)
        main = next(ch.new for ch in p.changes if ch.name == integrate.MAIN_FILE)
        for pin in ("x.pos-fb", "x.enable", "x.drv-fault", "joint.0.motor-pos-fb"):
            self.assertNotIn(pin + " ", main + " ")
            self.assertNotIn(pin + "\n", main)

    def test_apply_writes_the_module_between_joint_and_drive(self):
        # the joint's connections were the window's (an older version had moved
        # them): no line of the user's stands between joint and drive
        self.write("machine.hal", "".join(
            x for x in MACHINE.splitlines(keepends=True)
            if not x.startswith(("net x-", "                 => x.enable", "setp x.pos-scale"))))
        c = self.homecomp_cfg()
        with mock.patch.dict(os.environ, {"ECATSETUP_MODULE_DIR": self.lib.name}):
            open(os.path.join(self.lib.name, "cia402_homecomp.so"), "w").close()
            p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        self.assertEqual(p.warnings, [])
        integrate.apply(p)
        main = self.read("ecatsetup.hal")
        for line in ("net x-pos-cmd joint.0.motor-pos-cmd => x.pos-cmd",
                     "net x-pos-cmd joint.0.cia-pos-cmd",
                     "net x-pos-fb joint.0.cia-pos-fb-out => joint.0.motor-pos-fb",
                     "net x-pos-actual x.pos-fb => joint.0.cia-pos-fb-in",
                     # postgui.hal reads a signal x-enable: the joint's gets another name
                     "net ecat-x-enable joint.0.amp-enable-out => joint.0.cia-enable-in",
                     "net x-drive-enable joint.0.cia-enable-out => x.enable",
                     "net x-amp-fault x.drv-fault => joint.0.amp-fault-in",
                     "net x-amp-fault joint.0.cia-stat-fault",
                     "net x-home joint.0.cia-home => x.home",
                     "net x-homed x.stat-homed => joint.0.cia-stat-homed",
                     "net x-home-error x.home-error => joint.0.cia-stat-homing-error",
                     "net x-opmode x.opmode-display => joint.0.cia-opmode-display",
                     "setp joint.0.request-custom-homing 1",
                     "setp x.home-hold 1"):
            self.assertIn(line + "\n", main)
        self.assertNotIn("index-enable", main)
        ini = self.read("machine.ini")
        self.assertIn("[EMCMOT]\nHOMEMOD = cia402_homecomp\n", ini)
        # every pin on one signal only
        nets = {}
        for line in main.splitlines():
            t = line.split()
            if t[:1] == ["net"]:
                for pin in t[2:]:
                    if pin not in ("=>", "<=", "<=>"):
                        self.assertNotIn(pin, nets, line)
                        nets[pin] = t[1]
        # back to index-enable: the module's lines and HOMEMOD go
        integrate.set_joint_homing(c, 0, "index")
        integrate.apply(integrate.plan(self.ini, c))
        self.assertNotIn("cia-", self.read("ecatsetup.hal"))
        self.assertIn("index-enable", self.read("ecatsetup.hal"))
        self.assertNotIn("HOMEMOD", self.read("machine.ini"))

    def test_missing_module_is_a_warning(self):
        c = self.homecomp_cfg()
        with mock.patch.dict(os.environ, {"ECATSETUP_MODULE_DIR": self.lib.name}):
            p = integrate.plan(self.ini, c)
        self.assertTrue(any("no such module" in w for w in p.warnings), p.warnings)

    def test_module_lines_left_after_switching_back(self):
        c = self.homecomp_cfg()
        self.write("machine.hal", MACHINE + "setp joint.0.cia-timeout-ms 120000  # mine\n")
        with mock.patch.dict(os.environ, {"ECATSETUP_MODULE_DIR": self.lib.name}):
            open(os.path.join(self.lib.name, "cia402_homecomp.so"), "w").close()
            self.assertEqual(integrate.plan(self.ini, c).warnings, [])
            integrate.set_joint_homing(c, 0, "index")
            w = integrate.plan(self.ini, c).warnings
        self.assertEqual(len(w), 1)
        self.assertIn("machine.hal line 16 uses joint.0.cia-timeout-ms", w[0])

    def test_user_homemod_left_alone(self):
        self.write("machine.ini", INI.replace("[EMCMOT]\n", "[EMCMOT]\nHOMEMOD = myhoming\n"))
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.apply(integrate.plan(self.ini, c))
        self.assertIn("HOMEMOD = myhoming", self.read("machine.ini"))

    def test_home_use_index_note(self):
        c = self.homecomp_cfg()
        base = INI + "FERROR = 1\nMIN_FERROR = 1\n"
        self.write("machine.ini", base)
        self.assertEqual(integrate.joint_checks(self.ini, c), [])
        self.write("machine.ini", base + "HOME_USE_INDEX = YES\n")
        self.assertIn("set it to NO", integrate.joint_checks(self.ini, c)[0])


class TestCommTimeout(Folder):
    """[EMCMOT]COMM_TIMEOUT at least MIN_COMM_TIMEOUT: task waits only that long for
    motion while the HAL files load, ecat's with a bus scan (QtPlasma, 2026-12-15)."""

    def emcmot(self):
        text = self.read("machine.ini")
        return text.split("[EMCMOT]\n", 1)[1].split("\n[", 1)[0]

    def applied(self):
        p = integrate.plan(self.ini, cfg())
        integrate.apply(p)
        return p

    def test_added_when_missing(self):
        p = self.applied()
        self.assertEqual(self.emcmot(), "SERVO_PERIOD = 1000000\nCOMM_TIMEOUT = 3.0\n")
        self.assertTrue(any("COMM_TIMEOUT: 1 s becomes 3 s" in n for n in p.notes), p.notes)
        # written again: nothing to change, nothing said
        p = integrate.plan(self.ini, cfg())
        self.assertFalse(any("COMM_TIMEOUT" in n for n in p.notes))
        self.assertNotIn("machine.ini", [c.name for c in p.changes])

    def test_a_short_one_raised_in_its_place(self):
        self.write("machine.ini", INI.replace("[EMCMOT]\n", "[EMCMOT]\nCOMM_TIMEOUT =     1.0\n", 1))
        self.applied()
        self.assertEqual(self.emcmot(), "COMM_TIMEOUT =     3.0\nSERVO_PERIOD = 1000000\n")

    def test_a_longer_one_stays(self):
        self.write("machine.ini", INI.replace("[EMCMOT]\n", "[EMCMOT]\nCOMM_TIMEOUT = 5\n", 1))
        p = self.applied()
        self.assertEqual(self.emcmot(), "COMM_TIMEOUT = 5\nSERVO_PERIOD = 1000000\n")
        self.assertFalse(any("COMM_TIMEOUT" in n for n in p.notes))

    def test_no_emcmot_section_no_line(self):
        self.write("machine.ini", INI.replace("[EMCMOT]\nSERVO_PERIOD = 1000000\n\n", "", 1))
        p = self.applied()
        self.assertNotIn("COMM_TIMEOUT", self.read("machine.ini"))
        self.assertFalse(any("COMM_TIMEOUT" in n for n in p.notes))


class TestKnownPins(unittest.TestCase):
    def test_orient_fault_is_a_sint_input(self):
        self.assertEqual(integrate.known_pin("spindle.0.orient-fault"), ("sint", "in"))
        self.assertIsNone(integrate.known_pin("spindle.0.orient-fault-in"))

    def test_no_lube_pins_in_2_10(self):
        # iocontrol.0.lube and lube_level are gone from LinuxCNC 2.10 (also halui's)
        for pin in ("iocontrol.0.lube", "iocontrol.0.lube_level", "halui.lube.on"):
            self.assertIsNone(integrate.known_pin(pin), pin)


class TestParams(Folder):
    """linuxcnc.params: slave parameters given a value in ecatsetup.hal."""

    def cfg(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        c["slaves"][-1]["encoders"] = [{"name": "enc", "index": "0x6010"}]
        return c

    def test_offered_and_checked(self):
        from ecatsetup import halpins
        c = self.cfg()
        known = halpins.parameters(c)
        self.assertEqual(known["y.enc.pos-scale"], ("real", 1.0))
        self.assertEqual(known["y.enc.velocity-window-ms"], ("uint", 10))
        self.assertEqual(known["x.auto-fault-reset"], ("bool", True))
        # a joint sets its drive's pos-scale; the master's parameters are not offered
        self.assertNotIn("x.pos-scale", known)
        self.assertFalse([k for k in known if k.startswith("ecat.")])
        self.assertEqual(halpins.encoder_scales(c), ["y.enc.pos-scale"])
        for bad in ({"pin": "x.pos-scale", "value": 5.0},
                    {"pin": "ecat.0.pll-step", "value": 5},
                    {"pin": "y.enc.pos-scale", "value": 0},
                    {"pin": "y.enc.pos-scale", "value": "4096"},
                    {"pin": "y.enc.velocity-window-ms", "value": -1},
                    {"pin": "x.auto-fault-reset", "value": 1}):
            c2 = self.cfg()
            c2.setdefault("linuxcnc", {})["params"] = [bad]
            self.assertTrue([e for e in config.check(c2) if "linuxcnc.params" in e], bad)
        integrate.set_param(c, "y.enc.pos-scale", -4096.0)
        integrate.set_param(c, "x.auto-fault-reset", False)
        integrate.set_param(c, "y.enc.velocity-window-ms", 20)
        # (the made-up encoder has no counter mapped: that error is not ours)
        self.assertEqual([e for e in config.check(c) if "linuxcnc.params" in e], [])

    def test_written_into_ecatsetup_hal_and_a_clash_is_said(self):
        c = self.cfg()
        integrate.set_param(c, "y.enc.pos-scale", 4096.0)
        integrate.set_param(c, "x.auto-fault-reset", False)
        integrate.set_param(c, "y.enc.velocity-window-ms", 20)
        self.write("machine.hal", MACHINE + "setp y.enc.pos-scale 1000\n")
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        # in ecatsetup-load.hal, before the user's files: the user's own line applies
        load = next(ch.new for ch in p.changes if ch.name == "ecatsetup-load.hal")
        for line in ("setp y.enc.pos-scale 4096.0", "setp x.auto-fault-reset FALSE",
                     "setp y.enc.velocity-window-ms 20"):
            self.assertIn("\n" + line + "\n", load)
        self.assertGreater(load.index("# parameters"), load.index("setp x.pos-scale [JOINT_0]SCALE"))
        self.assertNotIn("setp", next(ch.new for ch in p.changes if ch.name == "ecatsetup.hal"))
        self.assertIn("y.enc.pos-scale is set in machine.hal line 16 too (to 1000): that line "
                      "applies in LinuxCNC, not the window's 4096.0", p.notes)
        self.assertFalse([n for n in p.notes if "x.auto-fault-reset is set" in n])

    def test_removed_again(self):
        c = self.cfg()
        integrate.set_param(c, "y.enc.pos-scale", 4096.0)
        self.assertEqual(integrate.params(c), [{"pin": "y.enc.pos-scale", "value": 4096.0}])
        integrate.set_param(c, "y.enc.pos-scale", None)
        self.assertEqual(integrate.params(c), [])
        self.assertEqual([j["joint"] for j in c["linuxcnc"]["joints"]], [0])
        p = integrate.plan(self.ini, c)
        main = next(ch.new for ch in p.changes if ch.name == "ecatsetup.hal")
        self.assertNotIn("# parameters", main)


class TestNoYaml(Folder):
    """ethercat.yaml is not written since 1.0: only read, to be moved into the INI file."""

    def test_the_plan_refuses_a_file_of_its_own(self):
        p = integrate.plan(self.ini, cfg(), "ethercat.yaml")
        self.assertEqual(p.errors, ["ethercat.yaml is not written since 1.0: the configuration goes into "
                                    "the INI file's [ETHERCAT]"])
        self.assertEqual(p.changes, [])
        self.assertEqual(integrate.plan(self.ini, cfg()).errors, [])     # the INI file itself

    def test_config_write_refuses_it(self):
        path = os.path.join(self.dir.name, "ethercat.yaml")
        with self.assertRaisesRegex(ValueError, "ethercat.yaml is not written since 1.0"):
            config.write(cfg(), path)
        self.assertFalse(os.path.exists(path))
        config.write(cfg(), os.path.join(self.dir.name, "bus.ini"))      # an INI file of the bus alone

    def test_an_old_file_is_still_read(self):
        path = os.path.join(self.dir.name, "ethercat.yaml")
        with open(path, "w") as f:
            f.write(config.dumps(cfg()))
        self.assertEqual([s["name"] for s in config.load(path)["slaves"]], ["x", "io", "y"])


class TestScaleInIni(Folder):
    """The joints' scales live in the INI file ([JOINT_n]SCALE), not in [ETHERCAT]."""

    def setUp(self):
        super().setUp()
        self.write("machine.ini", INI + "\n[ETHERCAT]\nCONFIG = ethercat.yaml\n")
        self.yaml = os.path.join(self.dir.name, "ethercat.yaml")

    def written(self, c):
        """The machine with c written into its INI file (the scales into [JOINT_n])."""
        integrate.apply(integrate.plan(self.ini, c), overwrite_edited=True)

    def test_set_in_the_ini_file(self):
        texts = integrate.scale_texts(self.ini, {0: 100.0, 1: 2000.0, 2: 66.666666})
        text = texts[self.ini]
        self.assertIn("[JOINT_0]\nTYPE = LINEAR\nSCALE = 100\n", text)     # the same number: as it was
        self.assertIn("\n[JOINT_1]\nSCALE = 2000.0\n", text)                # a section added
        self.assertIn("\n[JOINT_2]\nSCALE = 66.666666\n", text)
        texts = integrate.scale_texts(self.ini, {0: 400.0})
        self.assertIn("[JOINT_0]\nTYPE = LINEAR\nSCALE = 400.0\n", texts[self.ini])
        self.assertEqual(integrate.scale_texts(self.ini, {0: 100.0}), {})   # nothing changes

    def test_in_an_included_file(self):
        self.write("joints.inc", "[JOINT_0]\nTYPE = LINEAR\nSCALE = 5\n")
        self.write("machine.ini", INI.replace("[JOINT_0]\nTYPE = LINEAR\nSCALE = 100\n", "")
                   + "#INCLUDE joints.inc\n[ETHERCAT]\nCONFIG = ethercat.yaml\n")
        self.assertEqual(integrate.ini_scales(self.ini), {0: 5.0})
        written = integrate.write_scales(self.ini, {0: 7.5})
        self.assertEqual(written, [os.path.join(self.dir.name, "joints.inc")])
        self.assertIn("SCALE = 7.5\n", self.read("joints.inc"))
        self.assertIn("SCALE = 5\n", self.read("joints.inc.bak"))

    def test_session_reads_and_writes_the_ini_file(self):
        from ecatsetup import session
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        self.written(c)
        self.assertNotIn("scale", self.read("machine.ini").split("[ETHERCAT]")[1].split("\n[")[0])
        s = session.Session(ini_path=self.ini)
        s.load(self.ini)
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 100.0)
        self.assertFalse(s.dirty)
        integrate.set_joint(s.cfg, 0, "x", 250.0)
        s.save()
        self.assertEqual(integrate.ini_scales(self.ini), {0: 250.0})
        self.assertNotIn("scale", self.read("machine.ini").split("[ETHERCAT]")[1].split("\n[")[0])
        self.assertIn("SCALE = 100\n", self.read("machine.ini.bak"))
        self.assertEqual(s.changed_on_disk(), [])

    def test_an_older_yaml_gives_its_scale_to_the_ini_file(self):
        from ecatsetup import session
        c = cfg()
        integrate.set_joint(c, 0, "x", 400.0)
        with open(self.yaml, "w") as f:                     # with scale: 400.0, as up to 0.29
            f.write(config.dumps(c))
        s = session.Session(ini_path=self.ini)
        s.load(self.yaml)
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 400.0)
        p = integrate.plan(self.ini, s.cfg)
        self.assertIn("[JOINT_0]SCALE: 100.0 in the INI file becomes 400.0, the joint's scale",
                      p.notes)
        integrate.apply(p)
        self.assertEqual(integrate.ini_scales(self.ini), {0: 400.0})

    def test_a_file_changed_on_disk_is_read_again(self):
        from ecatsetup import session
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        self.written(c)
        s = session.Session(ini_path=self.ini)
        s.load(self.ini)
        self.assertEqual(s.changed_on_disk(), [])
        # the user changes the scale in the INI file with an editor
        self.write("machine.ini", self.read("machine.ini").replace("SCALE = 100", "SCALE = 2000"))
        os.utime(self.ini, ns=(1, 1))
        self.assertEqual(s.changed_on_disk(), [self.ini])
        s.reload()
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 2000.0)
        self.assertEqual(s.changed_on_disk(), [])

    @unittest.skipIf(gui is None, "no PyQt5")
    def test_the_window_reads_again(self):
        from ecatsetup import session
        self.app = QApplication.instance() or QApplication([])
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        self.written(c)
        s = session.Session(ini_path=self.ini)
        s.load(self.ini)
        w = gui.MainWindow(s)
        self.addCleanup(w.close)
        self.write("machine.ini", self.read("machine.ini").replace("SCALE = 100", "SCALE = 2000"))
        os.utime(self.ini, ns=(1, 1))
        with mock.patch.object(gui.QMessageBox, "question") as asked:
            w.check_disk()
        asked.assert_not_called()                       # nothing changed here: read again
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 2000.0)
        # changes here not saved: asked first; Keep mine keeps them and asks no more
        integrate.set_joint(s.cfg, 0, "x", 300.0)
        self.write("machine.ini", self.read("machine.ini").replace("SCALE = 2000", "SCALE = 50"))
        os.utime(self.ini, ns=(2, 2))
        with mock.patch.object(gui.QMessageBox, "question", return_value=gui.QMessageBox.No) as asked:
            w.check_disk()
            w.check_disk()
        self.assertEqual(asked.call_count, 1)
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 300.0)
        os.utime(self.ini, ns=(3, 3))
        with mock.patch.object(gui.QMessageBox, "question", return_value=gui.QMessageBox.Yes):
            w.check_disk()
        self.assertEqual(integrate.joints(s.cfg)[0]["scale"], 50.0)
        s.saved = s.cfg


class TestSettingParams(Folder):
    """Settings from HAL parameters: param: makes <slave>.<param>, hal-value: is what
    ecatsetup-load.hal sets it to (docs/reference.md, settings)."""

    def cfg(self, **kw):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        st = {"object": "0x2009:00", "type": "UINT", "value": 6400, "param": "command-filter",
              "hal-value": "[JOINT_0]COMMAND_FILTER"}
        st.update(kw)
        c["slaves"][0]["settings"].append(st)
        return c

    def test_checked(self):
        from ecatsetup import halpins
        c = self.cfg()
        self.assertEqual(config.check(c), [])
        self.assertEqual(halpins.pins(c)["x.command-filter"], ("uint", "rw"))
        # not offered for linuxcnc.params: its hal-value sets it
        self.assertNotIn("x.command-filter", halpins.parameters(c))
        self.assertEqual(halpins.pins(self.cfg(param=True))["x.sdo-2009-00"], ("uint", "rw"))
        self.assertEqual(halpins.pins(self.cfg(type="REAL", value=1.5))["x.command-filter"], ("real", "rw"))
        for kw, text in (({"param": "a b"}, "is not a HAL name"),
                         ({"param": "pos-scale"}, "is a pin or parameter of the slave already"),
                         ({"value": None, "data": "01 02"}, "param needs a type"),
                         ({"object": "0x607A:00"}, "is in the process data"),
                         ({"param": None}, "hal-value needs param"),
                         ({"hal-value": "1 2"}, "is not a HAL value")):
            c = self.cfg(**kw)
            st = c["slaves"][0]["settings"][-1]
            for k in [k for k, v in st.items() if v is None]:
                del st[k]
            self.assertTrue([e for e in config.check(c) if text in e], (kw, config.check(c)))
        # no value: the slave's own (with param only)
        c = self.cfg(value=None)
        del c["slaves"][0]["settings"][-1]["value"]
        self.assertEqual(config.check(c), [])
        del c["slaves"][0]["settings"][-1]["param"]
        del c["slaves"][0]["settings"][-1]["hal-value"]
        self.assertTrue([e for e in config.check(c) if "has neither value nor data" in e], config.check(c))
        # the drive's mode, and a drive that homes: its homing values
        c = cfg()
        c["slaves"][0]["settings"][0]["param"] = True
        self.assertTrue([e for e in config.check(c) if "the drive's mode follows cia402.mode" in e])
        for o, t in (("0x6098:00", "SINT"), ("0x6099:02", "UDINT"), ("0x607C:00", "DINT")):
            c = self.cfg(object=o, type=t)
            self.assertEqual([e for e in config.check(c) if "homing card" in e], [])     # no hm: allowed
            c["slaves"][0]["cia402"]["modes"] = ["hm"]
            self.assertTrue([e for e in config.check(c) if "homing is set on the homing card" in e], o)

    def test_written_into_ecatsetup_hal(self):
        self.write("machine.hal", MACHINE + "setp x.command-filter 100\n")
        c = self.cfg()
        c["slaves"][0]["settings"].append({"object": "0x2011:00", "type": "BOOL", "value": 0, "param": "own"})
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.errors, [])
        main = next(ch.new for ch in p.changes if ch.name == "ecatsetup-load.hal")
        self.assertIn("\nsetp x.command-filter [JOINT_0]COMMAND_FILTER\n", main)
        self.assertNotIn("x.own", main)         # no hal-value: the user's own HAL files set it
        # the INI file lacks the key: said, not written (the INI file is the user's)
        self.assertTrue([n for n in p.notes if "[JOINT_0]COMMAND_FILTER, which is not in the INI file" in n])
        self.assertIn("x.command-filter is set in machine.hal line 16 too (to 100): that line "
                      "applies in LinuxCNC, not [JOINT_0]COMMAND_FILTER", p.notes)
        ini = next((ch.new for ch in p.changes if ch.name == "machine.ini"), "")
        self.assertNotIn("COMMAND_FILTER", ini)
        self.write("machine.ini", INI + "COMMAND_FILTER = 2000\n")
        p = integrate.plan(self.ini, c)
        self.assertFalse([n for n in p.notes if "not in the INI file" in n])

    def test_a_parameter_taken_away_is_said(self):
        # param: taken off the setting: the user's setp of it would stop LinuxCNC
        self.write("machine.hal", MACHINE + "setp x.command-filter 100\n")
        p = integrate.plan(self.ini, self.cfg())
        self.assertFalse([w for w in p.warnings if "command-filter" in w])
        p = integrate.plan(self.ini, self.cfg(param=False, **{"hal-value": None}))
        self.assertTrue(any(w.startswith("machine.hal line 16 uses x.command-filter, which the "
                                         "configuration does not have") for w in p.warnings), p.warnings)

    def test_set_in_a_postgui_file_comes_a_moment_later(self):
        # the drive gets the start value when the master starts, this one as a change
        self.write("postgui.hal", POSTGUI + "setp x.command-filter 100\n")
        p = integrate.plan(self.ini, self.cfg())
        self.assertIn("postgui.hal line 2 sets x.command-filter in a POSTGUI file, read after the "
                      "master has started: the drive gets the start value first and this one a "
                      "moment later. Set it in a HALFILE (or with hal-value in the window) for the "
                      "drive to start with it", p.notes)
        self.assertEqual(p.warnings, [])
        # in a HALFILE it is in time
        self.write("postgui.hal", POSTGUI)
        self.write("machine.hal", MACHINE + "setp x.command-filter 100\n")
        p = integrate.plan(self.ini, self.cfg())
        self.assertFalse([n for n in p.notes if "POSTGUI" in n])

    def test_a_number_and_none(self):
        p = integrate.plan(self.ini, self.cfg(**{"hal-value": 2000}))
        main = next(ch.new for ch in p.changes if ch.name == "ecatsetup-load.hal")
        self.assertIn("\nsetp x.command-filter 2000\n", main)
        self.assertFalse([n for n in p.notes if "not in the INI file" in n])
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        main = next(ch.new for ch in integrate.plan(self.ini, c).changes if ch.name == "ecatsetup-load.hal")
        self.assertNotIn("settings written at start", main)
