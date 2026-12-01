"""Home and limit switches as the standard has them: 0x60FD bits 0 to 2, and the
switches a homing method needs (ecatsetup/switches.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
if not os.environ.get("ECATSETUP_DEVICES"):
    os.environ["ECATSETUP_DEVICES"] = os.path.join(os.path.dirname(__file__), "no-such-dir")

from ecatsetup import homing, quirks, switches  # noqa: E402

ECT60 = {"name": "x", "profile": "cia402", "identity": {"vendor": "0x00000A88", "product": "0x0A880002"},
         "cia402": {"mode": "csp", "modes": ["hm"]},
         "process-data": {"inputs": [{"pdo": "0x1A00", "entries": [
             {"object": "0x6041:00", "use": "profile"},
             {"object": "0x60FD:00", "bits": 32, "type": "UDINT", "pin": "digital-inputs"}]}]}}


class TestRead(unittest.TestCase):
    def test_pin_and_state(self):
        self.assertEqual(switches.input_pin(ECT60), "digital-inputs")
        self.assertIsNone(switches.input_pin(dict(ECT60, **{"process-data": {}})))
        # the plasma cutter's X with its home switch on IN5 pressed (2026-11-24)
        self.assertEqual(switches.state(1245188), {"home": True, "negative": False, "positive": False})
        self.assertEqual(switches.state(0b011), {"home": False, "negative": True, "positive": True})
        # the physical inputs (bits 16 and up) are not switches to the program
        self.assertEqual(switches.state(0xFFFF0000), {"home": False, "negative": False, "positive": False})

    def test_a_bit_field(self):
        # 0x60FD as a bit field (the user, 2026-11-28): a box per named bit, from its pin
        e = {"object": "0x60FD:00", "bits": 32, "type": "UDINT",
             "split": ["neg", "", "home"] + [""] * 17 + ["in5"], "invert": ["in5"]}
        s = dict(ECT60, **{"process-data": {"inputs": [{"pdo": "0x1A00", "entries": [e]}]}})
        self.assertIsNone(switches.input_pin(s))
        boxes = switches.boxes(s)
        self.assertEqual([(b.bit, b.text, b.pin, b.shift, b.kind) for b in boxes],
                         [(0, "neg", "neg", None, None), (2, "home", "home", None, None),
                          (20, "in5", "in5", None, None)])
        pins = {"home": "TRUE", "neg": "FALSE", "in5": "FALSE"}
        # an inverted pin is shown as the drive sees it
        self.assertEqual(switches.read(boxes, pins.get), {0: False, 2: True, 20: True})
        self.assertEqual(switches.read(boxes, {}.get), {})
        # the whole object's pin: the standard's three switches, from the bits of its value
        boxes = switches.boxes(ECT60)
        self.assertEqual([(b.bit, b.kind, b.text) for b in boxes],
                         [(2, "home", "Home switch"), (0, "negative", "Negative limit switch"),
                          (1, "positive", "Positive limit switch")])
        self.assertEqual(switches.read(boxes, {"digital-inputs": "0x00100004"}.get),
                         {2: True, 0: False, 1: False})
        self.assertEqual(switches.boxes(dict(ECT60, **{"process-data": {}})), [])

    def test_bit_pins_beside_the_word_pin_are_followed(self):
        # the Lichuan CL3-E57H: 0x60FD's words swapped, the switches on bits 16 to 18,
        # named as bit pins beside the word pin (2026-12-01)
        e = {"object": "0x60FD:00", "bits": 32, "type": "UDINT", "pin": "digital-inputs",
             "split": [""] * 16 + ["neg-limit", "pos-limit", "home"], "invert": ["home"]}
        s = dict(ECT60, **{"process-data": {"inputs": [{"pdo": "0x1A00", "entries": [e]}]}})
        boxes = switches.boxes(s)
        self.assertEqual([(b.bit, b.text, b.pin, b.shift) for b in boxes],
                         [(16, "neg-limit", "digital-inputs", 16), (17, "pos-limit", "digital-inputs", 17),
                          (18, "home", "digital-inputs", 18)])
        # read from the word pin, so as the drive sees it, whatever the bit pin's invert
        self.assertEqual(switches.read(boxes, {"digital-inputs": "0x00050003"}.get),
                         {16: True, 17: False, 18: True})

    def test_needed_by_the_method(self):
        s = dict(ECT60)
        self.assertEqual(switches.needed(s), [])
        homing.apply(s, 0, {"method": 21, "fast": 3000})
        self.assertEqual(switches.needed(s), ["home"])
        homing.apply(s, 0, {"method": 35})
        self.assertEqual(switches.needed(s), [])

    def test_the_guide_names_the_bit_and_sends_to_the_manual(self):
        text = switches.guide(["home"])
        self.assertIn("0x60FD home switch bit 2", text)
        self.assertIn("manual", text)
        self.assertIn("negative limit switch bit 0", switches.guide(["negative"]))


class TestQuirks(unittest.TestCase):
    def test_old_input_keys_are_taken_without_them(self):
        q = quirks.parse({"name": "x", "match": {"vendor": "0x1", "product": "0x1"},
                          "homing": {"methods": [21], "input-bits": {"IN5": 20},
                                     "inputs": {"function": {}}}}, "x.yaml")
        self.assertNotIn("homing", q)        # retired with the other fact keys (2026-11-28)


if __name__ == "__main__":
    unittest.main()
