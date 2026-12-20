"""Tests of exporting ecat's HAL files without a LinuxCNC configuration
(integrate.export_hal, the HAL & LinuxCNC page's Export HAL files,
--export-hal).

Run with: python3 -m unittest discover -s tests
"""

import contextlib
import io
import os
# the user's own settings.yaml (theme, language) must not count
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_integrate  # noqa: E402  (the environment: quirks, state, series)
from test_integrate import cfg  # noqa: E402

from ecatsetup import __main__ as cli, config, halcheck, integrate  # noqa: E402
os.environ.setdefault("ECATSETUP_TERMS", "master")    # the command line takes the terms of the setting

try:
    from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox
    from ecatsetup import gui, session
except ImportError:      # pragma: no cover
    gui = None

# a configuration with nothing of its own on the slaves' pins: Write gives
# what export gives (no axis letters: the joints' signals are j<n>-...)
BARE_INI = """\
[EMCMOT]
SERVO_PERIOD = 1000000

[KINS]
JOINTS = 2
KINEMATICS = trivkins

[HAL]
HALFILE = core.hal

[JOINT_0]
SCALE = 100

[JOINT_1]
SCALE = 200
"""
CORE = """\
loadrt [KINS]KINEMATICS
loadrt [EMCMOT]EMCMOT servo_period_nsec=[EMCMOT]SERVO_PERIOD num_joints=[KINS]JOINTS
addf motion-command-handler servo-thread
addf motion-controller servo-thread
"""


def machine_cfg():
    """Two joints, a net to a LinuxCNC pin, a parameter, a setting from the INI file."""
    c = cfg()
    integrate.set_joint(c, 0, "x", 100.0)
    integrate.set_joint(c, 1, "y", 200.0)
    integrate.set_net(c, "io.out-1", ["motion.digital-out-00"], "io-out")
    c["slaves"][0]["settings"].append(
        {"object": "0x2009:00", "type": "UINT", "value": 6400, "param": "command-filter",
         "hal-value": "[JOINT_0]COMMAND_FILTER"})
    return c


