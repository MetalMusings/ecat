"""The terms: slave and master (the default) or ETG's SubDevice and MainDevice
(i18n.TERMS): the window's texts, the texts that leave it, the pins and the
INI file's lines."""

import os
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from ecatsetup import config, halpins, i18n, iniconfig, pindocs  # noqa: E402

from test_i18n import placeholders  # noqa: E402

LANGS = ("en", "sv", "de", "fr", "es", "it")

# technical names keep their words: ec_master, x.slave-online, master.dc,
# yaml keys of the old format, ETG's own section and package names, the
# kernel master's MASTER0_DEVICE
KEEP = re.compile(r"""
    [\w.-]*[-._/<]\b(?:slaves?|masters?)\b[\w.-]*
  | \b(?:slaves?|masters?)(?=[-_]|\.[\w%{])[\w.%{}-]*
  | \w*_(?:slaves?|masters?)\w* | \b(?:slaves?|masters?)_\w*
  | \b(?:uspace|ethercat)\ slaves\b
  | \bS?LAVES?\b|\bMASTERS?\b|\bMASTER\d\w*
  | \{[^{}]*\}
""", re.X)
# the old words, per language
OLD = {"en": r"\b(slaves?|masters?)\b", "sv": r"\b(slav\w*|master\w*)\b",
       "de": r"\b(\w*[Ss]lave\w*|\w*[Mm]aster\w*)\b",
       "fr": r"\b(esclave\w*|maîtres?|masters?|slaves?)\b",
       "es": r"\b(esclav\w*|maestr\w*|masters?|slaves?)\b", "it": r"\b(slaves?|masters?)\b"}


def old_words(text, lang):
    return re.findall(OLD[lang], KEEP.sub(" ", text), re.I)


def outside_texts():
    """The texts that leave the window (T_): marked in the code, the pin docs
    (T_ where shown) and the command line's description."""
    here = os.path.join(os.path.dirname(__file__), "..", "ecatsetup")
    paths = [os.path.join(here, n) for n in sorted(os.listdir(here)) if n.endswith(".py")]
    out = i18n.plain(paths) + [text for _rx, _key, text in pindocs.PATTERNS]
    with open(os.path.join(here, "__main__.py"), encoding="utf-8") as f:
        out.append(f.read().split('"""')[1].split("\n")[0])
    return out


class TestCatalogs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.window = i18n.texts()
        cls.outside = outside_texts()

    def test_every_text_with_the_old_words_has_etg_terms(self):
        etg = i18n.catalog("en", "etg")
        for t in self.window + self.outside:
            if old_words(t, "en"):
                self.assertIn(t, etg, "no text with ETG's terms for %r" % t)

    def test_the_etg_texts_have_no_old_words(self):
        for lang in LANGS:
            table, etg = (i18n.catalog(lang) if lang != "en" else {}), i18n.catalog(lang, "etg")
            for t in self.window + (self.outside if lang == "en" else []):
                shown = etg.get(t, table.get(t, t))
                self.assertEqual(old_words(shown, lang), [], "%s: %r" % (lang, shown))

    def test_no_entry_without_its_text(self):
        known = set(self.window) | set(self.outside)
        for lang in LANGS:
            stale = [t for t in i18n.catalog(lang, "etg") if t not in known]
            self.assertEqual(stale, [], "%s: ETG entries for texts no longer in the code" % lang)

    def test_placeholders_are_the_same(self):
        for lang in LANGS:
            for en, text in i18n.catalog(lang, "etg").items():
                self.assertEqual(placeholders(en), placeholders(text), "%s: %r" % (lang, en))

    def test_the_outside_texts_are_english_only(self):
        # T_ texts are not the window's: no language has them
        only = [t for t in self.outside if t not in self.window]
        self.assertTrue(only)
        for lang in ("sv", "de"):
            table = i18n.catalog(lang)
            self.assertEqual([t for t in only if t in table], [])


