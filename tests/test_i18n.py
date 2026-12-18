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

# %-templates of the code, {name}/{x.y:.1f} fields of the rules' prose
PLACEHOLDER = re.compile(r"%[-#0 +]*\d*(?:\.\d+)?[sdifgxX%]|\{[^{}]*\}")


def placeholders(text):
    return sorted(PLACEHOLDER.findall(text))


class TestCatalogs(unittest.TestCase):
    def setUp(self):
        self.marked = i18n.texts()

    def test_texts_are_marked(self):
        self.assertIn("Read the bus", self.marked)
        self.assertIn("%d SubDevices read.", self.marked)
        self.assertIn("Bus trial in LinuxCNC", self.marked)      # a task (N_)
        self.assertIn("Deep C-states on the real-time CPU", self.marked)     # a rule's title (YAML)
        # casual_keeps: both texts (0.36's debs lost "Add needed" without it)
        self.assertIn("Add needed", self.marked)
        self.assertIn("Add what is missing", self.marked)

    def test_every_language_has_every_text(self):
        for lang in ("sv", "de", "en-plain", "fr", "es", "it"):
            table = i18n.catalog(lang)
            missing = [t for t in self.marked if t not in table]
            self.assertEqual(missing, [], "%s: texts without an entry" % lang)

    def test_the_list_texts(self):
        self.assertEqual([short for _k, short, _n in i18n.LANGUAGES], ["EN", "EN casual", "SV", "DE", "FR", "ES", "IT"])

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


class TestFormatting(unittest.TestCase):
    def test_every_translation_formats_as_its_english(self):
        """A template the code fills with % must fill the same in every
        language ("99.99 % within" would raise in Python's %)."""
        conv = re.compile(r"%(?:\(\w+\))?[-#0 +]*\d*(?:\.\d+)?([sdifgxXr%])")

        def args(t):
            names = re.findall(r"%\((\w+)\)", t)
            if names:
                return {n: "x" for n in names}
            return tuple(1 if c in "dixX" else 1.5 if c in "fg" else "x" for c in conv.findall(t) if c != "%")
        for lang, _s, _n in i18n.LANGUAGES:
            for en, text in i18n.catalog(lang).items():
                if "%" not in en:
                    continue
                a = args(en)
                try:
                    en % a
                except (TypeError, ValueError, KeyError):
                    continue        # a text with a plain "%", not filled by the code
                try:
                    text % a
                except (TypeError, ValueError, KeyError) as e:
                    self.fail("%s: %r: %s" % (lang, text, e))


