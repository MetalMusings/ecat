"""Tests of the ecat setup prototype, without a bus.

Run with: python3 -m unittest discover -s tests
"""

import copy
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
# the tests are written for 2.10 unless they say otherwise (lcnc_env.series)
os.environ.setdefault("ECATSETUP_LINUXCNC_SERIES", "2.10")
# device files: only those that come with the program
os.environ["ECATSETUP_DEVICES"] = os.path.join(os.path.dirname(__file__), "no-such-dir")
os.environ["ECATSETUP_MEASURED"] = os.path.join(os.path.dirname(__file__), "no-such-dir")
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
# state (test lock, drive limits): never the user's own
if "ECATSETUP_TEST_STATE" not in os.environ:
    # one folder for the whole run: the state, and every temporary file of the
    # tests and of what they start (TMPDIR); removed when the run ends
    os.environ["ECATSETUP_TEST_STATE"] = os.environ["XDG_STATE_HOME"] = os.environ["TMPDIR"] = \
        __import__("tempfile").tempdir = __import__("tempfile").mkdtemp(prefix="ecatsetup-test-state-")
    __import__("atexit").register(__import__("shutil").rmtree, os.environ["ECATSETUP_TEST_STATE"], True)

from ecatsetup import halpins, update, diagnose, coe, config, esi, importxml, lcecxml, propose, sii  # noqa: E402
os.environ.setdefault("ECATSETUP_TERMS", "master")    # the command line takes the terms of the setting

DATA = os.path.join(os.path.dirname(__file__), "data")


def easercat():
    with open(os.path.join(DATA, "easercat7000.sii"), "rb") as f:
        s = sii.parse(f.read())
    with open(os.path.join(DATA, "easercat7000-sdos.txt")) as f:
        d = coe.Dictionary(f.read())
    return s, d


class TestSii(unittest.TestCase):
    def test_identity_and_names(self):
        s, _ = easercat()
        self.assertEqual((s.vendor_id, s.product_code, s.revision), (0xD0BED1D0, 0x7000, 2))
        self.assertEqual(s.name, "MetalMusings EaserCAT 7000")
        self.assertTrue(s.has_coe)

    def test_sync_managers_and_pdos(self):
        s, _ = easercat()
        self.assertEqual([m.type for m in s.sync_managers],
                         ["mailbox out", "mailbox in", "outputs", "inputs"])
        pdos = {p.index: p for p in s.pdos}
        self.assertEqual(pdos[0x1A01].sm, 3)
        self.assertEqual([e.name for e in pdos[0x1A01].entries][:2], ["RawData", "CalculatedVoltage"])
        self.assertEqual(pdos[0x1A01].entries[1].data_type, "REAL")
        # This slave's SII gives subindex 0 for every entry of a record.
        self.assertEqual({e.subindex for e in pdos[0x1A01].entries}, {0})


class TestCoe(unittest.TestCase):
    def test_dictionary(self):
        _, d = easercat()
        self.assertEqual(d.objects[0x2000], "Settings_Unit1")
        self.assertEqual([e.subindex for e in d.subentries(0x6001)], [1, 2, 3, 4, 5])
        self.assertEqual(d.name(0x6001, 2), "Out_Unit1: CalculatedVoltage")


