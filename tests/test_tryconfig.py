"""Tests of the configuration to try the bus in (tryconfig, Make a
configuration to try..., --try-config).

Run with: python3 -m unittest discover -s tests
"""

import contextlib
import copy
import io
import os
# the user's own settings.yaml (theme, language) must not count
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import test_integrate  # noqa: E402,F401  (the environment: quirks, state, series)
from test_integrate import cfg  # noqa: E402

from ecatsetup import __main__ as cli, config, halcheck, iniconfig, integrate, tryconfig  # noqa: E402
os.environ.setdefault("ECATSETUP_TERMS", "master")    # the command line takes the terms of the setting

try:
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from ecatsetup import gui, session
except ImportError:      # pragma: no cover
    gui = None
else:
    # who drives the bus is read from this computer's processes: the tests see none
    # (a LinuxCNC running on this computer made Start LinuxCNC unavailable, 2026-12-14)
    gui.MainWindow.processes = staticmethod(lambda: (None, False))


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
            ["ecat-try.ini", "machine.hal", "tool.tbl",
             integrate.LOAD_FILE, integrate.MAIN_FILE]))     # no .bak in a new folder
        text = self.read("ecat-try.ini")
        for line in ("DISPLAY = axis", "COORDINATES = X Y Z", "KINEMATICS = trivkins coordinates=XYZ",
                     "JOINTS = 3", "SERVO_PERIOD = 1000000",
                     "HOME_SEARCH_VEL = 0", "THE E-STOP IS ONLY IN THE PROGRAM"):
            self.assertIn(line, text)
        # the scale under the note that it is a guess: 100 counts per unit, whatever the drive
        self.assertIn("[JOINT_0]\n# when made: d0 (guessed, bus order), SCALE 100.0 (guessed: "
                      "100 counts per mm, a plain guess)\nSCALE = 100.0", text)
        self.assertIn("[ECATSETUP]", text)
        self.assertIn("JOINT_2 = d2 guessed 100.0 guessed", text)
        # ecat's files first and last, the machine's in between
        # the bus is the INI file's [ETHERCAT] (branch ini-config), no file of its own
        self.assertIn("\n[ETHERCAT]\n", text)
        self.assertIn("\nSLAVE = 10 d0 ", text)
        self.assertNotIn("\nCONFIG =", text)
        self.assertIn("loadrt ecat config=$(INI_FILE_NAME)", self.read(integrate.LOAD_FILE))
        hal = [l for l in text.splitlines() if l.startswith("HALFILE")]
        self.assertEqual(hal, ["HALFILE = " + integrate.LOAD_FILE, "HALFILE = machine.hal",
                               "HALFILE = " + integrate.MAIN_FILE])
        main = self.read(integrate.MAIN_FILE)
        for n in range(3):
            self.assertIn("joint.%d.motor-pos-cmd => d%d.pos-cmd" % (n, n), main)
        self.assertNotIn("motor-pos-fb", self.read("machine.hal"))
        # the scales are the INI file's, not the configuration's
        self.assertEqual(config.load(os.path.join(self.dir, "ecat-try.ini"))["linuxcnc"]["joints"],
                         [{"joint": n, "slave": "d%d" % n} for n in range(3)])
        self.assertEqual(halcheck.check(ini, config.load(os.path.join(self.dir, "ecat-try.ini"))), [])

    def test_a_rotary_axis_guessed_the_same(self):
        p, _, _ = self.made(drives(4))
        self.assertEqual(p.letters, "XYZA")
        text = self.read("ecat-try.ini")
        self.assertIn("[JOINT_3]\n# when made: d3 (guessed, bus order), SCALE 100.0 "
                      "(guessed: 100 counts per degree, a plain guess)\nSCALE = 100.0", text)
        self.assertIn("TYPE = ANGULAR", text)

    def test_no_drive_one_simulated_joint(self):
        p, ini, _ = self.made(drives(0))
        self.assertEqual((p.letters, p.simulated), ("X", [0]))
        self.assertTrue(any("no drive runs in CSP" in n for n in p.notes))
        self.assertIn("net j0-sim joint.0.motor-pos-cmd => joint.0.motor-pos-fb", self.read("machine.hal"))
        self.assertEqual(halcheck.check(ini, config.load(os.path.join(self.dir, "ecat-try.ini"))), [])

    def test_the_joints_it_has_are_kept_and_the_rest_of_linuxcnc_left_out(self):
        c = drives(2)
        integrate.set_joint(c, 0, "d1", 400.0)
        integrate.set_joint(c, 2, "d0", 1.0)
        integrate.set_net(c, "io.out-1", ["qtplasmac.torch-on"], "torch")
        p, _, _ = self.made(c)
        self.assertEqual((p.letters, p.simulated, p.guessed), ("XYZ", [1], [2]))
        self.assertTrue(any("left out: linuxcnc.nets" in n for n in p.notes))
        text = self.read("ecat-try.ini")
        self.assertIn("[JOINT_0]\n# when made: d1 (kept), SCALE 400.0 (kept)\nSCALE = 400", text)
        self.assertIn("[JOINT_2]\n# when made: d0 (kept), SCALE 100.0 (guessed:", text)
        self.assertIn("JOINT_1 = - simulated - -", text)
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
        c = config.load(os.path.join(self.dir, "ecat-try.ini"))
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
        # the bus in the INI file (branch ini-config)
        self.assertIn("SLAVE = 10 d0", self.read("ecat-try.ini"))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "bus.yaml")))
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
        offered = []

        def where(_parent, _title, start, _filter):
            offered.append(start)
            return start, ""
        with mock.patch.object(tryconfig, "free_folder", return_value=self.dir), \
                mock.patch.object(gui.QFileDialog, "getSaveFileName", where), \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as ask, \
                mock.patch.object(QMessageBox, "information"), \
                mock.patch.object(w, "ask_save", return_value=True) as ask_save:
            w.go("tryconfig")
        # a proposal from the bus, no machine: it goes into the new configuration, not
        # saved first (the question opened Save as, 2026-12-14)
        ask_save.assert_not_called()
        self.assertEqual(ask.call_count, 1)
        # where it is made is asked, the first free folder offered
        self.assertEqual(offered, [os.path.join(self.dir, "ecat-try.ini")])
        self.assertIn("e-stop is only in the program", ask.call_args[0][2])
        self.assertEqual(s.ini_path, os.path.join(self.dir, "ecat-try.ini"))
        self.assertEqual(s.path, os.path.join(self.dir, "ecat-try.ini"))
        self.assertEqual({j["joint"]: j["scale"] for j in integrate.joints(s.cfg)}, {0: 100.0, 1: 100.0})
        # nothing left to write: the files are as the window would write them
        self.assertIsNone(w.linuxcnc_stale())


    def test_made_where_the_user_chooses(self):
        # the folder and the INI file's name are the user's choice (2026-12-14)
        s = session.Session()
        s.cfg = drives(2)
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        chosen = os.path.join(self.dir, "mine", "try")       # no .ini: added
        # never ~/linuxcnc/configs, even when the code under test ignores the choice
        self.enterContext(mock.patch.object(tryconfig, "configs_dir",
                                            return_value=os.path.join(self.dir, "configs")))
        w.tabs.setCurrentWidget(w.start_page)
        with mock.patch.object(gui.QFileDialog, "getSaveFileName", lambda *a, **k: (chosen, "")), \
                mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as ask, \
                mock.patch.object(QMessageBox, "information"):
            w.go("tryconfig")
        ini = chosen + ".ini"
        # the Start page knows at once: the machine chosen, Start LinuxCNC the blue one
        self.assertIn("machine: try.ini", w.start_page.state.text())
        start = w.start_page.stage_buttons["startlcnc"]
        self.assertEqual((start.isEnabled(), start.objectName()), (True, "primary"))
        self.assertIn(ini, ask.call_args[0][2])
        self.assertEqual((s.ini_path, s.path), (ini, ini))
        self.assertTrue(tryconfig.is_try(ini))
        self.assertTrue(integrate.ini_holds_config(ini))
        self.assertTrue(os.path.exists(os.path.join(self.dir, "mine", "ecatsetup.hal")))
        self.assertIsNone(w.linuxcnc_stale())
        # cancelled: nothing made
        with mock.patch.object(gui.QFileDialog, "getSaveFileName", lambda *a, **k: ("", "")), \
                mock.patch.object(tryconfig, "make") as make:
            w.go("tryconfig")
            make.assert_not_called()
        # a folder that has files: refused, nothing written into it
        with mock.patch.object(gui.QFileDialog, "getSaveFileName",
                               lambda *a, **k: (os.path.join(self.dir, "mine", "b.ini"), "")), \
                mock.patch.object(QMessageBox, "warning") as warn:
            w.go("tryconfig")
        self.assertIn("new or empty folder", warn.call_args[0][2])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "mine", "b.ini")))


