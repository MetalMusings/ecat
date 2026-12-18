"""Tests of the HAL check (halcheck.py), the component's pin list
(halpins.py), hand edits of ecatsetup.hal and renames into the user's HAL
files.

Run with: python3 -m unittest discover -s tests
"""

import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
# the tests are written for 2.10 unless they say otherwise (lcnc_env.series)
os.environ.setdefault("ECATSETUP_LINUXCNC_SERIES", "2.10")
sys.path.insert(0, os.path.dirname(__file__))
os.environ["ECATSETUP_DEVICES"] = os.path.join(os.path.dirname(__file__), "no-such-dir")
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
# state (test lock, drive limits): never the user's own
if "ECATSETUP_TEST_STATE" not in os.environ:
    # one folder for the whole run: the state, and every temporary file of the
    # tests and of what they start (TMPDIR); removed when the run ends
    os.environ["ECATSETUP_TEST_STATE"] = os.environ["XDG_STATE_HOME"] = os.environ["TMPDIR"] = \
        __import__("tempfile").tempdir = __import__("tempfile").mkdtemp(prefix="ecatsetup-test-state-")
    __import__("atexit").register(__import__("shutil").rmtree, os.environ["ECATSETUP_TEST_STATE"], True)

from ecatsetup import testmode, __main__ as cli, config, halcheck, halpins, integrate  # noqa: E402
from test_integrate import Folder, cfg  # noqa: E402

COMPONENT = os.path.join(os.path.dirname(__file__), "..", "component")
HALTYPE = {"HAL_BOOL": "bool", "HAL_REAL": "real", "HAL_SINT": "sint", "HAL_UINT": "uint"}
HALDIR = {"HAL_IN": "in", "HAL_OUT": "out", "HAL_IO": "io", "HAL_RW": "rw", "HAL_RO": "ro"}


def c_tables(path):
    """{table name: [(name, type, dir)]} of a C file's pin and parameter tables."""
    with open(os.path.join(COMPONENT, path)) as f:
        text = f.read()
    out = {}
    for m in re.finditer(r"static const lcec_(?:pin|param)desc_t (\w+)\[\] = \{(.*?)\n\};", text, re.S):
        out[m.group(1)] = [(name.split(".")[-1], HALTYPE[t], HALDIR[d]) for t, d, name in re.findall(
            r"\{(HAL_\w+), (HAL_\w+), [^\"]*\"([^\"]+)\"\}", m.group(2))]
    return out