class TestPropose(unittest.TestCase):
    def test_a_legacy_encoder_without_esi_says_what_is_missing(self):
        from ecatsetup import sii
        pdos = [sii.Pdo(0x1600, "rx", 2, "Outputs", False, False, [
                    sii.PdoEntry(0x7000, 1, "Ctrl", "USINT", 8), sii.PdoEntry(0x7000, 2, "Value", "UINT", 16)]),
                sii.Pdo(0x1A00, "tx", 3, "Inputs", False, False, [
                    sii.PdoEntry(0x6000, 1, "Status", "USINT", 8), sii.PdoEntry(0x6000, 2, "Value", "UINT", 16),
                    sii.PdoEntry(0x6000, 3, "Latch", "UINT", 16)])]
        s = sii.Sii(0x2, 0x13ED3052, 0x3F90000, 0, 0x04, name="EL5101", pdos=pdos)
        p = propose.propose({"position": 3, "dc": False}, s, coe.Dictionary(), device_type=5001)
        self.assertEqual(p.encoders, [])
        self.assertTrue(any("no ESI file matches it" in n and "Standard 32 Bit (MDP 511)" in n
                            for n in p.notes), p.notes)

    def test_pdos_as_read_when_neither_sii_nor_esi_has_any(self):
        # MetalMusings' THCAD reader (2026-12-11): its SII has no PDO categories, 0x1000
        # says MDP, no ESI file; the master read 0x1C12/0x1C13 over CoE
        from ecatsetup import pdoreq
        d = coe.Dictionary('SDO 0x6000, "Velocity"\n  0x6000:00, r-r-r-, float, 32 bit, "Velocity"\n'
                           'SDO 0x7000, "Scale"\n  0x7000:00, r-r-r-, float, 32 bit, "Scale"\n')
        own = [(2, "rx", 0x1600, "Scale", [(0x7000, 0, 32, "Scale")]),
               (3, "tx", 0x1A00, "Velocity", [(0x6000, 0, 32, "Velocity")])]
        read = pdoreq.own_pdos(own, None, d)
        self.assertEqual([pd.entries[0].data_type for pd in read], ["REAL", "REAL"])  # not UDINT
        s = sii.Sii(0xAAA, 0xCADCAD, 3, 1, 0x04, name="THCAD Reader", pdos=[])
        p = propose.propose({"position": 4, "dc": False}, s, d, device_type=5001, read_pdos=read)
        entries = {(e.index, e.subindex): e for pd in p.pdos for e in pd.entries}
        self.assertEqual(sorted(entries), [(0x6000, 0), (0x7000, 0)])
        self.assertEqual(entries[(0x6000, 0)].hal_type, "real")
        self.assertIn("as the master read it", p.pdo_source)
        self.assertFalse(any("no process data" in n for n in p.notes), p.notes)
        # the SII's own PDOs come first: what was read is only the last resort
        s.pdos = [sii.Pdo(0x1A00, "tx", 3, "Inputs", False, False, [sii.PdoEntry(0x6000, 0, "V", "UDINT", 32)])]
        p = propose.propose({"position": 4, "dc": False}, s, d, device_type=5001, read_pdos=read)
        self.assertEqual([pd.index for pd in p.pdos], [0x1A00])
        self.assertIn("SII", p.pdo_source)

    def test_entries_of_bit_array_or_no_type_are_plain_unsigned(self):
        # EaserCAT 5000 (2026-12-13): a LAN9252 in Digital I/O mode, no mailbox, so no
        # CoE; its ESI types the bytes BITARR8, an SII made without types has type 0
        pdos = [sii.Pdo(0x1A00, "rx", 0, "Byte 0", False, False, [
                    sii.PdoEntry(0x3101, 1, "Output", "BITARR8", 8)]),
                sii.Pdo(0x1600, "tx", 1, "Byte 0", False, False, [
                    sii.PdoEntry(0x3001, 1, "Input", "type 0x00", 8),
                    sii.PdoEntry(0x3002, 1, "Word", "BITARR16", 16),
                    sii.PdoEntry(0x3003, 1, "Flag", "type 0x00", 1)])]
        s = sii.Sii(0x4D8, 0xD, 1, 0, 0, name="LAN9252-DIGIO", pdos=pdos)
        p = propose.propose({"position": 4, "dc": False}, s, coe.Dictionary())
        types = {(e.index, e.subindex): (e.data_type, e.hal_type) for pd in p.pdos for e in pd.entries}
        self.assertEqual(types, {(0x3101, 1): ("USINT", "uint"), (0x3001, 1): ("USINT", "uint"),
                                 (0x3002, 1): ("UINT", "uint"), (0x3003, 1): ("BOOL", "bool")})
        self.assertTrue(any("BITARR8 taken as USINT" in n for n in p.notes), p.notes)
        self.assertEqual(config.check(config.from_proposals([p], "enp2s0", "raw")), [])

    def test_mdp_slave(self):
        s, d = easercat()
        p = propose.propose({"position": 3, "dc": False}, s, d, device_type=5001)
        self.assertEqual(p.profile, 5001)
        entries = {(e.index, e.subindex): e for pd in p.pdos for e in pd.entries}
        # Subindexes corrected from the CoE dictionary.
        self.assertIn((0x6001, 2), entries)
        self.assertEqual(entries[(0x6001, 2)].pin, "out-unit1.calculated-voltage")
        self.assertEqual(entries[(0x6001, 2)].hal_type, "real")
        # no device file: the I/O words are whole pins (the user names bits in the window)
        self.assertFalse(entries[(0x7000, 0)].split)
        self.assertTrue(entries[(0x7000, 0)].pin)
        self.assertFalse(any("device file" in n for n in p.notes))
        self.assertTrue(any("subindexes taken from the CoE dictionary" in n for n in p.notes))
        self.assertIsNone(p.dc_assign)

    def test_optional_dc_is_not_used(self):
        # An I/O terminal such as the EL5101 lists free run first, DC as an option.
        s, d = easercat()
        s.dc_modes = [sii.DcMode("Synchron", 0, 0, 0, 0), sii.DcMode("DC", 0x320, 0, 0, 1)]
        p = propose.propose({"position": 3, "dc": True}, s, d, device_type=5001)
        self.assertIsNone(p.dc_assign)
        self.assertTrue(any("DC is optional" in n for n in p.notes))
        self.assertEqual(len(p.settings), 10)

    def test_a_pdo_on_a_mailbox_sync_manager_is_not_assigned(self):
        # a Lichuan LC10E's SII (forum, 2026-11-28): optional PDOs on SM0, the
        # mailbox, where 0xFF ("not assigned") belongs
        s = sii.parse(lc10e_like_sii())
        self.assertEqual({p.index: p.sm for p in s.pdos},
                         {0x1600: 2, 0x1701: None, 0x1A00: 3, 0x1B01: None})
        # said in the proposal, with the other notes on the device
        p = propose.propose({"position": 1, "dc": False}, s, coe.Dictionary())
        self.assertTrue(any("PDOs 0x1701, 0x1B01 to SM0, the mailbox (not standard" in n
                            for n in p.notes), p.notes)
        # a standard SII says nothing of it
        p = propose.propose({"position": 1, "dc": False}, self.cia402_sii([]), coe.Dictionary())
        self.assertFalse(any("mailbox" in n for n in p.notes), p.notes)

    def cia402_sii(self, tx_entries):
        s = sii.Sii(0xA88, 0xA880002, 0x202, 0, 0x04, name="Drive")
        s.pdos = [
            sii.Pdo(0x1600, "rx", 2, "Receive PDO 1", False, False, [
                sii.PdoEntry(0x6040, 0, "Control Word", "UINT", 16),
                sii.PdoEntry(0x6060, 0, "Modes of Operation", "SINT", 8),
                sii.PdoEntry(0x607A, 0, "Target Position", "DINT", 32)]),
            sii.Pdo(0x1A00, "tx", 3, "Transmit PDO 1", False, False, tx_entries),
        ]
        s.dc_modes = [sii.DcMode("DC", 0x300, 0, 0, 1), sii.DcMode("Synchron", 0, 0, 0, 1)]
        return s

    def analog_sii(self, name):
        s = sii.Sii(0x2, 0x0C1E3052, 0x00140000, 0, 0x04, name=name)
        s.pdos = [
            sii.Pdo(0x1A00, "tx", 3, "AI Standard Channel 1", False, False, [
                sii.PdoEntry(0x6000, 1, "Status__Underrange", "BOOL", 1),
                sii.PdoEntry(0x6000, 7, "Status__Error", "BOOL", 1),
                sii.PdoEntry(0x6000, 0x11, "Value", "INT", 16)]),
            sii.Pdo(0x1600, "rx", 2, "AO Outputs Channel 1", False, False, [
                sii.PdoEntry(0x7000, 0x11, "Analog output", "INT", 16)]),
        ]
        return s

    def test_stepper_terminal(self):
        s = sii.Sii(0x2, 0x1B813052, 0x00100000, 0, 0x04, name="EL7041 1Ch. Stepper motor output stage (50V, 5A)")
        s.pdos = [
            sii.Pdo(0x1602, "rx", 2, "STM RxPDO-Map Control", False, False, [
                sii.PdoEntry(0x7010, 0x01, "Enable", "BOOL", 1),
                sii.PdoEntry(0x7010, 0x02, "Reset", "BOOL", 1),
                sii.PdoEntry(0x7010, 0x03, "Reduce torque", "BOOL", 1),
                sii.PdoEntry(0, 0, "", "", 13)]),
            sii.Pdo(0x1604, "rx", 2, "STM RxPDO-Map Velocity", False, False, [
                sii.PdoEntry(0x7010, 0x21, "Velocity", "INT", 16)]),
            sii.Pdo(0x1A03, "tx", 3, "STM TxPDO-Map Status", False, False, [
                sii.PdoEntry(0x6010, 0x01, "Status__Ready to enable", "BOOL", 1),
                sii.PdoEntry(0x6010, 0x04, "Status__Error", "BOOL", 1)]),
        ]
        p = propose.propose({"position": 1, "dc": False}, s, coe.Dictionary(), device_type=5001)
        e = {(x.index, x.subindex): x for pd in p.pdos for x in pd.entries}
        self.assertEqual([(e[(0x7010, i)].pin, e[(0x7010, i)].hal_type) for i in (1, 2, 3)],
                         [("enable", "bool"), ("reset", "bool"), ("reduce-torque", "bool")])
        v = e[(0x7010, 0x21)]
        self.assertEqual((v.pin, v.hal_type, v.scale), ("velocity", "real", 32767.0))
        self.assertEqual(e[(0x6010, 4)].pin, "error")
        self.assertTrue(any("from the device file beckhoff-el7041.yaml" in n for n in p.notes), p.notes)
        slave = config.slave_from_proposal(p)
        cfg = {"ecat": 1, "master": {"interface": "x", "transport": "raw"}, "slaves": [slave]}
        self.assertEqual(config.check(cfg), [])

    def test_read_modules(self):
        from unittest import mock
        from ecatsetup import session, tool
        c = coe.Dictionary()
        c.objects = {0xF050: "Detected Module Ident List"}
        vals = {(0xF050, 0): 2, (0xF050, 1): 0x101, (0xF050, 2): 0x202}
        with mock.patch.object(tool, "upload", lambda pos, i, sub, t: vals.get((i, sub))):
            self.assertEqual(session.read_modules(3, c, 0xF050), [0x101, 0x202])
            self.assertIsNone(session.read_modules(3, c, 0xF030))     # not in the dictionary
            del vals[(0xF050, 2)]
            self.assertIsNone(session.read_modules(3, c, 0xF050))     # a sub could not be read

    def test_modular_device(self):
        p = propose.Proposal(1, 2, 3, 0, 0, "Coupler")
        propose.add_modules(p, [0x101, 0x202], [0x101])
        self.assertEqual(p.modules, [0x101, 0x202])
        self.assertIn("modular device: 2 modules detected (0xF050: 0x00000101, 0x00000202)",
                      p.notes[0])
        self.assertIn("differ from those detected", p.notes[1])
        self.assertEqual(config.slave_from_proposal(p)["modules"], ["0x00000101", "0x00000202"])
        q = propose.Proposal(1, 2, 3, 0, 0, "Terminal")
        propose.add_modules(q, None, None)
        self.assertIsNone(q.modules)
        self.assertNotIn("modules", config.slave_from_proposal(q))

    def test_analog_range(self):
        self.assertEqual(propose.analog_range("EL3102 2K. Ana. Eingang +/-10V, DIFF"),
                         (-10.0, 10.0, "V"))
        self.assertEqual(propose.analog_range("EL3052 2Ch. Ana. Input 4-20mA"), (4.0, 20.0, "mA"))
        self.assertEqual(propose.analog_range("EL4002 0..10 V"), (0.0, 10.0, "V"))
        self.assertEqual(propose.analog_range("±75 mV"), (-75.0, 75.0, "mV"))
        self.assertIsNone(propose.analog_range("EL3202 PT100 (RTD)"))
        self.assertIsNone(propose.analog_range("EL1008 8Ch. Dig. Input 24V, 3ms"))
        # raw 0x7FFF is the top; 0 the bottom of 4..20 mA, or 0 of +/-10 V
        sc, off = propose.analog_scaling((4.0, 20.0, "mA"), output=False)
        self.assertAlmostEqual(0x7FFF * sc + off, 20.0)
        self.assertAlmostEqual(0 * sc + off, 4.0)
        sc, off = propose.analog_scaling((4.0, 20.0, "mA"), output=True)
        self.assertAlmostEqual((12.0 + off) * sc, 0x7FFF / 2)
        sc, off = propose.analog_scaling((-10.0, 10.0, "V"), output=False)
        self.assertAlmostEqual(-0x7FFF * sc + off, -10.0)

    def test_analog_terminal(self):
        p = propose.propose({"position": 2, "dc": False},
                            self.analog_sii("EL3102 2Ch. Ana. Input +/-10V, Diff."),
                            coe.Dictionary(), device_type=5001)
        e = {(x.index, x.subindex): x for pd in p.pdos for x in pd.entries}
        v, out = e[(0x6000, 0x11)], e[(0x7000, 0x11)]
        self.assertEqual((v.pin, v.hal_type), ("value", "real"))
        self.assertAlmostEqual(v.scale, 10.0 / 0x7FFF)
        self.assertEqual(out.hal_type, "real")
        self.assertAlmostEqual(out.scale, 0x7FFF / 10.0)
        self.assertEqual(e[(0x6000, 7)].pin, "error")
        self.assertTrue(any("value: analog input, -10..10 V" in n for n in p.notes))
        s = config.slave_from_proposal(p)
        entry = s["process-data"]["inputs"][0]["entries"][2]
        self.assertEqual((entry["hal-type"], round(entry["scale"], 9)), ("real", round(10 / 0x7FFF, 9)))
        self.assertNotIn("offset", entry)
        cfg = {"ecat": 1, "master": {"interface": "x", "transport": "raw"}, "slaves": [s]}
        self.assertEqual(config.check(cfg), [])
        # no range in the name: raw counts, with a note
        p = propose.propose({"position": 2, "dc": False}, self.analog_sii("Analog box"),
                            coe.Dictionary(), device_type=5001)
        v = next(x for pd in p.pdos for x in pd.entries if x.subindex == 0x11)
        self.assertEqual(v.hal_type, "sint")
        self.assertTrue(any("raw counts" in n for n in p.notes))

    def test_cia402_drive(self):
        s = self.cia402_sii([sii.PdoEntry(0x6041, 0, "Status Word", "UINT", 16),
                             sii.PdoEntry(0x6064, 0, "Position Actual Value", "DINT", 32)])
        p = propose.propose({"position": 0, "dc": True}, s, coe.Dictionary(),
                            device_type=0x00040192, drive_modes=0x1AD)
        self.assertEqual(p.profile, 402)
        self.assertEqual(p.drive_modes, ["PP", "PV", "TQ", "HM", "CSP", "CSV"])
        roles = {e.index: (e.role, e.pin) for pd in p.pdos for e in pd.entries}
        self.assertEqual(roles[0x6040], ("profile", ""))
        self.assertEqual(roles[0x607A], ("profile", ""))
        self.assertEqual(roles[0x6064], ("profile", ""))
        self.assertEqual((p.dc_assign, p.dc_sync0_factor), (0x300, 1))
        self.assertEqual(p.notes, [])

    def test_digital_outputs_are_a_bit_pattern(self):
        # the digital outputs are bits, not a number: a value too wide is cut, not held at the top
        s = sii.Sii(0xA88, 0xA880010, 1, 0, 0x04, name="DRV")
        s.pdos = [
            sii.Pdo(0x1600, "rx", 2, "RxPDO", False, False, [
                sii.PdoEntry(0x6040, 0, "Control Word", "UINT", 16),
                sii.PdoEntry(0x607A, 0, "Target Position", "DINT", 32),
                sii.PdoEntry(0x60FE, 1, "Digital Outputs", "UDINT", 32)]),
            sii.Pdo(0x1A00, "tx", 3, "TxPDO", False, False, [
                sii.PdoEntry(0x6041, 0, "Status Word", "UINT", 16),
                sii.PdoEntry(0x6064, 0, "Position Actual Value", "DINT", 32),
                sii.PdoEntry(0x60FD, 0, "Digital Inputs", "UDINT", 32)])]
        p = propose.propose({"position": 0, "dc": True}, s, coe.Dictionary(), device_type=0x192)
        slave = config.slave_from_proposal(p, "d")
        entries = {e["object"]: e for k in ("outputs", "inputs")
                   for pdo in slave["process-data"][k] for e in pdo["entries"]}
        out = entries["0x60FE:01"]
        self.assertEqual((out["pin"], out["hal-type"], out.get("raw")), ("digital-outputs", "uint", True))
        self.assertNotIn("raw", entries["0x60FD:00"])
        self.assertEqual(config.check({"ecat": 1, "master": {}, "slaves": [slave]}), [])

    def test_two_axes(self):
        s = sii.Sii(0xA88, 0xA880010, 1, 0, 0x04, name="ECT60x2")
        s.pdos = [
            sii.Pdo(0x1600, "rx", 2, "Receive PDO 1", False, False, [
                sii.PdoEntry(0x6040, 0, "Control Word", "UINT", 16),
                sii.PdoEntry(0x607A, 0, "Target Position", "DINT", 32),
                sii.PdoEntry(0x6840, 0, "Control Word", "UINT", 16),
                sii.PdoEntry(0x687A, 0, "Target Position", "DINT", 32)]),
            sii.Pdo(0x1A00, "tx", 3, "Transmit PDO 1", False, False, [
                sii.PdoEntry(0x6041, 0, "Status Word", "UINT", 16),
                sii.PdoEntry(0x6064, 0, "Position Actual Value", "DINT", 32),
                sii.PdoEntry(0x60FD, 0, "Digital Inputs", "UDINT", 32),
                sii.PdoEntry(0x6841, 0, "Status Word", "UINT", 16),
                sii.PdoEntry(0x6864, 0, "Position Actual Value", "DINT", 32),
                sii.PdoEntry(0x68FD, 0, "Digital Inputs", "UDINT", 32)]),
        ]
        p = propose.propose({"position": 0, "dc": True}, s, coe.Dictionary(), device_type=0x192)
        self.assertEqual(p.axes, 2)
        roles = {e.index: (e.role, e.pin) for pd in p.pdos for e in pd.entries}
        self.assertEqual(roles[0x6840], ("profile", ""))
        self.assertEqual(roles[0x6864], ("profile", ""))
        self.assertEqual(roles[0x60FD], ("pin", "digital-inputs-1"))
        self.assertEqual(roles[0x68FD], ("pin", "digital-inputs-2"))
        slave = config.slave_from_proposal(p, "xy")
        self.assertEqual(slave["cia402"], {"mode": "csp", "axes": ["xy-1", "xy-2"]})
        cfg = {"ecat": 1, "master": {"interface": "x", "transport": "raw"}, "slaves": [slave]}
        self.assertEqual(config.check(cfg), [])
        self.assertEqual(config.axes(slave), ["xy-1", "xy-2"])
        # each axis needs its objects; names must not clash
        out = slave["process-data"]["inputs"][0]["entries"]
        del out[3]                                 # 0x6841
        self.assertIn("slave 0: the cia402 profile needs 0x6841:00 in the process data",
                      config.check(cfg))
        del out[0]                                 # 0x6041: every mode needs the statusword
        self.assertIn("slave 0: the cia402 profile needs 0x6041:00 in the process data",
                      config.check(cfg))
        slave["cia402"]["axes"] = ["xy", "xy-2"]
        self.assertTrue(any("axis name 'xy' is used" in e for e in config.check(cfg)))
        slave["cia402"]["axes"] = ["a", "b", "c", "d", "e"]
        self.assertTrue(any("axes must be a list of 1 to 4" in e for e in config.check(cfg)))

    def test_cia402_feedforward(self):
        def drive(cia402, offsets=("0x60B1:00", "0x60B2:00")):
            def e(obj, bits, t):
                return {"object": obj, "bits": bits, "type": t, "use": "profile"}
            out = [e("0x6040:00", 16, "UINT"), e("0x607A:00", 32, "DINT")]
            out += [e(o, 32 if o.startswith("0x60B1") else 16, "DINT" if o.startswith("0x60B1") else "INT")
                    for o in offsets]
            inp = [e("0x6041:00", 16, "UINT"), e("0x6061:00", 8, "SINT"), e("0x6064:00", 32, "DINT")]
            return {"ecat": 1, "master": {}, "slaves": [{
                "position": 0, "name": "x", "identity": {"vendor": "0x99", "product": "0x1"},
                "profile": "cia402", "cia402": cia402, "process-data": {
                    "outputs": [{"pdo": "0x1600", "sm": 2, "entries": out}],
                    "inputs": [{"pdo": "0x1A00", "sm": 3, "entries": inp}]}}]}
        ff = {"velocity": 1.0, "torque": 0.012, "torque-max": 50}
        self.assertEqual(config.check(drive({"mode": "csp", "feedforward": ff})), [])
        # the offsets belong to the profile even without feedforward
        self.assertEqual(config.check(drive({"mode": "csp"})), [])
        self.assertEqual(sorted(halpins.pins(drive({"mode": "csp"}))).count("x.velocity-ff"), 1)
        self.assertIn("x.ff-torque-max", halpins.pins(drive({"mode": "csp"})))
        self.assertNotIn("x.torque-ff", halpins.pins(drive({"mode": "csp"}, ("0x60B1:00",))))
        cases = [
            (drive({"mode": "csp", "feedforward": {"velocity": 1}}, ()), "needs 0x60B1:00 (velocity offset)"),
            (drive({"mode": "csp", "feedforward": {"torque": 0.01}}, ("0x60B1:00",)),
             "needs 0x60B2:00 (torque offset)"),
            (drive({"mode": "csp", "feedforward": {"torque-max": 400}}), "torque-max: 0 to 300"),
            (drive({"mode": "csp", "feedforward": {"velocity": "fast"}}), "'fast' is not a number"),
            (drive({"mode": "csp", "feedforward": {"speed": 1}}), "unknown key 'speed'"),
            (drive({"mode": "csp", "feedforward": 1}), "feedforward needs"),
            (drive({"mode": "pp", "feedforward": {"velocity": 1}}), "works in CSP only"),
        ]
        for cfg, text in cases:
            self.assertTrue(any(text in e for e in config.check(cfg)), (text, config.check(cfg)))

    def test_cia402_missing_entries(self):
        s = self.cia402_sii([sii.PdoEntry(0x6041, 0, "Status Word", "UINT", 16)])
        p = propose.propose({"position": 0, "dc": True}, s, coe.Dictionary(), device_type=0x192)
        self.assertTrue(any("cannot run as CiA 402 in CSP" in n and "0x6064 Position actual value" in n
                            for n in p.notes), p.notes)

    def test_cia402_modes(self):
        def drive(cia402, with_mode_objects=True):
            def e(obj, bits, t):
                return {"object": obj, "bits": bits, "type": t, "use": "profile"}
            out = [e("0x6040:00", 16, "UINT"), e("0x607A:00", 32, "DINT")]
            inp = [e("0x6041:00", 16, "UINT"), e("0x6064:00", 32, "DINT")]
            if with_mode_objects:
                out.append(e("0x6060:00", 8, "SINT"))
                inp.append(e("0x6061:00", 8, "SINT"))
            return {"ecat": 1, "master": {}, "slaves": [{
                "position": 0, "name": "x", "identity": {"vendor": "0xa88", "product": "0xa880002"},
                "profile": "cia402", "cia402": cia402, "process-data": {
                    "outputs": [{"pdo": "0x1600", "sm": 2, "entries": out}],
                    "inputs": [{"pdo": "0x1A00", "sm": 3, "entries": inp}]}}]}
        self.assertEqual(config.check(drive({"mode": "csp", "modes": ["hm"]})), [])
        # one mode without the mode objects: the mode is a setting, which says that mode
        no_objects = drive({"mode": "csp"}, False)
        self.assertEqual(config.check(no_objects), [
            "slave 0: the drive's mode is neither set nor seen: add the setting 0x6060:00 = 8 (type SINT, "
            "the mode at start), or map 0x6060:00 or 0x6061:00"])
        no_objects["slaves"][0]["settings"] = [{"object": "0x6060:00", "type": "SINT", "value": 8}]
        self.assertEqual(config.check(no_objects), [])
        no_objects["slaves"][0]["settings"][0]["value"] = 3
        self.assertEqual(config.check(no_objects), [
            "slave 0: the setting 0x6060:00 is 3, but cia402.mode is 8: make them the same (the setting "
            "is the mode the drive is put in at start)"])
        no_objects["slaves"][0]["settings"][0]["value"] = 8
        no_objects["slaves"][0]["cia402"]["mode"] = "pv"
        config.sync_mode_setting(no_objects["slaves"][0])
        self.assertEqual(config.mode_setting(no_objects["slaves"][0]), 3)
        errors = config.check(drive({"mode": "csp", "modes": ["hm"]}, False))
        self.assertEqual(len(errors), 2)
        self.assertTrue(all("changing modes needs 0x606" in e for e in errors))
        self.assertTrue(any("'cst' is not supported" in e for e in config.check(drive({"mode": "csp", "modes": ["cst"]}))))
        # other modes need their objects, and PP its limits
        self.assertTrue(any("needs 0x60FF" in e for e in config.check(drive({"mode": "csp", "modes": ["pv"]}))))
        self.assertTrue(any("needs the setting 0x607D:01" in e
                            for e in config.check(drive({"mode": "csp", "modes": ["pp"]}))))
        self.assertTrue(any("must be a list" in e for e in config.check(drive({"mode": "csp", "modes": "hm"}))))
        self.assertEqual(config.check(drive({"mode": "csp", "zero-at-start": True})), [])
        self.assertEqual(config.check(drive({"mode": "csp", "home-enable-again": True, "home-speed": 3000})), [])
        self.assertTrue(any("home-enable-again must be true or false" in e
                            for e in config.check(drive({"mode": "csp", "home-enable-again": 1}))))
        for bad in (0, -1, 2.5, True, "fast"):
            self.assertTrue(any("home-speed is the fastest homing speed" in e
                                for e in config.check(drive({"mode": "csp", "home-speed": bad}))), bad)
        self.assertEqual(config.check(drive({"mode": "csp", "home-enable-again": True, "home-speed": 3000})), [])
        self.assertTrue(any("home-enable-again must be true or false" in e
                            for e in config.check(drive({"mode": "csp", "home-enable-again": 1}))))
        for bad in (0, -1, 2.5, True, "fast"):
            self.assertTrue(any("home-speed is the fastest homing speed" in e
                                for e in config.check(drive({"mode": "csp", "home-speed": bad}))), bad)
        self.assertTrue(any("zero-at-start must be true or false" in e
                            for e in config.check(drive({"mode": "csp", "zero-at-start": "yes"}))))
        # PV needs the velocity objects, not the position ones
        pv = drive({"mode": "pv"})
        self.assertTrue(any("needs 0x60FF" in e for e in config.check(pv)))
        for pdo, obj in (("outputs", "0x60FF:00"), ("inputs", "0x606C:00")):
            pv["slaves"][0]["process-data"][pdo][0]["entries"].append(
                {"object": obj, "bits": 32, "type": "DINT", "use": "profile"})
        self.assertEqual(config.check(pv), [])
        # PP needs the positions and the drive's limits as settings
        pp = drive({"mode": "pp"})
        found = sorted(e.split(": ", 1)[1] for e in config.check(pp))
        self.assertEqual(len(found), 2)
        self.assertTrue(found[0].startswith("cia402 mode pp needs the setting 0x607D:01: add it to the settings, "
                                            "type DINT, with the lowest position"))
        self.assertTrue(found[1].startswith("cia402 mode pp needs the setting 0x607D:02: add it to the settings, "
                                            "type DINT, with the highest position"))
        # 0x607F only where the drive has it (the ECT60 has none): not an error
        pp["slaves"][0]["settings"] = [{"object": "0x607D:01", "type": "DINT", "value": -1},
                                       {"object": "0x607D:02", "type": "DINT", "value": 1}]
        self.assertEqual(config.check(pp), [])
        from ecatsetup import coe, session
        has = coe.Dictionary(); has.objects = {0x607D: "Software Position Limit", 0x607F: "Max Profile Velocity"}
        hasnt = coe.Dictionary(); hasnt.objects = {0x607D: "Software Position Limit"}
        self.assertEqual(session.velocity_problems(pp["slaves"][0], hasnt), [])
        self.assertEqual(len(session.velocity_problems(pp["slaves"][0], has)), 1)
        self.assertIn("0x607F:00", session.velocity_problems(pp["slaves"][0], has)[0])
        self.assertEqual(session.velocity_problems(drive({"mode": "csp"})["slaves"][0], has), [])
        # PV needs it too, also as one of the modes
        self.assertEqual(len(session.velocity_problems(drive({"mode": "pv"})["slaves"][0], has)), 1)
        self.assertEqual(len(session.velocity_problems(drive({"mode": "csp", "modes": ["pv"]})["slaves"][0],
                                                       has)), 1)
        # without a dictionary nothing can be said
        self.assertEqual(session.velocity_problems(pp["slaves"][0], coe.Dictionary()), [])
        pp["slaves"][0]["settings"].append({"object": "0x607F:00", "type": "UDINT", "value": 500})
        self.assertEqual(session.velocity_problems(pp["slaves"][0], has), [])
        p = propose.Proposal(0, 0xa88, 0xa880002, 0, 0, "ECT60", profile=402, mode="pp")
        p.pp_limits = {(0x607D, 1): -1000, (0x607D, 2): 1000, (0x607F, 0): 500}
        pp["slaves"][0]["settings"] = config.slave_from_proposal(p)["settings"]
        self.assertEqual(config.check(pp), [])
        self.assertEqual(pp["slaves"][0]["settings"][0], {"object": "0x607D:01", "type": "DINT", "value": -1000})

    def test_dc_warnings(self):
        def cfg(**dc):
            return {"master": {"dc": dc}, "slaves": []}
        self.assertEqual(config.dc_warnings({"master": {}}), [])
        self.assertEqual(config.dc_warnings(cfg(**{"servo-thread-follows-ref-clock": True})), [])
        self.assertEqual(config.dc_warnings(cfg(**{"servo-thread-follows-ref-clock": True,
                                                   "ref-clock-sync-cycles": 1000})), [])
        for n in (1, 100):
            self.assertEqual(config.dc_warnings(cfg(**{"servo-thread-follows-ref-clock": False,
                                                       "ref-clock-sync-cycles": n})), [], n)
        for n in (None, 0, 101, 1000, "x", True):
            dc = {"servo-thread-follows-ref-clock": False}
            if n is not None:
                dc["ref-clock-sync-cycles"] = n
            w = config.dc_warnings(cfg(**dc))
            self.assertEqual(len(w), 1, n)
            self.assertIn("every 1 to 100 cycles", w[0])
        # not set at all counts as false, as in the component
        self.assertEqual(len(config.dc_warnings(cfg(**{"ref-clock-sync-cycles": 1000}))), 1)
        # what EtherCAT Setup proposes is not warned about
        self.assertEqual(config.dc_warnings(config.from_proposals([], None, "raw", None)), [])

    def test_kebab(self):
        self.assertEqual(propose.kebab("LowpassFilteredVoltage"), "lowpass-filtered-voltage")
        self.assertEqual(propose.kebab("Out_Unit1"), "out-unit1")
        self.assertEqual(propose.kebab("Target Position"), "target-position")


