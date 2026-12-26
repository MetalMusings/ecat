"""The configuration in the INI file's [ETHERCAT] section (ecatsetup/iniconfig.py,
component/ecat_iniconfig.c; experiment, branch ini-config)."""

import contextlib
import io
import os
import shutil
# the user's own settings.yaml (theme, language) must not count
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_integrate  # noqa: E402,F401  (the environment: quirks, state, series)
from test_tryconfig import drives  # noqa: E402

from ecatsetup import __main__ as cli, config, halcheck, halwiring, iniconfig, integrate, session, tryconfig  # noqa: E402
os.environ.setdefault("ECATSETUP_TERMS", "master")    # the command line takes the terms of the setting

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data", "ini")
INI2YAML = os.path.join(HERE, "..", "component", "tests", "ini2yaml")
COMPARE = os.path.join(HERE, "..", "component", "tests", "config_compare")

# Every part of the format: axes, settings with param, encoders, serial,
# eoe, split with invert, nets, params, old pins.
RICH = {
    "ecat": 1,
    "master": {"interface": "enp2s0", "transport": "raw", "irq-cpu": 3,
               "dc": {"ref-clock-sync-cycles": 1000, "sync0-shift-ns": "auto",
                      "servo-thread-follows-ref-clock": True}},
    "slaves": [
        {"position": 0, "name": "X drive", "device": "Two axes, 'quoted'",
         "identity": {"vendor": "0x00000A88", "product": "0x0A880002"},
         "profile": "cia402",
         "cia402": {"mode": "csp", "modes": ["csv", "hm"],
                    "axes": [{"name": "x1", "offset": 0}, {"name": "x2", "offset": 2048}]},
         "process-data": {
             "outputs": [{"pdo": "0x1600", "sm": 2, "entries": [
                 {"object": "0x6040:00", "bits": 16, "type": "UINT", "use": "profile"},
                 {"object": "0x0000:00", "bits": 8, "use": "gap"}]}],
             "inputs": [{"pdo": "0x1A00", "sm": 3, "entries": [
                 {"object": "0x60FD:00", "bits": 32, "type": "UDINT", "pin": "digital-inputs",
                  "hal-type": "uint", "split": ["neg", None, "home"], "invert": ["home"]}]}]},
         "settings": [{"object": "0x2009:00", "name": "Command filter: on", "type": "UINT",
                       "value": 6400, "param": "command-filter", "hal-value": "[JOINT_0]FILTER"},
                      {"object": "0x2010:00", "data": "a0 0f"}],
         "init-cmds": [{"at": "PS", "object": "0x6060:00", "from": "profile"}]},
        {"position": 1, "name": "enc", "profile": "generic",
         "encoders": [{"name": "enc", "status": "0x6000", "counter": "0x6000:11"}],
         "serial": [{"name": "rs485", "index": "0x7000", "baud": 9600}],
         "eoe": {"ip": "10.0.0.2/24", "gateway": "10.0.0.1"},
         "unused": False},
    ],
    "linuxcnc": {
        "joints": [{"joint": 0, "slave": "X drive", "homing": "homecomp"}],
        "nets": [{"signal": "home-x", "pins": ["enc.in-1", "joint.0.home-sw-in"]}],
        "params": [{"pin": "enc.enc.pos-scale", "value": 4096.0},
                   {"pin": "X drive.flag", "value": True}],
        "old-pins": [{"old": "lcec.0.E7000.in-1", "new": "E7000.in-1"},
                     {"old": "lcec.0.E7000.rawData-1"}],
        "check-hal-at-start": True,
    },
}


def ini_of(cfg, before="[EMC]\nVERSION = 1.1\n\n", after="\n[HAL]\nHALFILE = x.hal\n"):
    return before + "[ETHERCAT]\n" + "\n".join(iniconfig.lines(cfg)) + "\n" + after


def fixtures():
    out = {"rich": RICH}
    for name in sorted(os.listdir(DATA)):
        if name.endswith(".yaml"):
            with open(os.path.join(DATA, name)) as f:
                out[name] = yaml.safe_load(f)
    return out


def norm(x):
    """Empty lists of a slave are left out of the INI file."""
    if isinstance(x, dict):
        return {k: norm(v) for k, v in x.items()
                if not (v == [] and k in iniconfig.SLAVE_LISTS.values())}
    if isinstance(x, list):
        return [norm(v) for v in x]
    return x


class RoundTrip(unittest.TestCase):

    def test_each_configuration_reads_back_the_same(self):
        for name, cfg in fixtures().items():
            with self.subTest(name):
                self.assertEqual(norm(iniconfig.parse(ini_of(cfg))), norm(cfg))

    def test_lines_are_short_for_linuxcnc_2_9(self):
        # 2.9's INI reader takes 255 characters a line; continuations make the rest
        for name, cfg in fixtures().items():
            text = ini_of(cfg)
            self.assertLess(max(len(x) for x in text.splitlines()), 200, name)
            for x in text.splitlines():
                self.assertNotIn("\\", x.rstrip(" \\"), "a backslash LinuxCNC 2.10 would read as an escape")

    def test_the_written_configuration_checks_as_the_yaml(self):
        cfg = fixtures()["ecat-try-3.yaml"]
        self.assertEqual(config.check(iniconfig.parse(ini_of(cfg))), config.check(cfg))

    def test_one_line_per_kind(self):
        text = "\n".join(iniconfig.lines(fixtures()["ecat-try-3.yaml"]))
        self.assertIn("SLAVE = 0 drive-0 ", text)
        self.assertIn("PDO = drive-0 out 0x1600 sm=2", text)
        self.assertIn("ENTRY = drive-0 0x1600 0x6040:00 16 UINT use=profile", text)
        self.assertIn("ENTRY = drive-0 0x1A00 0x60FD:00 32 UDINT pin=digital-inputs hal-type=uint", text)
        self.assertIn("INIT_CMD = drive-0 at=PS object=0x6060:00 from=profile", text)
        self.assertIn("JOINT = 0 drive-0", text)
        self.assertIn("device='MetalMusings EaserCAT 7000'", text)