class TestTr(unittest.TestCase):
    def tearDown(self):
        i18n.use("en")

    def test_english_is_the_text(self):
        i18n.use("en")
        self.assertEqual(i18n.tr("Read the bus"), "Read the bus")

    def test_swedish(self):
        i18n.use("sv")
        self.assertEqual(i18n.tr("Read the bus"), "Läs bussen")
        self.assertEqual(i18n.ntr("%d SubDevice read.", "%d SubDevices read.", 1) % 1, "1 SubDevice läst.")
        self.assertEqual(i18n.ntr("%d SubDevice read.", "%d SubDevices read.", 3) % 3, "3 SubDevices lästa.")

    def test_a_text_without_entry_stays(self):
        i18n.use("en-plain")
        self.assertEqual(i18n.tr("Not a marked text"), "Not a marked text")
        with mock.patch.dict(i18n._state["table"], clear=True):     # a text without an entry
            self.assertEqual(i18n.tr("Read the bus"), "Read the bus")

    def test_english_until_the_window_takes_its_language(self):
        """The command line never calls use(): its texts stay English even
        with a language in the settings."""
        i18n._state.update(lang="en", table={})
        with mock.patch.dict(os.environ, {"ECATSETUP_LANG": "sv"}):
            self.assertEqual(i18n.tr("Read the bus"), "Read the bus")
            self.assertEqual(i18n.current(), "en")

    def test_english_for_a_while(self):
        i18n.use("sv")
        with i18n.english():
            self.assertEqual(i18n.tr("Read the bus"), "Read the bus")
        self.assertEqual(i18n.tr("Read the bus"), "Läs bussen")

    def test_english_only_in_its_thread(self):
        import threading
        i18n.use("sv")
        seen = []
        with i18n.english():
            t = threading.Thread(target=lambda: seen.append(i18n.tr("Read the bus")))
            t.start(); t.join()
        self.assertEqual(seen, ["Läs bussen"])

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
        box = w.header.language                     # the window was made again
        self.assertEqual(box.text(), "DE ▾")
        self.assertTrue(w.header.language_actions["de"].isChecked())
        texts = self.texts(w)
        self.assertIn("INBETRIEBNAHME", texts)
        self.assertIn("Bus einlesen", texts)
        self.assertNotIn("Read the bus", texts)
        self.assertEqual(w.guide.back.text(), "◂ Zurück")
        # the Start page is still the one shown (it was made again)
        self.assertIs(gui.QStackedWidget.currentWidget(w.tabs), w.start_page)
        self.assertEqual(w.tabs.bar.currentIndex(), w.tabs.indexOf(w.start_page))
        w.set_language("en", save=False)
        self.assertIn("Read the bus", self.texts(w))
        self.assertEqual(w.guide.back.text(), "◂ Back")

    def test_no_window_of_its_own_while_the_window_is_made_again(self):
        # a widget shown before it has a parent is a window of its own: a language
        # change flashed empty windows (the advanced view's boxes)
        w = self.window()
        w.show()
        w.set_expert(True, save=False)
        shown = []

        from PyQt5.QtCore import QObject

        class Spy(QObject):
            def eventFilter(self, obj, ev):
                if ev.type() == gui.QEvent.Show and isinstance(obj, gui.QWidget) and obj.isWindow() \
                        and obj is not w and not isinstance(obj, (gui.QMenu, gui.QDialog)) \
                        and obj.windowType() not in (gui.Qt.ToolTip, gui.Qt.Popup):
                    shown.append(type(obj).__name__)
                return False
        spy = Spy()
        gui.QApplication.instance().installEventFilter(spy)
        try:
            w.set_language("sv", save=False)
        finally:
            gui.QApplication.instance().removeEventFilter(spy)
            w.set_language("en", save=False)
        self.assertEqual(shown, [])

    def test_the_whole_window_changes_on_the_page_shown(self):
        # every page is made again in the language; the tab, the Bus tab's mode
        # and the chosen slave stay
        w = self.window()
        w.select_slave(1)
        w.show_tab(w.trouble_page)          # Bus, Diagnose
        old_bus, old_hal = w.bus_page, w.hal_page
        w.set_language("sv", save=False)
        self.assertIsNot(w.bus_page, old_bus)
        self.assertIsNot(w.hal_page, old_hal)
        self.assertIs(gui.QStackedWidget.currentWidget(w.tabs), w.bus_page)
        self.assertEqual(w.bus_page.mode, "diagnose")
        self.assertIs(w.tabs.currentWidget(), w.trouble_page)
        self.assertEqual(w.current, 1)
        w.bus_page.set_mode("configure")
        self.assertEqual(w.slave_page.title.text(), "SubDevice 1 · MetalMusings EaserCAT 7000")
        self.assertEqual(w.a_read.text(), "Läs bussen")             # the menu
        self.assertEqual(w.tabs.bar.tabText(w.tabs.indexOf(w.hal_page)), "LinuxCNC")
        # one shortcut per key: the old menu's actions are gone from the window
        keys = [a.shortcut().toString() for a in w.actions() if not a.shortcut().isEmpty()]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertIn("Språk: Svenska", w.statusBar().currentMessage())

    def test_a_language_chosen_while_the_bus_is_in_use_waits(self):
        w = self.window()
        w.select_slave(1)
        page = w.bus_page
        w.test = mock.Mock(watching=False)
        w.set_language("de", save=False)
        self.assertIs(w.bus_page, page)                         # nothing made again yet
        self.assertEqual(i18n.current(), "en")
        self.assertEqual(w.statusBar().currentMessage(),
                         "The language changes when the workbench ends.")
        self.assertEqual(w.header.language.text(), "DE ▾")      # the choice is shown
        w.check_news()                                          # still in use
        self.assertIs(w.bus_page, page)
        w.test = None
        w.check_news()                                          # its end: taken now
        self.assertIsNot(w.bus_page, page)
        self.assertEqual(i18n.current(), "de")
        self.assertEqual(w.current, 1)
        self.assertEqual(w.slave_page.title.text(), "SubDevice 1 · MetalMusings EaserCAT 7000")
        self.assertEqual(w.a_read.text(), "Bus einlesen")

    def test_the_help_section_and_the_guide_stay(self):
        w = self.window()
        w.open_guide("bus")
        w.show_help("tab:hal")
        section = w.help_page.current
        w.set_language("de", save=False)
        self.assertIs(w.tabs.currentWidget(), w.help_page)
        self.assertEqual(w.help_page.current, section)
        self.assertEqual(w.guide.key, "bus")
        self.assertFalse(w.guide.isHidden())
        w.help_back()                       # Back still goes to the page F1 came from
        self.assertIs(gui.QStackedWidget.currentWidget(w.tabs), w.bus_page)

    def test_english_start_page(self):
        w = self.window()
        self.assertIn("Read the bus", self.texts(w))


if __name__ == "__main__":
    unittest.main()