class TestJointStatus(Dir):
    """What the Joints card says of each joint: made (guessed, kept) or
    changed by you; never that it is right."""

    def test_guessed_then_changed(self):
        _, ini, _ = self.made(drives(2))
        self.assertTrue(tryconfig.is_try(ini))
        c = config.load(os.path.join(self.dir, "ecat-try.ini"))
        integrate.fill_scales(ini, c)
        st = lambda j: tryconfig.joint_status(ini, c, j)
        self.assertEqual(st(0), "drive guessed (bus order) · scale guessed")
        integrate.set_joint(c, 0, "d0", -100.0)
        self.assertEqual(st(0), "drive guessed (bus order) · direction turned by you")
        integrate.set_joint(c, 0, "d0", 2500.0)
        self.assertEqual(st(0), "drive guessed (bus order) · scale set by you")
        # renamed: the same drive (its bus position)
        for sl in c["slaves"]:
            if sl["name"] == "d0":
                sl["name"] = "drive-X"
        for j in integrate.joints(c):
            if j["slave"] == "d0":
                j["slave"] = "drive-X"
        self.assertEqual(st(0), "drive guessed (bus order) · scale set by you")
        for sl in c["slaves"]:
            if sl["name"] == "drive-X":
                sl["name"] = "d0"
        integrate.set_joint(c, 0, "d0", 2500.0)
        # the order swapped: both drives chosen by you
        integrate.set_joint(c, 0, "d1", 2000.0)
        integrate.set_joint(c, 1, "d0", 2000.0)
        self.assertEqual(st(0), "drive chosen by you · scale set by you")
        integrate.set_joint(c, 1, None)
        self.assertEqual(st(1), "drive taken off by you")
        self.assertEqual(st(5), "")

    def test_kept_and_simulated(self):
        c = drives(2)
        integrate.set_joint(c, 0, "d1", 400.0)
        integrate.set_joint(c, 2, "d0", 1.0)
        _, ini, _ = self.made(c)
        c = config.load(os.path.join(self.dir, "ecat-try.ini"))
        integrate.fill_scales(ini, c)
        self.assertEqual(tryconfig.joint_status(ini, c, 0), "drive as it was · scale as it was")
        self.assertEqual(tryconfig.joint_status(ini, c, 2), "drive as it was · scale guessed")
        self.assertEqual(tryconfig.joint_status(ini, c, 1), "simulated when made")
        integrate.set_joint(c, 1, "d0", 1000.0)
        self.assertEqual(tryconfig.joint_status(ini, c, 1), "drive chosen by you · scale set by you")

    def test_a_record_without_the_position(self):
        # made before the position was recorded: compared by name, as before
        _, ini, _ = self.made(drives(1))
        with open(ini) as f:
            text = f.read()
        old = next(l for l in text.splitlines() if l.startswith("JOINT_0 = "))
        with open(ini, "w") as f:
            f.write(text.replace(old, old.rsplit(" ", 1)[0]))
        c = config.load(ini)
        integrate.fill_scales(ini, c)
        self.assertEqual(tryconfig.joint_status(ini, c, 0), "drive guessed (bus order) · scale guessed")

    def test_not_a_configuration_to_try(self):
        os.makedirs(self.dir)
        ini = os.path.join(self.dir, "m.ini")
        with open(ini, "w") as f:
            f.write("[EMC]\n[ECATSETUP]\nTRY_CONFIG = 0\n")
        self.assertFalse(tryconfig.is_try(ini))
        self.assertFalse(tryconfig.is_try(os.path.join(self.dir, "none.ini")))
        self.assertEqual(tryconfig.joint_status(ini, drives(1), 0), "")