class TestPinList(unittest.TestCase):
    def test_a_loaded_configuration_gets_the_new_names(self):
        c = {"linuxcnc": {"nets": [{"signal": "s", "pins": ["io.slave-oper", "x.pos-fb"]}],
                          "params": [{"pin": "ecat.slaves-responding", "value": 1}],
                          "old-pins": [{"old": "lcec.0.io.slave-oper", "new": "io.slave-oper"}]}}
        config.renamed_pins(c)
        self.assertEqual(c["linuxcnc"]["nets"][0]["pins"], ["io.subdevice-oper", "x.pos-fb"])
        self.assertEqual(c["linuxcnc"]["params"][0]["pin"], "ecat.subdevices-responding")
        self.assertEqual(c["linuxcnc"]["old-pins"][0], {"old": "lcec.0.io.slave-oper", "new": "io.subdevice-oper"})

    def test_mirrors_the_c_tables(self):
        m = c_tables("lcec_main.c")
        self.assertEqual(halpins.MASTER_GLOBAL, m["master_global_pins"])
        self.assertEqual(halpins.MASTER, m["master_pins"] + m["master_params"])
        self.assertEqual(halpins.SLAVE, m["slave_pins"])
        c = c_tables("devices/ecat_cia402.c")
        self.assertEqual(halpins.CIA402, c["pins"] + c["params"])
        self.assertEqual(halpins.CIA402_HOMING, c["homing_pins"] + c["homing_params"])
        self.assertEqual(halpins.CIA402_PV, c["pv_pins"])
        self.assertEqual(halpins.CIA402_PP, c["pp_pins"] + c["pp_params"])
        self.assertEqual(halpins.CIA402_PP_VELOCITY, c["pp_velocity_pins"])
        self.assertEqual(halpins.CIA402_STOP, c["stop_params"])
        self.assertEqual(halpins.CIA402_ZERO, c["zero_pins"])
        self.assertEqual(halpins.CIA402_MODE, c["mode_pins"])
        self.assertEqual(halpins.CIA402_FF_VELOCITY, c["ff_velocity_pins"] + c["ff_velocity_params"])
        self.assertEqual(halpins.CIA402_FF_TORQUE, c["ff_torque_pins"] + c["ff_torque_params"])
        e = c_tables("devices/ecat_encoder.c")
        self.assertEqual(halpins.ENCODER, e["pins"] + e["params"])
        self.assertEqual(halpins.ENCODER_INDEX, e["index_pins"])
        self.assertEqual(halpins.ENCODER_LATCH, e["latch_pins"])
        self.assertEqual(halpins.SERIAL, c_tables("devices/ecat_serial.c")["pins"])
        self.assertEqual([p for p, _, _ in halpins.SERIAL], list(config.SERIAL_PINS))

    def test_pins_of_a_configuration(self):
        c = cfg()
        p = halpins.pins(c)
        self.assertEqual(p["io.out-1"], ("bool", "in"))
        self.assertEqual(p["x.pos-fb"], ("real", "out"))
        self.assertEqual(p["x.pos-scale"], ("real", "rw"))
        self.assertEqual(p["ecat.0.all-op"], ("bool", "out"))
        self.assertEqual(p["ecat.take-down"], ("bool", "in"))
        self.assertNotIn("x.index-enable", p)
        c["slaves"][0]["cia402"]["modes"] = ["hm"]
        self.assertIn("x.index-enable", halpins.pins(c))
        self.assertNotIn("x.opmode-cmd", halpins.pins(c))
        c["slaves"][0]["cia402"]["modes"] = ["hm", "pv"]
        self.assertIn("x.opmode-cmd", halpins.pins(c))
        self.assertIn("x.at-speed", halpins.pins(c))

    def test_bit_pins_have_an_invert_parameter(self):
        """As lcec_generic.c: <slave>.<pin>-invert for each bit pin (a split's
        too) whose name fits in 2.9's 47 characters; not a Parameters row."""
        c = cfg()
        p = halpins.pins(c)
        self.assertEqual(p["io.out-1-invert"], ("bool", "rw"))
        self.assertEqual(halpins.invert_params(c)["io.out-1"], "io.out-1-invert")
        self.assertNotIn("io.out-1-invert", halpins.parameters(c))
        self.assertFalse([n for n in p if n.startswith("x.") and n.endswith("-invert")])
        self.assertFalse(halpins.invert_values(c)["io.out-1-invert"])
        io = next(s for s in c["slaves"] if s["name"] == "io")
        e = next(e for pdo in io["process-data"]["outputs"] for e in pdo["entries"]
                 if e.get("pin") == "out-1")
        e["invert"] = True
        self.assertTrue(halpins.invert_values(c)["io.out-1-invert"])
        self.assertEqual(halpins.INVERT_NAME_MAX, 47)
        self.assertEqual(halpins.invert_param("s", "p" * 38), "s.%s-invert" % ("p" * 38))
        self.assertIsNone(halpins.invert_param("s", "p" * 39))
        with open(os.path.join(os.path.dirname(__file__), "..", "component", "devices",
                               "lcec_generic.h")) as f:
            self.assertIn("#define ECAT_INVERT_NAME_MAX %d" % halpins.INVERT_NAME_MAX, f.read())

    def test_unused_slave_has_no_pins(self):
        c = cfg()
        self.assertIn("io.out-1", halpins.pins(c))
        io = next(s for s in c["slaves"] if s["name"] == "io")
        io["unused"] = True
        p = halpins.pins(c)
        self.assertNotIn("io.out-1", p)
        self.assertFalse([n for n in p if n.startswith("io.")])
        self.assertIn("x.pos-fb", p)                       # the others are unchanged
        io["unused"] = False
        self.assertIn("io.out-1", halpins.pins(c))