ESI = """<?xml version="1.0"?>
<EtherCATInfo>
  <Vendor><Id>#x0A88</Id></Vendor>
  <Descriptions><Devices>
    <Device>
      <Type ProductCode="#x0A880002" RevisionNo="#x00000201">ECT60</Type>
      <Name>ECT60</Name>
      <Profile><ProfileNo>402</ProfileNo></Profile>
      <RxPdo Sm="2" Fixed="1"><Index>#x1600</Index><Name>Outputs</Name>
        <Entry><Index>#x6040</Index><SubIndex>0</SubIndex><BitLen>16</BitLen>
          <Name>Control Word</Name><DataType>UINT</DataType></Entry>
      </RxPdo>
      <Dc><OpMode><Name>DC</Name><Desc>DC sync</Desc><AssignActivate>#x0300</AssignActivate>
        <CycleTimeSync0 Factor="1">0</CycleTimeSync0><ShiftTimeSync0>0</ShiftTimeSync0></OpMode></Dc>
    </Device>
  </Devices></Descriptions>
</EtherCATInfo>
"""


ENCODER_ESI = """<?xml version="1.0"?>
<EtherCATInfo><Vendor><Id>2</Id></Vendor><Descriptions><Devices>
<Device><Type ProductCode="#x13ed3052" RevisionNo="#x03ff0000">EL5101</Type><Name>Encoder</Name>
 <Info><VendorSpecific><TwinCAT>
  <AlternativeSmMapping><Name>Legacy</Name><Sm No="3"><Pdo>#x1a00</Pdo></Sm></AlternativeSmMapping>
  <AlternativeSmMapping Default="1"><Name>Standard 16 Bit</Name><Sm No="3"><Pdo>#x1a03</Pdo></Sm></AlternativeSmMapping>
  <AlternativeSmMapping><Name>Standard 32 Bit</Name><Sm No="3"><Pdo>#x1a04</Pdo></Sm></AlternativeSmMapping>
 </TwinCAT></VendorSpecific></Info>
 <TxPdo Sm="3" Fixed="1"><Index>#x1a00</Index><Name>Inputs</Name>
  <Entry><Index>#x6000</Index><SubIndex>2</SubIndex><BitLen>16</BitLen><Name>Value</Name><DataType>UINT</DataType></Entry></TxPdo>
 <TxPdo Fixed="1"><Index>#x1a03</Index><Name>ENC Status compact</Name>
  <Entry><Index>#x6010</Index><SubIndex>17</SubIndex><BitLen>16</BitLen><Name>Counter value</Name><DataType>UINT</DataType></Entry></TxPdo>
 <TxPdo Fixed="1"><Index>#x1a04</Index><Name>ENC Status</Name>
  <Entry><Index>#x6010</Index><SubIndex>1</SubIndex><BitLen>1</BitLen><Name>Status__Latch C valid</Name><DataType>BOOL</DataType></Entry>
  <Entry><Index>#x6010</Index><SubIndex>17</SubIndex><BitLen>32</BitLen><Name>Counter value</Name><DataType>UDINT</DataType></Entry></TxPdo>
</Device></Devices></Descriptions></EtherCATInfo>
"""


# A drive without SDO information (StepperOnline A6): the profile per
# channel, the dictionary only in the ESI file.
NO_SDO_INFO_ESI = """<?xml version="1.0"?>
<EtherCATInfo>
  <Vendor><Id>#x00400000</Id></Vendor>
  <Descriptions><Devices>
    <Device>
      <Type ProductCode="#x00000715" RevisionNo="#x00002EF8">A6N Servo Driver</Type>
      <Name>A6N</Name>
      <Profile>
        <ChannelInfo><ProfileNo>402</ProfileNo></ChannelInfo>
        <Dictionary>
          <DataTypes><DataType><Name>UDINT</Name><BitSize>32</BitSize></DataType></DataTypes>
          <Objects>
            <Object><Index>#x1000</Index><Name>Device type</Name><Type>UDINT</Type><BitSize>32</BitSize>
              <Flags><Access>ro</Access></Flags></Object>
            <Object><Index>#x6502</Index><Name>Supported drive modes</Name><Type>UDINT</Type><BitSize>32</BitSize>
              <Flags><Access>ro</Access></Flags></Object>
          </Objects>
        </Dictionary>
      </Profile>
      <RxPdo Sm="2" Fixed="1"><Index>#x1701</Index><Name>Outputs</Name>
        <Entry><Index>#x6040</Index><SubIndex>0</SubIndex><BitLen>16</BitLen><Name>Control word</Name><DataType>UINT</DataType></Entry>
        <Entry><Index>#x607A</Index><SubIndex>0</SubIndex><BitLen>32</BitLen><Name>Target position</Name><DataType>DINT</DataType></Entry>
      </RxPdo>
      <TxPdo Sm="3" Fixed="1"><Index>#x1B01</Index><Name>Inputs</Name>
        <Entry><Index>#x6041</Index><SubIndex>0</SubIndex><BitLen>16</BitLen><Name>Status word</Name><DataType>UINT</DataType></Entry>
        <Entry><Index>#x6064</Index><SubIndex>0</SubIndex><BitLen>32</BitLen><Name>Position actual value</Name><DataType>DINT</DataType></Entry>
      </TxPdo>
    </Device>
  </Devices></Descriptions>
</EtherCATInfo>
"""


