"""Who drives the bus (busowner) and what each action needs.

Run with: python3 -m unittest discover -s tests
"""

import os
import sys
import types
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from ecatsetup import busowner as b  # noqa: E402


class TestOwner(unittest.TestCase):
    def test_what_runs_decides(self):
        bench = types.SimpleNamespace(running=True, watching=False)
        watch = types.SimpleNamespace(running=True, watching=True)
        ended = types.SimpleNamespace(running=False, watching=False)
        self.assertEqual(b.owner(), b.NONE)
        self.assertEqual(b.owner(master_pid=4711), b.MASTER)
        self.assertEqual(b.owner(master_pid=4711, linuxcnc=True), b.LINUXCNC)
        self.assertEqual(b.owner(bench, master_pid=4711), b.WORKBENCH)
        self.assertEqual(b.owner(watch, linuxcnc=True), b.WATCHING)
        # a run that has ended counts for nothing
        self.assertEqual(b.owner(ended, master_pid=4711), b.MASTER)

    def test_what_each_action_needs(self):
        self.assertIsNone(b.why_not("sdo", b.MASTER))
        self.assertIsNone(b.why_not("sdo", b.WORKBENCH))
        self.assertIn("needs a MainDevice", b.why_not("sdo", b.NONE))
        # through LinuxCNC's master too (the user, 2026-12-14)
        self.assertIsNone(b.why_not("sdo", b.WATCHING))
        self.assertIsNone(b.why_not("sdo", b.LINUXCNC))
        self.assertIsNone(b.why_not("workbench", b.MASTER))
        self.assertIn("stop LinuxCNC", b.why_not("workbench", b.LINUXCNC))
        self.assertIsNone(b.why_not("watch", b.LINUXCNC))
        self.assertIn("does not run", b.why_not("watch", b.MASTER))
        self.assertIsNone(b.why_not("read", b.LINUXCNC))
        self.assertIn("idle MainDevice", b.why_not("read", b.NONE))

    def test_every_state_has_words(self):
        for s in b.STATES:
            self.assertTrue(b.label(s).startswith("● "))
            self.assertIn(b.kind(s), ("grey", "green", "amber", "blue"))
            self.assertTrue(b.EXPLAIN[s])
        self.assertEqual(b.label(b.MASTER, "4 SubDevices read"), "● MainDevice (idle) · 4 SubDevices read")


if __name__ == "__main__":
    unittest.main()
