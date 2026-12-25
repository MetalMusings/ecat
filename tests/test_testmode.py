"""Tests of the I/O test mode against a fake halrun and halcmd.

Run with: python3 -m unittest discover -s tests
"""

import json
import copy
import os
import stat
import subprocess
import sys
import tempfile
import time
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

from ecatsetup import testmode  # noqa: E402

# The fake HAL keeps its pins in a JSON file: name -> [type, dir, value].
FAKE_HALRUN = """\
#!/usr/bin/python3
import json, os, sys
state = os.environ["FAKE_HAL_STATE"]
if os.environ.get("FAKE_HAL_FAIL"):
    # as halrun -I: the error in the file is reported, and it goes on reading commands
    print("ecat: slave 1 is EL2008 (vendor 0x00000002, product 0x07D83052); the configuration "
          "expects d there", flush=True)
    print("ecat: the bus does not match the configuration, so ecat does not start", flush=True)
    print("ecat: failure, clearing config", flush=True)
    print("ecat: exiting", flush=True)
    print("%s:2: insmod for ecat failed, returned -1" % sys.argv[-1], flush=True)
    for line in sys.stdin:
        pass
    sys.exit(0)
json.dump(json.loads(os.environ["FAKE_HAL_PINS"]), open(state, "w"))
for line in sys.stdin:
    with open(state + ".cmds", "a") as f:
        f.write(line)
    if line.strip() == "exit":
        break
os.unlink(state)
"""
FAKE_HALCMD = """\
#!/usr/bin/python3
import json, os, sys
state = os.environ["FAKE_HAL_STATE"]
pins = json.load(open(state)) if os.path.exists(state) else {}
a = sys.argv[1:]
if a[:2] == ["-k", "-f"]:
    for line in sys.stdin:
        f = line.split()
        if len(f) == 3 and f[0] == "setp":
            pins.setdefault(f[1], ["param", "IN", ""])[2] = f[2]
            with open(state + ".setp", "a") as log:
                log.write("%s %s\\n" % (f[1], f[2]))
    json.dump(pins, open(state, "w"))
    sys.exit(0)
if a[:3] == ["-s", "show", "comp"]:
    print("    2  User  halcmd%d   %d ready" % (os.getpid(), os.getpid()))
    if pins:
        print("    4  RT    ecat   ready")
elif a[:3] == ["-s", "show", "param"]:
    for n in sorted(pins):
        if pins[n][1] == "RW" and (len(a) < 4 or n.startswith(a[3])):
            print("ecat %s RW %s %s" % (pins[n][0], pins[n][2], n))
elif a[:3] == ["-s", "show", "pin"]:
    for n in sorted(pins):
        if pins[n][1] != "RW" and (len(a) < 4 or n.startswith(a[3])):
            t, d, v = pins[n][:3]
            sig = pins[n][3:]       # the signal it is linked to, if any
            print("ecat %s %s %s %s%s" % (t, d, v, n, " <== " + sig[0] if sig else ""))
elif a[0] == "setp":
    if a[1] not in pins or pins[a[1]][1] != "IN":
        print("pin '%s' is not writable" % a[1], file=sys.stderr)
        sys.exit(1)
    pins[a[1]][2] = a[2]
    if a[1] == "ecat.take-down" and a[2] == "TRUE":
        pins["ecat.state-op"][2] = "FALSE"
        pins["ecat.state-preop"][2] = "TRUE"
    json.dump(pins, open(state, "w"))
    with open(state + ".setp", "a") as f:
        f.write("%s %s\\n" % (a[1], a[2]))
"""

PINS = {
    "ecat.0.all-op": ["bool", "OUT", "TRUE"],
    "ecat.0.slaves-responding": ["uint", "OUT", "0x00000002"],
    "ecat.take-down": ["bool", "IN", "FALSE"],
    "ecat.state-op": ["bool", "OUT", "TRUE"],
    "ecat.state-safeop": ["bool", "OUT", "FALSE"],
    "ecat.state-preop": ["bool", "OUT", "FALSE"],
    "io.out-1": ["bool", "IN", "FALSE"],
    "io.level": ["real", "IN", "0"],
    "io.in-1": ["bool", "OUT", "TRUE"],
    "x.enable": ["bool", "IN", "FALSE"],
}