class TestStart(Dir):
    """lcncstart: never a real LinuxCNC here (the process is a fake)."""

    def test_started_in_its_folder_and_its_own_session(self):
        from ecatsetup import lcncstart
        _, ini, _ = self.made(drives(1))
        calls = []

        class Proc:
            code = None

            def poll(self):
                return self.code

        def popen(cmd, **kw):
            calls.append((cmd, kw))
            kw["stdout"].write("LinuxCNC says hello\n")
            return Proc()
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp.name}):
            st = lcncstart.Started(ini, popen=popen)
        cmd, kw = calls[0]
        self.assertEqual(cmd[-1], os.path.abspath(ini))
        self.assertTrue(cmd[0].endswith("linuxcnc"))
        self.assertEqual(kw["cwd"], os.path.dirname(os.path.abspath(ini)))
        self.assertTrue(kw["start_new_session"])
        self.assertIsNone(st.exited())
        st.proc.code = 1
        self.assertEqual(st.exited(), 1)
        self.assertIn("hello", st.tail())
        self.assertNotIn("# ", st.tail())       # the command line is not a message

    def test_what_linuxcnc_says_is_caught(self):
        # the start script's files (no terminal: stdout and stderr to /tmp/linuxcnc.*,
        # removed when LinuxCNC ends) are held open and read to the end; the lines about
        # EtherCAT come first, its errors and warnings become messages (2026-12-14)
        from ecatsetup import lcncstart
        _, ini, _ = self.made(drives(1))
        made = {}
        for name in ("print", "debug"):
            fd, path = tempfile.mkstemp(prefix="linuxcnc.%s.ecattest" % name, dir="/tmp")
            os.close(fd)
            made[name] = path
            self.addCleanup(lambda p=path: os.path.exists(p) and os.unlink(p))
        writers = {n: open(p, "w") for n, p in made.items()}
        self.addCleanup(lambda: [w.close() for w in writers.values()])

        class Proc:
            pid, code = 4242, None

            def poll(self):
                return self.code
        proc = Proc()
        targets = {1: made["print"], 2: made["debug"]}
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp.name}):
            st = lcncstart.Started(ini, popen=lambda *a, **k: proc,
                                   target=lambda pid, fd: targets[fd])
        writers["debug"].write("Note: Using POSIX realtime\necat: slave 3 (io-3): AL status 0x001B, "
                               "error\nhalf a li")
        writers["debug"].flush()
        writers["print"].write("Found file(REL): ./ecatsetup.hal\n")
        writers["print"].flush()
        new = st.read()
        self.assertEqual([x for _, _, x in new if "realtime" in x], ["Note: Using POSIX realtime"])
        self.assertNotIn("half a li", [x for _, _, x in st.lines])
        got = lcncstart.texts(st.lines)
        self.assertEqual([(t.level, t.source) for t in got], [(3, "LinuxCNC")])
        # LinuxCNC ends: the script removes its files; what came last is read all the same
        for p in made.values():
            os.unlink(p)
        writers["debug"].write("ne\necat: warning: DC sync not reached\nshutting down\n")
        writers["debug"].flush()
        proc.code = 1
        self.assertEqual(st.exited(), 1)
        self.assertIn("half a line", [x for _, _, x in st.lines])
        self.assertEqual([t.level for t in lcncstart.texts(st.lines)], [3, 4])
        tail = st.tail()
        self.assertTrue(tail.startswith("About EtherCAT:\necat: slave 3"))
        self.assertIn("Its last messages:", tail)
        self.assertIn("shutting down", tail)
        with open(st.log) as f:
            log = f.read()
        self.assertIn("DC sync not reached", log)
        self.assertIn("ecatsetup.hal", log)

    def test_why_not(self):
        from ecatsetup import lcncstart
        _, ini, _ = self.made(drives(1))
        with mock.patch.object(lcncstart.masterstart, "linuxcnc_running", return_value=False), \
                mock.patch.object(lcncstart.testmode, "hal_running", return_value=False):
            self.assertIsNone(lcncstart.why_not(ini))
            self.assertEqual(lcncstart.why_not(None), "there is no INI file")
        with mock.patch.object(lcncstart.masterstart, "linuxcnc_running", return_value=True):
            self.assertEqual(lcncstart.why_not(ini), "LinuxCNC runs already")
        with mock.patch.object(lcncstart.masterstart, "linuxcnc_running", return_value=False), \
                mock.patch.object(lcncstart.testmode, "hal_running", return_value=True):
            self.assertIn("a HAL session runs already", lcncstart.why_not(ini))