class TestCheck(Folder):
    def check(self, c=None):
        return [(f.severity, f.file, f.line, f.text) for f in halcheck.check(self.ini, c or cfg())]

    def test_clean(self):
        # the fixture's files: x and io pins that exist
        self.assertEqual(self.check(), [])

    def test_the_old_names_of_renamed_pins(self):
        # x.slave-online is the old name of x.subdevice-online: HAL finds either
        self.write("machine.hal", "net a x.slave-online => motion.digital-in-00\n"
                                  "net b x.subdevice-oper => motion.digital-in-01\n"
                                  "net c ecat.slaves-responding => motion.analog-in-00\n")
        self.assertEqual(self.check(), [])
        have = halpins.pins(cfg())
        self.assertIn("x.subdevice-online", have)
        self.assertNotIn("x.slave-online", have)
        self.assertIn("x.slave-online", halpins.pins(cfg(), old_names=True))
        self.assertEqual(halpins.renamed("x.slave-state-op"), "x.subdevice-state-op")
        self.assertEqual(halpins.renamed("ecat.0.slaves-responding"), "ecat.0.subdevices-responding")
        self.assertEqual(halpins.renamed("x.pos-fb"), "x.pos-fb")
        # an older component's halcmd output reads with the new names
        pins = testmode.parse_pins("ecat bit OUT TRUE x.slave-online\n")
        self.assertEqual(list(pins), ["x.subdevice-online"])

    def test_findings(self):
        self.write("machine.hal", "net a io.out1 <= motion.digital-out-00\n"
                                  "net b x.pos-fb => joint.0.motor-pos-fb\n"
                                  "net c x.pos-fb => halui.machine.on\n"
                                  "setp x.pos-fb 3\n"
                                  "net d motion.digital-out-01 halui.machine.is-on => io.out-1\n"
                                  "net e io.out-9 joint.0.home-sw-in\n"
                                  "net f joint.0.amp-fault-in => io.out-1\n")
        found = self.check()
        texts = [t for _, _, _, t in found]
        self.assertIn("io.out1 is not a pin of the configuration; the nearest pin is io.out-1", texts)
        self.assertIn("x.pos-fb is on two nets, b and c; HAL refuses the second", texts)
        self.assertIn("setp of x.pos-fb, which is on net b; HAL refuses to set a connected pin",
                      texts)
        self.assertIn("setp of x.pos-fb, an output of the SubDevice", texts)
        self.assertIn("net d has two writers, motion.digital-out-01 and halui.machine.is-on",
                      texts)
        self.assertIn("io.out-1 is on two nets, d and f; HAL refuses the second", texts)
        self.assertTrue(any(t.startswith("io.out-9 is not a pin") for t in texts))
        self.assertIn(("error", "machine.hal", 1, texts[texts.index(
            "io.out1 is not a pin of the configuration; the nearest pin is io.out-1")]), found)

    def test_unlinkp_and_delsig(self):
        # as LinuxCNC's axis_manualtoolchange.hal: unlink, then connect anew
        self.write("machine.hal", "net loop io.in-x x.enable\n"
                                  "net a motion.digital-out-00 => io.out-1\n"
                                  "unlinkp io.out-1\n"
                                  "net b motion.digital-out-01 => io.out-1\n"
                                  "net c motion.digital-out-02 => x.fault-reset\n"
                                  "delsig c\n"
                                  "net d motion.digital-out-03 => x.fault-reset\n")
        texts = [t for _, _, _, t in self.check()]
        self.assertFalse(any("two signals" in t for t in texts), texts)

    def test_nothing_writes(self):
        self.write("machine.hal", "net g joint.0.home-sw-in io.out-1\n"
                                  "net h => io.out-1-not-there\n"
                                  "net plasmac:laser-on => io.out-1\n")
        texts = [t for _, _, _, t in self.check()]
        self.assertNotIn("nothing writes net plasmac:laser-on", " ".join(texts))
        # g: two readers and no writer; but io.out-1 is on g and plasmac:laser-on
        self.assertIn("nothing writes net g, so io.out-1 stays at its default", texts)

    def test_mb2hal_frame_against_a_serial_channel(self):
        c = cfg()
        c["slaves"].append({"position": 9, "name": "rs485", "identity": {"vendor": "0x2", "product": "0x17853052"},
                            "profile": "generic", "serial": [{"name": "vfd", "output-pdo": "0x1602",
                                                              "input-pdo": "0x1A02", "port": "/dev/ttyECAT0",
                                                              "baud": 19200, "frame": "8E1"}]})
        self.write("machine.hal", self.read("machine.hal") +
                   "loadusr -W mb2hal config=mb2hal.ini\n")
        mb = ("[MB2HAL_INIT]\nINIT_DEBUG=0\n"
              "[TRANSACTION_00]\nLINK_TYPE=serial\nSERIAL_PORT=/dev/ttyECAT0\nSERIAL_BAUD=%s\n"
              "SERIAL_BITS=%s\nSERIAL_PARITY=%s\nSERIAL_STOP=1\nMB_SLAVE_ID=1\n"
              "[TRANSACTION_01]\nMB_SLAVE_ID=1\nFIRST_ELEMENT=5\n"
              "[TRANSACTION_02]\nLINK_TYPE=serial\nSERIAL_PORT=/dev/ttyUSB0\nSERIAL_PARITY=odd\n")

        def warnings(baud, bits, parity):
            self.write("mb2hal.ini", mb % (baud, bits, parity))
            return [t for sev, _, _, t in self.check(c) if "mb2hal" in t and sev == "warn"]
        # the same frame: nothing; the other port (ttyUSB0) is not ours
        self.assertEqual(warnings(19200, 8, "even"), [])
        # parity differs: once, though transaction 01 takes it over
        found = warnings(19200, 8, "none")
        self.assertEqual(len(found), 1, found)
        self.assertIn("serial channel rs485.vfd has frame 8E1", found[0])
        self.assertIn("parity none", found[0])
        self.assertEqual(len(warnings(19200, 7, "even")), 1)
        # a rate the terminals do not have
        found = warnings(28800, 8, "even")
        self.assertEqual(len(found), 1, found)
        self.assertIn("28800 baud", found[0])
        # a transaction takes the port of the one before it
        self.write("mb2hal.ini", "[TRANSACTION_00]\nLINK_TYPE=serial\nSERIAL_PORT=/dev/ttyECAT0\n"
                                 "SERIAL_BITS=8\nSERIAL_PARITY=even\n[TRANSACTION_01]\nSERIAL_PARITY=odd\n")
        found = [t for _, _, _, t in self.check(c) if "mb2hal" in t]
        self.assertEqual(len(found), 1, found)
        self.assertIn("[TRANSACTION_01]", " ".join(f.file for f in halcheck.check(self.ini, c)
                                                   if "mb2hal" in f.text))
        # without serial channels, mb2hal is not looked at
        self.write("mb2hal.ini", mb % (19200, 8, "none"))
        self.assertFalse(any("mb2hal" in t for _, _, _, t in self.check(cfg())))

    def test_renamed_slave(self):
        c = cfg()
        for s in c["slaves"]:
            s["name"] = "lcec.0.%s" % s["name"]
        self.write("machine.hal", "net a lcec.0.io.out-1 <= motion.digital-out-00\n")
        self.assertEqual(self.check(c), [])
        c["slaves"][1]["name"] = "lcec.0.board"
        texts = [t for _, _, _, t in self.check(c)]
        self.assertEqual(texts, ["lcec.0.io.out-1 is not a pin of the configuration; the nearest "
                                 "pin is lcec.0.board.out-1"])