def cfg():
    def slave(pos, name, profile):
        s = {"position": pos, "name": name, "device": "d", "profile": profile,
             "identity": {"vendor": "0x00000A88", "product": "0x0A880002"},
             "configure-pdos": False, "process-data": {"outputs": [
                 {"pdo": "0x1600", "sm": 2, "entries": [
                     {"object": "0x7000:01", "bits": 1, "type": "BOOL", "pin": "out-1",
                      "hal-type": "bool"}]}]}}
        if profile == "cia402":
            s["cia402"] = {"mode": "csp"}
            # 0x6060 is not mapped: the mode is a setting (config.check needs it set or seen)
            s["settings"] = [{"object": "0x6060:00", "type": "SINT", "value": 8}]
            s["process-data"] = {"outputs": [{"pdo": "0x1600", "sm": 2, "entries": [
                {"object": "0x6040:00", "bits": 16, "type": "UINT", "use": "profile"},
                {"object": "0x607A:00", "bits": 32, "type": "DINT", "use": "profile"}]}],
                "inputs": [{"pdo": "0x1A00", "sm": 3, "entries": [
                    {"object": "0x6041:00", "bits": 16, "type": "UINT", "use": "profile"},
                    {"object": "0x6064:00", "bits": 32, "type": "DINT", "use": "profile"}]}]}
        return s
    return {"ecat": 1, "master": {"interface": "enp1s0", "transport": "raw"},
            "slaves": [slave(0, "x", "cia402"), slave(1, "io", "generic")]}