class TestTr(unittest.TestCase):
    def tearDown(self):
        i18n.use_terms("master")
        i18n.use("en")

    def test_slave_and_master_until_taken(self):
        self.assertEqual(i18n.terms(), "master")
        self.assertEqual(i18n.tr("%d slaves read."), "%d slaves read.")
        self.assertEqual(i18n.T_("Read %d slaves from the bus"), "Read %d slaves from the bus")

    def test_etg_in_english_and_swedish(self):
        i18n.use_terms("etg")
        self.assertTrue(i18n.etg())
        self.assertEqual(i18n.tr("%d slaves read."), "%d SubDevices read.")
        self.assertEqual(i18n.T_("Read %d slaves from the bus"), "Read %d SubDevices from the bus")
        self.assertEqual(i18n.tr("Read the bus"), "Read the bus")         # no old words: as it is
        i18n.use("sv")
        self.assertIn("SubDevice", i18n.tr("%d slaves read."))
        self.assertEqual(i18n.tr("Read the bus"), "Läs bussen")
        # the report stays English, with ETG's terms
        with i18n.english():
            self.assertEqual(i18n.tr("%d slaves read."), "%d SubDevices read.")
        # and back
        i18n.use_terms("master")
        self.assertNotIn("SubDevice", i18n.tr("%d slaves read."))

    def test_en_casual_keeps_its_words(self):
        i18n.use_terms("etg")
        i18n.use("en-plain")
        self.assertEqual(i18n.tr("%d slaves read."), i18n.catalog("en-plain")["%d slaves read."])

    def test_setting(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "settings.yaml")
            with mock.patch.dict(os.environ, {"ECATSETUP_SETTINGS": path}):
                os.environ.pop("ECATSETUP_TERMS", None)
                self.assertEqual(i18n.terms_setting(), "master")
                with open(path, "w") as f:
                    f.write("terms: etg\n")
                self.assertEqual(i18n.terms_setting(), "etg")
                with open(path, "w") as f:
                    f.write("terms: nonsense\n")
                self.assertEqual(i18n.terms_setting(), "master")
                with mock.patch.dict(os.environ, {"ECATSETUP_TERMS": "etg"}):
                    self.assertEqual(i18n.terms_setting(), "etg")
                    self.assertEqual(i18n.use_terms(), "etg")
                    self.assertTrue(i18n.etg())


class TestPins(unittest.TestCase):
    CFG = {"ecat": 1, "master": {"interface": "eth0"},
           "slaves": [{"position": 0, "name": "io", "profile": "generic"}],
           "linuxcnc": {"nets": [{"signal": "s", "pins": ["io.slave-oper", "io.subdevice-online", "x.y"]}],
                        "params": [{"pin": "ecat.slaves-responding", "value": 1}],
                        "old-pins": [{"old": "lcec.0.io.slave-oper", "new": "io.subdevice-oper"}]}}

    def tearDown(self):
        i18n.use_terms("master")

    def test_named(self):
        self.assertEqual(halpins.named("io.subdevice-online"), "io.slave-online")
        self.assertEqual(halpins.named("io.slave-online"), "io.slave-online")
        self.assertEqual(halpins.named("ecat.0.subdevices-responding"), "ecat.0.slaves-responding")
        self.assertEqual(halpins.named("io.slave-online", etg=True), "io.subdevice-online")
        self.assertEqual(halpins.named("slaves-responding", etg=True), "subdevices-responding")
        self.assertEqual(halpins.named("io.din-0", etg=True), "io.din-0")
        self.assertEqual(halpins.named("io.slave-onlinex", etg=True), "io.slave-onlinex")
        self.assertEqual(halpins.other_name("io.slave-oper"), "io.subdevice-oper")
        self.assertIsNone(halpins.other_name("io.din-0"))

    def test_the_pin_list_follows_the_terms(self):
        pins = halpins.pins(self.CFG)
        self.assertIn("io.slave-online", pins)
        self.assertNotIn("io.subdevice-online", pins)
        self.assertIn("io.subdevice-online", halpins.pins(self.CFG, both=True))
        i18n.use_terms("etg")
        pins = halpins.pins(self.CFG)
        self.assertIn("io.subdevice-online", pins)
        self.assertIn("ecat.subdevices-responding", pins)
        self.assertNotIn("io.slave-online", pins)
        self.assertIn("io.slave-online", halpins.pins(self.CFG, both=True))

    def test_a_loaded_configuration_gets_the_names_in_use(self):
        import copy
        c = config.renamed_pins(copy.deepcopy(self.CFG))
        self.assertEqual(c["linuxcnc"]["nets"][0]["pins"], ["io.slave-oper", "io.slave-online", "x.y"])
        self.assertEqual(c["linuxcnc"]["old-pins"][0]["new"], "io.slave-oper")
        i18n.use_terms("etg")
        c = config.renamed_pins(c)
        self.assertEqual(c["linuxcnc"]["nets"][0]["pins"], ["io.subdevice-oper", "io.subdevice-online", "x.y"])
        self.assertEqual(c["linuxcnc"]["params"][0]["pin"], "ecat.subdevices-responding")
        self.assertEqual(c["linuxcnc"]["old-pins"][0], {"old": "lcec.0.io.slave-oper", "new": "io.subdevice-oper"})

    def test_the_workbench_reads_either_name(self):
        from ecatsetup import testmode
        text = "ecat bit OUT TRUE io.subdevice-online\necat bit OUT TRUE io.slave-oper\n"
        self.assertEqual(sorted(testmode.parse_pins(text)), ["io.slave-online", "io.slave-oper"])
        i18n.use_terms("etg")
        self.assertEqual(sorted(testmode.parse_pins(text)), ["io.subdevice-online", "io.subdevice-oper"])