class TestHandEdits(Folder):
    def test_checksum_and_overwrite(self):
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.apply(integrate.plan(self.ini, c))
        main = self.read("ecatsetup.hal")
        self.assertIn(halcheck.CHECKSUM, main)
        self.assertFalse(halcheck.edited(main))
        self.assertEqual(halcheck.check(self.ini, c), [])
        self.write("ecatsetup.hal", main + "net mine x.stat-fault => halui.machine.off\n")
        found = halcheck.check(self.ini, c)
        self.assertEqual([(f.severity, f.file) for f in found], [("warn", "ecatsetup.hal")])
        integrate.set_joint(c, 0, "x", 50.0)
        p = integrate.plan(self.ini, c)
        self.assertEqual(p.edited, ["ecatsetup.hal"])
        with self.assertRaisesRegex(ValueError, "changed by hand"):
            integrate.apply(p)
        integrate.apply(p, overwrite_edited=True)
        self.assertNotIn("net mine", self.read("ecatsetup.hal"))
        self.assertEqual(integrate.plan(self.ini, c).edited, [])

    def test_check_at_start(self):
        c = cfg()
        c["linuxcnc"] = {"check-hal-at-start": True}
        self.assertEqual(config.check(c), [])
        integrate.apply(integrate.plan(self.ini, c))
        load = self.read("ecatsetup-load.hal")
        self.assertLess(load.index("loadusr -w ecatsetup --check-hal"), load.index("loadrt ecat"))
        c["linuxcnc"] = {"check-hal-at-start": "yes"}
        self.assertIn("linuxcnc.check-hal-at-start: must be true or false", config.check(c))


