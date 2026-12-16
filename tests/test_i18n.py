"""The window's languages (trial): the catalogs against the texts marked in
the code, and the Start page in another language."""

import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from ecatsetup import i18n  # noqa: E402

PLACEHOLDER = re.compile(r"%[-#0 +]*\d*(?:\.\d+)?[sdifgxX%]")


def placeholders(text):
    return sorted(PLACEHOLDER.findall(text))


class TestCatalogs(unittest.TestCase):
    def setUp(self):
        self.marked = i18n.marked(i18n.sources())

    def test_texts_are_marked(self):
        self.assertIn("Read the bus", self.marked)
        self.assertIn("%d slaves read.", self.marked)
        self.assertIn("Bus trial in LinuxCNC", self.marked)      # a task (N_)

    def test_every_language_has_every_text(self):
        for lang in ("sv", "de", "en-plain"):
            table = i18n.catalog(lang)
            missing = [t for t in self.marked if t not in table]
            self.assertEqual(missing, [], "%s: texts without an entry" % lang)

    def test_the_list_texts(self):
        self.assertEqual([short for _k, short, _n in i18n.LANGUAGES], ["EN", "EN casual", "SV", "DE"])

    def test_no_entry_without_its_text(self):
        for lang, _s, _n in i18n.LANGUAGES:
            stale = [t for t in i18n.catalog(lang) if t not in self.marked]
            self.assertEqual(stale, [], "%s: entries for texts no longer in the code" % lang)

    def test_placeholders_are_the_same(self):
        for lang, _s, _n in i18n.LANGUAGES:
            for en, text in i18n.catalog(lang).items():
                self.assertEqual(placeholders(en), placeholders(text), "%s: %r" % (lang, en))

    def test_plain_explains(self):
        plain = i18n.catalog("en-plain")
        self.assertNotEqual(plain["Process data"], "Process data")      # said in words
        self.assertNotIn("PDO", plain["Data exchanged every cycle"] if "Data exchanged every cycle" in plain
                         else plain["Process data"])


class TestTr(unittest.TestCase):
    def tearDown(self):
        i18n.use("en")

    def test_english_is_the_text(self):
        i18n.use("en")
        self.assertEqual(i18n.tr("Read the bus"), "Read the bus")

    def test_swedish(self):
        i18n.use("sv")
        self.assertEqual(i18n.tr("Read the bus"), "Läs bussen")
        self.assertEqual(i18n.ntr("%d slave read.", "%d slaves read.", 1) % 1, "1 slav läst.")
        self.assertEqual(i18n.ntr("%d slave read.", "%d slaves read.", 3) % 3, "3 slavar lästa.")

    def test_a_text_without_entry_stays(self):
        i18n.use("en-plain")
        self.assertEqual(i18n.tr("Not a marked text"), "Not a marked text")
        with mock.patch.dict(i18n._state["table"], clear=True):     # a text without an entry
            self.assertEqual(i18n.tr("Read the bus"), "Read the bus")

    def test_setting(self):
        with mock.patch.dict(os.environ, {"ECATSETUP_LANG": "sv"}):
            self.assertEqual(i18n.setting(), "sv")
        with mock.patch.dict(os.environ, {"ECATSETUP_LANG": "xx"}):
            self.assertEqual(i18n.setting(), "en")


try:
    from test_gui import WindowBase, gui
except ImportError:         # no PyQt5
    WindowBase, gui = unittest.TestCase, None


@unittest.skipIf(gui is None, "PyQt5 is not installed")
class TestStartPage(WindowBase):
    def tearDown(self):
        i18n.use("en")

    def texts(self, w):
        return [x.text() for x in w.start_page.findChildren(gui.QLabel)] + \
            [x.text() for x in w.start_page.findChildren(gui.QPushButton)]

    def test_swedish_start_page(self):
        with mock.patch.dict(os.environ, {"ECATSETUP_LANG": "sv"}):
            w = self.window()
        texts = self.texts(w)
        self.assertIn("DRIFTSÄTTNING", texts)
        self.assertIn("Läs bussen", texts)
        self.assertIn("PROVA BUSSEN I LINUXCNC", texts)        # a task card's title
        self.assertNotIn("Read the bus", texts)
        # a card's help still finds its topic (the name stays English)
        card = next(c for c in w.start_page.findChildren(gui.Card) if c.name == "Bus trial in LinuxCNC")
        self.assertEqual(card.name, "Bus trial in LinuxCNC")

    def test_the_language_changes_at_once(self):
        w = self.window()
        w.tabs.setCurrentWidget(w.start_page)
        self.assertIn("Read the bus", self.texts(w))
        box = w.header.language
        self.assertEqual(box.text(), "EN ▾")
        w.set_language("de", save=False)
        self.assertEqual(box.text(), "DE ▾")
        self.assertTrue(w.header.language_actions["de"].isChecked())
        texts = self.texts(w)
        self.assertIn("INBETRIEBNAHME", texts)
        self.assertIn("Bus einlesen", texts)
        self.assertNotIn("Read the bus", texts)
        self.assertIs(w.tabs.widget(w.tabs.indexOf(w.start_page)), w.start_page)
        self.assertEqual(w.guide.back.text(), "◂ Zurück")
        # the Start page is still the one shown (it was made again)
        self.assertIs(gui.QStackedWidget.currentWidget(w.tabs), w.start_page)
        self.assertEqual(w.tabs.bar.currentIndex(), w.tabs.indexOf(w.start_page))
        w.set_language("en", save=False)
        self.assertIn("Read the bus", self.texts(w))
        self.assertEqual(w.guide.back.text(), "◂ Back")

    def test_english_start_page(self):
        w = self.window()
        self.assertIn("Read the bus", self.texts(w))


if __name__ == "__main__":
    unittest.main()
