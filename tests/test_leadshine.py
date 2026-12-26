"""A two-axis Leadshine stepper drive (2CS3E / 2EM3E) from its ESI file to the
HAL files, without a bus: the proposal, the check, the INI lines and the HAL
lines ecat writes, and the device file (ecatsetup/devices/leadshine-2cs3e-2em3e.yaml).

The ESI file below is cut down from Leadshine's 2CS3E-Flat_V1.00.xml (not kept
in the repository): its assigned PDOs, one optional PDO, the DC modes and the
0x5500 record mapped by subindex, as the real file has them."""

import os
import tempfile
import unittest

os.environ.setdefault("ECATSETUP_DEVICES", "/nonexistent")

from ecatsetup import coe, config, esi, iniconfig, integrate, propose, quirks, sii  # noqa: E402


def _entry(index, sub, bits, name, dtype):
    return ("<Entry><Index>#x%04X</Index><SubIndex>%d</SubIndex><BitLen>%d</BitLen>"
            "<Name>%s</Name><DataType>%s</DataType></Entry>" % (index, sub, bits, name, dtype))


def _axis_pdos(a):
    """Axis a's (0 or 1) PDOs, at + 0x800 and + 0x10 for the second axis."""
    o, n = a * 0x800, a * 0x10
    rx = ("<RxPdo Sm=\"2\"><Index>#x%04X</Index><Name>RxPDO %d</Name>" % (0x1600 + n, a + 1)
          + _entry(0x6040 + o, 0, 16, "Control word", "UINT")
          + _entry(0x607A + o, 0, 32, "Target position", "DINT")
          + _entry(0x60B8 + o, 0, 16, "Touch probe function", "UINT") + "</RxPdo>")
    # an optional PDO (no Sm): not assigned by default
    rx += ("<RxPdo><Index>#x%04X</Index><Name>RxPDO PP %d</Name>" % (0x1601 + n, a + 1)
           + _entry(0x6040 + o, 0, 16, "Control word", "UINT")
           + _entry(0x607A + o, 0, 32, "Target position", "DINT")
           + _entry(0x6081 + o, 0, 32, "Profile velocity", "UDINT")
           + _entry(0x6060 + o, 0, 8, "Modes of operation", "SINT") + "</RxPdo>")
    tx = ("<TxPdo Sm=\"3\"><Index>#x%04X</Index><Name>TxPDO %d</Name>" % (0x1A00 + n, a + 1)
          + _entry(0x603F + o, 0, 16, "Error code", "UINT")
          + _entry(0x6041 + o, 0, 16, "Status word", "UINT")
          + _entry(0x6061 + o, 0, 8, "Modes of operation display", "SINT")
          + _entry(0x6064 + o, 0, 32, "Position actual value", "DINT")
          + _entry(0x60B9 + o, 0, 16, "Touch probe status", "UINT")
          + _entry(0x60BA + o, 0, 32, "Touch probe pos1 pos value", "DINT")
          + _entry(0x60FD + o, 0, 32, "Digital inputs", "UDINT")
          + _entry(0x5500 + o, 1, 32, "Number of Turns of Absolute Encoder", "UDINT")
          + _entry(0x5500 + o, 2, 32, "Single Turn Position of Absolute Encoder", "DINT")
          + "</TxPdo>")
    return rx, tx


def esi_text(product=0x3100, name="2CS3E-D507"):
    rx1, tx1 = _axis_pdos(0)
    rx2, tx2 = _axis_pdos(1)
    return ("<?xml version=\"1.0\"?><EtherCATInfo><Vendor><Id>#x00004321</Id></Vendor>"
            "<Descriptions><Devices><Device Physics=\"YY\">"
            "<Type ProductCode=\"#x%04X\" RevisionNo=\"1\">%s</Type><Name>%s(COE)</Name>"
            "<Profile><ProfileNo>402</ProfileNo></Profile>"
            "<Sm ControlByte=\"#x26\" Enable=\"1\" StartAddress=\"#x1000\">MBoxOut</Sm>"
            "<Sm ControlByte=\"#x22\" Enable=\"1\" StartAddress=\"#x1400\">MBoxIn</Sm>"
            "<Sm ControlByte=\"#x64\" Enable=\"1\" StartAddress=\"#x1800\">Outputs</Sm>"
            "<Sm ControlByte=\"#x20\" Enable=\"1\" StartAddress=\"#x1C00\">Inputs</Sm>"
            % (product, name, name)
            + rx1 + rx2 + tx1 + tx2 +
            "<Mailbox><CoE SdoInfo=\"1\" PdoAssign=\"1\" PdoConfig=\"1\"/></Mailbox>"
            "<Dc><OpMode><Name>DC</Name><Desc>DC-Synchron</Desc><AssignActivate>#x0700</AssignActivate>"
            "<CycleTimeSync0 Factor=\"1\">0</CycleTimeSync0><ShiftTimeSync0>0</ShiftTimeSync0>"
            "<CycleTimeSync1 Factor=\"1\">0</CycleTimeSync1></OpMode>"
            "<OpMode><Name>Free Run</Name><Desc>Free-Run</Desc><AssignActivate>#x0000</AssignActivate></OpMode></Dc>"
            "</Device></Devices></Descriptions></EtherCATInfo>")


