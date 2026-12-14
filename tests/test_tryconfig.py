"""Tests of the configuration to try the bus in (tryconfig, Make a
configuration to try..., --try-config).

Run with: python3 -m unittest discover -s tests
"""

import contextlib
import copy
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_integrate  # noqa: E402,F401  (the environment: quirks, state, series)
from test_integrate import cfg  # noqa: E402

from ecatsetup import __main__ as cli, config, halcheck, integrate, tryconfig  # noqa: E402

try:
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from ecatsetup import gui, session
except ImportError:      # pragma: no cover
    gui = None


def drives(n):
    """A configuration with n CSP drives (d0, d1, ...) and an I/O slave."""
    c = cfg()
    x = c["slaves"][0]
    c["slaves"] = [s for s in c["slaves"] if s.get("profile") != "cia402"]
    for i in range(n):
        d = copy.deepcopy(x)
        d.update(position=10 + i, name="d%d" % i)
        c["slaves"].append(d)
    return c


class Dir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "try")

    def read(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return f.read()

    def made(self, c):
        p = tryconfig.make(c, self.dir)
        self.assertEqual(p.errors, [])
        ini, written = tryconfig.write(p)
        return p, ini, written


class TestMake(Dir):
    def test_a_joint_per_drive_in_bus_order_with_a_guessed_scale(self):
        p, ini, written = self.made(drives(3))
        self.assertEqual(p.letters, "XYZ")
        self.assertEqual(p.guessed, [0, 1, 2])
        self.assertEqual(p.simulated, [])
        self.assertEqual(sorted(os.listdir(self.dir)), sorted(
            ["ecat-try.ini", "machine.hal", "tool.tbl", "ethercat.yaml",
             integrate.LOAD_FILE, integrate.MAIN_FILE]))     # no .bak in a new folder
        text = self.read("ecat-try.ini")
        for line in ("DISPLAY = axis", "COORDINATES = X Y Z", "KINEMATICS = trivkins coordinates=XYZ",
                     "JOINTS = 3", "CONFIG = ethercat.yaml", "SERVO_PERIOD = 1000000",
                     "HOME_SEARCH_VEL = 0", "THE E-STOP IS ONLY IN THE PROGRAM"):
            self.assertIn(line, text)
        # the scale under the note that it is a guess, 10000 counts per 5 mm
        self.assertIn("SCALE is a guess: 10000 counts per motor revolution, 5 mm per "
                      "revolution\nSCALE = 2000", text)
        # ecat's files first and last, the machine's in between
        hal = [l for l in text.splitlines() if l.startswith("HALFILE")]
        self.assertEqual(hal, ["HALFILE = " + integrate.LOAD_FILE, "HALFILE = machine.hal",
                               "HALFILE = " + integrate.MAIN_FILE])
        main = self.read(integrate.MAIN_FILE)
        for n in range(3):
            self.assertIn("joint.%d.motor-pos-cmd => d%d.pos-cmd" % (n, n), main)
        self.assertNotIn("motor-pos-fb", self.read("machine.hal"))
        # the scales are the INI file's, not the configuration's
        self.assertEqual(config.load(os.path.join(self.dir, "ethercat.yaml"))["linuxcnc"]["joints"],
                         [{"joint": n, "slave": "d%d" % n} for n in range(3)])
        self.assertEqual(halcheck.check(ini, config.load(os.path.join(self.dir, "ethercat.yaml"))), [])

    def test_a_rotary_axis_guessed_in_degrees(self):
        p, _, _ = self.made(drives(4))
        self.assertEqual(p.letters, "XYZA")
        text = self.read("ecat-try.ini")
        self.assertIn("[JOINT_3]\n# d3. SCALE is a guess: 10000 counts per motor revolution, "
                      "360 degrees per revolution\nSCALE = 27.7777", text)
        self.assertIn("TYPE = ANGULAR", text)

    def test_no_drive_one_simulated_joint(self):
        p, ini, _ = self.made(drives(0))
        self.assertEqual((p.letters, p.simulated), ("X", [0]))
        self.assertTrue(any("no drive runs in CSP" in n for n in p.notes))
        self.assertIn("net j0-sim joint.0.motor-pos-cmd => joint.0.motor-pos-fb", self.read("machine.hal"))
        self.assertEqual(halcheck.check(ini, config.load(os.path.join(self.dir, "ethercat.yaml"))), [])

    def test_the_joints_it_has_are_kept_and_the_rest_of_linuxcnc_left_out(self):
        c = drives(2)
        integrate.set_joint(c, 0, "d1", 400.0)
        integrate.set_joint(c, 2, "d0", 1.0)
        integrate.set_net(c, "io.out-1", ["qtplasmac.torch-on"], "torch")
        p, _, _ = self.made(c)
        self.assertEqual((p.letters, p.simulated, p.guessed), ("XYZ", [1], [2]))
        self.assertTrue(any("left out: linuxcnc.nets" in n for n in p.notes))
        text = self.read("ecat-try.ini")
        self.assertIn("[JOINT_0]\n# d1\nSCALE = 400", text)
        self.assertIn("[JOINT_2]\n# d0. SCALE is a guess", text)
        self.assertNotIn("qtplasmac", self.read(integrate.MAIN_FILE))
        self.assertIn("net j1-sim joint.1.motor-pos-cmd => joint.1.motor-pos-fb", self.read("machine.hal"))
        # the configuration it was made from is not changed
        self.assertEqual(c["linuxcnc"]["joints"][1], {"joint": 2, "slave": "d0", "scale": 1.0})

    def test_a_new_folder_only(self):
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, "mine.ini"), "w") as f:
            f.write("[EMC]\n")
        p = tryconfig.make(drives(1), self.dir)
        self.assertTrue(any("not empty" in e for e in p.errors))
        with self.assertRaises(ValueError):
            tryconfig.write(p)
        self.assertEqual(os.listdir(self.dir), ["mine.ini"])
        # the default folder is the first free one
        parent = self.tmp.name
        os.makedirs(os.path.join(parent, "ecat-try"))
        os.makedirs(os.path.join(parent, "ecat-try-2"))
        self.assertEqual(tryconfig.free_folder(parent), os.path.join(parent, "ecat-try-3"))

    def test_too_many_joints(self):
        c = drives(1)
        integrate.set_joint(c, 9, "d0", 1.0)
        self.assertTrue(any("at most 9 joints" in e for e in tryconfig.make(c, self.dir).errors))

    def test_put_right_afterwards_like_any_configuration(self):
        """The order swapped and written again, as the Joints card and Write do:
        only ecat's own files and the scales change, nothing is commented."""
        _, ini, _ = self.made(drives(2))
        machine = self.read("machine.hal")
        c = config.load(os.path.join(self.dir, "ethercat.yaml"))
        integrate.fill_scales(ini, c)
        integrate.set_joint(c, 0, "d1", -2000.0)
        integrate.set_joint(c, 1, "d0", 2000.0)
        p = integrate.plan(ini, c)
        self.assertEqual(p.errors, [])
        self.assertEqual(p.commented, [])
        integrate.apply(p)
        main = self.read(integrate.MAIN_FILE)
        self.assertIn("joint.0.motor-pos-cmd => d1.pos-cmd", main)
        self.assertIn("joint.1.motor-pos-cmd => d0.pos-cmd", main)
        self.assertEqual(self.read("machine.hal"), machine)
        self.assertEqual(integrate.ini_scales(ini), {0: -2000.0, 1: 2000.0})