class Reading(unittest.TestCase):

    def test_check_on_an_ini_file_without_a_configuration(self):
        # a message and exit code 1, no traceback (Turner's lathe_macros.ini, 2026-12-17)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "other.ini")
            with open(path, "w") as f:
                f.write("[EMC]\nMACHINE = x\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.check_file(path)
        self.assertEqual(code, 1)
        self.assertIn("Cannot read %s: %s has no ecat configuration in [ETHERCAT]" % (path, path), out.getvalue())

    def test_hand_written(self):
        cfg = iniconfig.parse(
            "[ETHERCAT]\n"
            "; a comment\n"
            "MASTER = interface=enp1s0\n"
            "MASTER = transport=xdp-native\n"
            "SLAVE = 3 io profile=generic \\\n"
            "   configure-pdos=false\n"
            "# continuation lines and comments between the lines\n"
            "PDO = io in 0x1A00 sm=3\n"
            "PDO = io out 0x1600 sm=2\n"
            "ENTRY = io 0x1600 0x7000:01 1 BOOL pin=out-1 hal-type=bool\n"
            "ENTRY = io 0x1A00 0x6000:01 1 BOOL pin=in-1 hal-type=bool invert=true\n"
            "SETTING = io 0x8000:01 type=UINT value=10\n"
            "NET = door io.in-1 halui.estop\n")
        self.assertEqual(cfg["master"], {"interface": "enp1s0", "transport": "xdp-native"})
        s = cfg["slaves"][0]
        self.assertEqual((s["position"], s["name"], s["configure-pdos"]), (3, "io", False))
        self.assertEqual(s["process-data"]["inputs"][0]["entries"][0]["invert"], True)
        self.assertEqual(s["process-data"]["outputs"][0]["pdo"], "0x1600")
        self.assertEqual(s["settings"], [{"object": "0x8000:01", "type": "UINT", "value": 10}])
        self.assertEqual(cfg["linuxcnc"]["nets"], [{"signal": "door", "pins": ["io.in-1", "halui.estop"]}])
        self.assertEqual(cfg["ecat"], 1)

    def test_no_configuration(self):
        self.assertIsNone(iniconfig.parse("[ETHERCAT]\nCONFIG = ethercat.yaml\n"))
        self.assertIsNone(iniconfig.parse("[EMC]\nSLAVE = 0 a\n"))
        self.assertFalse(iniconfig.has_config("[ETHERCAT]\nCONFIG = ethercat.yaml\n"))
        self.assertTrue(iniconfig.has_config("[ETHERCAT]\nSLAVE = 0 a\n"))

    ERRORS = [
        ("SLAVE = 0 a\nPDO = b in 0x1A00 sm=3\n", "line 3: no SLAVE line before it names b"),
        ("SLAVE = 0 a\nENTRY = a 0x1A00 0x6000:01 8 USINT\n", "line 3: no PDO line before it gives PDO 0x1A00 of a"),
        ("SLAVE = 0 a\nSLAVE = 1 a\n", "line 3: a slave named a is on line 2 already"),
        ("SLAVE = 0 a\nPDO = a up 0x1A00\n", "line 3: the direction is out or in, not up"),
        ("SLAVE = 0 a\nPDO = a in 0x1A00\nPDO = a out 0x1A00\n", "line 4: PDO 0x1A00 of a is given twice"),
        ("SLAVE = 0 a\nSLAVES = 1 b\n", "line 3: SLAVES is not a key of [ETHERCAT]"),
        ("SLAVE = 0 a cia402={mode: csp\n", "line 2: a bracket is not closed"),
        ("SLAVE = 0 a name='x\n", "line 2: a quote (') is not closed"),
        ("SLAVE = 0 a profile=generic profile=mdp\n", "line 2: profile given twice"),
        ("SLAVE = 0 a name=b\n", "line 2: name given twice"),
        ("SLAVE = 0 a profile=generic b\n", "after key=value"),
        ("SLAVE = 0\n", "line 2: SLAVE needs"),
        ("SLAVE = 0 a b\n", "SLAVE has 3 fields before key=value, not 2"),
        ("SLAVE = 0 a Profile=x\n", "'Profile' is not a key"),
        ("SLAVE = 0 a \\\n", "continuation"),
        ("FORMAT = 1\nFORMAT = 1\n", "line 3: FORMAT given twice"),
    ]

    def test_errors_name_the_line(self):
        for body, msg in self.ERRORS:
            with self.subTest(body):
                with self.assertRaises(iniconfig.IniConfigError) as e:
                    iniconfig.parse("[ETHERCAT]\n" + body)
                self.assertIn(msg, str(e.exception))

    def test_a_yaml_error_names_the_ini_line(self):
        with self.assertRaises(iniconfig.IniConfigError) as e:
            iniconfig.parse("[EMC]\n\n[ETHERCAT]\nSLAVE = 0 a\nSLAVE = 1 b dc={a: [1, 2}]\n")
        self.assertIn("[ETHERCAT] line 5", str(e.exception))


@unittest.skipUnless(os.access(INI2YAML, os.X_OK), "component/tests/ini2yaml not built (make -C component check)")
class SameAsTheComponent(unittest.TestCase):
    """The component's reading (ecat_iniconfig.c) gives the same YAML text."""

    def c_yaml(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False) as f:
            f.write(text)
        try:
            r = subprocess.run([INI2YAML, f.name], capture_output=True, text=True)
        finally:
            os.unlink(f.name)
        return r.stdout

    def py_yaml(self, text):
        try:
            y, where = iniconfig.to_yaml(iniconfig.section_lines(text))
        except iniconfig.IniConfigError as e:
            return "ERROR %s\n" % e
        return y + "# where: %s\n" % " ".join(str(n) for n in where)

    def test_the_configurations(self):
        for name, cfg in fixtures().items():
            with self.subTest(name):
                text = ini_of(cfg)
                self.assertEqual(self.c_yaml(text), self.py_yaml(text))

    def test_hand_written_and_errors(self):
        texts = ["[ETHERCAT]\nMASTER = interface=enp1s0\n\nSLAVE = 3 io \\\n  profile=generic\n"
                 "PDO = io in 0x1A00 sm=3\nENTRY = io 0x1A00 0x6000:01 1 BOOL pin=in-1\n"
                 "NET = door io.in-1 halui.estop\nLINUXCNC = check-hal-at-start=true\n"
                 "[X]\nSLAVE = 9 z\n[ETHERCAT]\nSLAVE = 4 'with blank' x={a: 'b c'}\n"]
        texts += ["[ETHERCAT]\n" + body for body, _ in Reading.ERRORS]
        for text in texts:
            with self.subTest(text):
                c, py = self.c_yaml(text), self.py_yaml(text)
                if py.startswith("ERROR"):
                    # the same line; the words may differ
                    self.assertTrue(c.startswith("ERROR"), c)
                    self.assertEqual(c.split(":")[0], py.split(":")[0])
                else:
                    self.assertEqual(c, py)


@unittest.skipUnless(os.access(COMPARE, os.X_OK), "component/tests/config_compare not built (make -C component check)")
class SameRecordsInTheComponent(unittest.TestCase):
    """The component makes the same records from the INI file EtherCAT Setup
    writes as from the YAML file of the same configuration."""

    def test_the_configurations(self):
        with tempfile.TemporaryDirectory() as d:
            for name, cfg in fixtures().items():
                with self.subTest(name):
                    y, i = os.path.join(d, "c.yaml"), os.path.join(d, "c.ini")
                    with open(y, "w") as f:
                        f.write(config.dumps(cfg))
                    with open(i, "w") as f:
                        f.write(ini_of(cfg))
                    r = subprocess.run([COMPARE, y, i], capture_output=True, text=True)
                    if name == "rich":
                        # not a configuration the component takes (made-up fields): both refuse it alike
                        self.assertIn("does not load", r.stdout)
                        self.assertIn("c.yaml", r.stdout)
                    else:
                        self.assertEqual(r.returncode, 0, r.stdout)


class Writing(unittest.TestCase):

    def test_section_moved_to_the_end(self):
        # the user, 2026-12-15: long and seldom changed by hand, so last in the file
        cfg = fixtures()["ecat-try-3.yaml"]
        text = ("[EMC]\nVERSION = 1.1\n\n[ETHERCAT]\n# old comment\nCONFIG = ethercat.yaml\n"
                "\n[HAL]\nHALFILE = a.hal \\\n  more\n")
        new = iniconfig.section_text(text, cfg)
        self.assertTrue(new.startswith("[EMC]\nVERSION = 1.1\n\n[HAL]\nHALFILE = a.hal \\\n  more\n\n[ETHERCAT]\n"))
        self.assertEqual(new.count("[ETHERCAT]"), 1)
        self.assertNotIn("CONFIG", new)
        self.assertNotIn("old comment", new)
        self.assertEqual(norm(iniconfig.parse(new)), norm(cfg))
        # written again: the same text
        self.assertEqual(iniconfig.section_text(new, cfg), new)

    def test_old_lines_and_their_continuations_go(self):
        cfg = {"ecat": 1, "slaves": [{"position": 0, "name": "a", "profile": "generic"}]}
        text = "[ETHERCAT]\nSLAVE = 0 old \\\n    profile=mdp\nPDO = old in 0x1A00\n[HAL]\n"
        new = iniconfig.section_text(text, cfg)
        self.assertNotIn("old", new)
        self.assertNotIn("profile=mdp", new)
        self.assertEqual(iniconfig.parse(new)["slaves"][0]["name"], "a")

    def test_a_key_of_its_own_stays_and_is_an_error(self):
        # not dropped by writing; reading names it (a mistyped SLAVE is not silently left out)
        cfg = {"ecat": 1, "slaves": [{"position": 0, "name": "a", "profile": "generic"}]}
        new = iniconfig.section_text("[ETHERCAT]\nMY_OWN = 1\n", cfg)
        self.assertIn("MY_OWN = 1\n", new)
        with self.assertRaises(iniconfig.IniConfigError):
            iniconfig.parse(new)

    def test_a_key_of_its_own_moves_with_the_section(self):
        cfg = {"ecat": 1, "slaves": [{"position": 0, "name": "a", "profile": "generic"}]}
        new = iniconfig.section_text("[ETHERCAT]\nMY_OWN = 1 \\\n  2\n\n[HAL]\nX = 1\n", cfg)
        self.assertTrue(new.startswith("[HAL]\nX = 1\n\n[ETHERCAT]\nMY_OWN = 1 \\\n  2\n"))

    def test_new_section_at_the_end(self):
        cfg = {"ecat": 1, "slaves": [{"position": 0, "name": "a", "profile": "generic"}]}
        new = iniconfig.section_text("[EMC]\nX = 1\n\n[HAL]\nHALFILE = a.hal\n", cfg)
        self.assertGreater(new.index("[ETHERCAT]"), new.index("[HAL]"))
        self.assertEqual(new.count("[ETHERCAT]"), 1)
        new = iniconfig.section_text("[EMC]\nX = 1", cfg)
        self.assertTrue(new.startswith("[EMC]\nX = 1\n\n[ETHERCAT]\n"))

    def test_write_and_load(self):
        cfg = fixtures()["ecat-try-3.yaml"]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "m.ini")
            with open(path, "w") as f:
                f.write("[EMC]\nVERSION = 1.1\n")
            iniconfig.write(cfg, path)
            # without HAL files beside it: no wiring (the HAL files hold it)
            self.assertEqual(norm(config.load(path)),
                             norm(halwiring.without_wiring(config.canonical_hal_types(cfg))))
            self.assertNotIn("JOINT =", open(path).read())
            with open(path, "a") as f:
                f.write("SLAVE = 0 a b\n")
            with self.assertRaises(ValueError):
                config.load(path)

    def test_an_ini_file_naming_ethercat_yaml_loads_the_yaml(self):
        # the old format: [ETHERCAT]CONFIG = ethercat.yaml beside the INI file,
        # as the component still reads it (--check on Turner.ini, 0.33)
        cfg = fixtures()["ecat-try-3.yaml"]
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "ethercat.yaml"), "w") as f:
                yaml.safe_dump(cfg, f)
            path = os.path.join(d, "m.ini")
            with open(path, "w") as f:
                f.write("[EMC]\nVERSION = 1.1\n\n[ETHERCAT]\nCONFIG = ethercat.yaml\n")
            self.assertEqual(norm(config.load(path)), norm(config.canonical_hal_types(cfg)))
            with open(path, "w") as f:
                f.write("[EMC]\nVERSION = 1.1\n")
            with self.assertRaises(iniconfig.IniConfigError):
                config.load(path)


