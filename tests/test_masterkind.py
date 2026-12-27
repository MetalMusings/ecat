"""EtherCAT Setup with an ecat built for IgH's kernel master
(masterkind.py): which master, its tool, its start, its messages, the
commands in the texts, the I/O test's check."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("ECATSETUP_LINUXCNC_SERIES", "2.10")

from ecatsetup import i18n, kernelmaster, masterkind, masterlog, masterstart, testmode  # noqa: E402

KERNEL = {"ECAT_MASTER": "kernel"}
USPACE = {"ECAT_MASTER": "uspace"}
CONF = "MASTER0_DEVICE=\"c4:62:37:06:66:54\"\nDEVICE_MODULES=\"igc\"\n"


class Dirs(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        masterkind._cache.clear()
        self.addCleanup(masterkind._cache.clear)

    def file(self, name, data):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb" if isinstance(data, bytes) else "w") as f:
            f.write(data)
        return path

    def net(self, name, mac):
        self.file(os.path.join("net", name, "address"), mac + "\n")
        return os.path.join(self.dir, "net")


class KindTest(Dirs):
    def env(self, **extra):
        e = {"ECATSETUP_MODULE_DIR": os.path.join(self.dir, "rtlib"), "ECAT_MASTER": ""}
        e.update(extra)
        return mock.patch.dict(os.environ, e)

    def have(self, uspace_tool=True, kernel_lib=True):
        return mock.patch.multiple(masterkind, _kernel_library=lambda: kernel_lib,
                                   shutil=mock.Mock(which=lambda n: "/usr/bin/" + n if uspace_tool else None))

    def test_an_old_ecat_so_is_the_master_it_links(self):
        lib = b"\x7fELF....libyaml-0.so.2\0libethercat.so.%d\0libc.so.6\0"
        self.file("rtlib/ecat.so", lib % 1)
        with self.env():
            self.assertEqual(masterkind.installed(), [masterkind.KERNEL])
            self.assertEqual(masterkind.tool(), "ethercat")
            masterkind._cache.clear()
            self.file("rtlib/ecat.so", lib % 2)
            self.assertEqual(masterkind.installed(), [masterkind.USPACE])
            self.assertEqual(masterkind.tool(), "ethercat-uspace")
            self.assertFalse(masterkind.choosable())

    def test_no_component_is_the_userspace_master(self):
        with self.env():
            self.assertEqual(masterkind.kind(), masterkind.USPACE)

    def test_parts_count_with_their_master(self):
        self.file("rtlib/ecat.so", b"loader")
        self.file("rtlib/ecat_uspace.so", b"part")
        self.file("rtlib/ecat_kernel.so", b"part")
        with self.env(), self.have():
            self.assertEqual(masterkind.installed(), ["uspace", "kernel"])
            self.assertTrue(masterkind.choosable())
        for us, k, want in ((True, False, ["uspace"]), (False, True, ["kernel"])):
            masterkind._cache.clear()
            with self.env(), self.have(us, k):
                self.assertEqual(masterkind.installed(), want)
                self.assertFalse(masterkind.choosable())

    def test_the_configuration_chooses_when_both_are_there(self):
        self.file("rtlib/ecat_uspace.so", b"part")
        self.file("rtlib/ecat_kernel.so", b"part")
        dev = os.path.join(self.dir, "EtherCAT0")
        with self.env(), self.have():
            k = {"master": {"variant": "kernel"}}
            self.assertEqual(masterkind.kind(k, kernel_device=dev), "kernel")
            self.assertEqual(masterkind.kind({"master": {"variant": "uspace"}}, kernel_device=dev), "uspace")
            # without: the kernel master while it is loaded
            self.assertEqual(masterkind.kind({}, kernel_device=dev), "uspace")
            self.file("EtherCAT0", "")
            self.assertEqual(masterkind.kind({}, kernel_device=dev), "kernel")
            self.assertEqual(masterkind.kind({"master": {"variant": "uspace"}}, kernel_device=dev), "uspace")
            # the followed configuration
            cfg = {"master": {"variant": "uspace"}}
            masterkind.follow(lambda: cfg)
            self.addCleanup(masterkind.follow, lambda: None)
            self.assertEqual(masterkind.kind(kernel_device=dev), "uspace")
            cfg["master"]["variant"] = "kernel"
            self.assertEqual(masterkind.tool(), "ethercat")

    def test_a_variant_that_is_not_installed_is_not_taken(self):
        self.file("rtlib/ecat_uspace.so", b"part")
        self.file("rtlib/ecat_kernel.so", b"part")
        with self.env(), self.have(kernel_lib=False):
            self.assertEqual(masterkind.kind({"master": {"variant": "kernel"}}), "uspace")

    def test_the_variable_decides(self):
        self.file("rtlib/ecat.so", b"libethercat.so.1\0")
        with self.env(ECAT_MASTER="uspace"):
            self.assertEqual(masterkind.kind(), masterkind.USPACE)
        with mock.patch.dict(os.environ, KERNEL):
            self.assertTrue(masterkind.is_kernel())

    def test_commands_follow_the_master(self):
        text = "Start one with: sudo ethercat-uspace start; then ethercat-uspace reg_read -p 1"
        with mock.patch.dict(os.environ, USPACE):
            self.assertEqual(masterkind.commands(text), text)
        with mock.patch.dict(os.environ, KERNEL):
            self.assertEqual(masterkind.commands(text),
                             "Start one with: sudo systemctl start ethercat; then ethercat reg_read -p 1")

    def test_running(self):
        dev = os.path.join(self.dir, "EtherCAT0")
        proc = os.path.join(self.dir, "proc")
        self.file("proc/12/comm", "bash\n")
        self.assertFalse(masterkind.running("kernel", dev, proc))
        self.assertFalse(masterkind.running("uspace", dev, proc))
        self.file("EtherCAT0", "")
        self.file("proc/13/comm", "ec_master\n")
        self.assertTrue(masterkind.running("kernel", dev, proc))
        self.assertTrue(masterkind.running("uspace", dev, proc))


class StartTest(Dirs):
    def test_the_service_is_started(self):
        conf = self.file("ethercat.conf", CONF)
        net = self.net("enp2s0", "c4:62:37:06:66:54")
        with mock.patch.dict(os.environ, KERNEL), \
                mock.patch.object(masterstart, "uspace_master_running", return_value=False):
            p = masterstart.plan({"master": {"interface": "enp2s0", "transport": "xdp-native"}},
                                 sys_net=net, kernel_confs=[conf])
        self.assertEqual(p.commands, [["systemctl", "start", "ethercat"]])
        self.assertEqual(p.notes, [])
        self.assertFalse(p.needs_interface)
        self.assertEqual(masterstart.text(p), "sudo systemctl start ethercat")

    def test_the_userspace_master_is_stopped_first(self):
        conf = self.file("ethercat.conf", CONF)
        with mock.patch.dict(os.environ, KERNEL), \
                mock.patch.object(masterstart, "uspace_master_running", return_value=True):
            p = masterstart.plan(None, sys_net=self.dir, kernel_confs=[conf])
        self.assertEqual([c[-1] for c in p.commands], ["stop", "ethercat"])
        self.assertTrue(p.switch)
        self.assertTrue(p.commands[0][0].endswith("ethercat-uspace"))
        self.assertEqual(len(p.notes), 1)

    def test_another_card_is_named(self):
        conf = self.file("ethercat.conf", CONF)
        net = self.net("enp3s0", "00:11:22:33:44:55")
        with mock.patch.dict(os.environ, KERNEL), \
                mock.patch.object(masterstart, "uspace_master_running", return_value=False):
            p = masterstart.plan({"master": {"interface": "enp3s0"}}, sys_net=net, kernel_confs=[conf])
        self.assertEqual(len(p.notes), 1)
        self.assertIn("enp3s0", p.notes[0])
        self.assertIn("c4:62:37:06:66:54", p.notes[0])

    def test_no_card_in_its_configuration(self):
        conf = self.file("ethercat.conf", "MASTER0_DEVICE=\"\"\n")
        with mock.patch.dict(os.environ, KERNEL), \
                mock.patch.object(masterstart, "uspace_master_running", return_value=False):
            p = masterstart.plan(None, sys_net=self.dir, kernel_confs=[conf])
        self.assertIn("MASTER0_DEVICE", p.notes[0])

    def test_restart(self):
        with mock.patch.dict(os.environ, KERNEL):
            p = masterstart.restart_plan(None)
        self.assertEqual(p.commands, [["systemctl", "restart", "ethercat"]])

    def test_userspace_plan_unchanged(self):
        with mock.patch.dict(os.environ, USPACE):
            p = masterstart.plan(None, sys_net=self.dir, kernel_device=os.path.join(self.dir, "no"),
                                 conf=self.file("u.conf", "INTERFACE=enp2s0\n"))
        self.assertEqual(p.commands[0][-1], "start")


class InTheWayTest(Dirs):
    def test_never_in_the_way_of_its_own_ecat(self):
        dev = self.file("EtherCAT0", "")
        conf = self.file("ethercat.conf", CONF)
        net = self.net("enp2s0", "c4:62:37:06:66:54")
        with mock.patch.dict(os.environ, USPACE):
            self.assertIsNotNone(kernelmaster.conflict("enp2s0", device=dev, confs=[conf], sys_net=net))
            self.assertIsNotNone(kernelmaster.at_boot("enp2s0", True, confs=[conf], sys_net=net))
        with mock.patch.dict(os.environ, KERNEL):
            self.assertIsNone(kernelmaster.conflict("enp2s0", device=dev, confs=[conf], sys_net=net))
            self.assertIsNone(kernelmaster.at_boot("enp2s0", True, confs=[conf], sys_net=net))

    def test_main_device(self):
        conf = self.file("ethercat.conf", "# MASTER0_DEVICE=\"x\"\n" + CONF)
        self.assertEqual(kernelmaster.main_device([conf]), (conf, "c4:62:37:06:66:54"))
        self.assertEqual(kernelmaster.main_device([os.path.join(self.dir, "no")]), (None, None))


class TestModeTest(Dirs):
    def test_the_kernel_master_must_run(self):
        cfg = {"master": {"interface": "nosuchcard"}, "slaves": []}
        dev = os.path.join(self.dir, "EtherCAT0")
        with mock.patch.dict(os.environ, KERNEL), mock.patch.object(testmode, "KERNEL_MASTER", dev):
            self.assertIn("systemctl start ethercat", testmode.interface_problem(cfg))
            self.file("EtherCAT0", "")
            self.assertIsNone(testmode.interface_problem(cfg))
        with mock.patch.dict(os.environ, USPACE), \
                mock.patch.object(testmode, "KERNEL_MASTER", os.path.join(self.dir, "none")):
            self.assertIn("nosuchcard", testmode.interface_problem(cfg))


class LogTest(Dirs):
    def test_found_while_loaded(self):
        dev = os.path.join(self.dir, "EtherCAT0")
        with mock.patch.dict(os.environ, KERNEL):
            self.assertIsNone(masterlog.find_master(self.dir, dev))
            self.file("EtherCAT0", "")
            self.assertEqual(masterlog.find_master(self.dir, dev), masterlog.KERNEL)

    def test_kernel_log_since_loaded(self):
        dev = self.file("EtherCAT0", "")
        cmd = masterlog.journal_command(masterlog.KERNEL, ["sudo", "-n"], device=dev)
        self.assertEqual(cmd[:3], ["sudo", "-n", "journalctl"])
        self.assertIn("--dmesg", cmd)
        self.assertIn("--grep=EtherCAT", cmd)
        self.assertIn("--since=@%d" % int(os.stat(dev).st_ctime), cmd)
        self.assertFalse(any(a.startswith("_PID=") for a in cmd))

    def test_followed_with_its_name(self):
        lines = ['{"MESSAGE": "EtherCAT 0: Domain0: Working counter changed to 3/3.", '
                 '"PRIORITY": "6", "__REALTIME_TIMESTAMP": "1766650000000000"}\n']

        class Proc:
            stdout = iter(lines)

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0
        log = masterlog.MasterLog(find=lambda: masterlog.KERNEL, access=lambda: ([], None),
                                  popen=lambda *a, **k: Proc())
        log.poll()
        log.follower.thread.join(5)
        t = log.texts()
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0].source, masterlog.KERNEL_SOURCE)
        self.assertIn("kernel log", log.status())
        log.close()


class EoeTest(unittest.TestCase):
    def test_system_lines(self):
        from ecatsetup import config
        s = {"position": 3, "eoe": {"ip": "192.168.10.2", "mask": "255.255.0.0", "host-ip": "192.168.10.1"}}
        self.assertEqual(config.eoe_system_lines(s),
                         "allow-hotplug eoe0s3\niface eoe0s3 inet static\n    address 192.168.10.1/16")
        self.assertIsNone(config.eoe_system_lines({"position": 3, "eoe": {"ip": "192.168.10.2/24"}}))
        self.assertIsNone(config.eoe_system_lines({"position": 3, "eoe": {"ip": "192.168.10.2/24",
                                                                          "host-ip": "10.0.0.1"}}))
        self.assertIsNone(config.eoe_system_lines({"position": 3}))


class RtCheckTest(Dirs):
    def test_the_kernel_masters_card_for_the_interrupt_rules(self):
        from ecatsetup import rtcheck
        conf = self.file("ethercat.conf", CONF)
        self.file("sys/class/net/enp3s0/address", "00:11:22:33:44:55\n")
        roots = rtcheck.Roots(os.path.join(self.dir, "proc"), os.path.join(self.dir, "sys"))
        # a native driver (ec_igc) took the card away: nothing
        self.assertEqual(rtcheck.kernel_master_nics(roots, [conf]), [])
        # ec_generic: the card stays the system's, with its own interrupt
        self.file("sys/class/net/enp2s0/address", "C4:62:37:06:66:54\n")
        self.assertEqual(rtcheck.kernel_master_nics(roots, [conf]), ["enp2s0"])
        self.assertEqual(rtcheck.kernel_master_nics(roots, [self.file("e.conf", "")]), [])
        # or by its name
        named = self.file("named.conf", 'MASTER0_DEVICE="enp3s0"\n')
        self.assertEqual(rtcheck.kernel_master_nics(roots, [named]), ["enp3s0"])


class CommandsTest(unittest.TestCase):
    TEXT = ("Start one with: sudo ethercat-uspace start\nor sudo ethercat-uspace start -- -i enp2s0; "
            "read with ethercat-uspace reg_read -p N; (sudo ethercat-uspace stop); "
            "linuxcnc-ethercat-uspace 1.8, ethercat-uspace.conf, `ethercat-uspace master`")

    def test_the_kernel_masters_commands(self):
        with mock.patch.dict(os.environ, KERNEL):
            got = i18n.commands(self.TEXT)
        self.assertEqual(got, "Start one with: sudo systemctl start ethercat\nor sudo systemctl start ethercat; "
                              "read with ethercat reg_read -p N; (sudo systemctl stop ethercat); "
                              "linuxcnc-ethercat-uspace 1.8, ethercat-uspace.conf, `ethercat master`")

    def test_unchanged_for_the_userspace_master(self):
        with mock.patch.dict(os.environ, USPACE):
            self.assertEqual(i18n.commands(self.TEXT), self.TEXT)
            self.assertEqual(i18n.tr("sudo ethercat-uspace start"), "sudo ethercat-uspace start")

    def test_in_every_language(self):
        text = "Cannot reach a master: %s\nStart one with: sudo ethercat-uspace start"
        try:
            for lang in ("sv", "de", "fr", "es", "it", "en-plain"):
                i18n.use(lang)
                with mock.patch.dict(os.environ, KERNEL):
                    got = i18n.tr(text)
                self.assertNotEqual(got, text)
                self.assertIn("sudo systemctl start ethercat", got, lang)
                self.assertNotIn("ethercat-uspace", got, lang)
        finally:
            i18n.use("en")


if __name__ == "__main__":
    unittest.main()