class Dir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name

    def read(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return f.read()


class TestExport(Dir):
    def test_the_same_files_as_write_in_a_configuration_of_their_own(self):
        cfgdir = os.path.join(self.dir, "machine")
        os.mkdir(cfgdir)
        for name, text in (("machine.ini", BARE_INI), ("core.hal", CORE)):
            with open(os.path.join(cfgdir, name), "w") as f:
                f.write(text)
        c = machine_cfg()
        written = {x.name: x.new for x in integrate.plan(os.path.join(cfgdir, "machine.ini"), c,
                                                         "machine.ini").changes}
        exported = {x.name: x.new for x in integrate.export_hal(c, None).changes}
        for name in (integrate.LOAD_FILE, integrate.MAIN_FILE):
            self.assertEqual(exported[name], written[name], name)
        main = exported[integrate.MAIN_FILE]
        self.assertIn("net j0-pos-cmd joint.0.motor-pos-cmd => x.pos-cmd", main)
        self.assertIn("net j1-pos-fb y.pos-fb => joint.1.motor-pos-fb", main)
        self.assertIn("net io-out motion.digital-out-00 => io.out-1", main)
        load = exported[integrate.LOAD_FILE]
        self.assertIn("loadrt ecat config=$(INI_FILE_NAME)", load)
        self.assertIn("setp x.pos-scale [JOINT_0]SCALE", load)
        self.assertIn("setp x.command-filter [JOINT_0]COMMAND_FILTER", load)

    def test_written_into_a_folder(self):
        c = machine_cfg()
        p = integrate.export_hal(c, self.dir)
        self.assertEqual(p.errors, [])
        self.assertEqual(sorted(x.name for x in p.changes),
                         sorted([integrate.LOAD_FILE, integrate.MAIN_FILE, integrate.INI_SNIPPET]))
        integrate.apply(p)
        ini = self.read(integrate.INI_SNIPPET)
        for line in ("[ETHERCAT]\n", "\nSLAVE = ", "HALFILE = ecatsetup-load.hal",
                     "HALFILE = ecatsetup.hal", "[JOINT_1]\nSCALE = 200", "#   [JOINT_0]COMMAND_FILTER"):
            self.assertIn(line, ini)
        self.assertNotIn("CONFIG =", ini)
        self.assertLess(ini.index("HALFILE = ecatsetup-load.hal"), ini.index("HALFILE = ecatsetup.hal"))
        self.assertNotIn("HOMEMOD", ini)
        # the bus in the snippet is the configuration's, without the wiring and the scales
        from ecatsetup import halwiring, iniconfig
        self.assertEqual(iniconfig.parse(ini), config.canonical_hal_types(
            halwiring.without_wiring(integrate.without_scales(c))))
        # again: nothing to change
        self.assertEqual(integrate.export_hal(c, self.dir).changes, [])

    def test_a_hand_edit_is_named(self):
        c = machine_cfg()
        integrate.apply(integrate.export_hal(c, self.dir))
        with open(os.path.join(self.dir, integrate.MAIN_FILE), "a") as f:
            f.write("net mine x.pos-fb\n")
        integrate.set_joint(c, 1, "y", 300.0)
        p = integrate.export_hal(c, self.dir)
        self.assertEqual(p.edited, [integrate.MAIN_FILE])
        with self.assertRaises(ValueError):
            integrate.apply(p)

    def test_no_joints_only_the_component(self):
        c = cfg()
        p = integrate.export_hal(c, None)
        texts = {x.name: x.new for x in p.changes}
        self.assertIn("addf ecat.read-all  servo-thread 1", texts[integrate.MAIN_FILE])
        self.assertEqual([x for x in texts[integrate.MAIN_FILE].splitlines() if x.startswith("net ")],
                         ["net ecat-ready ecat.0.ready => motion.enable"])
        self.assertNotIn("[JOINT_", texts[integrate.INI_SNIPPET])
        self.assertEqual(p.notes, [])

    def test_errors_write_nothing(self):
        c = cfg()
        integrate.set_joint(c, 0, "io", 1.0)
        p = integrate.export_hal(c, self.dir)
        self.assertIn("joint 0: 'io' is not a CSP drive in the configuration", p.errors)
        with self.assertRaises(ValueError):
            integrate.apply(p)
        self.assertEqual(os.listdir(self.dir), [])
        c = cfg()
        c["linuxcnc"] = {"joints": [{"joint": -1, "slave": "x"}]}
        self.assertIn("joint -1 is not a joint number", integrate.export_hal(c, None).errors)

    def test_homing_through_the_module(self):
        c = machine_cfg()
        integrate.set_joint_homing(c, 0, "homecomp")
        p = integrate.export_hal(c, None)
        ini = next(x.new for x in p.changes if x.name == integrate.INI_SNIPPET)
        self.assertIn("[EMCMOT]\nHOMEMOD = cia402_homecomp", ini)


class TestCommandLine(Dir):
    def run_cli(self, *argv):
        with mock.patch.object(sys, "argv", ["ecatsetup"] + list(argv)), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                cli.main()
        return e.exception.code

    def test_export_hal(self):
        src = os.path.join(self.dir, "bus.yaml")
        config.write(machine_cfg(), src)
        out = os.path.join(self.dir, "out")
        os.mkdir(out)
        self.assertEqual(self.run_cli("--export-hal", src, out, "--yes"), 0)
        self.assertEqual(sorted(os.listdir(out)), sorted(
            [integrate.LOAD_FILE, integrate.MAIN_FILE, integrate.INI_SNIPPET]))
        self.assertEqual(self.run_cli("--export-hal", src, os.path.join(self.dir, "none")), 2)
        # without --yes and no answer: nothing written
        os.remove(os.path.join(out, integrate.MAIN_FILE))
        with mock.patch("builtins.input", side_effect=EOFError):
            self.assertEqual(self.run_cli("--export-hal", src, out), 1)
        self.assertFalse(os.path.exists(os.path.join(out, integrate.MAIN_FILE)))


@unittest.skipIf(gui is None, "PyQt5 is not installed")
class TestWindow(Dir):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        s = session.Session()
        s.cfg, s.path = machine_cfg(), os.path.join(self.dir, "bus.yaml")
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        w.tabs.setCurrentWidget(w.hal_page)
        w.hal_page.refresh()
        return w

    def test_shown_and_exported_without_an_ini_file(self):
        w = self.window()
        page = w.hal_page
        self.assertIsNone(page.ini())
        self.assertFalse(page.write_button.isEnabled())
        self.assertTrue(page.export_button.isEnabled())
        self.assertIn("net j0-pos-cmd joint.0.motor-pos-cmd => x.pos-cmd", page.code.toPlainText())
        out = os.path.join(self.dir, "out")
        os.mkdir(out)
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=out), \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            page.export()
        self.assertEqual(sorted(os.listdir(out)), sorted(
            [integrate.LOAD_FILE, integrate.MAIN_FILE, integrate.INI_SNIPPET]))
        # what was shown is what was written
        for name in (integrate.LOAD_FILE, integrate.MAIN_FILE):
            self.assertIn("# ---- %s ----\n%s" % (name, self.read(os.path.join("out", name))),
                          page.code.toPlainText())

    def test_cancelled_or_with_errors(self):
        w = self.window()
        page = w.hal_page
        out = os.path.join(self.dir, "out")
        os.mkdir(out)
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=out), \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            page.export()
        self.assertEqual(os.listdir(out), [])
        integrate.set_joint(w.session.cfg, 0, "io", 1.0)
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=out), \
                mock.patch.object(QMessageBox, "warning") as warn, \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as ask:
            page.export()
        # refused before asking
        ask.assert_not_called()
        self.assertTrue(warn.call_args[0][2].startswith("Not exported"))
        self.assertIn("is not a CSP drive", warn.call_args[0][2])
        self.assertEqual(os.listdir(out), [])


if __name__ == "__main__":
    unittest.main()
