"""Tests of the homing method catalog (homing.py).

Run with: python3 -m unittest discover -s tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
# the tests are written for 2.10 unless they say otherwise (lcnc_env.series)
os.environ.setdefault("ECATSETUP_LINUXCNC_SERIES", "2.10")
os.environ["ECATSETUP_DEVICES"] = os.path.join(os.path.dirname(__file__), "no-such-dir")
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
# state (test lock, drive limits): never the user's own
if "ECATSETUP_TEST_STATE" not in os.environ:
    # one folder for the whole run: the state, and every temporary file of the
    # tests and of what they start (TMPDIR); removed when the run ends
    os.environ["ECATSETUP_TEST_STATE"] = os.environ["XDG_STATE_HOME"] = os.environ["TMPDIR"] = \
        __import__("tempfile").tempdir = __import__("tempfile").mkdtemp(prefix="ecatsetup-test-state-")
    __import__("atexit").register(__import__("shutil").rmtree, os.environ["ECATSETUP_TEST_STATE"], True)

from ecatsetup import homing, integrate  # noqa: E402

ECT = {"position": 0, "identity": {"vendor": "0x00000A88", "product": "0x0A880002"}}
OTHER = {"position": 1, "identity": {"vendor": "0x00000001", "product": "0x00000001"}}


def reader(table):
    return lambda i, s, t: table.get((i, s))


class TestHoming(unittest.TestCase):
    def test_catalog(self):
        self.assertTrue(homing.CATALOG[17].moves)
        self.assertFalse(homing.CATALOG[35].moves)
        self.assertIn(homing.INDEX, homing.CATALOG[1].needs)
        self.assertNotIn(homing.INDEX, homing.CATALOG[17].needs)
        self.assertNotIn(15, homing.CATALOG)

    def test_a_quirk_file_says_nothing_of_support(self):
        # the ECT60 has no 0x60E3: every method may be tried (its notes list the manual's)
        self.assertEqual(homing.supported(ECT, read=reader({})), (None, None))

    def test_drive_object(self):
        nums, where = homing.supported(OTHER, read=reader(
            {(0x60E3, 0): 3, (0x60E3, 1): 1, (0x60E3, 2): 17, (0x60E3, 3): 35}))
        self.assertEqual((nums, where), ([1, 17, 35], "drive (0x60E3)"))

    def test_unknown_support(self):
        self.assertEqual(homing.supported(OTHER, read=reader({})), (None, None))
        self.assertTrue(all(ok is None for _, ok in homing.choices(OTHER, read=reader({}))))

    def test_choices_mark_unsupported(self):
        got = {m.number: ok for m, ok in homing.choices(OTHER, read=reader(
            {(0x60E3, 0): 2, (0x60E3, 1): 17, (0x60E3, 2): 36}))}
        self.assertTrue(got[36])
        self.assertFalse(got[1])
        self.assertIn("Manufacturer", homing.method(36, ECT).text)

    def test_apply_tells_the_profile(self):
        s = dict(ECT, profile="cia402", cia402={"mode": "csp", "modes": ["hm"]})
        homing.apply(s, 0, {"method": 36, "fast": 3000, "slow": 1000})
        self.assertNotIn("home-enable-again", s["cia402"])     # the user's word only
        self.assertEqual(s["cia402"]["home-speed"], 3000)
        homing.apply(s, 0, {"method": 36, "fast": 3000, "enable-again": True})
        self.assertTrue(s["cia402"]["home-enable-again"])
        homing.apply(s, 0, {"method": 21, "fast": 2000, "slow": 4000})
        self.assertNotIn("home-enable-again", s["cia402"])
        self.assertEqual(s["cia402"]["home-speed"], 4000)
        homing.apply(s, 0, {"method": 35})
        self.assertEqual(s["cia402"]["home-speed"], 1)       # it does not move
        homing.apply(s, 0, None)
        self.assertEqual(s["cia402"], {"mode": "csp", "modes": ["hm"]})
        # several axes: either needs it, the faster one counts
        two = dict(ECT, profile="cia402", cia402={"mode": "csp", "modes": ["hm"], "axes": ["a", "b"]})
        homing.apply(two, 0, {"method": 21, "fast": 1000})
        homing.apply(two, 1, {"method": 36, "fast": 5000, "enable-again": True})
        self.assertEqual((two["cia402"]["home-enable-again"], two["cia402"]["home-speed"]), (True, 5000))

    def test_hal_lines(self):
        import tempfile
        cfg = {"linuxcnc": {"joints": [{"joint": 0, "slave": "X-drive", "scale": 100.0}]}}
        x = dict(ECT, name="X-drive", profile="cia402", cia402={"mode": "csp", "modes": ["hm"]})
        self.assertIsNone(homing.hal_help(cfg, x))           # no method chosen
        homing.apply(x, 0, {"method": 36, "fast": 3000})
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, "m.ini")
            with open(ini, "w") as f:
                f.write("[KINS]\nJOINTS = 1\nKINEMATICS = trivkins coordinates=X\n"
                        "[AXIS_X]\nMIN_LIMIT = 0\nMAX_LIMIT = 693\n[JOINT_0]\nTYPE = LINEAR\n")
            lines = [t for t, _ in homing.hal_help(cfg, x, 0, ini)]
            # 693 mm and 5 %, up to 10; the axis at 30 mm/s twice, at least 60 s
            self.assertIn("setp X-drive.home-max-travel 730", lines)
            self.assertIn("setp X-drive.home-timeout-ms 60000", lines)
            self.assertIn("#   net x-index-enable joint.0.index-enable <=> X-drive.index-enable", lines)
            # slower: the time limit grows
            homing.apply(x, 0, {"method": 36, "fast": 500})
            self.assertIn("setp X-drive.home-timeout-ms 280000",
                          [t for t, _ in homing.hal_help(cfg, x, 0, ini)])
            # the net's name as Apply wrote it
            with open(os.path.join(d, "ecatsetup.hal"), "w") as f:
                f.write(integrate.HEADER + "net xx-home joint.0.index-enable <=> X-drive.index-enable\n")
            self.assertIn("#   net xx-home joint.0.index-enable <=> X-drive.index-enable",
                          [t for t, _ in homing.hal_help(cfg, x, 0, ini)])
        # without an INI file: what to put, not a value
        lines = [t for t, _ in homing.hal_help(cfg, x)]
        self.assertIn("setp X-drive.home-max-travel <axis length + a margin>", lines)
        self.assertIn("#setp X-drive.home-timeout-ms 60000", lines)
        # through cia402_homecomp: its lines, and its own time limit too
        cfg["linuxcnc"]["joints"][0]["homing"] = "homecomp"
        homing.apply(x, 0, {"method": 36, "fast": 3000})
        lines = [t for t, _ in homing.hal_help(cfg, x)]
        self.assertIn("#   setp joint.0.request-custom-homing 1", lines)
        self.assertIn("#   setp X-drive.home-hold 1", lines)
        self.assertIn("#setp joint.0.cia-timeout-ms 60000", lines)
        self.assertFalse([t for t in lines if "index-enable" in t])
        ini = [t for t, _ in homing.ini_help(cfg, x)]
        self.assertIn("HOMEMOD = cia402_homecomp", ini)
        self.assertIn("HOME_USE_INDEX = NO", ini)
        self.assertIn("HOME_LATCH_VEL = 0", ini)
        del cfg["linuxcnc"]["joints"][0]["homing"]
        self.assertIn("HOME_USE_INDEX = YES", [t for t, _ in homing.ini_help(cfg, x)])
        # a method that does not move: only the net
        homing.apply(x, 0, {"method": 35})
        lines = homing.hal_help(cfg, x)
        self.assertFalse([t for t, setting in lines if setting])
        self.assertIn("does not move", lines[-1][0])

    def test_gantry(self):
        import tempfile
        x = dict(ECT, name="X1", profile="cia402", cia402={"mode": "csp", "modes": ["hm"]})
        x2 = dict(ECT, name="X2", profile="cia402", cia402={"mode": "csp", "modes": ["hm"]})
        cfg = {"slaves": [x, x2],
               "linuxcnc": {"joints": [{"joint": 0, "slave": "X1", "scale": 100.0},
                                       {"joint": 1, "slave": "X2", "scale": 100.0}]}}
        homing.apply(x, 0, {"method": 21, "fast": 3000})
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, "m.ini")

            def write(s0, s1, s2=0):
                with open(ini, "w") as f:
                    f.write("[KINS]\nJOINTS = 3\nKINEMATICS = trivkins coordinates=XXY\n"
                            "[JOINT_0]\nHOME_SEQUENCE = %s\n[JOINT_1]\nHOME_SEQUENCE = %s\n"
                            "[JOINT_2]\nHOME_SEQUENCE = %s\n" % (s0, s1, s2))
            write(-1, -1)
            self.assertEqual(homing.gantry(cfg, "X1", ini), (-1, 0, [(1, "X2", True)]))
            text = homing.gantry_text(cfg, "X1", ini)
            self.assertIn("Joint 0 is a side of a gantry", text)
            self.assertIn("joint 1 (X2)", text)
            self.assertIn("home-group 1", text)
            self.assertIn("home-max-twist", text)
            self.assertNotIn("through LinuxCNC's own homing", text)
            lines = [t for t, _ in homing.hal_help(cfg, x, 0, ini)]
            self.assertIn("#   setp X1.home-group 1", lines)
            self.assertIn("setp X1.home-max-twist <how far apart the switches are + a margin>", lines)
            # the other side homes through LinuxCNC: not coupled, said so
            x2["cia402"]["modes"] = []
            text = homing.gantry_text(cfg, "X1", ini)
            self.assertIn("Joint 1 (X2) homes through LinuxCNC's own homing", text)
            self.assertNotIn("home-group", text)
            self.assertFalse([t for t, _ in homing.hal_help(cfg, x, 0, ini) if "home-group" in t
                              or "home-max-twist" in t])
            x2["cia402"]["modes"] = ["hm"]
            # not a gantry: a positive sequence, or other numbers
            for seqs in ((1, 1), (-1, -2), (0, 0)):
                write(*seqs)
                self.assertIsNone(homing.gantry(cfg, "X1", ini), seqs)
                self.assertEqual(homing.gantry_text(cfg, "X1", ini), "")
            # a third joint without a drive in the sequence
            write(-2, 3, -2)
            self.assertEqual(homing.gantry(cfg, "X1", ini), (-2, 0, [(2, None, False)]))
        self.assertIsNone(homing.gantry(cfg, "X1", None))
        self.assertIsNone(homing.gantry(cfg, "nobody", ini))

    def test_plan(self):
        p = homing.plan(OTHER, 17, {"fast": 3000, "slow": 1000, "accel": 5000, "offset": 0})
        self.assertEqual([(s["object"], s["value"]) for s in p],
                         [("0x6098:00", 17), ("0x6099:01", 3000), ("0x6099:02", 1000),
                          ("0x609A:00", 5000), ("0x607C:00", 0)])
        self.assertEqual(p[0]["type"], "SINT")

    def test_plan_stay_has_only_the_offset(self):
        p = homing.plan(OTHER, 35, {"fast": 3000, "offset": 7})
        self.assertEqual([s["object"] for s in p], ["0x6098:00", "0x607C:00"])

    def test_plan_moves_to_the_axis(self):
        p = homing.plan(ECT, 36, {"fast": 3000}, axis=1)
        self.assertEqual([x["object"] for x in p], ["0x6898:00", "0x6899:01"])

if __name__ == "__main__":
    unittest.main()


class TestChoice(unittest.TestCase):
    def slave(self, **kw):
        s = {"position": 0, "name": "x", "identity": dict(OTHER["identity"]),
             "settings": [{"object": "0x2000:01", "type": "UINT", "value": 5}]}
        s.update(kw)
        return s

    def test_apply_and_change(self):
        s = self.slave()
        homing.apply(s, 0, {"method": 17, "fast": 3000, "slow": 1000})
        self.assertEqual(s["homing"], {"method": 17, "fast": 3000, "slow": 1000})
        self.assertEqual([x["object"] for x in s["settings"]],
                         ["0x2000:01", "0x6098:00", "0x6099:01", "0x6099:02"])
        homing.apply(s, 0, {"method": 35})
        self.assertEqual([x["object"] for x in s["settings"]], ["0x2000:01", "0x6098:00"])
        homing.apply(s, 0, None)
        self.assertNotIn("homing", s)
        self.assertEqual(s["settings"], [{"object": "0x2000:01", "type": "UINT", "value": 5}])

    def test_choice_reads_both_forms(self):
        self.assertEqual(homing.choice({"homing": {"method": 17}}), {"method": 17})
        self.assertIsNone(homing.choice({"homing": {"method": 17}}, 1))
        self.assertEqual(homing.choice({"homing": [None, {"method": 18}]}, 1), {"method": 18})
        self.assertIsNone(homing.choice({}))


class TestIniHelp(unittest.TestCase):
    def test_none_without_a_choice(self):
        self.assertIsNone(homing.ini_help({}, {"name": "x"}))

    def test_lines_for_the_joint_of_the_drive(self):
        cfg = {"linuxcnc": {"joints": [{"joint": 2, "slave": "z", "scale": 1.0}]}}
        s = {"name": "z", "homing": {"method": 17}}
        lines = homing.ini_help(cfg, s)
        text = "\n".join(t for t, _ in lines)
        self.assertIn("[JOINT_2]", text)
        self.assertIn("HOME_SEARCH_VEL = 0", text)
        self.assertIn("HOME_USE_INDEX = YES", text)
        # the net is among the HAL lines now
        self.assertNotIn("index-enable <=>", text)
        self.assertIn("joint.2.index-enable <=> z.index-enable",
                      "\n".join(t for t, _ in homing.hal_help(cfg, s)))
        self.assertIn("MOVES", text)
        self.assertIn("does not move", "\n".join(
            t for t, _ in homing.ini_help(cfg, {"name": "z", "homing": {"method": 35}})))
        self.assertIn("[JOINT_N]", homing.ini_help({}, s)[0][0])