class TestRename(Folder):
    def test_rename_in_hal(self):
        before = ("net io-out io.out-1 <= motion.digital-out-00  # io.out-1\n"
                  "setp x.pos-scale 100\nnet z xio.out-1 => radio.x\n")
        self.write("machine.hal", before)
        c = cfg()
        renamed = integrate.rename_slave(c, "io", "board")
        p = integrate.rename_in_hal(self.ini, renamed)
        self.assertEqual([(ch.name, ch.what) for ch in p.changes], [("machine.hal", "1 pin renamed")])
        integrate.apply(p)
        text = self.read("machine.hal")
        # whole pin names only; comments left alone
        self.assertIn("net io-out board.out-1 <= motion.digital-out-00  # io.out-1\n", text)
        self.assertIn("net z xio.out-1 => radio.x\n", text)
        self.assertEqual(self.read("machine.hal.bak"), before)
        c["slaves"][1]["name"] = "board"
        self.assertEqual([f for f in halcheck.check(self.ini, c) if f.severity == "error"], [])


class TestCommand(Folder):
    def test_check_hal(self):
        c = cfg()
        config.write(c, os.path.join(self.dir.name, "ethercat.yaml"))
        with open(self.ini) as f:
            ini = f.read().replace("[HAL]", "[ETHERCAT]\nCONFIG = ethercat.yaml\n\n[HAL]")
        self.write("machine.ini", ini)
        out = []
        with mock.patch.dict(os.environ, {"INI_FILE_NAME": self.ini}), \
                mock.patch("builtins.print", out.append):
            self.assertEqual(cli.check_hal(cli.argparse.Namespace(check_hal="", ini=None)), 0)
        self.assertEqual(out, ["ecatsetup: the HAL files match ethercat.yaml"])
        self.write("machine.hal", "net a io.out-2 <= motion.digital-out-00\n")
        out = []
        with mock.patch.dict(os.environ, {"INI_FILE_NAME": self.ini}), \
                mock.patch("builtins.print", out.append):
            self.assertEqual(cli.check_hal(cli.argparse.Namespace(check_hal="", ini=None)), 1)
        self.assertIn("1 error", out[-1])