class TestIniLines(unittest.TestCase):
    CFG = {"ecat": 1, "master": {"interface": "enp2s0"},
           "slaves": [{"position": 0, "name": "a", "device": "X", "profile": "generic"}]}

    def tearDown(self):
        i18n.use_terms("master")

    def test_written_with_the_terms_in_use(self):
        text = "\n".join(iniconfig.lines(self.CFG))
        self.assertIn("\nMASTER = interface=enp2s0\n", text)
        self.assertIn("\n# slave 0: X\nSLAVE = 0 a ", text)
        i18n.use_terms("etg")
        etg = "\n".join(iniconfig.lines(self.CFG))
        self.assertIn("\nMAINDEVICE = interface=enp2s0\n", etg)
        self.assertIn("\n# SubDevice 0: X\nSUBDEVICE = 0 a ", etg)
        self.assertNotIn("SLAVE =", etg)
        # either is read, whatever the terms
        for t in (text, etg):
            for choice in ("master", "etg"):
                i18n.use_terms(choice)
                self.assertEqual(iniconfig.parse("[ETHERCAT]\n" + t), self.CFG)
                self.assertTrue(iniconfig.has_config("[ETHERCAT]\n" + t))

    def test_an_old_line_among_new_ones(self):
        self.assertEqual(iniconfig.parse("[ETHERCAT]\nFORMAT = 1\nMAINDEVICE = interface=enp2s0\n"
                                         "SLAVE = 0 a device=X profile=generic\n"), self.CFG)


if __name__ == "__main__":
    unittest.main()


try:
    from test_gui import WindowBase, gui
except ImportError:         # no PyQt5
    WindowBase, gui = unittest.TestCase, None


@unittest.skipIf(gui is None, "PyQt5 is not installed")
class TestWindow(WindowBase):
    def tearDown(self):
        i18n.use_terms("master")
        i18n.use("en")
        super().tearDown()

    def test_the_terms_change_at_once(self):
        w = self.window()
        w.select_slave(1)
        self.assertEqual(w.slave_page.title.text(), "Slave 1 · MetalMusings EaserCAT 7000")
        self.assertTrue(w.a_terms["master"].isChecked())
        w.set_terms("etg", save=False)
        self.assertTrue(i18n.etg())
        self.assertEqual(w.current, 1)                          # the window made again, same slave
        self.assertEqual(w.slave_page.title.text(), "SubDevice 1 · MetalMusings EaserCAT 7000")
        self.assertTrue(w.a_terms["etg"].isChecked())
        self.assertEqual(w.header.language.text(), "EN ▾")
        w.set_language("sv", save=False)                         # a language keeps the terms
        self.assertTrue(w.slave_page.title.text().startswith("SubDevice 1"))
        w.set_terms("master", save=False)
        self.assertTrue(w.slave_page.title.text().startswith("Slav 1"), w.slave_page.title.text())

    def test_saved_and_waiting_for_the_workbench(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "settings.yaml")
            with mock.patch.dict(os.environ, {"ECATSETUP_SETTINGS": path}):
                w = self.window()
                page = w.bus_page
                w.test = mock.Mock(watching=False)
                w.set_terms("etg")
                with open(path) as f:
                    self.assertIn("terms: etg", f.read())
                self.assertIs(w.bus_page, page)                 # nothing made again yet
                self.assertFalse(i18n.etg())
                self.assertEqual(w.statusBar().currentMessage(), "The terms change when the workbench ends.")
                w.test = None
                w.check_news()
                self.assertTrue(i18n.etg())
                self.assertIsNot(w.bus_page, page)

    def test_the_configurations_pins_follow(self):
        w = self.window()
        s = w.session
        s.cfg.setdefault("linuxcnc", {})["nets"] = [{"signal": "s", "pins": ["io.slave-oper", "x.y"]}]
        w.set_terms("etg", save=False)
        self.assertEqual(w.session.cfg["linuxcnc"]["nets"][0]["pins"], ["io.subdevice-oper", "x.y"])