def proposal(product=0x3100):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "2CS3E-Flat.xml")
        with open(path, "w") as f:
            f.write(esi_text(product))
        dev = esi.load_file(path)[0]
    s = sii.Sii(0x4321, product, 1, 0, 0x04, name="2CS3E-D507")
    return propose.propose({"position": 0, "dc": True}, s, coe.Dictionary(), device_type=0x00020192,
                           esi_dev=dev, esi_exact=True)


class TestTwoAxisLeadshine(unittest.TestCase):
    def setUp(self):
        quirks.load(reload=True)
        self.p = proposal()
        self.slave = config.slave_from_proposal(self.p, "xy")
        self.cfg = {"ecat": 1, "master": {"interface": "eth0", "transport": "raw"}, "slaves": [self.slave]}

    def test_two_cia402_axes_from_the_esi_file(self):
        self.assertEqual(self.p.axes, 2)
        self.assertEqual(self.slave["cia402"], {"mode": "csp", "axes": ["xy-1", "xy-2"]})
        # the ESI file's assigned PDOs, not the optional ones
        got = {k: [pdo["pdo"] for pdo in self.slave["process-data"][k]] for k in ("outputs", "inputs")}
        self.assertEqual(got, {"outputs": ["0x1600", "0x1610"], "inputs": ["0x1A00", "0x1A10"]})
        roles = {(e.index, e.subindex): (e.role, e.pin) for pd in self.p.pdos for e in pd.entries}
        for o in (0, 0x800):
            self.assertEqual(roles[(0x6040 + o, 0)][0], "profile")
            self.assertEqual(roles[(0x607A + o, 0)][0], "profile")
            self.assertEqual(roles[(0x6041 + o, 0)][0], "profile")
        self.assertEqual(roles[(0x60FD, 0)], ("pin", "digital-inputs-1"))
        self.assertEqual(roles[(0x68FD, 0)], ("pin", "digital-inputs-2"))
        # the absolute encoder record, mapped by subindex: plain pins of each axis
        self.assertEqual(roles[(0x5500, 1)][0], "pin")
        self.assertEqual(roles[(0x5D00, 1)][0], "pin")
        self.assertNotEqual(roles[(0x5500, 1)][1], roles[(0x5D00, 1)][1])

    def test_the_mode_is_written_at_start(self):
        # 0x6060 is not in the assigned PDOs: each axis's mode goes in at PREOP->SAFEOP
        rows = {r["object"]: r for r in self.slave.get("init-cmds", [])}
        for obj in ("0x6060:00", "0x6860:00"):
            self.assertEqual((rows[obj]["at"], rows[obj]["from"]), ("PS", "profile"), obj)

    def test_dc_with_sync1_at_every_sync0(self):
        self.assertEqual(self.slave["dc"]["assign-activate"], "0x0700")
        self.assertEqual(self.slave["dc"]["sync0-cycles"], 1)
        self.assertEqual((self.slave["dc"]["sync1-cycles"], self.slave["dc"]["sync1-shift-ns"]), (1, 0))
        self.assertFalse([n for n in self.p.notes if "SYNC1" in n])

    def test_check_ini_lines_and_hal(self):
        self.assertEqual(config.check(self.cfg), [])
        # the INI file's [ETHERCAT] lines read back as the same configuration
        text = iniconfig.section_text("", self.cfg)
        back = iniconfig.parse(text)
        self.assertEqual(config.check(back), [])
        self.assertEqual(back["slaves"][0]["dc"], self.slave["dc"])
        self.assertEqual(back["slaves"][0]["cia402"], self.slave["cia402"])
        self.assertEqual(back["slaves"][0]["process-data"], self.slave["process-data"])
        # one joint per axis, as a machine has them
        self.assertEqual(sorted(integrate.drives(self.cfg)), ["xy-1", "xy-2"])
        integrate.set_joint(self.cfg, 0, "xy-1", 100.0)
        integrate.set_joint(self.cfg, 1, "xy-2", 100.0)
        self.assertEqual(config.check(self.cfg), [])
        p = integrate.Plan()
        load, main = integrate.ecat_hal(self.cfg, integrate.Context(), p)
        self.assertEqual(p.errors, [])
        self.assertIn("loadrt ecat", load)
        for joint, axis in ((0, "xy-1"), (1, "xy-2")):
            self.assertIn("joint.%d.motor-pos-cmd => %s.pos-cmd" % (joint, axis), main)
            self.assertIn("setp %s.pos-scale [JOINT_%d]SCALE" % (axis, joint), load)

    def test_device_file_matches_old_and_new_codes(self):
        for product in (0x3100, 0x2100, 0x2200, 0xB100, 0xB200, 0xA100, 0xA200, 0xA300):
            self.assertEqual(quirks.of((0x4321, product)).get("name"), "Leadshine 2CS3E / 2EM3E",
                             hex(product))
        self.assertEqual(quirks.of((0x4321, 0x1100)), {})       # the one-axis CS3E-D507
        notes = "\n".join(t for _, t in quirks.notes((0x4321, 0x3100)))
        for fact in ("0x5400:01", "0x2010:01", "0x2152", "bit 4 (IN1)", "0x3FFE:01", "0x2073"):
            self.assertIn(fact, notes)
        # notes only: the device file sets no pins and no settings
        self.assertEqual(quirks.pins((0x4321, 0x3100)), {})
        self.assertEqual(quirks.settings((0x4321, 0x3100)), [])


if __name__ == "__main__":
    unittest.main()