class TestPinSources(unittest.TestCase):
    def test_objects_of_pins(self):
        c = {"slaves": [
            {"name": "io", "profile": "generic", "process-data": {"inputs": [{"pdo": "0x1A00", "entries": [
                {"object": "0x6000:00", "bits": 32, "type": "UDINT", "split": ["in-1", None, "in-3"]},
                {"object": "0x6010:00", "bits": 8, "type": "USINT", "split": ["flag"]},
                {"object": "0x6020:01", "bits": 16, "type": "UINT", "pin": "word", "hal-type": "uint"}]}]}},
            {"name": "x", "profile": "cia402", "cia402": {"mode": "csp"}, "process-data": {
                "outputs": [{"pdo": "0x1600", "entries": [{"object": "0x6040:00", "use": "profile"},
                                                         {"object": "0x607A:00", "use": "profile"}]}],
                "inputs": [{"pdo": "0x1A00", "entries": [{"object": "0x6041:00", "use": "profile"},
                                                        {"object": "0x6064:00", "use": "profile"}]}]}},
            {"name": "gone", "unused": True}]}
        src = halpins.sources(c)
        t = {k: halpins.source_text(v) for k, v in src.items()}
        self.assertEqual(t["io.in-1"], "0x6000:00 bit 0")
        self.assertEqual(t["io.in-3"], "0x6000:00 bit 2")
        self.assertEqual(t["io.flag"], "0x6010:00 bit 0")   # a bit of an 8-bit entry
        self.assertEqual(t["io.word"], "0x6020:01")
        self.assertEqual(src["io.word"][3], 0x1A00)
        # the profile's pins with one source, where the object is mapped
        self.assertEqual((t["x.pos-fb"], t["x.pos-cmd"], t["x.stat-op-enabled"]),
                         ("0x6064:00", "0x607A:00", "0x6041:00 bit 2"))
        self.assertEqual(src["x.pos-cmd"][3], 0x1600)
        self.assertNotIn("x.velocity-fb", src)       # 0x606C not mapped
        self.assertNotIn("x.fault-reason", src)      # no single object
        # a second axis's objects are 0x800 on
        c["slaves"][1]["cia402"]["axes"] = ["a", "b"]
        c["slaves"][1]["process-data"]["inputs"][0]["entries"].append({"object": "0x6864:00", "use": "profile"})
        self.assertEqual(halpins.source_text(halpins.sources(c)["b.pos-fb"]), "0x6864:00")


if __name__ == "__main__":
    unittest.main()


try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt5.QtWidgets import QApplication, QMessageBox
    from ecatsetup import gui, session
except ImportError:     # pragma: no cover
    gui = None


@unittest.skipIf(gui is None, "no PyQt5")
class TestWindow(Folder):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        s = session.Session(ini_path=self.ini)
        s.cfg, s.path = cfg(), os.path.join(self.dir.name, "ethercat.yaml")
        w = gui.MainWindow(s)
        self.addCleanup(lambda: (s.__setattr__("saved", s.cfg), w.close()))
        return s, w

    def test_check_card_and_start_option(self):
        self.write("machine.hal", "net a io.out1 <= motion.digital-out-00\n")
        s, w = self.window()
        w.tabs.setCurrentWidget(w.hal_page)
        page = w.hal_page
        page.refresh()
        self.assertEqual(page.check_table.rowCount(), 1)
        self.assertEqual(page.check_table.item(0, 1).text(), "machine.hal:1")
        self.assertIn("the nearest pin is io.out-1", page.check_table.item(0, 2).text())
        page.check_at_start.setChecked(True)
        self.assertIs(s.cfg["linuxcnc"]["check-hal-at-start"], True)
        page.check_at_start.setChecked(False)
        self.assertNotIn("linuxcnc", s.cfg)

    def test_rename_offered_for_hal_files(self):
        self.write("machine.hal", "net io-out io.out-1 <= motion.digital-out-00\n")
        s, w = self.window()
        w.select_slave(1)
        w.slave_page.name.setText("board")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as q:
            w.slave_page.general_edited()
        self.assertIn("machine.hal: 1 pin renamed", q.call_args[0][2])
        self.assertIn("board.out-1", self.read("machine.hal"))