class TestWatchWhen(unittest.TestCase):
    """The window watches only once ecat.read-all has run: while LinuxCNC still
    reads its HAL files, halcmd calls from the window delay the threads' start."""

    def loaded(self, getp, running=True):
        from ecatsetup import lcncstart
        with mock.patch.object(lcncstart.testmode, "hal_running", return_value=running), \
                mock.patch.object(lcncstart.testmode, "halcmd", return_value=getp) as h:
            return lcncstart.ecat_loaded(), h

    def test_not_before_the_thread_runs(self):
        self.assertFalse(self.loaded("0\n")[0])          # loaded, the thread not started
        self.assertFalse(self.loaded("")[0])             # not loaded: no such pin
        self.assertFalse(self.loaded("2.9e-05\n", running=False)[0])

    def test_once_read_all_has_run(self):
        ok, h = self.loaded("2.9872e-05\n")
        self.assertTrue(ok)
        self.assertEqual(h.call_args[0], ("-s", "getp", "ecat.read-all.tmax"))


@unittest.skipIf(gui is None, "PyQt5 is not installed")
class TestWindowBackAndForth(Dir):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        from ecatsetup import lcncstart
        _, ini, _ = self.made(drives(2))
        s = session.Session()
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.lcnc_timer.stop(), w.close()))
        w.load(os.path.join(self.dir, "ecat-try.ini"))
        w.set_ini(ini)
        return w, ini, lcncstart

    def test_the_joints_card_says_what_was_made(self):
        w, ini, _ = self.window()
        w.tabs.setCurrentWidget(w.hal_page)
        w.hal_page.refresh()
        self.assertFalse(w.hal_page.try_text.isHidden())
        self.assertFalse(w.hal_page.start_button.isHidden())
        self.assertEqual([r.made.text() for r in w.hal_page.rows],
                         ["drive guessed (bus order) · scale guessed"] * 2)
        integrate.set_joint(w.session.cfg, 0, "d0", -100.0)
        w.changed()
        w.hal_page.refresh()
        self.assertEqual(w.hal_page.rows[0].made.text(),
                         "drive guessed (bus order) · direction turned by you")

    def test_started_watched_and_given_back(self):
        w, ini, lcncstart = self.window()
        self.assertEqual(gui.next_step(w)[2], "startlcnc")
        self.assertEqual(gui.guide_step(w, "try")[1], ("Start LinuxCNC", "startlcnc"))

        class Fake:
            def __init__(self, ini):
                self.ini, self.log, self.since, self.code = ini, "/x.log", 0, None
                self.lines = []

            def exited(self):
                return self.code

            def read(self):
                return []

            def tail(self):
                return "the last lines"
        with mock.patch.object(lcncstart, "why_not", return_value=None), \
                mock.patch.object(lcncstart, "Started", side_effect=Fake) as started, \
                mock.patch.object(lcncstart, "ecat_loaded", return_value=True), \
                mock.patch.object(gui.time, "monotonic", return_value=1.0), \
                mock.patch.object(w, "start_watch") as watch:
            w.go("startlcnc")
            started.assert_called_once_with(ini)
            self.assertTrue(w.lcnc_timer.isActive())
            w.check_started_linuxcnc()
            watch.assert_called_once_with()
            # an error about EtherCAT in what LinuxCNC says: a message of the window's,
            # counted as news (the dot on the Bus tab), named in the status bar
            w.news_seen = 0
            before = w.news()[0]
            w.lcnc_started.lines = [(5.0, "debug", "ecat: slave 1 (io): AL status 0x001B, error"),
                                    (5.0, "debug", "note: jog_order='XYZ'")]
            w.check_started_linuxcnc()
            self.assertEqual([t.source for t in w.lcnc_texts], ["LinuxCNC"])
            self.assertEqual(w.news()[0], before + 1)
            self.assertIn("AL status 0x001B", w.statusBar().currentMessage())
            # AXIS closed with an error: the window says so, and is free again
            w.lcnc_started.code = 1
            with mock.patch.object(QMessageBox, "warning") as warn:
                w.check_started_linuxcnc()
            self.assertIn("the last lines", warn.call_args[0][2])
            # nothing in the log (LinuxCNC's script keeps its messages without a
            # terminal): its own window is named instead
            w.go("startlcnc")
            w.lcnc_started.code, w.lcnc_started.tail = 1, lambda: ""
            with mock.patch.object(QMessageBox, "warning") as warn:
                w.check_started_linuxcnc()
            self.assertIn("in the window LinuxCNC showed", warn.call_args[0][2])
            self.assertIsNone(w.lcnc_started)
            self.assertFalse(w.lcnc_timer.isActive())

    def test_any_machine_is_started(self):
        # Start LinuxCNC for the machine's own INI file too, not only one made to try
        # (the user, 2026-12-14); blue on the LinuxCNC page once nothing is left to write
        w, ini, lcncstart = self.window()
        text = open(ini).read()
        # without its [ECATSETUP] section ([ETHERCAT] comes after it)
        own = re.sub(r"\[ECATSETUP\]\n(?:[^\[\n].*\n|\n)*", "", text)
        with open(ini, "w") as f:
            f.write(own)
        w.set_ini(ini)
        self.assertFalse(tryconfig.is_try(ini))
        self.assertIsNone(w.linuxcnc_stale())
        self.assertEqual(gui.next_step(w)[2], "startlcnc")
        self.assertEqual(gui.guide_step(w, "try")[1], ("Start LinuxCNC", "startlcnc"))
        w.tabs.setCurrentWidget(w.hal_page)
        w.hal_page.refresh()
        hp = w.hal_page
        self.assertFalse(hp.start_button.isHidden())
        self.assertTrue(hp.start_button.isEnabled())
        self.assertEqual((hp.start_button.objectName(), hp.write_button.objectName()),
                         ("primary", ""))
        with mock.patch.object(lcncstart, "why_not", return_value=None), \
                mock.patch.object(lcncstart, "Started") as started:
            w.go("startlcnc")
        started.assert_called_once_with(ini)
        w.lcnc_timer.stop()
        w.lcnc_started = None
        # something to write: Write is the blue one again
        integrate.set_joint(w.session.cfg, 0, "d0", 2000.0)
        w.changed()
        hp.refresh()
        self.assertIsNotNone(w.linuxcnc_stale())
        self.assertEqual((hp.start_button.objectName(), hp.write_button.objectName()),
                         ("", "primary"))

    def test_save_is_write_with_a_machine(self):
        # the configuration is in the machine's INI file: Save is Write, not a second
        # way into the same file (the user, 2026-12-14)
        w, ini, _ = self.window()
        self.assertEqual(w.machine_ini(), ini)
        w.refresh()
        self.assertEqual(w.header.save.text(), "Written")
        self.assertEqual(w.a_save.text(), "Write into LinuxCNC")
        self.assertFalse(w.a_save_as.isEnabled())
        integrate.set_joint(w.session.cfg, 0, "d0", 2000.0)
        w.changed()
        self.assertEqual(w.header.save.text(), "Write to %s \u25cf" % os.path.basename(os.path.dirname(ini)))
        self.assertEqual(w.header.save.objectName(), "savedirty")
        self.assertEqual(gui.next_step(w)[2], "write")
        with mock.patch.object(w.hal_page, "write", return_value=True) as write:
            w.header.save.click()
            write.assert_called_once_with()
            self.assertIs(w.tabs.currentWidget(), w.hal_page)
            w.a_save.trigger()
            self.assertEqual(write.call_count, 2)
        # dropping the changes asks to write them, not to save them
        with mock.patch.object(w, "write_into_linuxcnc", return_value=True) as wil, \
                mock.patch.object(gui.QMessageBox, "exec_", lambda box: box.buttons()[0].click()):
            self.assertTrue(w.ask_save())
            wil.assert_called_once_with()

    def test_open_is_the_one_way_to_the_ini_file(self):
        w, ini, _ = self.window()
        self.assertIs(gui.MainWindow.choose_ini, gui.MainWindow.open_file)
        # a machine's INI file without a configuration: the one shown stays, for it
        sim = os.path.join(self.dir, "sim.ini")
        with open(sim, "w") as f:
            f.write("[EMCMOT]\nSERVO_PERIOD = 500000\n")
        cfg = w.session.cfg
        with mock.patch.object(gui.QFileDialog, "getOpenFileName", lambda *a, **k: (sim, "")), \
                mock.patch.object(w, "ask_save") as ask:
            w.go("ini")
            ask.assert_not_called()
        self.assertEqual(w.session.ini_path, sim)
        self.assertIs(w.session.cfg, cfg)
        # one with its configuration: that one is opened, after asking about changes
        integrate.set_joint(w.session.cfg, 0, "d0", 2000.0)
        w.changed()
        with mock.patch.object(gui.QFileDialog, "getOpenFileName", lambda *a, **k: (ini, "")), \
                mock.patch.object(w, "ask_save", return_value=True) as ask:
            w.go("open")
            ask.assert_called_once_with()
        self.assertEqual((w.session.ini_path, w.session.path), (ini, os.path.abspath(ini)))
        self.assertFalse(w.session.dirty)

    def test_save_as_into_a_machine_is_write(self):
        # a configuration from the bus (no joints, no machine) saved as an existing
        # machine's INI file: asked first, then the machine chosen and Write; never its
        # joints dropped unasked (ecat-try-5, 2026-12-14)
        w, ini, _ = self.window()
        s = w.session
        hal = os.path.join(os.path.dirname(ini), "ecatsetup.hal")
        before = open(hal).read()
        s.cfg = copy.deepcopy(s.cfg)
        s.cfg["linuxcnc"]["joints"] = []
        s.ini_path, s.path, s.saved = None, None, None
        w.refresh()
        self.assertTrue(w.a_save_as.isEnabled())
        with mock.patch.object(gui.QFileDialog, "getSaveFileName", lambda *a, **k: (ini, "")), \
                mock.patch.object(gui.QMessageBox, "warning",
                                  return_value=gui.QMessageBox.Cancel) as warn, \
                mock.patch.object(w.hal_page, "write") as write:
            self.assertFalse(w.save_as())
            self.assertIn("no joints", warn.call_args[0][2])
            write.assert_not_called()
        self.assertEqual(open(hal).read(), before)
        self.assertIsNone(s.ini_path)
        with mock.patch.object(gui.QFileDialog, "getSaveFileName", lambda *a, **k: (ini, "")), \
                mock.patch.object(gui.QMessageBox, "warning", return_value=gui.QMessageBox.Yes), \
                mock.patch.object(w.hal_page, "write", return_value=True) as write:
            self.assertTrue(w.save_as())
            write.assert_called_once_with()
        self.assertEqual(s.ini_path, ini)
        self.assertEqual(integrate.joints(s.cfg), [])    # the one shown, not the INI file's
        self.assertEqual(open(hal).read(), before)        # Write (mocked here) writes it

    def test_a_saved_ini_file_of_the_bus_is_the_one_in_use(self):
        w, ini, _ = self.window()
        s = w.session
        s.ini_path, s.path, s.saved = None, None, None
        bus = os.path.join(self.dir, "bus", "ethercat.ini")
        os.makedirs(os.path.dirname(bus))
        with mock.patch.object(gui.QFileDialog, "getSaveFileName", lambda *a, **k: (bus, "")):
            self.assertTrue(w.save_as())
        self.assertTrue(iniconfig.is_bus_only(bus))
        self.assertIn("ethercat.ini: the bus alone", gui.stage_texts(w)["config"])

    def test_the_workbench_is_stopped_first(self):
        w, ini, lcncstart = self.window()
        w.test = mock.Mock(watching=False)
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes), \
                mock.patch.object(w, "stop_test") as stop, \
                mock.patch.object(lcncstart, "Started") as started:
            w.start_linuxcnc()
        started.assert_not_called()
        self.assertTrue(callable(stop.call_args[1]["then"]))
        w.test = None

    def test_written_first(self):
        w, ini, lcncstart = self.window()
        integrate.set_joint(w.session.cfg, 0, "d1", 2000.0)
        integrate.set_joint(w.session.cfg, 1, "d0", 2000.0)
        w.changed()
        with mock.patch.object(QMessageBox, "information") as info, \
                mock.patch.object(lcncstart, "Started") as started:
            w.start_linuxcnc()
        started.assert_not_called()
        self.assertIn("Write into LinuxCNC first", info.call_args[0][2])
