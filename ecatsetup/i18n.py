"""The window's languages.

English is the source: every text is written in English in the code, and
tr() gives it in the chosen language, or as it is when the language has no
entry for it. A language is a file ecatsetup/lang/<code>.yaml mapping the
English text (a %-format template) to its translation; the placeholders
must be the same (tests/test_i18n.py).

The languages:

- en: English, technical (the source);
- en-plain: English for someone new to EtherCAT: explaining instead of
  naming, a few basic terms (see lang/en-plain.yaml), the exact values
  still there; a text without an entry stays technical;
- sv: Swedish, technical; the English abbreviations and names stay (PDO,
  SDO, Sync Manager, DC, CSP, slave = slav);
- de: German, technical, Beckhoff's and CiA 402's German terms (not yet
  reviewed by a native speaker);
- fr, es, it: French, Spanish, Italian, technical, short (not yet reviewed
  by native speakers; the terms are listed at the top of each file).

Only the window: the report, the files written, the command line and the
documentation stay English. tr() gives English until the window takes the
language (use()), so the modules' texts are English on the command line and
in the window's language there; english() is English for a while (the
report). The language is `language:` in settings.yaml, or ECATSETUP_LANG;
the header's list changes it at once.
"""

import contextlib
import os
import threading

import yaml

from . import settings

# (code, the language list's short text, its tooltip): ISO 639-1 codes; the plain
# English has none of its own (BCP 47 would be a private use tag such as en-x-plain)
LANGUAGES = [("en", "EN", "English"), ("en-plain", "EN casual", ""),
             ("sv", "SV", "Svenska"), ("de", "DE", "Deutsch (ungeprüft)"),
             ("fr", "FR", "Français (non relu)"), ("es", "ES", "Español (sin revisar)"),
             ("it", "IT", "Italiano (non revisionato)")]
NAMES = {k: name or short for k, short, name in LANGUAGES}
DIR = os.path.join(os.path.dirname(__file__), "lang")

# English until the window takes its language with use()
_state = {"lang": "en", "table": {}}
_local = threading.local()      # english(): per thread (the report is made in a worker)


def setting():
    """The language asked for: ECATSETUP_LANG, else settings.yaml's
    `language:`, else English."""
    v = os.environ.get("ECATSETUP_LANG")
    if not v:
        try:
            v = settings.load().get("language")
        except Exception:
            v = None
    return v if v in NAMES else "en"


def catalog(lang):
    """{English: translation} of a language ({} for English or no file)."""
    if lang == "en":
        return {}
    path = os.path.join(DIR, lang + ".yaml")
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except OSError:
        return {}
    return {str(k): str(v) for k, v in data.items() if v is not None and str(v).strip()}


def use(lang=None):
    """Take a language for tr() (None: the setting)."""
    lang = lang if lang in NAMES else setting()
    _state["lang"] = lang
    _state["table"] = catalog(lang)
    return lang


def current():
    return _state["lang"]


@contextlib.contextmanager
def english():
    """English in this thread for a while (a text that leaves the window: the
    report); the window's own thread keeps its language."""
    before = getattr(_local, "english", False)
    _local.english = True
    try:
        yield
    finally:
        _local.english = before


def tr(text):
    """text in the current language (as it is when there is no entry)."""
    if not text or getattr(_local, "english", False):
        return text
    return _state["table"].get(text, text)


def casual_keeps(new, old):
    """tr(new), or in EN casual tr(old): a wording change for EN and the other languages
    that EN casual does not take (the user, 2026-12-17)."""
    return tr(old) if current() == "en-plain" else tr(new)


def N_(text):
    """A text marked for translation where it is defined (module data such as
    the Start page's tasks), translated with tr() where it is shown."""
    return text


def ntr(one, many, n):
    """The singular or plural template for n, translated (English, Swedish
    and German share the rule: one for 1, many otherwise)."""
    return tr(one if n == 1 else many)


def marked(paths):
    """The English texts marked in the source files paths: the literal
    arguments of tr(), ntr(), N_() and casual_keeps() (its new text and the
    old one EN casual keeps), in order, once each."""
    import ast
    out = []
    for path in paths:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in ("tr", "ntr", "N_", "casual_keeps"):
                n = 2 if node.func.id in ("ntr", "casual_keeps") else 1
                for a in node.args[:n]:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value not in out:
                        out.append(a.value)
    return out


def texts():
    """Every text the window's languages translate: those marked in the
    program's files, then the real-time rules' and the symptoms' prose (YAML)."""
    from . import explain, rtrules
    out = marked(sources())
    seen = set(out)
    for t in rtrules.prose_texts() + explain.prose_texts():
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def sources():
    """The program's files whose texts are translated: those that import tr()."""
    here = os.path.dirname(__file__)
    out = []
    for name in sorted(os.listdir(here)):
        if name.endswith(".py") and name != "i18n.py":
            with open(os.path.join(here, name), encoding="utf-8") as f:
                if "from .i18n import" in f.read():
                    out.append(os.path.join(here, name))
    return out
