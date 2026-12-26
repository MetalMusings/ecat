"""Why IgH's kernel master does not work (ecatsetup/kernelcheck.py), against
fake /sys, /lib/modules and /proc trees and fake commands."""

import os
import tempfile
import types
import unittest
from unittest import mock

from ecatsetup import kernelcheck, masterstart

RELEASE = "6.12.0-test"
WORKING = """Master0
  Phase: Idle
  Active: no
  Slaves: 4
  Ethernet devices:
    Main: c4:62:37:06:66:54 (attached)
      Link: UP
"""
WAITING = """Master0
  Phase: Waiting for device(s)...
  Active: no
  Slaves: 0
  Ethernet devices:
    Main: c4:62:37:06:66:54 (waiting...)
      Link: DOWN
"""


class Tree:
    def __init__(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = self.dir.name
        self.conf = self.path("etc/ethercat.conf")
        self.device = self.path("dev/EtherCAT0")
        self.roots = kernelcheck.Roots(sys=self.path("sys"), lib_modules=self.path("lib/modules"),
                                       device=self.device, confs=(self.conf,), proc=self.path("proc"),
                                       release=RELEASE)
        os.makedirs(self.path("proc"))
        os.makedirs(self.path("sys/class/net"))
        os.makedirs(self.path("sys/module/ec_master/holders"))

    def path(self, p):
        return os.path.join(self.root, p)

    def write(self, p, text=""):
        full = self.path(p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)

    def working(self):
        """A kernel master that works: built, loaded 1.6.8, its device, a card."""
        self.write("lib/modules/%s/updates/dkms/ec_master.ko.xz" % RELEASE)
        self.write("sys/module/ec_master/version", "1.6.8 1.6.8.g2543cc5\n")
        self.write("dev/EtherCAT0")
        self.write("etc/ethercat.conf", 'MASTER0_DEVICE="c4:62:37:06:66:54"\nDEVICE_MODULES="igc"\n')
        os.makedirs(self.path("sys/module/ec_master/holders/ec_igc"))
        return self

    def card(self, name, mac, driver):
        self.write("sys/class/net/%s/address" % name, mac + "\n")
        os.makedirs(self.path("drivers/" + driver), exist_ok=True)
        os.makedirs(self.path("sys/class/net/%s/device" % name), exist_ok=True)
        os.symlink(self.path("drivers/" + driver), self.path("sys/class/net/%s/device/driver" % name))


def runner(master=WORKING, state="inactive", log=""):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        if argv[:2] == ["ethercat", "master"]:
            return types.SimpleNamespace(returncode=0 if master is not None else 1, stdout=master or "", stderr="")
        if argv[:2] == ["systemctl", "is-active"]:
            return types.SimpleNamespace(returncode=3, stdout=state + "\n", stderr="")
        if "journalctl" in argv:
            return types.SimpleNamespace(returncode=0, stdout=log, stderr="")
        raise AssertionError(argv)
    run.calls = calls
    return run


def texts(tree, run=None, writable=True):
    return [f.text for f in kernelcheck.check(tree.roots, run or runner(), access=lambda: (["sudo", "-n"], None),
                                              writable=lambda path: writable)]


class LadderTest(unittest.TestCase):
    def setUp(self):
        self.t = Tree().working()
        self.addCleanup(self.t.dir.cleanup)

    def test_a_working_master_has_no_findings(self):
        self.assertEqual(texts(self.t), [])

    def test_not_built_for_the_running_kernel(self):
        os.rename(self.t.path("sys/module/ec_master"), self.t.path("sys/module/gone"))
        os.remove(self.t.path("lib/modules/%s/updates/dkms/ec_master.ko.xz" % RELEASE))
        self.t.write("lib/modules/6.1.0-old/updates/dkms/ec_master.ko.xz")   # an older kernel's
        self.assertEqual(texts(self.t), ["IgH's kernel module (ec_master) is not built for the running "
                                         "kernel %s." % RELEASE])

    def test_built_but_not_running(self):
        os.rename(self.t.path("sys/module/ec_master"), self.t.path("sys/module/gone"))
        self.assertEqual(texts(self.t), ["The kernel master is not running."])

    def test_a_failed_service_shows_its_log(self):
        os.rename(self.t.path("sys/module/ec_master"), self.t.path("sys/module/gone"))
        run = runner(state="failed", log="Starting ethercat.service...\nFATAL: Module ec_igc not found.\n")
        f = kernelcheck.check(self.t.roots, run, access=lambda: (["sudo", "-n"], None), writable=lambda p: True)
        self.assertEqual(f[0].text, "ethercat.service failed:")
        self.assertEqual(f[0].more, ["Starting ethercat.service...", "FATAL: Module ec_igc not found."])
        journal = [c for c in run.calls if "journalctl" in c][0]
        self.assertEqual(journal[:3], ["sudo", "-n", "journalctl"])
        self.assertIn("--unit=ethercat", journal)

    def test_a_failed_service_without_a_readable_log(self):
        os.rename(self.t.path("sys/module/ec_master"), self.t.path("sys/module/gone"))
        f = kernelcheck.check(self.t.roots, runner(state="failed"), access=lambda: (None, "no"),
                              writable=lambda p: True)
        self.assertEqual(f[0].more, ["systemctl status ethercat"])

    def test_the_userspace_master_has_the_card(self):
        os.rename(self.t.path("sys/module/ec_master"), self.t.path("sys/module/gone"))
        self.t.write("proc/123/comm", "ec_master\n")
        self.assertEqual(texts(self.t), ["The userspace master has the network card."])

    def test_too_old(self):
        self.t.write("sys/module/ec_master/version", "1.5.2 1.5.2.gabc\n")
        self.assertEqual(texts(self.t), ["IgH 1.5 is loaded: ecat needs 1.6 or newer."])

    def test_no_device_file(self):
        os.remove(self.t.device)
        self.assertEqual(texts(self.t), ["ec_master is loaded, but %s is missing." % self.t.device])

    def test_no_card_named(self):
        self.t.write("etc/ethercat.conf", 'MASTER0_DEVICE=""\n')
        self.assertEqual(texts(self.t), ["%s: MASTER0_DEVICE not set" % self.t.conf])

    def test_waiting_while_the_cards_own_driver_has_it(self):
        self.t.card("enp2s0", "c4:62:37:06:66:54", "igc")
        self.assertEqual(texts(self.t, runner(WAITING)), [
            "enp2s0 still has its own driver igc: ec_igc cannot take the card."])

    def test_waiting_by_name(self):
        self.t.write("etc/ethercat.conf", 'MASTER0_DEVICE="enp2s0"\nDEVICE_MODULES="igc"\n')
        self.t.card("enp2s0", "c4:62:37:06:66:54", "igc")
        self.assertIn("own driver igc", texts(self.t, runner(WAITING))[0])

    def test_waiting_without_the_masters_driver(self):
        os.rmdir(self.t.path("sys/module/ec_master/holders/ec_igc"))
        self.assertEqual(texts(self.t, runner(WAITING)), [
            "The kernel master waits for its network card: DEVICE_MODULES has igc, but ec_igc is not loaded."])

    def test_waiting_for_an_address_no_card_has(self):
        self.t.card("enp3s0", "aa:bb:cc:dd:ee:ff", "r8169")
        self.assertEqual(texts(self.t, runner(WAITING)), [
            "The kernel master waits for c4:62:37:06:66:54: no network card has this address."])

    def test_waiting_with_the_generic_driver(self):
        self.t.write("etc/ethercat.conf", 'MASTER0_DEVICE="enp2s0"\nDEVICE_MODULES="generic"\n')
        self.t.card("enp2s0", "c4:62:37:06:66:54", "igc")
        self.assertEqual(texts(self.t, runner(WAITING)), ["The kernel master waits for its network card (enp2s0)."])

    def test_no_link(self):
        self.assertEqual(texts(self.t, runner(WORKING.replace("Link: UP", "Link: DOWN"))),
                         ["The kernel master's network card has no link."])

    def test_no_slaves(self):
        self.assertEqual(texts(self.t, runner(WORKING.replace("Slaves: 4", "Slaves: 0"))),
                         ["The kernel master sees no slaves."])

    def test_not_writable_is_noted_and_does_not_stop(self):
        f = kernelcheck.check(self.t.roots, runner(WORKING.replace("Slaves: 4", "Slaves: 0")),
                              writable=lambda p: False)
        self.assertEqual([x.text for x in f], [
            "The kernel master sees no slaves.",
            "%s: no permission to write" % self.t.device])
        self.assertEqual([x.stop for x in f], [True, False])

    def test_explain_points_at_igh_documentation(self):
        lines = kernelcheck.explain([kernelcheck.Finding("wrong", ["cmd"])])
        self.assertEqual(lines, ["wrong", "  cmd", "Setting up the kernel master: IgH's documentation, "
                                 + kernelcheck.DOCS])
        # only a note: no pointer
        self.assertEqual(kernelcheck.explain([kernelcheck.Finding("note", stop=False)]), ["note"])
        self.assertEqual(kernelcheck.explain([]), [])


class EoeTest(unittest.TestCase):
    """An EoE device that is up with IgH older than 1.7: its slave's SDO answers get lost."""

    def setUp(self):
        self.t = Tree().working()
        self.addCleanup(self.t.dir.cleanup)

    def eoe(self, name, flags):
        self.t.write("sys/class/net/%s/flags" % name, flags + "\n")

    def test_an_eoe_device_up_is_noted(self):
        self.eoe("eoe0s5", "0x1003")     # IFF_UP
        self.eoe("eoe0s2", "0x1002")     # down: nothing
        self.t.write("sys/class/net/enp2s0/flags", "0x1003\n")   # not EoE
        f = kernelcheck.check(self.t.roots, runner(), access=lambda: (["sudo", "-n"], None),
                              writable=lambda path: True)
        self.assertEqual([x.text for x in f], ["eoe0s5 is up: IgH 1.6 loses this slave's SDO answers while it is up."])
        self.assertEqual(f[0].more, ["sudo ip link set eoe0s5 down"])
        self.assertFalse(f[0].stop)
        self.assertEqual(f[0].device, "eoe0s5")
        # not a stopping finding: no pointer to IgH's documentation
        self.assertNotIn("IgH's documentation", "\n".join(kernelcheck.explain(f)))

    def test_igh_1_7_has_the_fix(self):
        self.eoe("eoe0s5", "0x1003")
        self.t.write("sys/module/ec_master/version", "1.7.0 1.7.0.gabc\n")
        self.assertEqual(kernelcheck.eoe_notes(self.t.roots), [])

    def test_without_the_kernel_master(self):
        self.eoe("eoe0s5", "0x1003")
        os.rename(self.t.path("sys/module/ec_master"), self.t.path("sys/module/gone"))
        self.assertEqual(kernelcheck.eoe_notes(self.t.roots), [])


class DiagnoseTest(unittest.TestCase):
    """The note under its slave in the bus diagnosis."""

    def test_the_note_goes_to_its_slave(self):
        from ecatsetup import diagnose, masterkind
        f = kernelcheck.Finding("eoe0s5 is up: ...", ["sudo ip link set eoe0s5 down"], stop=False)
        f.device = "eoe0s5"
        g = kernelcheck.Finding("eoe0a7 is up: ...", [], stop=False)    # by alias: not a position
        g.device = "eoe0a7"
        with mock.patch.object(masterkind, "is_kernel", lambda cfg=None: True), \
                mock.patch.object(kernelcheck, "eoe_notes", lambda: [f, g]):
            self.assertEqual(diagnose._eoe_notes(), {5: [f]})
        with mock.patch.object(masterkind, "is_kernel", lambda cfg=None: False), \
                mock.patch.object(kernelcheck, "eoe_notes", lambda: [f]):
            self.assertEqual(diagnose._eoe_notes(), {})


class VersionTest(unittest.TestCase):
    def test_version(self):
        self.assertEqual(kernelcheck.version("1.6.8 1.6.8.g2543cc5-1+27.3"), (1, 6))
        self.assertEqual(kernelcheck.version("1.10.0"), (1, 10))
        self.assertIsNone(kernelcheck.version(None))


class StartTest(unittest.TestCase):
    def test_a_failed_kernel_start_is_explained(self):
        p = masterstart.Plan([["systemctl", "start", "ethercat"]], [], kernel=True)
        run = lambda argv, **kw: types.SimpleNamespace(returncode=1, stderr="Job failed.")
        with mock.patch.object(kernelcheck, "check", return_value=[kernelcheck.Finding("why", ["cmd"])]):
            ok, message = masterstart.run(p, runner=run)
        self.assertFalse(ok)
        self.assertEqual(message.splitlines(), ["systemctl start ethercat: Job failed.", "", "why", "  cmd",
                                                "Setting up the kernel master: IgH's documentation, "
                                                + kernelcheck.DOCS])

    def test_the_userspace_start_is_not(self):
        p = masterstart.Plan([["ethercat-uspace", "start"]], [])
        run = lambda argv, **kw: types.SimpleNamespace(returncode=1, stderr="no")
        with mock.patch.object(kernelcheck, "check", side_effect=AssertionError):
            ok, message = masterstart.run(p, runner=run)
        self.assertEqual(message, "ethercat-uspace start: no")

    def test_the_kernel_plans_are_marked(self):
        with mock.patch.object(masterstart.masterkind, "is_kernel", return_value=True):
            self.assertTrue(masterstart.restart_plan().kernel)
        self.assertTrue(masterstart.kernel_plan(kernel_confs=("/nonexistent",), proc="/nonexistent").kernel)


if __name__ == "__main__":
    unittest.main()