class TestCommandLine(Dir):
    def run_cli(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["ecatsetup"] + list(argv)), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as e:
                cli.main()
        return e.exception.code, out.getvalue()

    def test_try_config(self):
        src = os.path.join(self.tmp.name, "bus.yaml")
        config.write(drives(2), src)
        with mock.patch("builtins.input", side_effect=EOFError):
            code, _ = self.run_cli("--try-config", src, self.dir)
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(self.dir))
        code, out = self.run_cli("--try-config", src, self.dir, "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("X: d0, scale guessed", out)
        self.assertIn("e-stop is only in the program", out)
        self.assertIn("CONFIG = bus.yaml", self.read("ecat-try.ini"))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "bus.yaml")))
        code, out = self.run_cli("--try-config", src, self.dir, "--yes")
        self.assertEqual(code, 1)
        self.assertIn("not empty", out)


@unittest.skipIf(gui is None, "PyQt5 is not installed")
class TestWindow(Dir):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_made_and_opened_as_the_machine(self):
        s = session.Session()
        s.cfg = drives(2)
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        self.assertEqual(gui.guide_step(w, "ini")[1], ("Make a configuration to try...", "tryconfig"))
        with mock.patch.object(tryconfig, "free_folder", return_value=self.dir), \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as ask, \
                mock.patch.object(QMessageBox, "information"), \
                mock.patch.object(w, "ask_save", return_value=True):
            w.go("tryconfig")
        self.assertIn("e-stop is only in the program", ask.call_args[0][2])
        self.assertEqual(s.ini_path, os.path.join(self.dir, "ecat-try.ini"))
        self.assertEqual(s.path, os.path.join(self.dir, "ethercat.yaml"))
        self.assertEqual({j["joint"]: j["scale"] for j in integrate.joints(s.cfg)}, {0: 2000.0, 1: 2000.0})
        # nothing left to write: the files are as the window would write them
        self.assertIsNone(w.linuxcnc_stale())