class TestNoSdoInformation(unittest.TestCase):
    def test_profile_per_channel_in_the_esi(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a6.xml")
            with open(path, "w") as f:
                f.write(NO_SDO_INFO_ESI)
            self.assertEqual(esi.load_file(path)[0].profile, 402)

    def test_drive_read_from_the_esi_dictionary(self):
        from ecatsetup import session, sii as sii_mod, tool
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a6.xml")
            with open(path, "w") as f:
                f.write(NO_SDO_INFO_ESI)
            devices = esi.load_file(path)
            the_sii = sii_mod.Sii(vendor_id=0x400000, product_code=0x715, revision=0x2EF8,
                                  serial=0, mailbox_protocols=0x04)
            asked = []

            def upload(pos, index, sub, dtype):
                asked.append(index)
                return {0x1000: 0x20192, 0x6502: 0x80}.get(index)
            info = {"position": 4, "dc": True, "dc_clock": "64", "coe": True, "vendor_id": 0x400000,
                    "product_code": 0x715, "revision": 0x2EF8, "serial": 0, "state": "PREOP",
                    "al_status_code": None}
            with mock.patch.object(tool, "slave_info", lambda pos: info), \
                    mock.patch.object(tool, "fmmus", lambda pos: 8), \
                    mock.patch.object(tool, "sii", lambda pos: b""), \
                    mock.patch.object(tool, "pdos", lambda pos: []), \
                    mock.patch.object(sii_mod, "parse", lambda data: the_sii), \
                    mock.patch.object(tool, "sdos_settled", lambda pos, **kw: ""), \
                    mock.patch.object(tool, "upload", upload):
                _info, _coe, p = session.read_slave(4, devices, "csp")
        self.assertEqual(p.profile, 402)
        self.assertEqual(p.drive_modes, ["CSP"])
        # only what the ESI's dictionary lists is asked for
        self.assertEqual(sorted(set(asked)), [0x1000, 0x6502])


class TestEsi(unittest.TestCase):
    def test_parsed_files_are_kept_between_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "esi")
            os.makedirs(os.path.join(folder, "sub"))
            for name, text in (("enc.xml", ENCODER_ESI), ("sub/drive.xml", ESI), ("notes.txt", "x")):
                with open(os.path.join(folder, name), "w") as f:
                    f.write(text)
            cache = os.path.join(tmp, "cache", "esi.pickle")
            parsed = []
            real = esi.load_file

            def counting(path):
                parsed.append(os.path.basename(path))
                return real(path)
            with mock.patch.dict(os.environ, {"ECATSETUP_ESI_CACHE": cache}), \
                    mock.patch.object(esi, "load_file", counting):
                first = esi.load_dirs([folder])
                self.assertEqual(sorted(parsed), ["drive.xml", "enc.xml"])
                self.assertTrue(os.path.exists(cache))
                parsed.clear()
                second = esi.load_dirs([folder])
                self.assertEqual(parsed, [])          # from the cache
                self.assertEqual([(d.vendor_id, d.product_code, d.name) for d in second],
                                 [(d.vendor_id, d.product_code, d.name) for d in first])
                self.assertEqual(second[0].pdo_sets, first[0].pdo_sets)
                # a changed file is read again, the other is not
                path = os.path.join(folder, "enc.xml")
                st = os.stat(path)
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1000000000))
                esi.load_dirs([folder])
                self.assertEqual(parsed, ["enc.xml"])
                # another program version's cache, or a broken one, is not used
                parsed.clear()
                with mock.patch.object(esi, "CACHE_VERSION", esi.CACHE_VERSION + 1):
                    esi.load_dirs([folder])
                self.assertEqual(sorted(parsed), ["drive.xml", "enc.xml"])
                with open(cache, "wb") as f:
                    f.write(b"not a pickle")
                parsed.clear()
                self.assertEqual(len(esi.load_dirs([folder])), len(first))
                self.assertEqual(len(parsed), 2)
                # a file asked for alone keeps the others in the cache
                parsed.clear()
                esi.load_dirs([path])
                esi.load_dirs([folder])
                self.assertEqual(parsed, [])
            # no cache at all
            parsed.clear()
            with mock.patch.dict(os.environ, {"ECATSETUP_ESI_CACHE": ""}), \
                    mock.patch.object(esi, "load_file", counting):
                esi.load_dirs([folder])
                esi.load_dirs([folder])
            self.assertEqual(len(parsed), 4)

    def test_predefined_pdo_assignments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "enc.xml")
            with open(path, "w") as f:
                f.write(ENCODER_ESI)
            dev = esi.load_file(path)[0]
        self.assertEqual([(s.name, s.default) for s in dev.pdo_sets],
                         [("Legacy", False), ("Standard 16 Bit", True), ("Standard 32 Bit", False)])
        s = sii.Sii(2, 0x13ED3052, 0x03FF0000, 0, 0, name="EL5101")
        info = {"position": 3, "dc": False}
        p = propose.propose(info, s, coe.Dictionary(), esi_dev=dev, esi_exact=True)
        self.assertEqual([pd.index for pd in p.pdos], [0x1A03])          # the ESI's default
        self.assertEqual(len([n for n in p.notes if "16-bit counter" in n]), 1)
        # a counter that wraps at its width goes on counting in 64 bits
        counters = [e for pd in p.pdos for e in pd.entries if e.role == "pin" and e.extend]
        self.assertEqual([(e.bitlen, e.hal_type) for e in counters], [(16, "sint")])
        slave16 = config.slave_from_proposal(p)
        ext = [e for pdo in slave16["process-data"]["inputs"] for e in pdo["entries"] if e.get("extend")]
        self.assertEqual(len(ext), 1)
        self.assertEqual(config.check({"ecat": 1, "master": {}, "slaves": [slave16]}), [])
        p = propose.propose(info, s, coe.Dictionary(), esi_dev=dev, esi_exact=True,
                            pdo_set="standard 32 bit")
        self.assertEqual([(pd.sm, pd.index) for pd in p.pdos], [(3, 0x1A04)])
        # an MDP 511 encoder channel: the encoder function handles it
        self.assertEqual(p.encoders, [("enc", 0x6010)])
        self.assertEqual([e.role for e in p.pdos[0].entries], ["encoder", "encoder"])
        s = config.slave_from_proposal(p)
        self.assertEqual(s["encoders"], [{"name": "enc", "index": "0x6010"}])
        self.assertEqual(config.check({"ecat": 1, "master": {}, "slaves": [s]}), [])

    def test_encoder_rules(self):
        def slave(entries, encoders=({"name": "enc", "index": "0x6000"},)):
            return {"ecat": 1, "master": {}, "slaves": [{
                "position": 0, "name": "e", "identity": {"vendor": "0x2", "product": "0x13ed3052"},
                "profile": "mdp", "encoders": list(encoders),
                "process-data": {"inputs": [{"pdo": "0x1A04", "sm": 3, "entries": entries}]}}]}
        counter = {"object": "0x6000:11", "bits": 32, "type": "UDINT", "use": "profile"}
        self.assertEqual(config.check(slave([counter])), [])
        pinned = dict(counter, pin="count", **{"hal-type": "sint"})
        del pinned["use"]
        self.assertTrue(any("handled by encoder enc" in e for e in config.check(slave([pinned]))))
        valid = {"object": "0x6000:01", "bits": 1, "type": "BOOL", "use": "profile"}
        self.assertTrue(any("needs 0x6000:11" in e for e in config.check(slave([valid]))))
        self.assertTrue(any("status index" in e for e in config.check(
            slave([counter], [{"name": "enc", "index": "0x6001"}]))))
        self.assertTrue(any("only for objects" in e for e in config.check(slave([counter], []))))

    def test_a_serial_terminal_gets_a_serial_channel(self):
        # an EL6021 as its SII or ESI gives it: PDOs 0x1602/0x1A02 (a control word), or
        # the COM PDOs 0x1604/0x1A04 (the control bits one by one)
        def word(index, word_name, data):
            return [sii.PdoEntry(index, 1, word_name, "UINT", 16)] + [
                sii.PdoEntry(index, i + 2, "%s %d" % (data, i), "USINT", 8) for i in range(22)]

        def bits(index, word_name, names, data):
            return ([sii.PdoEntry(index, i + 1, "%s__%s" % (word_name, n), "BOOL", 1)
                     for i, n in enumerate(names)] + [sii.PdoEntry(0, 0, "", "", 8 - len(names)),
                                                      sii.PdoEntry(index, 9, word_name + "__Length", "USINT", 8)]
                    + [sii.PdoEntry(index, 0x11 + i, "%s %d" % (data, i), "USINT", 8) for i in range(22)])
        for out_pdo, in_pdo, out_e, in_e in (
                (0x1602, 0x1A02, word(0x3003, "Ctrl", "Data Out"), word(0x3103, "Status", "Data In")),
                (0x1604, 0x1A04, bits(0x7000, "Ctrl", ["Transmit request", "Receive accepted", "Init request",
                                                       "Send continues"], "Data Out"),
                 bits(0x6000, "Status", ["Transmit accepted", "Receive request", "Init accepted", "Buffer full",
                                         "Parity error", "Framing error", "Overrun error"], "Data In"))):
            s = sii.Sii(2, 0x17853052, 0x00100000, 0, 0x04, name="EL6021")
            s.pdos = [sii.Pdo(out_pdo, "rx", 2, "COM Outputs", True, False, out_e),
                      sii.Pdo(in_pdo, "tx", 3, "COM Inputs", True, False, in_e)]
            p = propose.propose({"position": 4, "dc": False}, s, coe.Dictionary())
            self.assertEqual(p.serial_channels, [("port", out_pdo, in_pdo)])
            self.assertEqual({e.role for pd in p.pdos for e in pd.entries} - {"gap"}, {"serial"})
            self.assertTrue(any("serial port" in n for n in p.notes))
            slave = config.slave_from_proposal(p)
            self.assertEqual(slave["serial"], [{"name": "port", "output-pdo": "0x%04X" % out_pdo,
                                                "input-pdo": "0x%04X" % in_pdo, "port": "/dev/ttyECAT4",
                                                "baud": 9600, "frame": "8N1"}])
            cfg = {"ecat": 1, "master": {}, "slaves": [slave]}
            self.assertEqual(config.check(cfg), [])
            self.assertIn("%s.port.state" % slave["name"], halpins.pins(cfg))
        # a terminal of another kind is not one
        s = sii.Sii(2, 0x1, 0, 0, 0, name="X")
        s.pdos = [sii.Pdo(0x1600, "rx", 2, "Outputs", True, False, word(0x7000, "Value", "Data Out"))]
        self.assertEqual(propose.propose({"position": 0, "dc": False}, s, coe.Dictionary()).serial_channels, [])

    def test_eoe_rules(self):
        # as ecat_config.c (component/tests/test_config.c test_eoe)
        def errs(**eoe):
            return config.eoe_errors(eoe)
        self.assertEqual(errs(ip="192.168.10.21/24", gateway="192.168.10.1", dns="8.8.8.8", hostname="drive-x",
                              mac="02:00:00:00:10:21"), [])
        self.assertEqual(errs(ip="10.0.0.5", mask="255.255.0.0"), [])
        self.assertEqual(errs(ip="10.0.0.5/32"), [])
        self.assertIn("needs ip", errs(gateway="10.0.0.1")[0])
        self.assertIn("not an IPv4 address", errs(ip="10.0.0.300")[0])
        self.assertIn("not an IPv4 address", errs(ip="10.0.0.5/33")[0])
        self.assertIn("not both", errs(ip="10.0.0.5/24", mask="255.255.255.0")[0])
        self.assertIn("not a subnet mask", errs(ip="10.0.0.5", mask="255.0.255.0")[0])
        self.assertIn("not a subnet mask", errs(ip="10.0.0.5", mask="0.0.0.0")[0])
        self.assertIn("eoe.mac", errs(ip="10.0.0.5", mac="02:00:00:00:10")[0])
        # YAML reads an unquoted 12:00:00:00:10:21 as one number
        self.assertIn("in quotes", errs(**config.yaml.safe_load("{ip: 10.0.0.5, mac: 12:00:00:00:10:21}"))[0])
        self.assertIn("eoe.hostname", errs(ip="10.0.0.5", hostname="")[0])
        self.assertIn("unknown key", errs(ip="10.0.0.5", host="x")[0])
        cfg = {"ecat": 1, "master": {}, "slaves": [
            {"position": 0, "name": "d", "profile": "generic", "identity": {"vendor": "0x2", "product": "0x1"},
             "eoe": {"ip": "10.0.0.5", "bogus": 1}}]}
        self.assertTrue(any("slave 0" in e and "bogus" in e for e in config.check(cfg)))

    def test_master_cpus(self):
        # as ecat_config.c (component/tests/test_config.c test_master_cpus)
        def errs(**master):
            return config.check({"ecat": 1, "master": master, "slaves": [
                {"position": 0, "name": "d", "profile": "generic", "identity": {"vendor": "0x2", "product": "0x1"}}]})
        self.assertEqual(errs(), [])
        self.assertEqual(errs(**{"irq-cpu": 3, "cpu": 1}), [])
        self.assertEqual(errs(**{"irq-cpu": -1}), [])
        for bad in (-2, 5000, "3", True, 1.5):
            self.assertTrue(any("master.irq-cpu" in e for e in errs(**{"irq-cpu": bad})), bad)
        self.assertTrue(any("master.cpu" in e for e in errs(cpu=-3)))

    def test_unused_slave(self):
        # as ecat_config.c (component/tests/test_config.c test_unused)
        def cfg(**extra):
            slave = {"position": 1, "name": "u", "profile": "generic", "identity": {"vendor": "0x2", "product": "0x1"}}
            slave.update(extra)
            return {"ecat": 1, "master": {}, "slaves": [
                {"position": 0, "name": "d", "profile": "generic", "identity": {"vendor": "0x2", "product": "0x1"}},
                slave]}
        self.assertEqual(config.check(cfg()), [])
        self.assertEqual(config.check(cfg(unused=True)), [])
        self.assertEqual(config.check(cfg(unused=False)), [])
        self.assertTrue(any("unused must be true or false" in e for e in config.check(cfg(unused="yes"))))
        # what the entry holds is not checked while it is unused ...
        junk = {"process-data": {"inputs": [{"pdo": "0x1a00", "sm": 3, "entries": [
            {"object": "0x6000:01", "bits": 8, "type": "USINT", "pin": "x y", "hal-type": "bogus"}]}]}}
        self.assertEqual(config.check(cfg(unused=True, **junk)), [])
        # ... and is, once it is used again
        self.assertNotEqual(config.check(cfg(**junk)), [])
        # a slave with a network address is used
        self.assertTrue(any("unused: true and eoe" in e for e in config.check(cfg(unused=True, eoe={"ip": "10.0.0.5/24"}))))
        # it is still a slave of the file: its identity and position count
        self.assertTrue(any("position used twice" in e for e in config.check(
            {"ecat": 1, "master": {}, "slaves": [cfg()["slaves"][0], dict(cfg()["slaves"][0], name="e", unused=True)]})))

    def test_eoe_warnings(self):
        def slave(pos, **eoe):
            return {"position": pos, "name": "s%d" % pos, "eoe": eoe}
        self.assertEqual(config.eoe_warnings({"slaves": [slave(0, ip="10.0.0.5/24", gateway="10.0.0.1")]}), [])
        w = config.eoe_warnings({"slaves": [slave(0, ip="10.0.0.5/24"), slave(1, ip="10.0.0.5", mask="255.255.255.0")]})
        self.assertEqual(len(w), 1)
        self.assertIn("also", w[0])
        w = config.eoe_warnings({"slaves": [slave(0, ip="10.0.0.5/24", gateway="10.1.0.1")]})
        self.assertEqual(len(w), 1)
        self.assertIn("not in the slave's subnet", w[0])
        # an invalid block is the check's business, not a warning
        self.assertEqual(config.eoe_warnings({"slaves": [slave(0, ip="nonsense")]}), [])

    def test_eoe_host_ip(self):
        # the rules, as ecat_config.c (component/tests/test_config.c test_eoe)
        def errs(**eoe):
            return config.eoe_errors({k.replace("_", "-"): v for k, v in eoe.items()})
        self.assertEqual(errs(ip="192.168.10.21/24", host_ip="192.168.10.1"), [])
        self.assertEqual(errs(ip="10.0.0.5", mask="255.255.0.0", host_ip="10.0.200.1"), [])
        self.assertIn("eoe.host-ip: needs the subnet", errs(ip="10.0.0.5", host_ip="10.0.0.1")[0])
        self.assertIn("is the slave's own address", errs(ip="10.0.0.5/24", host_ip="10.0.0.5")[0])
        self.assertIn("is not in the slave's subnet", errs(ip="10.0.0.5/24", host_ip="10.0.1.1")[0])
        self.assertIn("eoe.host-ip", errs(ip="10.0.0.5/24", host_ip="10.0.0.1/24")[0])
        self.assertIn("room for one address only", errs(ip="10.0.0.5/32", host_ip="10.0.0.1")[0])
        self.assertIn("eoe.host-ip: 'nonsense' is not an IPv4 address", errs(ip="10.0.0.5/24", host_ip="nonsense")[0])
        # one error for a bad ip, not a second one about host-ip
        self.assertEqual(len(errs(ip="nonsense", host_ip="10.0.0.1")), 1)

        def slave(pos, **eoe):
            return {"position": pos, "name": "s%d" % pos, "eoe": {k.replace("_", "-"): v for k, v in eoe.items()}}
        # each slave its own subnet: nothing to say
        two = {"slaves": [slave(0, ip="10.0.0.5/24", host_ip="10.0.0.1"), slave(1, ip="10.0.1.5/24", host_ip="10.0.1.1")]}
        self.assertEqual(config.eoe_warnings(two), [])
        # two network devices in one subnet
        w = config.eoe_warnings({"slaves": [slave(0, ip="10.0.0.5/24", host_ip="10.0.0.1"),
                                            slave(1, ip="10.0.0.6/24", host_ip="10.0.0.2")]})
        self.assertEqual(len(w), 1)
        self.assertIn("slave 1 (s1): eoe host-ip is in 10.0.0.0/24, as slave 0 (s0)'s", w[0])
        # without host-ip on one of them the computer has one device there
        self.assertEqual(config.eoe_warnings({"slaves": [slave(0, ip="10.0.0.5/24", host_ip="10.0.0.1"),
                                                         slave(1, ip="10.0.0.6/24")]}), [])
        # the computer's address is another slave's
        w = config.eoe_warnings({"slaves": [slave(0, ip="10.0.0.5/24"), slave(1, ip="10.0.0.6/24", host_ip="10.0.0.5")]})
        self.assertEqual(w, ["slave 1 (s1): eoe host-ip 10.0.0.5 is slave 0 (s0)'s address"])
        # the subnet is one the computer already has
        import ipaddress
        own = [("enp1s0", ipaddress.IPv4Network("10.0.0.0/16"))]
        w = config.eoe_warnings(two, own)
        self.assertEqual(len(w), 2)
        self.assertIn("slave 0 (s0): eoe subnet 10.0.0.0/24 is also the computer's own on enp1s0 (10.0.0.0/16)", w[0])
        self.assertEqual(config.eoe_warnings(two, [("enp1s0", ipaddress.IPv4Network("192.168.1.0/24"))]), [])
        # only with host-ip: the slave's own address is not the computer's business
        self.assertEqual(config.eoe_warnings({"slaves": [slave(0, ip="10.0.0.5/24")]}, own), [])

    def test_host_networks(self):
        import ipaddress
        import types
        text = ('[{"ifname":"lo","addr_info":[{"local":"127.0.0.1","prefixlen":8}]},'
                '{"ifname":"wlan0","addr_info":[{"local":"192.168.1.40","prefixlen":24}]},'
                '{"ifname":"eoe0s4","addr_info":[{"local":"192.168.77.1","prefixlen":24}]},'
                '{"ifname":"enp2s0","addr_info":[]}]')
        nets = config.host_networks(run=lambda *a, **k: types.SimpleNamespace(stdout=text))
        self.assertEqual(nets, [("wlan0", ipaddress.IPv4Network("192.168.1.0/24"))])
        self.assertEqual(config.host_networks(run=lambda *a, **k: types.SimpleNamespace(stdout="not json")), [])

        def missing(*a, **k):
            raise FileNotFoundError("ip")
        self.assertEqual(config.host_networks(run=missing), [])

    def test_eoe_note_from_sii(self):
        s = sii.Sii(2, 0x1, 0, 0, 0, name="X")
        s.mailbox_protocols = 0x06
        self.assertTrue(s.has_eoe)
        s.mailbox_protocols = 0x04
        self.assertFalse(s.has_eoe)
        self.assertFalse(propose.propose({"position": 0, "dc": False}, s, coe.Dictionary()).has_eoe)
        s.mailbox_protocols = 0x02
        self.assertTrue(propose.propose({"position": 0, "dc": False}, s, coe.Dictionary()).has_eoe)

    def test_serial_half_duplex_note(self):
        s = {"position": 4, "name": "rs485", "identity": {"vendor": "0x00000002", "product": "0x17853052"},
             "serial": [{"name": "port", "output-pdo": "0x1604", "input-pdo": "0x1A04", "port": "/dev/ttyECAT4"}]}
        notes = config.serial_notes({"slaves": [s]})
        self.assertEqual(len(notes), 1)
        self.assertIn("0x8000:06", notes[0])
        s["settings"] = [{"object": "0x8000:06", "type": "BOOL", "value": 1}]
        self.assertEqual(config.serial_notes({"slaves": [s]}), [])
        # an EL6001 (RS232) has none
        s["settings"] = []
        s["identity"]["product"] = "0x17713052"
        self.assertEqual(config.serial_notes({"slaves": [s]}), [])

    def test_serial_rules(self):
        # as ecat_config.c (component/tests/test_config.c test_serial_errors)
        def entries(index, n=22):
            return ([{"object": "0x%04X:01" % index, "bits": 16, "type": "UINT", "use": "profile"}] +
                    [{"object": "0x%04X:%02X" % (index, i + 2), "bits": 8, "type": "USINT", "use": "profile"}
                     for i in range(n)])

        def slave(serial, out_n=22, in_n=22, settings=None):
            s = {"position": 0, "name": "com", "identity": {"vendor": "0x2", "product": "0x17853052"},
                 "profile": "generic", "serial": serial,
                 "process-data": {"outputs": [{"pdo": "0x1602", "sm": 2, "entries": entries(0x3003, out_n)}],
                                  "inputs": [{"pdo": "0x1A02", "sm": 3, "entries": entries(0x3103, in_n)}]}}
            if settings:
                s["settings"] = settings
            return {"ecat": 1, "master": {}, "slaves": [s]}
        ok = {"name": "port", "output-pdo": "0x1602", "input-pdo": "0x1A02", "port": "/dev/ttyECAT0",
              "baud": 19200, "frame": "8E1"}

        def errors(*a, **k):
            return config.check(slave(*a, **k))

        def fails(text, *a, **k):
            self.assertTrue(any(text in e for e in errors(*a, **k)), (text, errors(*a, **k)))
        self.assertEqual(errors([ok]), [])
        self.assertEqual(errors([{"name": "p", "output-pdo": "0x1602", "input-pdo": "0x1A02",
                                  "port": "/dev/ttyECAT1"}]), [])
        fails("the output and input PDOs need the same size", [ok], in_n=21)
        fails("baud 28800 is not one of", [dict(ok, baud=28800)])
        fails("frame '7N1' is not one of", [dict(ok, frame="7N1")])
        fails("port must be a full path", [dict(ok, port="ttyECAT0")])
        fails("PDO 0x1603 is not in the outputs", [dict(ok, **{"output-pdo": "0x1603"})])
        fails("output-pdo (0x1600-0x17FF) and input-pdo", [dict(ok, **{"output-pdo": "0x1A02"})])
        fails("are its baud, frame and send-continuous", [ok],
              settings=[{"object": "0x8000:11", "value": 6, "type": "USINT"}])
        fails("are its baud, frame and send-continuous", [ok],
              settings=[{"object": "0x8000:04", "value": 1, "type": "BOOL"}])
        self.assertEqual(errors([dict(ok, **{"send-continuous": True})]), [])
        fails("send-continuous is true or false", [dict(ok, **{"send-continuous": "yes"})])
        pinned = slave([ok])
        e = pinned["slaves"][0]["process-data"]["outputs"][0]["entries"][4]
        del e["use"]
        e.update(pin="xx", **{"hal-type": "uint"})
        self.assertTrue(any("serial channel port handles this PDO" in x for x in config.check(pinned)))
        fails("a serial channel's PDO", [])
        # the pins are the function's
        self.assertIn("com.port.port-open", halpins.pins(slave([ok])))

    def test_sync_manager_rules(self):
        def slave(out_sm, in_sm):
            def pdo(index, sm, obj, pin):
                return {"pdo": index, "sm": sm, "entries": [
                    {"object": obj, "bits": 16, "type": "UINT", "pin": pin, "hal-type": "uint"}]}
            return {"ecat": 1, "master": {}, "slaves": [{
                "position": 0, "name": "s", "identity": {"vendor": "0x2", "product": "0x1"},
                "profile": "generic", "process-data": {
                    "outputs": [pdo("0x1600", out_sm, "0x7000:01", "a"), pdo("0x1601", out_sm, "0x7010:01", "b")],
                    "inputs": [pdo("0x1A00", in_sm, "0x6000:01", "c")]}}]}
        self.assertEqual(config.check(slave(2, 3)), [])
        # as the component: the inputs on sm 2 would be left out
        errors = config.check(slave(2, 2))
        self.assertEqual([e for e in errors if "sm 2 is used for outputs and inputs" in e], [errors[0]])
        self.assertEqual(len(errors), 1)
        self.assertTrue(any("sm must be 0 to 255" in e for e in config.check(slave(2, 256))))
        self.assertTrue(any("sm must be 0 to 255" in e for e in config.check(slave(None, 3))))

    def test_hal_types_in_2_10_names_and_the_old_ones_read(self):
        # a file written for 2.9 spells the types bit, s32, u32, float: read as the same types
        text = ("ecat: 1\nmaster: {}\nslaves:\n- position: 0\n  name: s\n"
                "  identity: {vendor: '0x2', product: '0x1'}\n  profile: generic\n"
                "  process-data:\n    inputs:\n    - pdo: '0x1A00'\n      sm: 3\n      entries:\n"
                "      - {object: '0x6000:01', bits: 1, type: BOOL, pin: a, hal-type: bit}\n"
                "      - {object: '0x6000:02', bits: 16, type: INT, pin: b, hal-type: s32}\n"
                "      - {object: '0x6000:03', bits: 16, type: UINT, pin: c, hal-type: u32}\n"
                "      - {object: '0x6000:04', bits: 16, type: INT, pin: d, hal-type: float, scale: 2}\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "e.yaml")
            with open(path, "w") as f:
                f.write(text)
            cfg = config.load(path)
        types = [e["hal-type"] for e in cfg["slaves"][0]["process-data"]["inputs"][0]["entries"]]
        self.assertEqual(types, ["bool", "sint", "uint", "real"])
        self.assertEqual(config.check(cfg), [])
        # written with the new names
        self.assertIn("hal-type: sint", config.dumps(cfg))
        self.assertNotIn("s32", config.dumps(cfg))

    def test_extend_and_raw_rules(self):
        def check(entry, kind="inputs"):
            return config.check({"ecat": 1, "master": {}, "slaves": [{
                "position": 0, "name": "s", "identity": {"vendor": "0x2", "product": "0x1"},
                "profile": "generic",
                "process-data": {kind: [{"pdo": "0x1A00", "sm": 3, "entries": [dict(
                    {"object": "0x6000:01", "bits": 32, "type": "UDINT", "pin": "c",
                     "hal-type": "sint"}, **entry)]}]}}]})
        self.assertEqual(check({"extend": True}), [])
        self.assertEqual(check({"bits": 16, "type": "UINT", "extend": True}), [])
        self.assertEqual(check({"extend": False}), [])
        self.assertTrue(any("extend is for an input entry of 8 to 32 bits with hal-type sint" in e
                            for e in check({"extend": True}, "outputs")))
        self.assertTrue(any("extend is for an input" in e for e in check({"hal-type": "uint", "extend": True})))
        self.assertTrue(any("extend is for an input" in e for e in check(
            {"bits": 64, "type": "LINT", "extend": True})))
        self.assertTrue(any("extend is true or false" in e for e in check({"extend": "yes"})))
        # raw: a bit pattern, an unsigned pin of up to 32 bits
        self.assertEqual(check({"hal-type": "uint", "raw": True}, "outputs"), [])
        self.assertTrue(any("raw is for an entry of up to 32 bits with hal-type uint" in e
                            for e in check({"raw": True})))
        self.assertTrue(any("raw is for an entry of up to 32 bits" in e for e in check(
            {"hal-type": "uint", "bits": 64, "type": "ULINT", "raw": True})))
        self.assertTrue(any("raw is true or false" in e for e in check({"raw": 1})))

    def test_a_pulse_counter_is_not_an_encoder(self):
        # EL2521: a "Counter value" without "Latch C valid"
        e = [propose.Entry(0x6020, 0x11, 32, "Counter value", "UDINT", "pin"),
             propose.Entry(0x6020, 0x03, 1, "Set counter done", "BOOL", "pin")]
        self.assertEqual(propose.encoder_channels(e), [])

    def test_parse_and_find(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ect.xml")
            with open(path, "w") as f:
                f.write(ESI)
            with open(os.path.join(tmp, "broken.xml"), "w") as f:
                f.write("<EtherCATInfo><Vendor>")
            devices = esi.load_dirs([tmp])
        self.assertEqual(len(devices), 1)
        d = devices[0]
        self.assertEqual((d.vendor_id, d.product_code, d.profile), (0xA88, 0xA880002, 402))
        self.assertEqual(d.pdos[0].entries[0].index, 0x6040)
        self.assertEqual(d.dc_modes[0].assign_activate, 0x300)
        found, exact = esi.find(devices, 0xA88, 0xA880002, 0x202)
        self.assertIs(found, d)
        self.assertFalse(exact)   # revision 0x201 against 0x202


LCEC = """<masters>
  <master idx="0" appTimePeriod="1000000" refClockSyncCycles="-1000">
    <slave idx="0" type="generic" vid="00000a88" pid="0a880002" configPdos="true">
      <dcConf assignActivate="300" sync0Cycle="*1" sync0Shift="0"/>
      <sdoConfig idx="2000" subIdx="0"><sdoDataRaw data ="a0 0f"/></sdoConfig>
      <syncManager idx="2" dir="out">
        <pdo idx="1600">
          <pdoEntry idx="607A" subIdx="00" bitLen="32" halPin="target-position" halType="s32"/>
          #<pdoEntry idx="60FF" subIdx="00" bitLen="32" halPin="target-velocity" halType="s32"/>
        </pdo>
      </syncManager>
    </slave>
  </master>
</masters>
"""


class TestLcecXml(unittest.TestCase):
    def test_load(self):
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as f:
            f.write(LCEC)
        try:
            cfg = lcecxml.load(f.name)
        finally:
            os.unlink(f.name)
        s = cfg.slaves[0]
        self.assertEqual((s.vendor_id, s.product_code, s.assign_activate), (0xA88, 0xA880002, 0x300))
        self.assertEqual(s.sdos, [(0x2000, 0, b"\xa0\x0f")])
        # "#" is not an XML comment: lcec maps the entry, and so does the reader.
        self.assertEqual([e.index for e in s.pdos[(2, 0x1600)]], [0x607A, 0x60FF])


class TestConfig(unittest.TestCase):
    def easercat_config(self):
        s, d = easercat()
        p = propose.propose({"position": 3, "dc": False}, s, d, device_type=5001)
        return config.from_proposals([p], "enp2s0", "xdp-native")

    def test_round_trip(self):
        cfg = self.easercat_config()
        self.assertEqual(config.check(cfg), [])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ethercat.ini")
            config.write(cfg, path)
            want = copy.deepcopy(cfg)
            for s in want["slaves"]:
                if s.get("settings") == []:
                    del s["settings"]       # an empty list: no SETTING lines
            self.assertEqual(config.load(path), want)
        self.assertEqual(cfg["slaves"][0]["name"], "io-3")
        self.assertEqual(cfg["slaves"][0]["profile"], "mdp")

    def test_master_dc_with_dc_slaves(self):
        self.assertNotIn("dc", self.easercat_config()["master"])
        s, d = easercat()
        p = propose.propose({"position": 3, "dc": False}, s, d, device_type=5001)
        p.dc_assign, p.dc_sync0_factor, p.dc_shift = 0x300, 1, 0
        cfg = config.from_proposals([p], "enp2s0", "xdp-native", 1000000)
        self.assertEqual(cfg["master"]["dc"], {"ref-clock-sync-cycles": 1000,
                                               "servo-thread-follows-ref-clock": True,
                                               "sync0-shift-ns": "auto"})
        self.assertEqual(config.check(cfg), [])

    def test_check_assign_activate(self):
        cfg = self.easercat_config()
        slave = cfg["slaves"][0]
        for value in ("", None):
            slave["dc"] = {"assign-activate": value, "sync0-cycles": 1}
            self.assertEqual(config.check(cfg), ["slave 3: DC sync needs an assign-activate value, such as "
                                                 "0x0300 (from the ESI file)"])
        slave["dc"]["assign-activate"] = "SYNC0"
        self.assertEqual(config.check(cfg), ["slave 3: dc assign-activate 'SYNC0' is not a hex number, "
                                             "such as 0x0300"])
        slave["dc"]["assign-activate"] = "0x0300"
        self.assertEqual(config.check(cfg), [])

    def test_check_master_shift(self):
        cfg = self.easercat_config()
        cfg["master"]["dc"] = {"sync0-shift-ns": "auto"}
        self.assertTrue(any("auto needs master.dc.servo-thread-follows-ref-clock" in e for e in config.check(cfg)))
        cfg["master"]["dc"] = {"servo-thread-follows-ref-clock": True, "sync0-shift-ns": "often"}
        self.assertTrue(any("'often' is not a number or auto" in e for e in config.check(cfg)))
        cfg["master"]["dc"] = {"servo-thread-follows-ref-clock": False, "sync0-shift-ns": 300000}
        self.assertEqual(config.check(cfg), [])
        cfg["master"]["dc"] = {"sync-to-ref-clock": True}
        self.assertTrue(any("now called servo-thread-follows-ref-clock" in e for e in config.check(cfg)))

    def test_fmmus_needed(self):
        from ecatsetup import session
        s = {"process-data": {"outputs": [{"pdo": "0x1600", "sm": 2}, {"pdo": "0x1601", "sm": 2}],
                              "inputs": [{"pdo": "0x1A00", "sm": 3}, {"pdo": "0x1A01"}, {"pdo": "0x1A02", "sm": 5}]}}
        # sync managers 2, 3 and 5; one more per input sync manager with two frames a cycle
        self.assertEqual(session.fmmus_needed(s), 3)
        self.assertEqual(session.fmmus_needed(s, 1), 5)
        self.assertEqual(session.fmmus_needed({}, 1), 0)
        self.assertEqual(session.fmmus_needed({"process-data": {"outputs": [{"pdo": "0x1600"}]}}, 1), 1)
        info = lambda n: session.BusSlave({"position": 0, "fmmus": n}, None, None)
        cfg = {"slaves": [dict(s, position=0, name="X-drive"), {"position": 1, "process-data": s["process-data"]}]}
        self.assertEqual(session.fmmus_short(cfg, {0: info(4)}, 1), [(0, "X-drive", 4, 5)])
        self.assertEqual(session.fmmus_short(cfg, {0: info(4)}, 2), [])
        self.assertEqual(session.fmmus_short(cfg, {0: info(None)}, 1), [])
        self.assertEqual(session.fmmus_short(None, {}, 1), [])

    def test_check_turnaround_cycles(self):
        cfg = self.easercat_config()
        auto = {"servo-thread-follows-ref-clock": True, "sync0-shift-ns": "auto"}
        for turn in (1, 2):
            cfg["master"]["dc"] = dict(auto, **{"turnaround-cycles": turn})
            self.assertEqual(config.check(cfg), [])
        cfg["master"]["dc"] = {"sync0-shift-ns": 200000, "turnaround-cycles": 1}
        self.assertEqual(config.check(cfg), ["master.dc.turnaround-cycles: 1 needs master.dc.sync0-shift-ns: auto"])
        for bad in (3, True, "1"):
            cfg["master"]["dc"] = dict(auto, **{"turnaround-cycles": bad})
            self.assertEqual(config.check(cfg), ["master.dc.turnaround-cycles: %r is not 1 or 2" % (bad,)])

    def test_check_finds_errors(self):
        cfg = self.easercat_config()
        s = cfg["slaves"][0]
        cfg["slaves"].append(dict(s))
        entries = s["process-data"]["inputs"][0]["entries"]
        entries[0]["split"] = ["a"] * 40
        s["process-data"]["inputs"][1]["entries"][0]["scale"] = 2.0
        s["settings"] = [{"object": "0x2000:01"}]
        errors = "\n".join(config.check(cfg))
        self.assertIn("position used twice", errors)
        self.assertIn("name 'io-3' used twice", errors)
        self.assertIn("split has more pins than bits", errors)
        self.assertIn("scale and offset need", errors)
        self.assertIn("neither value nor data", errors)

    def test_keep_pins(self):
        def slave(*entries):
            return {"process-data": {"inputs": [{"entries": list(entries)}]}}
        old = slave({"object": "0x6000:00", "bits": 32, "split": ["a", None, "b"], "invert": ["b"]},
                    {"object": "0x6001:01", "bits": 16, "pin": "volts", "hal-type": "real",
                     "scale": 2.0},
                    {"object": "0x6002:00", "bits": 8, "split": ["x"] * 9},
                    {"object": "0x6041:00", "bits": 16, "pin": "status"},
                    {"object": "0x6003:00", "bits": 8, "pin": "same"})
        new = slave({"object": "0x6000:00", "bits": 32, "pin": "word", "hal-type": "u32"},
                    {"object": "0x6001:01", "bits": 16, "pin": "unit1", "hal-type": "s32"},
                    {"object": "0x6002:00", "bits": 8, "pin": "w"},
                    {"object": "0x6041:00", "bits": 16, "use": "profile"},
                    {"object": "0x6003:00", "bits": 8, "pin": "same"},
                    {"object": "0x6004:00", "bits": 8, "pin": "new"})
        self.assertEqual(config.keep_pins(old, new), ["0X6000:00", "0X6001:01"])
        e = {x["object"]: x for x in new["process-data"]["inputs"][0]["entries"]}
        self.assertEqual(e["0x6000:00"], {"object": "0x6000:00", "bits": 32,
                                          "split": ["a", None, "b"], "invert": ["b"]})
        self.assertEqual((e["0x6001:01"]["pin"], e["0x6001:01"]["hal-type"], e["0x6001:01"]["scale"]),
                         ("volts", "real", 2.0))
        self.assertEqual(e["0x6002:00"]["pin"], "w")              # nine bit pins do not fit 8 bits
        self.assertEqual(e["0x6041:00"], {"object": "0x6041:00", "bits": 16, "use": "profile"})
        self.assertEqual(e["0x6004:00"]["pin"], "new")
        # outputs and inputs apart
        self.assertEqual(config.keep_pins({"process-data": {"outputs": old["process-data"]["inputs"]}},
                                          slave({"object": "0x6000:00", "bits": 32, "pin": "w"})), [])

    def test_invert_is_checked(self):
        cfg = self.easercat_config()
        entries = cfg["slaves"][0]["process-data"]["inputs"][0]["entries"]
        entries[0].pop("pin", None)
        entries[0]["split"] = ["in-%d" % n for n in range(1, 13)]
        entries[0]["invert"] = ["in-4", "in-7"]
        self.assertFalse(config.check(cfg))
        entries[0]["invert"] = ["in-4", "nope"]
        self.assertTrue(any("invert lists nope, which is not in split" in x
                            for x in config.check(cfg)))
        entries[0]["invert"] = True
        self.assertTrue(any("a list of names for a split" in x for x in config.check(cfg)))
        del entries[0]["invert"]
        other = cfg["slaves"][0]["process-data"]["inputs"][1]["entries"][0]   # a s32 pin
        other["invert"] = True
        self.assertTrue(any("invert is true or false, for a bit pin" in x for x in config.check(cfg)))
        other.update({"hal-type": "bool", "invert": True})
        self.assertFalse(any("invert" in x for x in config.check(cfg)))
        self.assertIn("invert: true", config.dumps(cfg))

    def test_an_input_has_its_word_and_bits(self):
        # a drive's digital inputs: the word and the bits it carries, two readers of one entry
        cfg = self.easercat_config()
        entries = cfg["slaves"][0]["process-data"]["inputs"][0]["entries"]
        entries[0].update({"pin": "word", "hal-type": "uint", "split": ["in-1", None, "in-3"],
                           "invert": ["in-3"]})
        self.assertEqual(config.check(cfg), [])
        pins = halpins.pins(cfg)
        name = cfg["slaves"][0]["name"]
        for p in ("word", "in-1", "in-3"):
            self.assertIn("%s.%s" % (name, p), pins)
        entries[0]["hal-type"] = "real"
        self.assertTrue(any("the entry's own pin is uint or sint" in x for x in config.check(cfg)))
        # an output's word and bits would be two writers of the same bits
        entries[0]["hal-type"] = "uint"
        out = cfg["slaves"][0]["process-data"].setdefault("outputs", [])
        out.append({"pdo": "0x1600", "sm": 2, "entries": [
            {"object": "0x7000:01", "bits": 8, "type": "USINT", "pin": "o", "hal-type": "uint",
             "split": ["o-0"]}]})
        self.assertTrue(any("an output entry has pin or split, not both" in x
                            for x in config.check(cfg)), config.check(cfg))

    def test_64_bit_entries_are_integer_pins(self):
        # LinuxCNC 2.10 has 64-bit integer pins; real (a float) still carries them to 2^53
        self.assertEqual(propose.HAL_TYPES["LINT"], "sint")
        self.assertEqual(propose.HAL_TYPES["ULINT"], "uint")
        cfg = self.easercat_config()
        e = cfg["slaves"][0]["process-data"]["inputs"][0]["entries"][0]
        e.pop("split", None)
        e.update(bits=64, type="LINT", pin="big", **{"hal-type": "sint"})
        self.assertFalse(any("LINT" in x or "hal-type" in x for x in config.check(cfg)))
        e["hal-type"] = "uint"
        self.assertTrue(any("a LINT entry takes hal-type sint" in x for x in config.check(cfg)))
        e["type"] = "ULINT"
        self.assertFalse(any("LINT" in x or "hal-type" in x for x in config.check(cfg)))
        e["hal-type"] = "sint"
        self.assertTrue(any("a ULINT entry takes hal-type uint" in x for x in config.check(cfg)))
        e["hal-type"] = "s64"
        self.assertTrue(any("unknown hal-type 's64'" in x for x in config.check(cfg)))
        e["hal-type"] = "real"
        self.assertFalse(any("LINT" in x or "hal-type" in x for x in config.check(cfg)))
        cfg["master"]["start-check"] = "yes"
        self.assertIn("master.start-check: must be true or false", config.check(cfg))


class TestImport(unittest.TestCase):
    def load(self, xml, bus=None):
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as f:
            f.write(xml)
        try:
            return importxml.import_lcec(lcecxml.load(f.name), bus, 1000000)
        finally:
            os.unlink(f.name)

    def test_stepper_modparams(self):
        xml = LCEC.replace('type="generic"', 'type="EL7041"').replace(
            '<dcConf', '<modParam name="maxCurrent" value="2.5"/>\n'
                       '      <modParam name="maxSpeed" value="4000"/>\n'
                       '      <modParam name="microsteps" value="3"/>\n'
                       '      <modParam name="kp" value="1"/>\n'
                       '      <dcConf')
        cfg, notes = self.load(xml)
        rows = {x["object"]: (x.get("type"), x.get("value")) for x in cfg["slaves"][0]["settings"]}
        self.assertEqual(rows["0x8010:01"], ("UINT", 2500))
        self.assertEqual(rows["0x8012:05"], ("UINT", 2))
        self.assertNotIn("0x8012:45", rows)
        self.assertTrue(any("microsteps=3 not imported: 3 is not one of 1, 2, 4" in n for n in notes))
        self.assertTrue(any("kp=1 not imported" in n for n in notes))
        self.assertFalse(any("<modParam> not imported" in n for n in notes))
        # el70x1: raw values, and the position interface
        cfg, notes = self.load(LCEC.replace('type="generic"', 'type="EL7041-0052"').replace(
            '<dcConf', '<modParam name="maxCurrent" value="1500"/>\n      <dcConf'))
        rows = {x["object"]: x.get("value") for x in cfg["slaves"][0]["settings"]}
        self.assertEqual((rows["0x8010:01"], rows["0x8012:01"]), (1500, 3))

    def test_ect60_zero_position_is_imported_as_lcec_had_it(self):
        # what 0x2010 is, the notes on the device say (2026-11-28): imported as lcec wrote it
        zero = '<sdoConfig idx="2010" subIdx="0"><sdoDataRaw data ="01 00"/></sdoConfig>'
        xml = LCEC.replace('<dcConf', zero + '\n      <dcConf').replace('type="generic"', 'type="DeASDA"')
        p = propose.Proposal(0, 0xa88, 0xa880002, 0, 0, "ECT60", profile=402, mode="csp")
        cfg, notes = self.load(xml, {0: (None, None, p)})
        s = cfg["slaves"][0]
        self.assertEqual(s["profile"], "cia402")
        self.assertNotIn("zero-at-start", s["cia402"])
        self.assertIn("0x2010:00", [x["object"] for x in s["settings"]])
        self.assertIn("0x2000:00", [x["object"] for x in s["settings"]])

    def test_sync1_gives_the_register_lcec_gave(self):
        # lcec's register 0x09A4 (sync1Cycle + sync1Shift on the fork) = ecat's
        # (sync1-cycles - 1) x SYNC0 + sync1-shift-ns; SYNC0 here 1 ms
        def dc(attrs):
            cfg, notes = self.load(LCEC.replace('sync0Shift="0"/>', 'sync0Shift="0" %s/>' % attrs))
            d = cfg["slaves"][0]["dc"]
            return (d.get("sync1-cycles"), d.get("sync1-shift-ns")), notes
        self.assertEqual(dc('')[0], (None, None))
        self.assertEqual(dc('sync1Cycle="*1"')[0], (2, 0))      # Leadshine in lcec: every 2nd SYNC0
        self.assertEqual(dc('sync1Cycle="0" sync1Shift="1000"')[0], (1, 1000))
        self.assertEqual(dc('sync1Cycle="*2" sync1Shift="250000"')[0], (3, 250000))
        got, notes = dc('sync1Cycle="1500000"')
        self.assertEqual(got, (2, 500000))
        self.assertTrue(any("no multiple of the SYNC0 cycle" in n for n in notes))
        got, notes = dc('sync1Cycle="0" sync1Shift="-5"')
        self.assertEqual(got, (None, None))
        self.assertTrue(any("SYNC1 before SYNC0" in n for n in notes))
        cfg, _ = self.load(LCEC.replace('sync0Shift="0"/>', 'sync0Shift="0" sync1Cycle="*1"/>'))
        self.assertEqual(config.check(cfg), [])

    def test_auto_shift(self):
        xml = LCEC.replace("<master idx", '<master globalShiftTime="auto" idx')
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as f:
            f.write(xml)
        try:
            cfg, notes = importxml.import_lcec(lcecxml.load(f.name), None, 1000000)
        finally:
            os.unlink(f.name)
        self.assertEqual(cfg["master"]["dc"]["sync0-shift-ns"], "auto")

    def test_no_interface_or_transport_asked_for_the_kernel_master(self):
        cfg, notes = self.load(LCEC)
        self.assertEqual(cfg["master"]["transport"], "raw")
        with mock.patch.dict(os.environ, {"ECAT_MASTER": "kernel"}):
            cfg, notes = self.load(LCEC)
        self.assertNotIn("transport", cfg["master"])
        self.assertFalse([n for n in notes if "interface" in n or "transport" in n], notes)
        self.assertEqual(config.check(cfg), [])

    def test_generic_slave(self):
        xml = LCEC.replace("<master idx", '<master interface="enp2s0" globalShiftTime="300000" idx')
        xml = xml.replace("</syncManager>", """</syncManager>
      <syncManager idx="3" dir="in">
        <pdo idx="1a00">
          <pdoEntry idx="6000" subIdx="00" bitLen="8" halType="complex">
            <complexEntry bitLen="1" halPin="in-1" halType="bit"/>
            <complexEntry bitLen="1"/>
            <complexEntry bitLen="1" halPin="in-3" halType="bit"/>
            <complexEntry bitLen="5"/>
          </pdoEntry>
          <pdoEntry idx="6001" subIdx="01" bitLen="16" halPin="analog" halType="float" scale="0.5"/>
        </pdo>
      </syncManager>
      <initCmds filename="x.xml"/>""")
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as f:
            f.write(xml)
        try:
            cfg, notes = importxml.import_lcec(lcecxml.load(f.name), None, 1000000)
        finally:
            os.unlink(f.name)
        self.assertEqual(config.check(cfg), [])
        m = cfg["master"]
        self.assertEqual((m["interface"], m["dc"]["sync0-shift-ns"]), ("enp2s0", 300000))
        self.assertTrue(m["dc"]["servo-thread-follows-ref-clock"])          # negative refClockSyncCycles
        s = cfg["slaves"][0]
        self.assertTrue(s["configure-pdos"])
        self.assertEqual(s["dc"], {"assign-activate": "0x0300", "sync0-cycles": 1, "sync0-shift-ns": 0})
        self.assertEqual(s["settings"], [{"object": "0x2000:00", "data": "a0 0f"}])
        inputs = s["process-data"]["inputs"][0]["entries"]
        self.assertEqual(inputs[0]["split"], ["in-1", None, "in-3"])
        self.assertEqual((inputs[1]["type"], inputs[1]["hal-type"], inputs[1]["scale"]),
                         ("INT", "real", 0.5))
        self.assertTrue(any("<initCmds> not imported" in n for n in notes))
        self.assertTrue(any("no transport" in n for n in notes))


class TestIni(unittest.TestCase):
    def test_servo_period(self):
        from ecatsetup.__main__ import servo_period
        with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False) as f:
            f.write("1# text before the first section\n[EMCMOT]\nSERVO_PERIOD = 1000000 # ns\n")
        try:
            self.assertEqual(servo_period(f.name), 1000000)
        finally:
            os.unlink(f.name)



def slave(pos, name, vendor, product, revision="0x00000001"):
    return {"position": pos, "name": name, "device": "dev %s" % product,
            "identity": {"vendor": vendor, "product": product, "revision": revision},
            "profile": "generic", "configure-pdos": False, "process-data": {},
            "settings": []}


class TestUpdate(unittest.TestCase):
    def setUp(self):
        # the file: the user's names and a setting
        self.old = {"ecat": 1, "master": {"interface": "enp2s0", "transport": "raw"},
                    "slaves": [slave(0, "x-drive", "0x1", "0xA"), slave(1, "y-drive", "0x1", "0xA"),
                               slave(2, "io", "0x2", "0xB")]}
        self.old["slaves"][0]["settings"] = [{"object": "0x2000:00", "type": "UINT", "value": 4000}]

    def fresh(self, *slaves):
        return {"ecat": 1, "master": {"transport": "raw"}, "slaves": list(slaves)}

    def test_unchanged_bus_keeps_the_file(self):
        cfg, notes = update.merge(self.old, self.fresh(
            slave(0, "drive-0", "0x1", "0xA"), slave(1, "drive-1", "0x1", "0xA"),
            slave(2, "io-2", "0x2", "0xB")))
        self.assertEqual(cfg, self.old)
        self.assertEqual(notes, [])

    def test_new_moved_and_missing_slaves(self):
        # a new I/O slave at 0 pushes the drives down; "io" is gone
        cfg, notes = update.merge(self.old, self.fresh(
            slave(0, "io-0", "0x3", "0xC"), slave(1, "drive-1", "0x1", "0xA"),
            slave(2, "drive-2", "0x1", "0xA")))
        self.assertEqual([(s["position"], s["name"]) for s in cfg["slaves"]],
                         [(0, "io-0"), (1, "x-drive"), (2, "y-drive")])
        self.assertEqual(cfg["slaves"][1]["settings"], self.old["slaves"][0]["settings"])
        text = "\n".join(notes)
        self.assertIn("x-drive (dev 0xA): moved from position 0 to 1", text)
        self.assertIn("slave 0: new", text)
        self.assertIn("io (dev 0xB) at position 2: not on the bus", text)

    def test_inserted_slave_moves_nothing_else(self):
        # file: X at 0, Z at 2 (Y was left out); bus: three drives
        del self.old["slaves"][1]
        self.old["slaves"][1]["position"] = 2  # "io"
        self.old["slaves"].insert(1, slave(1, "z-drive", "0x1", "0xA"))
        self.old["slaves"][1]["position"], self.old["slaves"][2]["position"] = 2, 3
        cfg, notes = update.merge(self.old, self.fresh(
            slave(0, "d0", "0x1", "0xA"), slave(1, "d1", "0x1", "0xA"),
            slave(2, "d2", "0x1", "0xA"), slave(3, "i3", "0x2", "0xB")))
        self.assertEqual([s["name"] for s in cfg["slaves"]], ["x-drive", "d1", "z-drive", "io"])
        self.assertEqual(len(notes), 1)

    def test_new_name_does_not_clash(self):
        self.old["slaves"][2]["name"] = "io-3"
        cfg, _ = update.merge(self.old, self.fresh(
            slave(0, "drive-0", "0x1", "0xA"), slave(1, "drive-1", "0x1", "0xA"),
            slave(2, "io-2", "0x2", "0xB"), slave(3, "io-3", "0x3", "0xC")))
        self.assertEqual(cfg["slaves"][3]["name"], "io-3-2")

    def test_revision_and_master_dc(self):
        fresh = self.fresh(slave(0, "drive-0", "0x1", "0xA", "0x00000002"),
                           slave(1, "drive-1", "0x1", "0xA"), slave(2, "io-2", "0x2", "0xB"))
        fresh["master"]["dc"] = {"ref-clock-sync-cycles": 1000, "servo-thread-follows-ref-clock": True}
        cfg, notes = update.merge(self.old, fresh)
        self.assertEqual(cfg["slaves"][0]["identity"]["revision"], "0x00000002")
        self.assertEqual(cfg["master"]["interface"], "enp2s0")
        self.assertIn("dc", cfg["master"])
        self.assertEqual(len(notes), 2)

    def test_linuxcnc_connections_kept_and_pruned(self):
        self.old["linuxcnc"] = {
            "joints": [{"joint": 0, "slave": "x-drive", "scale": 100.0}],
            "nets": [{"signal": "home", "pins": ["io.in-1", "joint.0.home-sw-in"]},
                     {"signal": "both", "pins": ["io.in-2", "x-drive.out", "motion.digital-in-00"]}],
            "check-hal-at-start": True}
        # all there: everything kept (before, an update lost the linuxcnc section)
        cfg, _ = update.merge(self.old, self.fresh(
            slave(0, "d0", "0x1", "0xA"), slave(1, "d1", "0x1", "0xA"), slave(2, "i2", "0x2", "0xB")))
        self.assertEqual(cfg["linuxcnc"], self.old["linuxcnc"])
        # io gone: its net goes, the other loses io's pin; the joint stays
        cfg, notes = update.merge(self.old, self.fresh(
            slave(0, "d0", "0x1", "0xA"), slave(1, "d1", "0x1", "0xA")))
        self.assertEqual(cfg["linuxcnc"]["nets"], [
            {"signal": "both", "pins": ["x-drive.out", "motion.digital-in-00"]}])
        self.assertEqual(cfg["linuxcnc"]["joints"], self.old["linuxcnc"]["joints"])
        self.assertIn("net home: pins of slaves not on the bus removed", notes)
        # one drive left: matched at its position, so y-drive is gone, and its joint
        self.old["linuxcnc"]["joints"].append({"joint": 1, "slave": "y-drive", "scale": 1.0})
        cfg, notes = update.merge(self.old, self.fresh(slave(0, "d0", "0x1", "0xA"),
                                                       slave(1, "i1", "0x2", "0xB")))
        self.assertEqual(cfg["linuxcnc"]["joints"], [{"joint": 0, "slave": "x-drive", "scale": 100.0}])
        self.assertTrue(any("joint 1: its drive y-drive is not on the bus" in n for n in notes))

    def test_modules(self):
        from ecatsetup import session
        self.old["slaves"][2]["modules"] = ["0x00000101", "0x00000202"]
        same = slave(2, "i2", "0x2", "0xB")
        same["modules"] = ["0x00000101", "0x00000202"]
        fresh = self.fresh(slave(0, "d0", "0x1", "0xA"), slave(1, "d1", "0x1", "0xA"), same)
        self.assertFalse(update.compare(self.old, fresh).any)
        other = dict(same, modules=["0x00000101"])
        fresh = self.fresh(slave(0, "d0", "0x1", "0xA"), slave(1, "d1", "0x1", "0xA"), other)
        ch = update.compare(self.old, fresh)
        self.assertEqual(ch.modules, [("io", 2)])
        cfg, notes = update.merge(self.old, fresh)
        self.assertTrue(any("its modules changed (0x00000101, the file had 0x00000101, "
                            "0x00000202); propose it again" in n for n in notes), notes)
        self.assertEqual(cfg["slaves"][2]["modules"], self.old["slaves"][2]["modules"])
        # recorded the first time the bus has them
        del self.old["slaves"][2]["modules"]
        cfg, _ = update.merge(self.old, fresh)
        self.assertEqual(cfg["slaves"][2]["modules"], ["0x00000101"])
        self.assertTrue(session.modules_match(None, [1]))
        self.assertTrue(session.modules_match(["0x1", "0x2"], [1, 2]))
        self.assertFalse(session.modules_match(["0x1"], [1, 2]))
        cfg["slaves"][2]["modules"] = ["x"]
        self.assertTrue(any("module 'x' is not a hex number" in e for e in config.check(cfg)))

    def test_compare_and_consequences(self):
        fresh = self.fresh(slave(0, "n0", "0x3", "0xC"), slave(1, "d1", "0x1", "0xA", "0x2"),
                           slave(2, "d2", "0x1", "0xA"))
        ch = update.compare(self.old, fresh)
        self.assertEqual(ch.moved, [("x-drive", "dev 0xA", 0, 1), ("y-drive", "dev 0xA", 1, 2)])
        self.assertEqual(ch.new, [(0, "dev 0xC")])
        self.assertEqual(ch.gone, [("io", "dev 0xB", 2)])
        self.assertEqual(ch.revision, [("x-drive", 1, "0x00000001", "0x2")])
        self.assertEqual(ch.summary(), "2 moved, 1 new, 1 missing, 1 of another revision")
        self.assertFalse(update.compare(self.old, self.old).any)
        self.old["linuxcnc"] = {"nets": [{"signal": "home", "pins": ["io.in-1", "joint.0.home-sw-in"]}]}
        with tempfile.TemporaryDirectory() as d:
            ini = os.path.join(d, "m.ini")
            with open(ini, "w") as f:
                f.write("[HAL]\nHALFILE = m.hal\n")
            with open(os.path.join(d, "m.hal"), "w") as f:
                f.write("net led io.out-3 => pyvcp.led\n")
            then = update.consequences(self.old, ch, ini)
        self.assertEqual(then, ["net home connects io.in-1, which will not exist",
                                "m.hal:1 uses io.out-3, which will not exist"])



def lc10e_like_sii(optional_sm=0):
    """A binary SII as a Lichuan LC10E's (forum, 2026-11-28): the optional PDOs
    0x1701 and 0x1B01 on SM `optional_sm` (0 there; 0xFF is the standard's
    "not assigned")."""
    import struct

    def cat(ctype, body):
        if len(body) % 2:
            body += b"\0"
        return struct.pack("<HH", ctype, len(body) // 2) + body

    def pdo(index, sm, entries):
        return struct.pack("<HBBBBH", index, len(entries), sm, 0, 0, 0) + b"".join(
            struct.pack("<HBBBBH", i, sub, 0, 0x07, bits, 0) for i, sub, bits in entries)
    header = bytearray(128)
    struct.pack_into("<IIII", header, 0x10, 0x766, 0x402, 1, 0)
    syncm = b"".join(struct.pack("<HHBBBB", a, n, c, 0, 1, t) for a, n, c, t in (
        (0x1000, 128, 0x26, 1), (0x1100, 128, 0x22, 2), (0x1200, 7, 0x64, 3), (0x1300, 11, 0x20, 4)))
    return bytes(header) + cat(sii.CAT_SYNCM, syncm) \
        + cat(sii.CAT_RXPDO, pdo(0x1600, 2, [(0x6040, 0, 16)])
              + pdo(0x1701, optional_sm, [(0x6040, 0, 16)])) \
        + cat(sii.CAT_TXPDO, pdo(0x1A00, 3, [(0x6041, 0, 16)])
              + pdo(0x1B01, optional_sm, [(0x6041, 0, 16)])) \
        + struct.pack("<H", sii.CAT_END)


class FakeBus:
    """Registers and SDOs of one slave, as the ethercat tool would give them."""

    # 0x0110 in the tests: bit 0 PDI operational and bit 1 PDI watchdog reloaded
    # (0x03) as on a working slave, and bits 4.. the links

    def __init__(self, regs, sdos, later=None, slave_line="0  0:0  OP  +  Some Drive", later_sdos=None):
        self.regs, self.sdos, self.later, self.reads = regs, sdos, later or {}, 0
        self.later_sdos = later_sdos or {}
        self.slave_line = slave_line
        self.verbose = "State: PREOP\nFlag: E\nMailboxes:\n  Supported protocols: CoE, FoE\n"
        self.listing = ""       # the slave's `ethercat sdos` output
        self.asked = []         # (index, "upload" or "diag"): what was asked of the slave
        self.sii = None         # the SII image (bytes); None: the tool cannot read it

    def run(self, *args, binary=False):
        if args[0] == "slaves" and "-v" in args:
            return self.verbose
        if args[0] == "slaves":
            return self.slave_line + "\n"
        if args[0] == "sdos":
            return self.listing
        if args[0] == "sii_read":
            if self.sii is None:
                raise diagnose.tool.ToolError("no SII")
            return self.sii
        if args[0] == "diag":
            self.asked.append((0x10F3, "diag"))
            return "Slave does not provide a diagnosis history (0x10F3).\n"
        if args[0] == "reg_read":
            address, length = int(args[3], 16), int(args[4])
            if address == 0x0300:
                self.reads += 1
            regs = dict(self.regs)
            if self.reads > 1:          # after the watch: what changed meanwhile
                regs.update(self.later)
            return " ".join("0x%02x" % regs.get(address + i, 0) for i in range(length))
        raise AssertionError(args)

    def upload(self, pos, index, subindex, dtype):
        self.asked.append((index, "upload"))
        sdos = dict(self.sdos)
        if self.reads > 1:
            sdos.update(self.later_sdos)
        return sdos.get((index, subindex), sdos.get(index))


class TestDiagnose(unittest.TestCase):
    def run_diagnose(self, bus, said=()):
        from ecatsetup import events
        lines = []
        with mock.patch.object(diagnose.tool, "run", bus.run), \
                mock.patch.object(diagnose.tool, "upload", bus.upload), \
                mock.patch.object(events, "slave_messages",
                                  lambda pos: (events.PATH, list(said)) if said else (None, [])):
            found = diagnose.diagnose([0], seconds=0, out=lines.append)
        return found, "\n".join(lines)

    def test_a_slave_without_coe_is_not_asked(self):
        # an EL2008 has no mailbox: each request would be "Slave does not support CoE!"
        bus = FakeBus({0x0130: 0x08, 0x0110: 0x13}, {})
        bus.verbose = "State: OP\nFlag: +\nDL information:\n  Distributed clocks: yes, delay " \
            "measurement only\nGeneral:\n"
        self.run_diagnose(bus)
        self.assertEqual(bus.asked, [])

    def test_the_masters_messages_about_the_slave(self):
        from ecatsetup import events
        said = [(events.Text(0, 1.7e9, 4, "EtherCAT WARNING 0-0: Slave seems not to support "
                                          "distributed clocks!"), 1),
                (events.Text(1, 1.7e9, 3, "EtherCAT ERROR 0-0: Failed to set DC cycle times: "
                                          "No response."), 3)]
        regs = {0x0130: 0x02, 0x0110: 0x13}
        _, text = self.run_diagnose(FakeBus(regs, {}, slave_line="0  0:0  PREOP  E  Some IO"), said)
        self.assertIn("Messages from the master:", text)
        self.assertIn("Slave seems not to support distributed clocks!", text)
        self.assertIn("Failed to set DC cycle times: No response. (3 times)", text)
        self.assertIn("the master gave up bringing the slave up", text)

    def test_watchdog_codes_give_the_register_commands_for_the_slave(self):
        regs = {0x0130: 0x14, 0x0134: 0x1B, 0x0110: 0x13}    # SAFEOP + error, SM watchdog
        _, text = self.run_diagnose(FakeBus(regs, {}))
        self.assertIn("error 0x001B: Sync manager watchdog", text)
        self.assertIn("ethercat-uspace reg_read -p 0 -t uint16 0x0420", text)
        self.assertIn("ethercat-uspace reg_write -p 0 -t uint16 0x0420 1000", text)
        self.assertNotIn("-p N", text)
        for code in (0x001B, 0x001F):
            _, hint = diagnose.al_hint(code, 7)
            self.assertIn("reg_read -p 7 -t uint16 0x0400", hint)
            self.assertIn("reg_write -p 7 -t uint16 0x0400 2498", hint)
            self.assertIn("powered off", hint)
            self.assertNotIn("-p N", hint)
        with mock.patch.dict(os.environ, {"ECAT_MASTER": "kernel"}):
            _, hint = diagnose.al_hint(0x001F, 7)
        self.assertIn("ethercat reg_read -p 7 -t uint16 0x0400", hint)
        self.assertNotIn("ethercat-uspace", hint)
        self.assertEqual(diagnose.al_hint(0x001D, 7), diagnose.AL_CODES[0x001D])
        self.assertEqual(diagnose.al_hint(0x9999), ("unknown code", ""))

    def test_state_error_cable_and_drive_fault(self):
        regs = {0x0130: 0x14, 0x0134: 0x1D,          # SAFEOP + error, invalid output configuration
                0x0110: 0x33, 0x0303: 3}             # link on ports 0 and 1; port 1 phy errors
        later = {0x0303: 9}                          # ... which grow
        sdos = {0x1000: 0x00020192, 0x6041: 0x0218, 0x603F: 0x7305, 0x6061: 8, 0x6060: 8}
        found, text = self.run_diagnose(FakeBus(regs, sdos, later))
        self.assertIn("State: SAFEOP, error 0x001D: Invalid output configuration", text)
        self.assertIn("Port 1: link; since power-on: phy 9", text)
        self.assertIn("phy increased by 6", text)
        self.assertIn("CiA 402: Fault (status word 0x0218), mode CSP", text)
        self.assertIn("0x7305 incremental sensor 1 fault", text)
        self.assertEqual(found, 4)  # state, cable, error code, fault

    def test_an_sii_with_pdos_on_the_mailbox(self):
        # seen without the component having run: in --diagnose, the report and Diagnose
        bus = FakeBus({0x0130: 0x08, 0x0110: 0x13}, {})
        bus.sii = lc10e_like_sii(0)
        found, text = self.run_diagnose(bus)
        self.assertIn("Note: The SII assigns PDOs 0x1701, 0x1B01 to SM0, the mailbox: not standard", text)
        self.assertEqual(found, 0)          # a note, not a problem
        bus.sii = lc10e_like_sii(0xFF)      # as the standard has it
        _, text = self.run_diagnose(bus)
        self.assertNotIn("mailbox", text)
        bus.sii = None                      # the SII cannot be read: nothing said, nothing stops
        _, text = self.run_diagnose(bus)
        self.assertNotIn("mailbox", text)
        self.assertIn("State: OP", text)

    def test_healthy_slave(self):
        regs = {0x0130: 0x08, 0x0110: 0x13, 0x0301: 255}   # OP; old saturated phy count
        found, text = self.run_diagnose(FakeBus(regs, {}))
        self.assertEqual(found, 0)
        self.assertIn("phy 255+", text)
        self.assertNotIn("->", text)
        # an old count at its limit is not a problem, but it hides whether it still grows
        self.assertIn("Note: phy at its limit (255+)", text)

    def test_objects_the_slave_does_not_list_are_not_asked_for(self):
        # the master logs an abort for each: only ask for what the dictionary has
        regs = {0x0130: 0x08, 0x0110: 0x13}
        bus = FakeBus(regs, {0x1001: 0})
        bus.listing = 'SDO 0x1000, "Device Type"\n  0x1000:00, r-r-r-, uint32, 32 bit, "Device Type"\n'
        self.run_diagnose(bus)
        self.assertEqual(bus.asked, [(0x1000, "upload")])

    def test_listed_objects_are_asked_for(self):
        regs = {0x0130: 0x08, 0x0110: 0x13}
        bus = FakeBus(regs, {0x1001: 0})
        bus.listing = "".join('SDO 0x%04x, "x"\n  0x%04x:00, r-r-r-, uint32, 32 bit, "x"\n' % (i, i)
                              for i in (0x1000, 0x1001, 0x10F3))
        self.run_diagnose(bus)
        self.assertEqual(sorted(bus.asked), [(0x1000, "upload"), (0x1001, "upload"),
                                             (0x10F3, "diag")])

    def test_an_empty_listing_asks_as_before(self):
        bus = FakeBus({0x0130: 0x08, 0x0110: 0x13}, {})
        self.run_diagnose(bus)
        self.assertEqual(sorted(bus.asked), [(0x1000, "upload"), (0x1001, "upload"),
                                             (0x10F3, "diag")])

    def test_a_count_that_is_not_at_its_limit_has_no_note(self):
        regs = {0x0130: 0x08, 0x0110: 0x13, 0x0301: 254}
        found, text = self.run_diagnose(FakeBus(regs, {}))
        self.assertEqual(found, 0)
        self.assertNotIn("at its limit", text)

    def test_error_acknowledged_by_the_master(self):
        regs = {0x0130: 0x02, 0x0110: 0x13}                # PREOP, no error flag, no code
        found, text = self.run_diagnose(FakeBus(regs, {}, slave_line="0  0:0  PREOP  E  Some IO"))
        self.assertEqual(found, 1)
        self.assertIn("the master's messages say which", text)

    PDI_WATCHDOG_100MS = {0x0400: 0xC2, 0x0401: 0x09, 0x0410: 0xE8, 0x0411: 0x03}   # 2498 -> 100 us units

    def test_the_slaves_processor_stopped(self):
        """The chip answers but the processor behind it stopped: the PDI
        watchdog expired (0x0110 bit 1), and grows (0x0443); PDI errors grow."""
        regs = {0x0130: 0x08, 0x0110: 0x11, 0x0443: 5, 0x030D: 1, **self.PDI_WATCHDOG_100MS}
        found, text = self.run_diagnose(FakeBus(regs, {}, later={0x0443: 9, 0x030D: 3}))
        self.assertIn("The slave's processor (behind the PDI):", text)
        self.assertIn("has stopped talking to its EtherCAT chip (PDI watchdog of 100 ms expired", text)
        self.assertIn("the PDI watchdog expired 4 times", text)
        self.assertIn("(PDI, such as SPI) grew by 2", text)
        self.assertEqual(found, 3)

    def test_pdi_not_operational(self):
        found, text = self.run_diagnose(FakeBus({0x0130: 0x01, 0x0110: 0x10}, {}))
        self.assertIn("is not running (PDI not operational, 0x0110)", text)

    def test_old_counts_and_a_watchdog_that_is_off_are_no_problem(self):
        # watchdog off (0x0410 = 0): bit 1 says nothing; old counts are notes
        regs = {0x0130: 0x08, 0x0110: 0x11, 0x0443: 2, 0x030D: 7}
        found, text = self.run_diagnose(FakeBus(regs, {}))
        self.assertEqual(found, 0)
        self.assertNotIn("stopped talking", text)
        self.assertIn("Note: the PDI watchdog expired 2 times since power-on", text)
        self.assertIn("Note: 7 PDI errors since power-on", text)

    def test_process_data_watchdog_only_counts_in_op(self):
        regs = {0x0110: 0x13, 0x0420: 0xE8, 0x0421: 0x03, 0x0400: 0xC2, 0x0401: 0x09, 0x0442: 1}
        found, text = self.run_diagnose(FakeBus({**regs, 0x0130: 0x08}, {}, later={0x0442: 4}))
        self.assertIn("process data watchdog (100 ms) expired 3 times", text)
        found, text = self.run_diagnose(FakeBus({**regs, 0x0130: 0x04}, {}, later={0x0442: 4}))
        self.assertNotIn("process data watchdog", text)

    def sync_bus(self, values, later):
        regs = {0x0130: 0x08, 0x0110: 0x13}
        bus = FakeBus(regs, {(0x1C32, k): v for k, v in values.items()},
                      later_sdos={(0x1C32, k): v for k, v in later.items()})
        bus.listing = 'SDO 0x1c32, "SM output parameter"\n' + "".join(
            '  0x1c32:%02x, r-r-r-, uint16, 16 bit, "x"\n' % k for k in values)
        return bus

    def test_synchronisation_of_the_slave(self):
        """0x1C32 (ETG.1020): the mode and times, and the counters that grow
        while watched; objects not listed are not asked for (no 0x1C33 here)."""
        bus = self.sync_bus({1: 2, 2: 1000000, 6: 663000, 0x0B: 5, 0x0C: 0, 0x20: 0}, {0x0B: 8})
        found, text = self.run_diagnose(bus)
        self.assertIn("Sync (0x1C32, outputs): DC SYNC0, cycle 1 ms, its own work 663 us", text)
        self.assertIn("-> 3 cycles without new process data", text)
        self.assertNotIn("0x1C33", text)
        self.assertNotIn((0x1C33, "upload"), bus.asked)
        self.assertEqual(found, 1)

    def test_a_shortest_cycle_the_slave_cannot_mean(self):
        # the ECT60 reports 0x1C32:05 = 0xE8480000 (3.9 s) while it runs at 1 ms
        bus = self.sync_bus({1: 2, 2: 1000000, 5: 0xE8480000, 6: 1}, {})
        found, text = self.run_diagnose(bus)
        self.assertIn("its own work 1 ns", text)
        self.assertNotIn("shortest cycle", text)        # left out: it cannot be meant
        self.assertEqual(found, 0)

    def test_a_cycle_too_short_for_the_slave(self):
        bus = self.sync_bus({1: 2, 2: 250000, 6: 663000, 0x0C: 10, 0x20: 1}, {0x0C: 12})
        found, text = self.run_diagnose(bus)
        self.assertIn("2 cycles were too short for the slave", text)
        self.assertIn("the slave needs 663 us but the cycle is 250 us", text)
        self.assertIn("reports a synchronisation error (0x1C32:20)", text)
        self.assertEqual(found, 3)

    def test_error_code_kept_by_the_master(self):
        regs = {0x0130: 0x02, 0x0110: 0x13}
        bus = FakeBus(regs, {}, slave_line="0  0:0  PREOP  E  Some IO")
        bus.verbose = "State: PREOP\nFlag: E\nLast AL status code: 0x001d\n"
        found, text = self.run_diagnose(bus)
        self.assertIn("refused with 0x001D: Invalid output configuration", text)
        self.assertIn("the output mapping is not accepted", text)


if __name__ == "__main__":
    unittest.main()