OLD = os.path.join(os.path.dirname(__file__), "data", "old-yaml")


def old_machine(name, directory):
    """A machine of ecat before 1.0, written by its code: ethercat.yaml beside the
    INI file, which names it ([ETHERCAT]CONFIG); tests/data/old-yaml/<name>."""
    shutil.copytree(os.path.join(OLD, name), directory)
    return os.path.join(directory, "ecat-try.ini")


class IntoLinuxCNC(unittest.TestCase):
    """A LinuxCNC configuration whose INI file holds the bus."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "m")
        # the way it was: ethercat.yaml beside the INI file
        self.ini = old_machine("basic", self.dir)
        self.yaml = os.path.join(self.dir, "ethercat.yaml")

    def read(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return f.read()

    def run_cli(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["ecatsetup"] + list(argv)), \
                contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit) as e:
                cli.main()
        return e.exception.code, out.getvalue()

    def test_twopass_gets_the_ini_files_name(self):
        # twopass reads the HAL files as Tcl: $(INI_FILE_NAME) is no variable there
        with open(self.ini) as f:
            text = f.read()
        with open(self.ini, "w") as f:
            f.write(text.replace("[HAL]\n", "[HAL]\nTWOPASS = true\n", 1))
        code, out = self.run_cli("--apply", self.yaml, "--ini", self.ini, "--into-ini", "--yes")
        self.assertEqual(code, 0, out)
        load = self.read(integrate.LOAD_FILE)
        self.assertIn("loadrt ecat config=ecat-try.ini\n", load)
        self.assertNotIn("$(", load)
        code, out = self.run_cli("--apply", self.ini, "--ini", self.ini, "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("Nothing to change", out)

    def test_moved_into_the_ini_file(self):
        self.assertIn("\nCONFIG = ethercat.yaml", self.read("ecat-try.ini"))
        cfg = config.load(self.yaml)
        code, out = self.run_cli("--apply", self.yaml, "--ini", self.ini, "--into-ini", "--yes")
        self.assertEqual(code, 0, out)
        text = self.read("ecat-try.ini")
        self.assertNotIn("\nCONFIG =", text)
        self.assertIn("\nSLAVE = 10 d0 ", text)
        self.assertIn("loadrt ecat config=$(INI_FILE_NAME)\n", self.read(integrate.LOAD_FILE))
        # what the INI file names is the INI file now; the scales stay in [JOINT_n]
        self.assertEqual(integrate.ini_config(self.ini), os.path.abspath(self.ini))
        self.assertTrue(integrate.belongs(self.ini, self.ini))
        self.assertFalse(integrate.belongs(self.ini, self.yaml))
        back = config.load(self.ini)
        self.assertEqual(norm(back), norm(integrate.without_scales(cfg)))
        self.assertNotIn("scale", text.split("[ETHERCAT]")[1].split("[HAL]")[0])
        self.assertEqual(halcheck.check(self.ini, back), [])
        # written again: nothing to change
        code, out = self.run_cli("--apply", self.ini, "--ini", self.ini, "--yes")
        self.assertEqual(code, 0, out)
        self.assertIn("Nothing to change", out)
        # the HAL check at LinuxCNC's start finds it from INI_FILE_NAME
        with mock.patch.dict(os.environ, {"INI_FILE_NAME": self.ini}):
            code, out = self.run_cli("--check-hal")
        self.assertEqual(code, 0, out)
        self.assertIn("match ecat-try.ini", out)

    def test_the_window_reads_and_writes_it(self):
        self.run_cli("--apply", self.yaml, "--ini", self.ini, "--into-ini", "--yes")
        s = session.Session()
        s.ini_path = self.ini
        s.load(self.ini)
        self.assertEqual({j["joint"]: j.get("scale") for j in integrate.joints(s.cfg)},
                         {0: 100.0, 1: 100.0})
        # a change saved there: the section and the scales, the rest of the file as it was
        s.cfg["slaves"][0]["name"] = "renamed"
        integrate.set_joint(s.cfg, 1, "d1", 250.0)
        before = self.read("ecat-try.ini")
        s.save(self.ini)
        text = self.read("ecat-try.ini")
        self.assertIn("\nSLAVE = 1 renamed ", text)
        self.assertIn("SCALE = 250.0", text)
        def section(t, name):
            return t.split("[%s]" % name)[1].split("\n[")[0]
        for name in ("EMC", "HAL", "TRAJ", "JOINT_0", "ECATSETUP"):
            self.assertEqual(section(text, name), section(before, name), name)
        self.assertIn("\nSCALE = 250.0\n", section(text, "JOINT_1"))
        self.assertEqual(self.read("ecat-try.ini.bak"), before)
        self.assertFalse(s.dirty)
        # a hand edit applies: read again, it is the configuration
        with open(self.ini, "w") as f:
            f.write(text.replace("SLAVE = 1 renamed ", "SLAVE = 1 by-hand ").replace("= renamed ", "= by-hand "))
        s.reload()
        self.assertEqual(s.cfg["slaves"][0]["name"], "by-hand")

    def test_first_saved_into_the_ini_file_the_scales_stay_in_joint_sections(self):
        s = session.Session()
        s.ini_path = self.ini
        s.load(self.yaml)
        self.assertFalse(integrate.ini_holds_config(self.ini))
        integrate.set_joint(s.cfg, 0, "d0", 321.0)
        s.save(self.ini)
        text = self.read("ecat-try.ini")
        self.assertIn("\nSLAVE = 10 d0 ", text)
        self.assertNotIn("321", text.split("[ETHERCAT]")[1].split("\n[")[0])
        self.assertIn("[JOINT_0]", text)
        self.assertIn("\nSCALE = 321.0\n", text.split("[JOINT_0]")[1].split("\n[")[0])

    def test_a_configuration_to_try_is_made_with_it(self):
        p = tryconfig.make(drives(1), os.path.join(self.tmp.name, "t"))
        ini, written = tryconfig.write(p)
        self.assertEqual(sorted(os.path.basename(x) for x in written),
                         sorted(["ecat-try.ini", "machine.hal", "tool.tbl", integrate.LOAD_FILE,
                                 integrate.MAIN_FILE]))
        self.assertEqual(integrate.plan(ini, config.load(ini), "ecat-try.ini").changes, [])

    def test_another_ini_name_is_refused(self):
        p = integrate.plan(self.ini, config.load(self.yaml), "other.ini")
        self.assertTrue(any("[ETHERCAT]" in e for e in p.errors), p.errors)


class HalIsTheWiring(unittest.TestCase):
    """With the configuration in the INI file, the joints, nets, parameters
    and settings' hal-value are ecat's HAL files' (halwiring), not [ETHERCAT]'s."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "m")
        p = tryconfig.make(drives(2), self.dir)
        self.assertEqual(p.errors, [])
        self.ini, _ = tryconfig.write(p)
        c = config.load(self.ini)
        integrate.set_net(c, "io.out-1", ["motion.digital-out-00"], "spark")
        d0 = next(x for x in c["slaves"] if x["name"] == "d0")
        d0.setdefault("settings", []).append(
            {"object": "0x2009:00", "type": "UINT", "value": 6400, "param": "command-filter",
             "hal-value": "[JOINT_0]SCALE"})
        c["linuxcnc"]["params"] = [{"pin": "d1.watchdog-ms", "value": 7}]
        c["linuxcnc"]["check-hal-at-start"] = True
        self.before = c
        plan = integrate.plan(self.ini, self.before, os.path.basename(self.ini))
        self.assertEqual(plan.errors, [])
        integrate.apply(plan, overwrite_edited=True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def read(self, name):
        with open(self.path(name)) as f:
            return f.read()

    def edit(self, name, old, new):
        text = self.read(name)
        self.assertIn(old, text)
        with open(self.path(name), "w") as f:
            f.write(text.replace(old, new))

    def test_only_in_the_hal_files(self):
        section = self.read("ecat-try.ini").split("[ETHERCAT]")[1].split("\n[")[0]
        for word in ("JOINT", "NET", "PARAM", "hal-value", "check-hal"):
            self.assertNotIn(word, section)
        self.assertIn("net spark ", self.read(integrate.MAIN_FILE))
        self.assertIn("setp d1.watchdog-ms 7", self.read(integrate.LOAD_FILE))
        self.assertIn("setp d0.command-filter [JOINT_0]SCALE", self.read(integrate.LOAD_FILE))
        self.assertNotIn("ecatsetup-checksum", self.read(integrate.MAIN_FILE))
        # read back: the same configuration
        back = config.load(self.ini)
        self.assertEqual(norm(back), norm(integrate.without_scales(self.before)))
        self.assertEqual(config.check(back), [])
        p = integrate.plan(self.ini, back, "ecat-try.ini")
        self.assertEqual((p.changes, p.edited), ([], []))

    def test_ready_to_motion_off_read_back(self):
        # ecat.0.ready => motion.enable is ecat's own net, not one of linuxcnc.nets;
        # left out, the marker line in ecatsetup.hal says so
        self.assertIn("net ecat-ready ecat.0.ready => motion.enable", self.read(integrate.MAIN_FILE))
        back = config.load(self.ini)
        self.assertNotIn("ready-to-motion", back["linuxcnc"])
        self.assertFalse(any(n["signal"] == "ecat-ready" for n in back["linuxcnc"].get("nets") or []))
        back["linuxcnc"]["ready-to-motion"] = False
        plan = integrate.plan(self.ini, back, os.path.basename(self.ini))
        integrate.apply(plan, overwrite_edited=True)
        self.assertNotIn("net ecat-ready", self.read(integrate.MAIN_FILE))
        again = config.load(self.ini)
        self.assertIs(again["linuxcnc"]["ready-to-motion"], False)
        p = integrate.plan(self.ini, again, os.path.basename(self.ini))
        self.assertEqual((p.changes, p.edited), ([], []))

    def test_a_pp_drive_s_open_nets(self):
        # d1 in PP: its joint goes, its pins are open nets; read back they are not the
        # configuration's, and a pin added to one by hand makes it a net of it
        c = config.load(self.ini)
        d1 = next(x for x in c["slaves"] if x["name"] == "d1")
        d1["cia402"]["mode"] = "pp"
        d1.setdefault("settings", []).extend([
            {"object": "0x607D:01", "type": "DINT", "value": -100000},
            {"object": "0x607D:02", "type": "DINT", "value": 100000}])
        self.assertEqual(integrate.drop_joints_of(c, d1), [1])
        plan = integrate.plan(self.ini, c, os.path.basename(self.ini))
        self.assertEqual(plan.errors, [])
        integrate.apply(plan, overwrite_edited=True)
        self.assertIn("\nnet d1-pp-target d1.pp-target\n", self.read(integrate.MAIN_FILE))
        back = config.load(self.ini)
        self.assertNotIn("d1-pp-target", [n["signal"] for n in integrate.nets(back)])
        self.assertEqual(halwiring.unknown_lines(self.ini), {})
        p = integrate.plan(self.ini, back, "ecat-try.ini")
        self.assertEqual((p.changes, p.edited), ([], []))
        self.edit(integrate.MAIN_FILE, "net d1-pp-target d1.pp-target",
                  "net d1-pp-target d1.pp-target motion.analog-out-00")
        back = config.load(self.ini)
        self.assertIn({"signal": "d1-pp-target", "pins": ["d1.pp-target", "motion.analog-out-00"]},
                      integrate.nets(back))
        p = integrate.plan(self.ini, back, "ecat-try.ini")
        main = next(ch.new for ch in p.changes if ch.path.endswith(integrate.MAIN_FILE)) if p.changes \
            else self.read(integrate.MAIN_FILE)
        self.assertEqual(main.count("d1.pp-target"), 1)

    def test_without_the_hal_files_the_ini_lines_count(self):
        # not written into LinuxCNC yet (or by hand): JOINT and NET lines of [ETHERCAT] are read
        for name in (integrate.LOAD_FILE, integrate.MAIN_FILE):
            os.remove(self.path(name))
        text = self.read("ecat-try.ini") + "JOINT = 0 d1\nNET = s io.out-1 x.y\n"   # [ETHERCAT] is last
        with open(self.ini, "w") as f:
            f.write(text)
        back = config.load(self.ini)
        self.assertEqual([(j["joint"], j["slave"]) for j in integrate.joints(back)], [(0, "d1")])
        self.assertEqual(integrate.nets(back), [{"signal": "s", "pins": ["io.out-1", "x.y"]}])

    def test_a_net_changed_by_hand_applies(self):
        self.edit(integrate.MAIN_FILE, "net spark motion.digital-out-00 => io.out-1",
                  "net torch-on io.out-1 <= motion.digital-out-00")
        back = config.load(self.ini)
        self.assertEqual(integrate.nets(back), [{"signal": "torch-on",
                                                 "pins": ["io.out-1", "motion.digital-out-00"]}])
        p = integrate.plan(self.ini, back, "ecat-try.ini")
        self.assertEqual(p.edited, [])      # the same net, written the program's way

    def test_joints_swapped_by_hand(self):
        text = self.read(integrate.MAIN_FILE)
        swapped = text.replace("d0.", "TMP.").replace("d1.", "d0.").replace("TMP.", "d1.")
        with open(self.path(integrate.MAIN_FILE), "w") as f:
            f.write(swapped)
        back = config.load(self.ini)
        self.assertEqual([(j["joint"], j["slave"]) for j in integrate.joints(back)],
                         [(0, "d1"), (1, "d0")])

    def test_values_changed_by_hand(self):
        self.edit(integrate.LOAD_FILE, "setp d1.watchdog-ms 7", "setp d1.watchdog-ms 9")
        self.edit(integrate.LOAD_FILE, "setp d0.command-filter [JOINT_0]SCALE", "setp d0.command-filter 300")
        self.edit(integrate.LOAD_FILE, "loadusr -w ecatsetup --check-hal\n", "")
        back = config.load(self.ini)
        self.assertEqual(integrate.params(back), [{"pin": "d1.watchdog-ms", "value": 9}])
        d0 = next(x for x in back["slaves"] if x["name"] == "d0")
        self.assertEqual(d0["settings"][-1]["hal-value"], 300)
        self.assertFalse(integrate.check_at_start(back))

    def test_a_line_it_cannot_make_again_is_named(self):
        with open(self.path(integrate.MAIN_FILE), "a") as f:
            f.write("loadrt and2 count=1\nsetp and2.0.in0 1\n")
        back = config.load(self.ini)
        self.assertEqual(integrate.params(back), [{"pin": "d1.watchdog-ms", "value": 7}])
        p = integrate.plan(self.ini, back, "ecat-try.ini")
        self.assertEqual(p.edited, [integrate.MAIN_FILE])
        self.assertTrue(any("loadrt and2 count=1; setp and2.0.in0 1" in n for n in p.notes), p.notes)
        s = session.Session()
        s.ini_path = self.ini
        s.load(self.ini)
        with self.assertRaises(ValueError) as e:
            s.save(self.ini)
        self.assertIn("loadrt and2", str(e.exception))
        self.assertIn("loadrt and2", self.read(integrate.MAIN_FILE))    # nothing written

    def test_saved_from_the_window(self):
        s = session.Session()
        s.ini_path = self.ini
        s.load(self.ini)
        integrate.set_net(s.cfg, "io.out-1", ["motion.digital-out-01"], "spark")
        s.save(self.ini)
        self.assertIn("motion.digital-out-01", self.read(integrate.MAIN_FILE))
        self.assertNotIn("NET", self.read("ecat-try.ini"))
        self.assertFalse(s.dirty)
        # the HAL file changed on disk: the window reads it again
        self.edit(integrate.MAIN_FILE, "motion.digital-out-01", "spindle.0.on")
        self.assertIn(self.path(integrate.MAIN_FILE), s.changed_on_disk())
        s.reload()
        self.assertIn("spindle.0.on", integrate.nets(s.cfg)[0]["pins"])


class MovedFromItsOwnFile(unittest.TestCase):
    """A machine with ethercat.yaml beside its INI file (ecat before the INI
    file held it): moved into [ETHERCAT] once, when the user says so."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "m")
        # written by ecat before 1.0: a net and a parameter in ethercat.yaml
        self.ini = old_machine("moved", self.dir)
        self.yaml = os.path.join(self.dir, "ethercat.yaml")
        c = config.load(self.yaml)
        integrate.fill_scales(self.ini, c)
        self.before = c

    def session(self):
        s = session.Session()
        s.ini_path = self.ini
        s.load(integrate.ini_config(self.ini))
        return s

    def read(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return f.read()

    def test_moved(self):
        s = self.session()
        self.assertEqual(s.yaml_to_move(), self.yaml)
        p = s.into_ini_plan()
        self.assertEqual((p.errors, p.edited), ([], []))
        written = s.move_into_ini(p)
        self.assertIn(self.yaml + ".bak", written)
        self.assertFalse(os.path.exists(self.yaml))
        self.assertTrue(integrate.ini_holds_config(self.ini))
        self.assertNotIn("\nCONFIG =", self.read("ecat-try.ini"))
        self.assertEqual(s.path, self.ini)
        self.assertIsNone(s.yaml_to_move())
        # the same configuration, the wiring in the HAL files only
        self.assertEqual(norm(config.load(self.ini)), norm(integrate.without_scales(self.before)))
        self.assertIn("net spark ", self.read(integrate.MAIN_FILE))
        self.assertIn("setp d1.watchdog-ms 7", self.read(integrate.LOAD_FILE))
        self.assertIn("loadrt ecat config=$(INI_FILE_NAME)", self.read(integrate.LOAD_FILE))
        self.assertEqual(integrate.plan(self.ini, config.load(self.ini), "ecat-try.ini").changes, [])

    def test_a_hand_edit_in_the_old_files_is_named(self):
        with open(os.path.join(self.dir, integrate.MAIN_FILE), "a") as f:
            f.write("loadrt and2 count=1\n")
        p = self.session().into_ini_plan()
        self.assertEqual(p.edited, [integrate.MAIN_FILE])
        self.assertTrue(any("loadrt and2 count=1" in n for n in p.notes), p.notes)

    def test_nothing_to_move(self):
        s = session.Session()
        self.assertIsNone(s.yaml_to_move())         # no INI file
        s.ini_path = self.ini
        s.load(self.yaml + "")
        other = os.path.join(self.dir, "other.yaml")
        shutil.copyfile(self.yaml, other)
        s.load(other)
        self.assertIsNone(s.yaml_to_move())         # not the file the INI file names
        # and it is not written
        with self.assertRaises(ValueError) as e:
            s.save(other)
        self.assertEqual(str(e.exception), "%s is not written since 1.0: write the configuration into an "
                         "INI file (.ini)" % other)
        self.assertEqual(os.path.getsize(other), os.path.getsize(self.yaml))     # as it was

    def test_the_window_asks_first(self):
        try:
            from PyQt5.QtWidgets import QApplication
            from ecatsetup import gui
        except ImportError:
            self.skipTest("needs PyQt5")
        self.app = QApplication.instance() or QApplication([])
        asked = []

        def answer(result):
            def exec_(dlg):
                asked.append(dlg.findChildren(gui.QPlainTextEdit)[0].toPlainText())
                return result
            return exec_
        with mock.patch.object(gui.MainWindow, "OFFER_INTO_INI", True):
            win = gui.MainWindow(self.session())
            self.addCleanup(win.close)
            with mock.patch.object(gui.IntoIniDialog, "exec_", answer(gui.QDialog.Rejected)):
                win.offer_into_ini()
                win.offer_into_ini()            # asked once
            self.assertEqual(len(asked), 1)
            self.assertIn("ecatsetup.hal", asked[0])
            self.assertTrue(os.path.exists(self.yaml))
            win.into_ini_asked.clear()
            with mock.patch.object(gui.IntoIniDialog, "exec_", answer(gui.QDialog.Accepted)):
                win.offer_into_ini()
        self.assertFalse(os.path.exists(self.yaml))
        self.assertEqual(win.session.path, self.ini)
        self.assertTrue(integrate.ini_holds_config(self.ini))

    def test_the_machine_opened_by_its_ini_file(self):
        try:
            from PyQt5.QtWidgets import QApplication
            from ecatsetup import gui
        except ImportError:
            self.skipTest("needs PyQt5")
        self.app = QApplication.instance() or QApplication([])
        win = gui.MainWindow(session.Session())
        self.addCleanup(win.close)
        with mock.patch.object(gui.QFileDialog, "getOpenFileName", return_value=(self.ini, "")):
            win.open_file()
        # the machine chosen, the ethercat.yaml it names opened (to be moved)
        self.assertEqual(win.session.ini_path, self.ini)
        self.assertEqual(win.session.path, self.yaml)
        win.session.move_into_ini(win.session.into_ini_plan())
        win.session.saved = win.session.cfg
        win2 = gui.MainWindow(session.Session())
        self.addCleanup(win2.close)
        with mock.patch.object(gui.QFileDialog, "getOpenFileName", return_value=(self.ini, "")):
            win2.open_file()
        self.assertEqual((win2.session.ini_path, win2.session.path), (self.ini, self.ini))
        self.assertEqual(integrate.joints(win2.session.cfg)[0]["slave"], "d0")


class TheBusAlone(unittest.TestCase):
    """The bus without a machine: an INI file with only [ETHERCAT] (to load
    ecat by hand, loadrt ecat config=FILE), its wiring in the section."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "bus.ini")
        self.cfg = drives(2)
        integrate.set_net(self.cfg, "io.out-1", ["and2.0.in0"], "spark")
        integrate.set_joint(self.cfg, 0, "d0", 100.0)

    def text(self):
        with open(self.path) as f:
            return f.read()

    def test_saved_and_read_back(self):
        s = session.Session()
        s.cfg = self.cfg
        s.save(self.path)
        self.assertEqual(iniconfig.sections(self.text()), ["ETHERCAT"])
        self.assertIn("\nNET = spark ", self.text())
        self.assertIn("\nJOINT = 0 d0", self.text())
        self.assertEqual(norm(config.load(self.path)), norm(config.canonical_hal_types(self.cfg)))
        self.assertEqual(s.path, self.path)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, integrate.MAIN_FILE)))
        # saved again: the old one kept
        s.save(self.path)
        self.assertTrue(os.path.exists(self.path + ".bak"))

    def test_a_machine_ini_is_not_the_bus_alone(self):
        self.assertTrue(iniconfig.bus_only(""))
        self.assertTrue(iniconfig.bus_only("# x\n[ETHERCAT]\nFORMAT = 1\n"))
        self.assertFalse(iniconfig.bus_only("[ETHERCAT]\n[HAL]\nHALFILE = a.hal\n"))
        self.assertTrue(iniconfig.is_bus_only(os.path.join(self.tmp.name, "none.ini")))

    def test_imported_from_lcec_on_the_command_line(self):
        from ecatsetup import tool
        import test_fromlcec
        xml = os.path.join(self.tmp.name, "ethercat-conf.xml")
        with open(xml, "w") as f:
            f.write(test_fromlcec.XML)
        out = io.StringIO()
        with mock.patch.object(tool, "slave_positions", side_effect=tool.ToolError("no master")), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
            cli.main(["--import", xml, "--write", self.path])
        self.assertEqual(e.exception.code, 0, out.getvalue())
        self.assertEqual(iniconfig.sections(self.text()), ["ETHERCAT"])
        self.assertIn("SLAVE = ", self.text())
        self.assertEqual(config.check(config.load(self.path)), [])


if __name__ == "__main__":
    unittest.main()
