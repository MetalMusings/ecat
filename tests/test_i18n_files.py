"""The files EtherCAT Setup writes are English whatever the window's
language: every text marked for translation is replaced by a made-up
language, and the files must come out byte for byte the same.

Run with: python3 -m unittest discover -s tests
"""

import contextlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import test_integrate  # noqa: E402  (the environment: quirks, state, series, settings)
from test_integrate import Folder, cfg  # noqa: E402

from ecatsetup import config, i18n, integrate, tryconfig  # noqa: E402


class Made(dict):
    """A language with an entry for every text: the text in « »."""

    def get(self, key, default=None):
        return "«" + key + "»"


@contextlib.contextmanager
def made_up_language():
    before = dict(i18n._state)
    i18n._state.update(lang="xx", table=Made())
    try:
        yield
    finally:
        i18n._state.clear()
        i18n._state.update(before)


def files(d):
    out = {}
    for root, _dirs, names in os.walk(d):
        for n in names:
            p = os.path.join(root, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, d)] = f.read().replace(os.fsencode(d), b"<dir>")
    return out


class TestTheLanguageIsMadeUp(unittest.TestCase):
    def test_tr_changes_every_text(self):
        with made_up_language():
            self.assertEqual(i18n.tr("Read the bus"), "«Read the bus»")
        self.assertEqual(i18n.tr("Read the bus"), "Read the bus")


class TestIntegrate(Folder):
    def written(self, lang):
        d = tempfile.mkdtemp(dir=self.dir.name)
        for name in ("machine.ini", "machine.hal", "postgui.hal"):
            with open(os.path.join(self.dir.name, name)) as f, open(os.path.join(d, name), "w") as g:
                g.write(f.read())
        c = cfg()
        integrate.set_joint(c, 0, "x", 100.0)
        integrate.set_net(c, "x.drv-fault", ["joint.0.amp-fault-in"])
        with lang():
            p = integrate.plan(os.path.join(d, "machine.ini"), c)
            self.assertEqual(p.errors, [])
            integrate.apply(p)
        return files(d)

    def test_the_files_are_english(self):
        english = self.written(contextlib.nullcontext)
        self.assertIn("ecatsetup.hal", english)
        self.assertEqual(self.written(made_up_language), english)


class TestTryConfig(unittest.TestCase):
    def written(self, lang):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = os.path.join(tmp.name, "try")
        with lang():
            p = tryconfig.make(cfg(), d)
            self.assertEqual(p.errors, [])
            tryconfig.write(p)
        return files(d)

    def test_the_files_are_english(self):
        english = self.written(contextlib.nullcontext)
        self.assertTrue(english)
        self.assertEqual(self.written(made_up_language), english)


class TestConfig(unittest.TestCase):
    def test_the_yaml_is_english(self):
        c = cfg()
        english = config.dumps(c)
        with made_up_language():
            self.assertEqual(config.dumps(c), english)


if __name__ == "__main__":
    unittest.main()