class TestTestMode(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        for name, text in (("halrun", FAKE_HALRUN), ("halcmd", FAKE_HALCMD)):
            path = os.path.join(d, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        self.state = os.path.join(d, "hal.json")
        for p in (mock.patch.object(testmode, "HALRUN", os.path.join(d, "halrun")),
                  mock.patch.object(testmode, "HALCMD", os.path.join(d, "halcmd")),
                  mock.patch.object(testmode, "KERNEL_MASTER", os.path.join(d, "none")),
                  mock.patch.object(testmode.netif, "interfaces", lambda: ["enp1s0", "enp2s0"]),
                  mock.patch.object(testmode.netif, "xdp_native", lambda name: name == "enp1s0"),
                  mock.patch.object(testmode.netif, "driver", {"enp1s0": "igb", "enp2s0": "r8169"}.get),
                  mock.patch.dict(os.environ, {"FAKE_HAL_STATE": self.state,
                                               "FAKE_HAL_PINS": json.dumps(PINS)})):
            p.start()
            self.addCleanup(p.stop)

    def started(self):
        run = testmode.TestRun(cfg(), 1000000)
        run.start(timeout=10)
        self.addCleanup(run.stop)
        return run

    def test_start_read_set_and_stop(self):
        run = self.started()
        self.assertTrue(run.running)
        with open(os.path.join(run.dir, "test.hal")) as f:
            hal = f.read()
        self.assertIn("loadrt ecat config=%s/ethercat.ini" % run.dir, hal)
        self.assertIn("period1=1000000", hal)
        pins = run.pins("io.")
        self.assertEqual(sorted(pins), ["io.in-1", "io.level", "io.out-1"])
        run.set_pin(pins["io.out-1"], True)
        run.set_pin(pins["io.level"], "2.5")
        self.assertEqual(run.pins("io.")["io.out-1"].value, "TRUE")
        run.stop()
        self.assertFalse(run.running)
        with open(self.state + ".setp") as f:
            setp = f.read().splitlines()
        # set during the test, then back to 0 before the thread stops
        # first every drive disabled, then the slaves to PREOP while process
        # data still flows
        self.assertEqual(setp, ["io.out-1 TRUE", "io.level 2.5", "x.enable FALSE",
                                "io.out-1 FALSE", "io.level 0", "ecat.take-down TRUE"])
        with open(self.state + ".cmds") as f:
            self.assertEqual(f.read(), "stop\nexit\n")

    def test_drives_master_and_inputs_are_not_set(self):
        run = self.started()
        pins = run.pins()
        for name in ("x.enable", "ecat.0.all-op", "io.in-1"):
            self.assertFalse(run.writable(pins[name]), name)
            with self.assertRaises(testmode.TestError):
                run.set_pin(pins[name], True)
        self.assertTrue(run.writable(pins["io.out-1"]))

    def test_watch_sets_only_what_linuxcnc_does_not_connect(self):
        """Watching LinuxCNC: an input of ecat with no net may be set and
        goes back to 0 when the watching stops; a connected one, a drive's
        and the master's are not set (the user, 2026-12-14)."""
        pins = dict(PINS)
        pins["io.level"] = ["real", "IN", "0", "spindle-speed"]    # LinuxCNC drives it
        with open(self.state, "w") as f:       # LinuxCNC runs
            json.dump(pins, f)
        run = testmode.WatchRun(cfg(), 1000000)
        run.start()
        self.assertTrue(run.watching and run.running)
        pins = run.pins("io.")
        self.assertEqual(sorted(pins), ["io.in-1", "io.level", "io.out-1"])
        self.assertEqual(pins["io.level"].signal, "spindle-speed")
        self.assertIsNone(pins["io.out-1"].signal)
        for name in ("io.level", "x.enable", "io.in-1", "ecat.take-down"):
            self.assertFalse(run.writable(run.pins()[name]), name)
            with self.assertRaises(testmode.TestError):
                run.set_pin(run.pins()[name], True)
        self.assertTrue(run.writable(pins["io.out-1"]))
        run.set_pin(pins["io.out-1"], True)
        self.assertEqual(run.pins("io.")["io.out-1"].value, "TRUE")
        with self.assertRaises(testmode.TestError):
            run.setp_many({"x.enable": "TRUE"})
        run.disable_drives()
        run.tick_watchdogs()
        run.stop()
        with open(self.state + ".setp") as f:   # only the pin set here, then back to 0
            self.assertEqual(f.read().splitlines(), ["io.out-1 TRUE", "io.out-1 FALSE"])
        self.assertTrue(os.path.exists(self.state))     # LinuxCNC is left as it was
        os.unlink(self.state)                           # LinuxCNC ends
        with self.assertRaisesRegex(testmode.TestError, "has stopped"):
            run.pins("ecat.0.")
        self.assertFalse(run.running)

    def test_inverts_set_where_they_differ(self):
        """A bit pin inverted in the file is inverted in the running HAL at once,
        also while LinuxCNC is watched; parameters it does not have are left."""
        pins = dict(PINS)
        pins["io.out-1-invert"] = ["bool", "RW", "FALSE"]
        pins["io.in-1-invert"] = ["bool", "RW", "TRUE"]
        with open(self.state, "w") as f:
            json.dump(pins, f)
        run = testmode.WatchRun(cfg(), 1000000)
        run.start()
        done = run.set_inverts({"io.out-1-invert": True, "io.in-1-invert": True,
                                "io.gone-invert": True})
        self.assertEqual(done, ["io.out-1-invert"])
        with open(self.state + ".setp") as f:
            self.assertEqual(f.read().splitlines(), ["io.out-1-invert TRUE"])
        self.assertEqual(run.set_inverts({"io.out-1-invert": True}), [])     # nothing differs
        self.assertEqual(run.set_inverts({"io.out-1-invert": False}), ["io.out-1-invert"])

    def test_watch_needs_linuxcnc_with_ecat(self):
        with self.assertRaisesRegex(testmode.TestError, "does not run"):
            testmode.WatchRun(cfg()).start()
        with open(self.state, "w") as f:
            json.dump({"io.in-1": ["bool", "OUT", "TRUE"]}, f)
        with self.assertRaisesRegex(testmode.TestError, "ecat component is not loaded"):
            testmode.WatchRun(cfg()).start()

    def test_watch_says_when_linuxcnc_runs_another_configuration(self):
        """The slaves are found by their names: a file whose slaves have no
        pins in LinuxCNC's HAL showed empty tables (the user, 2026-11-26)."""
        with open(self.state, "w") as f:
            json.dump(PINS, f)
        run = testmode.WatchRun(cfg())
        run.start()
        self.assertEqual(run.missing, [])
        other = cfg()
        other["slaves"][1]["name"] = "ek1100-1"       # a new proposal's name
        run = testmode.WatchRun(other)
        run.start()
        self.assertEqual(run.missing, ["ek1100-1"])
        other = cfg()
        for s in other["slaves"]:
            s["name"] += "-new"
        with self.assertRaisesRegex(testmode.TestError, "another configuration.*x-new, io-new"):
            testmode.WatchRun(other).start()
        # an unused slave has no pins and is not missed
        other = cfg()
        other["slaves"][1]["unused"] = True
        other["slaves"][1]["name"] = "spare"
        run = testmode.WatchRun(other)
        run.start()
        self.assertEqual(run.missing, [])

    def hold_lock_elsewhere(self):
        """The test lock held by another process, as by a second window."""
        code = ("import fcntl,os,sys,time\n"
                "f=open(sys.argv[1],'a+')\n"
                "try: fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
                "except OSError: print('busy', flush=True); sys.exit()\n"
                "f.seek(0); f.truncate(); f.write('%d\\n' % os.getpid()); f.flush()\n"
                "print('held', flush=True); time.sleep(60)\n")
        os.makedirs(os.path.dirname(testmode.TEST_LOCK), exist_ok=True)
        p = subprocess.Popen([sys.executable, "-c", code, testmode.TEST_LOCK],
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.assertEqual(p.stdout.readline().strip(), "held")
        return p.pid

    def test_one_test_at_a_time(self):
        pid = self.hold_lock_elsewhere()
        self.assertEqual(testmode.test_holder(), pid)
        with self.assertRaisesRegex(testmode.TestError, r"Another EtherCAT Setup \(process %d\)" % pid):
            testmode.TestRun(cfg()).start(timeout=1)

    def test_the_lock_is_held_while_the_test_runs_and_let_go_after(self):
        run = self.started()
        self.assertIsNotNone(run.lock)
        with self.assertRaises(testmode.TestError):
            testmode.lock_test()
        run.stop()
        testmode.unlock_test(testmode.lock_test())

    def test_a_test_that_cannot_start_lets_go_of_the_lock(self):
        with open(self.state, "w") as f:
            json.dump(PINS, f)
        run = testmode.TestRun(cfg())     # kept: its open file would hold the lock
        with self.assertRaisesRegex(testmode.TestError, "HAL runs already"):
            run.start(timeout=1)
        self.assertIsNone(run.lock)
        testmode.unlock_test(testmode.lock_test())

    def test_refuses_with_hal_running(self):
        with open(self.state, "w") as f:
            json.dump(PINS, f)
        with self.assertRaisesRegex(testmode.TestError, "HAL runs already"):
            testmode.TestRun(cfg()).start(timeout=1)

    def test_refuses_with_the_kernel_master_on_its_card(self):
        conf = os.path.join(self.dir.name, "ethercat.conf")
        with open(conf, "w") as f:
            f.write("MASTER0_DEVICE=enp1s0\n")
        with mock.patch.object(testmode, "KERNEL_MASTER", self.dir.name), \
                mock.patch.object(testmode, "KERNEL_CONFS", (conf,)):
            with self.assertRaisesRegex(testmode.TestError, "uses enp1s0.*\n.*systemctl stop ethercat"):
                testmode.TestRun(cfg()).start(timeout=1)
        # on another card it is not in the way: whatever stops the start, not that
        with open(conf, "w") as f:
            f.write("MASTER0_DEVICE=enp9s0\n")
        with mock.patch.object(testmode, "KERNEL_MASTER", self.dir.name), \
                mock.patch.object(testmode, "KERNEL_CONFS", (conf,)), \
                mock.patch.object(testmode, "hal_running", lambda: True):
            with self.assertRaisesRegex(testmode.TestError, "HAL runs already"):
                testmode.TestRun(cfg()).start(timeout=1)

    def test_refuses_an_interface_that_cannot_work(self):
        for master, text in (({"transport": "raw"}, "no network interface"),
                             ({"interface": "eth9", "transport": "raw"}, "eth9 does not exist"),
                             ({"interface": "enp2s0", "transport": "xdp-native"},
                              r"enp2s0 \(r8169\) cannot do xdp-native")):
            c = cfg()
            c["master"] = master
            with self.assertRaisesRegex(testmode.TestError, text):
                testmode.TestRun(c).start(timeout=1)
        for master in ({"interface": "enp2s0", "transport": "raw"},
                       {"interface": "enp1s0", "transport": "xdp-native"}):
            c = cfg()
            c["master"] = master
            self.assertIsNone(testmode.interface_problem(c))
        # the kernel master took the card: the reason is the master, not the card
        c = cfg()
        c["master"] = {"interface": "eth9", "transport": "raw", "variant": "uspace"}
        with mock.patch.object(testmode, "KERNEL_MASTER", self.dir.name):
            self.assertIn("The kernel master has the network card", testmode.interface_problem(c))

    def test_says_so_when_ecat_does_not_load(self):
        # halrun -I goes on after the file failed: the test must not wait and run "anyway"
        with mock.patch.dict(os.environ, {"FAKE_HAL_FAIL": "1"}):
            run = testmode.TestRun(cfg())
            t0 = time.monotonic()
            with self.assertRaises(testmode.TestError) as e:
                run.start(timeout=10)
            # the component's own reasons, not halrun's or its farewell
            self.assertEqual(str(e.exception), "ecat could not be started:\n"
                             "ecat: slave 1 is EL2008 (vendor 0x00000002, product 0x07D83052); "
                             "the configuration expects d there\n"
                             "ecat: the bus does not match the configuration, so ecat does not start")
            self.assertLess(time.monotonic() - t0, 5)
            self.assertFalse(run.running)

    def test_refuses_a_configuration_with_errors(self):
        c = cfg()
        c["slaves"][1]["name"] = "x"
        with self.assertRaisesRegex(testmode.TestError, "used twice"):
            testmode.TestRun(c)

    def test_sdo_writes_refused(self):
        x, io = cfg()["slaves"]
        # a command is the user's to run (Run command); the notes on the device say which
        self.assertIsNone(testmode.sdo_write_refused(x, 0x2010, 0))
        self.assertIn("process data", testmode.sdo_write_refused(io, 0x7000, 1))
        self.assertIn("CiA 402", testmode.sdo_write_refused(x, 0x6081, 0))
        self.assertIsNone(testmode.sdo_write_refused(x, 0x2000, 1))

    def test_hal_file(self):
        hal = testmode.hal_file(cfg(), "/t/ethercat.yaml", 500000)
        lines = hal.splitlines()
        self.assertIn("loadrt limit3 names=ecatjog0", lines)
        # pos-cmd comes from the limit3, which follows pos-fb until the
        # drive is in "Operation enabled"
        self.assertIn("net ecatjog0-cmd ecatjog0.out => x.pos-cmd", lines)
        self.assertIn("net ecatjog0-fb x.pos-fb => ecatsel0.in0", lines)
        self.assertIn("net ecatjog0-enabled x.stat-op-enabled => ecatsel0.sel ecatnot0.in", lines)
        self.assertIn("net ecatjog0-load ecatnot0.out => ecatjog0.load", lines)
        self.assertIn("setp ecatjog0.maxv 0", lines)
        self.assertIn("setp x.watchdog-ms %d" % testmode.WATCHDOG_MS, lines)
        # the jog runs between reading and writing the bus, and the response
        # sampler after it, so that it sees this cycle's pos-cmd
        order = [l for l in lines if l.startswith("addf")]
        self.assertEqual(order, ["addf ecat.read-all servo-thread", "addf ecatsel0 servo-thread",
                                 "addf ecatnot0 servo-thread", "addf ecatjog0 servo-thread",
                                 "addf sampler.0 servo-thread",
                                 "addf ecat.write-all servo-thread"])
        self.assertIn("loadrt sampler depth=16384 cfg=ffb", lines)
        self.assertIn("net ecatjog0-cmd => sampler.0.pin.0", lines)
        self.assertIn("net ecatjog0-fb => sampler.0.pin.1", lines)
        self.assertIn("net ecatjog0-enabled => sampler.0.pin.2", lines)
        # disabled until a measurement
        self.assertIn("setp sampler.0.enable 0", lines)

    def test_an_unused_drive_is_not_wired(self):
        # an unused slave gets no pins: wiring it stopped the I/O test ("Pin 'drive-0.pos-fb'
        # does not exist", the user's A6 test 2026-11-22)
        c = cfg()
        c["slaves"][0]["unused"] = True
        hal = testmode.hal_file(c, "/t/ethercat.yaml", 500000)
        self.assertNotIn("x.", hal)
        self.assertNotIn("limit3", hal)
        self.assertEqual(testmode.csp_drives(c), [])

    def test_heartbeat(self):
        run = self.started()
        run.tick_watchdogs()
        run.tick_watchdogs()
        with open(self.state + ".setp") as f:
            self.assertEqual(f.read().splitlines(), ["x.watchdog 1", "x.watchdog 2"])

    def test_heartbeat_leaves_out_an_unused_drive(self):
        # an unused cia402 slave has no watchdog pin: ticking it failed every step of the
        # Response measurement on a bus with unused drives (2026-12-10, the A6 sim on slave 4)
        c = cfg()
        c["slaves"].insert(0, copy.deepcopy(c["slaves"][0]))
        c["slaves"][0].update(position=9, name="spare", unused=True)
        run = testmode.TestRun(c, 1000000)
        run.start(timeout=10)
        self.addCleanup(run.stop)
        self.assertEqual(run.cia402, ["x"])
        run.tick_watchdogs()
        run.disable_drives()
        with open(self.state + ".setp") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines, ["x.watchdog 1", "x.enable FALSE"])

    def test_parse_pins(self):
        pins = testmode.parse_pins("ecat real IN 0 lcec.0.E7000.Level-1\n\n")
        p = pins["lcec.0.E7000.Level-1"]
        self.assertEqual((p.type, p.dir, p.value), ("real", "IN", "0"))


class TestOldRuns(unittest.TestCase):
    """remove_old_runs: only earlier tests' folders, only with a test's files."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def make(self, name, files=("ethercat.ini", "test.hal", "halrun.log")):
        path = os.path.join(self.dir.name, name)
        os.makedirs(path)
        for f in files:
            open(os.path.join(path, f), "w").close()
        return path

    def test_removes_runs_and_keeps_the_rest(self):
        runs = [self.make("ecatsetup-test-ab_cd123"), self.make("ecatsetup-test-x1y2z3w4", ())]
        state = self.make("ecatsetup-test-state-abcd1234")       # the test suite's
        other = self.make("ecatsetup-test-abcd1234", ("ethercat.yaml", "notes.txt"))
        mine = self.make("ecatsetup-capture-abcd1234")
        os.symlink(runs[0] + "-target", os.path.join(self.dir.name, "ecatsetup-test-linklink"))
        self.make("ecatsetup-test-ab_cd123-target")
        self.assertEqual(testmode.remove_old_runs(self.dir.name), 2)
        for p in runs:
            self.assertFalse(os.path.exists(p))
        for p in (state, other, mine, runs[0] + "-target"):
            self.assertTrue(os.path.isdir(p), p)
        self.assertTrue(os.path.islink(os.path.join(self.dir.name, "ecatsetup-test-linklink")))

    def test_no_folder(self):
        self.assertEqual(testmode.remove_old_runs(os.path.join(self.dir.name, "gone")), 0)


if __name__ == "__main__":
    unittest.main()
