"""Tests of an object mapped several times in one PDO (oversampling: Beckhoff's
MO1008, EL5101 "ENC TxPdo 4 Samples Counter value" with "Counter value__ARRAY
[n]" entries): the proposal names each sample's pin, the check takes it, and
the same object in two PDOs is still a mistake.

Run with: python3 -m unittest discover -s tests
"""

import copy
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("ECATSETUP_LINUXCNC_SERIES", "2.10")
os.environ["ECATSETUP_DEVICES"] = os.path.join(os.path.dirname(__file__), "no-such-dir")
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")

from ecatsetup import coe, config, esi, halpins, propose, sii  # noqa: E402


def entry(index, sub, bits, name):
    return ("<Entry><Index>#x%04X</Index><SubIndex>%d</SubIndex><BitLen>%d</BitLen>"
            "<Name>%s</Name><DataType>%s</DataType></Entry>"
            % (index, sub, bits, name, "UDINT" if bits == 32 else "UINT"))


def device(tx_entries):
    xml = ('<?xml version="1.0"?><EtherCATInfo><Vendor><Id>2</Id></Vendor><Descriptions><Devices>'
           '<Device><Type ProductCode="#x13ed3052" RevisionNo="#x100000">EL5101-0011</Type>'
           '<Name>Encoder</Name>'
           '<RxPdo Sm="2"><Index>#x1600</Index><Name>ENC Control</Name>%s</RxPdo>'
           '<TxPdo Sm="3"><Index>#x1A12</Index><Name>ENC TxPdo 4 Samples Counter value</Name>%s</TxPdo>'
           '</Device></Devices></Descriptions></EtherCATInfo>'
           % (entry(0x7000, 0x11, 32, "Control__Set counter value"), "".join(tx_entries)))
    fd, path = tempfile.mkstemp(suffix=".xml")
    os.write(fd, xml.encode())
    os.close(fd)
    try:
        return esi.load_file(path)[0]
    finally:
        os.unlink(path)


def proposal(dev):
    s = sii.Sii(vendor_id=2, product_code=0x13ED3052, revision=0x100000, serial=0,
                mailbox_protocols=0x04, name="EL5101-0011")
    return propose.propose({"position": 0, "dc": False}, s, coe.Dictionary(), esi_dev=dev,
                           esi_exact=True)


def tx_pins(p):
    return [e.pin for c in p.pdos if c.direction == "tx" for e in c.entries]


def configuration(p):
    c = config.from_proposals([p])
    c["master"] = {"interface": "eth0"}
    return c


class TestOversampling(unittest.TestCase):
    def test_the_samples_get_their_own_pins(self):
        p = proposal(device([entry(0x6000, 0x11, 32, "Counter value__ARRAY [%d]" % n)
                             for n in range(4)]))
        self.assertEqual(tx_pins(p), ["counter-value-%d" % n for n in range(4)])
        c = configuration(p)
        self.assertEqual(config.check(c), [])
        pins = halpins.pins(c)
        for n in range(4):
            self.assertIn("%s.counter-value-%d" % (c["slaves"][0]["name"], n), pins)

    def test_samples_without_names_of_their_own_are_numbered(self):
        p = proposal(device([entry(0x6000, 0x11, 32, "Counter value")] * 3))
        self.assertEqual(tx_pins(p), ["counter-value-0", "counter-value-1", "counter-value-2"])
        self.assertEqual(config.check(configuration(p)), [])

    def test_the_same_object_in_two_pdos_is_a_mistake(self):
        c = configuration(proposal(device([entry(0x6000, 0x11, 32, "Counter value__ARRAY [%d]" % n)
                                           for n in range(2)])))
        inputs = c["slaves"][0]["process-data"]["inputs"]
        second = copy.deepcopy(inputs[0])
        second["pdo"] = "0x1A13"
        second["entries"] = second["entries"][:1]
        second["entries"][0]["pin"] = "other"
        inputs.append(second)
        self.assertTrue(any("0x6000:11 mapped twice" in x for x in config.check(c)), config.check(c))

    def test_proposing_again_keeps_each_samples_name(self):
        dev = device([entry(0x6000, 0x11, 32, "Counter value__ARRAY [%d]" % n) for n in range(3)])
        old = configuration(proposal(dev))["slaves"][0]
        es = old["process-data"]["inputs"][0]["entries"]
        es[1]["pin"], es[2]["pin"] = "middle", "last"
        new = configuration(proposal(dev))["slaves"][0]
        config.keep_pins(old, new)
        self.assertEqual([e["pin"] for e in new["process-data"]["inputs"][0]["entries"]],
                         ["counter-value-0", "middle", "last"])


if __name__ == "__main__":
    unittest.main()
