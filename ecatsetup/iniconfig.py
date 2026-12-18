"""The ecat configuration in the INI file's [ETHERCAT] section (experiment,
branch ini-config).

The section holds the same configuration as ethercat.yaml, one line per
slave, PDO, entry, setting ..., so that the INI file is the one place it
lives: the component reads it at loadrt (`loadrt ecat config=$(INI_FILE_NAME)`),
EtherCAT Setup writes it, and a line changed by hand applies.

    [ETHERCAT]
    FORMAT = 1
    MASTER = interface=enp2s0 transport=xdp-native
    SLAVE = 0 drive-0 profile=cia402 cia402={mode: csp} \\
        identity={vendor: '0x00000A88', product: '0x0A880002'}
    PDO = drive-0 out 0x1600 sm=2
    ENTRY = drive-0 0x1600 0x6040:00 16 UINT use=profile
    SETTING = drive-0 0x2000:00 type=UINT value=4000
    JOINT = 0 drive-0

A line is KIND = positional fields, then key=value; a value is YAML (a
number, a word, 'a quoted text', {a: map} or [a, list]). The lines are
turned into the YAML text of the same configuration, which is then read as
ethercat.yaml is: component/ecat_config.c does the same, line for line
(ini_to_yaml); keep the two in step (tests/test_iniconfig.py compares them).
"""

import os
import re

import yaml

from . import i18n
from .i18n import T_

SECTION = "ETHERCAT"
FORMAT = 1

# KIND: positional fields; the first are required. A field marked "=" is a
# number (written as it is), the others are texts (quoted in the YAML).
KINDS = {
    "FORMAT": ["=ecat"],
    "MASTER": [],
    "SLAVE": ["=position", "name"],
    "PDO": ["slave", "dir", "pdo"],
    "ENTRY": ["slave", "pdo", "object", "=bits", "type"],
    "SETTING": ["slave", "object"],
    "INIT_CMD": ["slave"],
    "ENCODER": ["slave"],
    "SERIAL": ["slave"],
    "JOINT": ["=joint", "slave"],
    "NET": ["signal"],          # then the pins
    "PARAM": ["pin", "=value"],
    "OLD_PIN": ["old", "new"],
    "LINUXCNC": [],
}
# Lines with ETG's terms: written so when the window has ETG's terms
# (i18n.etg()), read always (component/ecat_iniconfig.c renamed_kinds: keep
# in step; there they also give the component's pins and messages ETG's terms)
ALIASES = {"MAINDEVICE": "MASTER", "SUBDEVICE": "SLAVE"}
NEW_NAMES = {v: k for k, v in ALIASES.items()}
REQUIRED = {"FORMAT": 1, "SLAVE": 2, "PDO": 3, "ENTRY": 3, "SETTING": 1, "INIT_CMD": 1,
            "ENCODER": 1, "SERIAL": 1, "JOINT": 2, "NET": 1, "PARAM": 2, "OLD_PIN": 1}
# a slave's lists with lines of their own: KIND -> key
SLAVE_LISTS = {"SETTING": "settings", "INIT_CMD": "init-cmds", "ENCODER": "encoders",
               "SERIAL": "serial"}
LINUXCNC_LISTS = {"JOINT": "joints", "NET": "nets", "PARAM": "params", "OLD_PIN": "old-pins"}
DIRS = {"out": "outputs", "in": "inputs"}
# keys of the old format ([ETHERCAT]CONFIG = ethercat.yaml), not configuration lines
OTHER_KEYS = {"CONFIG"}

KEY_RE = re.compile(r"[a-z0-9][a-z0-9_-]*$")
WRAP = 100          # a written line is broken (" \") before this many characters


class IniConfigError(ValueError):
    pass


# reading

def section_lines(text):
    """[(line number, KEY, value)] of the first [ETHERCAT] section and every
    later one (LinuxCNC merges them), continuation lines (ending in a
    backslash) joined as LinuxCNC joins them; comments left out."""
    out = []
    section = None
    pending, start = None, 0
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if pending is not None:
            joined = pending + line
            if joined.endswith("\\"):
                pending = joined[:-1]
                continue
            line, pending = joined, None
            n = start
        elif line.endswith("\\"):
            s = line.lstrip()
            if section == SECTION and s and s[0] not in "#;[":
                pending, start = line[:-1], n
                continue
        s = line.strip()
        if not s or s[0] in "#;":
            continue
        if s.startswith("["):
            section = s[1:s.index("]")].strip() if "]" in s else None
            continue
        if section != SECTION or "=" not in s:
            continue
        key, _, value = s.partition("=")
        out.append((n, key.strip(), value.strip()))
    if pending is not None:
        raise IniConfigError("line %d: the last line ends in a continuation (\\)" % start)
    return out


def has_config(text):
    """Whether the INI text's [ETHERCAT] holds the configuration itself."""
    return any(ALIASES.get(k, k) in KINDS for _, k, _ in section_lines(text))


def tokens(value, n=0):
    """The value split at blanks outside quotes and brackets."""
    out, cur, depth, quote = [], "", 0, None
    i = 0
    while i < len(value):
        ch = value[i]
        if quote:
            cur += ch
            if ch == quote:
                if quote == "'" and value[i + 1:i + 2] == "'":
                    cur += "'"
                    i += 1
                else:
                    quote = None
            elif ch == "\\" and quote == '"' and i + 1 < len(value):
                cur += value[i + 1]
                i += 1
        elif ch in "'\"":
            quote = ch
            cur += ch
        elif ch in "{[":
            depth += 1
            cur += ch
        elif ch in "}]":
            depth -= 1
            if depth < 0:
                raise IniConfigError("line %d: '%s' without its opening bracket" % (n, ch))
            cur += ch
        elif ch in " \t" and depth == 0:
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    if quote:
        raise IniConfigError("line %d: a quote (%s) is not closed" % (n, quote))
    if depth:
        raise IniConfigError("line %d: a bracket is not closed" % n)
    if cur:
        out.append(cur)
    return out


def _quote(text):
    """A positional text as a YAML scalar: as it is when already quoted."""
    if text[:1] in "'\"":
        return text
    return "'" + text.replace("'", "''") + "'"


def _split(kind, n, value):
    """(positional fields {name: YAML text}, [(key, YAML text)], extra positionals)."""
    fields = KINDS[kind]
    pos, kv, extra = {}, [], []
    for t in tokens(value, n):
        m = re.match(r"([^'\"{}\[\]=]+)=(.*)$", t)
        if m:
            key = m.group(1)
            if not KEY_RE.match(key):
                raise IniConfigError("line %d: %r is not a key" % (n, key))
            if key in [f.lstrip("=") for f in fields] or key in [k for k, _ in kv]:
                raise IniConfigError("line %d: %s given twice" % (n, key))
            kv.append((key, m.group(2)))
        elif kv:
            raise IniConfigError("line %d: %r after key=value: the positional fields come first"
                                 % (n, t))
        elif len(pos) < len(fields):
            f = fields[len(pos)]
            pos[f.lstrip("=")] = t if f.startswith("=") else _quote(t)
        else:
            extra.append(_quote(t))
    if len(pos) < REQUIRED.get(kind, 0):
        raise IniConfigError("line %d: %s needs %s" % (
            n, kind, " ".join(f.lstrip("=").upper() for f in fields[:REQUIRED[kind]])))
    if extra and kind != "NET":
        raise IniConfigError("line %d: %s has %d fields before key=value, not %d"
                             % (n, kind, len(fields) + len(extra), len(fields)))
    return pos, kv, extra


def _unquote(y):
    return yaml.safe_load(y) if y[:1] in "'\"" else y


class _Out:
    def __init__(self):
        self.lines, self.where = [], []

    def add(self, text, n):
        self.lines.append(text)
        self.where.append(n)

    def mapping(self, indent, items, n, dash=False):
        """Block mapping lines; the first with "- " when dash."""
        for i, (k, v) in enumerate(items):
            lead = (" " * indent + "- ") if dash and i == 0 else " " * (indent + (2 if dash else 0))
            self.add("%s%s: %s" % (lead, k, v), n)


def to_yaml(lines):
    """The YAML text of the section's lines [(n, KEY, value)], and for each
    of its lines the INI line it comes from. Raises IniConfigError."""
    fmt, master = None, []
    slaves, by_name = [], {}
    lcnc = {k: [] for k in LINUXCNC_LISTS.values()}
    lcnc_kv = []
    for n, key, value in lines:
        if key in OTHER_KEYS:
            continue
        key = ALIASES.get(key, key)
        if key not in KINDS:
            raise IniConfigError("line %d: %s is not a key of [%s] (%s)" % (
                n, key, SECTION, ", ".join(KINDS)))
        pos, kv, extra = _split(key, n, value)
        if key == "FORMAT":
            if fmt is not None:
                raise IniConfigError("line %d: FORMAT given twice" % n)
            fmt = (n, pos["ecat"])
        elif key == "MASTER":
            master += [(k, v, n) for k, v in kv]
        elif key == "SLAVE":
            name = _unquote(pos["name"])
            if name in by_name:
                raise IniConfigError(T_("line %d: a slave named %s is on line %d already")
                                     % (n, name, by_name[name]["n"]))
            s = {"n": n, "items": [("position", pos["position"]), ("name", pos["name"])] + kv,
                 "pdos": {"outputs": [], "inputs": []}, "lists": {k: [] for k in SLAVE_LISTS.values()}}
            slaves.append(s)
            by_name[name] = s
        elif key in LINUXCNC_LISTS:
            items = list(pos.items())
            if key == "NET":
                items.append(("pins", "[" + ", ".join(extra) + "]"))
            lcnc[LINUXCNC_LISTS[key]].append((n, items + kv))
        elif key == "LINUXCNC":
            lcnc_kv += [(k, v, n) for k, v in kv]
        else:
            name = _unquote(pos["slave"])
            s = by_name.get(name)
            if s is None:
                raise IniConfigError("line %d: no SLAVE line before it names %s" % (n, name))
            if key == "PDO":
                d = _unquote(pos["dir"])
                if d not in DIRS:
                    raise IniConfigError("line %d: the direction is out or in, not %s" % (n, d))
                pdo = _unquote(pos["pdo"])
                if any(_unquote(p["pdo"]) == pdo for ps in s["pdos"].values() for p in ps):
                    raise IniConfigError("line %d: PDO %s of %s is given twice" % (n, pdo, name))
                s["pdos"][DIRS[d]].append({"n": n, "pdo": pdo,
                                           "items": [("pdo", pos["pdo"])] + kv, "entries": []})
            elif key == "ENTRY":
                pdo = _unquote(pos["pdo"])
                p = [p for ps in s["pdos"].values() for p in ps if _unquote(p["pdo"]) == pdo]
                if not p:
                    raise IniConfigError("line %d: no PDO line before it gives PDO %s of %s"
                                         % (n, pdo, name))
                items = [(f, pos[f]) for f in ("object", "bits", "type") if f in pos]
                p[0]["entries"].append((n, items + kv))
            else:
                items = [(f, pos[f]) for f in KINDS[key][1:] if f in pos]
                s["lists"][SLAVE_LISTS[key]].append((n, items + kv))

    out = _Out()
    out.add("ecat: %s" % (fmt[1] if fmt else FORMAT), fmt[0] if fmt else 0)
    if master:
        out.add("master:", master[0][2])
        for k, v, n in master:
            out.add("  %s: %s" % (k, v), n)
    out.add("slaves:" if slaves else "slaves: []", slaves[0]["n"] if slaves else 0)
    for s in slaves:
        out.mapping(0, s["items"], s["n"], dash=True)
        if s["pdos"]["outputs"] or s["pdos"]["inputs"]:
            out.add("  process-data:", s["n"])
            for d in ("outputs", "inputs"):
                if not s["pdos"][d]:
                    continue
                out.add("    %s:" % d, s["pdos"][d][0]["n"])
                for p in s["pdos"][d]:
                    out.mapping(4, p["items"], p["n"], dash=True)
                    out.add("      entries:" if p["entries"] else "      entries: []", p["n"])
                    for n, items in p["entries"]:
                        out.mapping(6, items, n, dash=True)
        for key, items_list in s["lists"].items():
            if items_list:
                out.add("  %s:" % key, items_list[0][0])
                for n, items in items_list:
                    out.mapping(2, items, n, dash=True)
    if any(lcnc.values()) or lcnc_kv:
        first = min([v[0][0] for v in lcnc.values() if v] + [n for _, _, n in lcnc_kv])
        out.add("linuxcnc:", first)
        for key, items_list in lcnc.items():
            if items_list:
                out.add("  %s:" % key, items_list[0][0])
                for n, items in items_list:
                    out.mapping(2, items, n, dash=True)
        for k, v, n in lcnc_kv:
            out.add("  %s: %s" % (k, v), n)
    return "\n".join(out.lines) + "\n", out.where


def parse(text, name="the INI file"):
    """The configuration in the INI text's [ETHERCAT] section, or None when
    the section holds none. Raises IniConfigError."""
    lines = section_lines(text)
    if not any(ALIASES.get(k, k) in KINDS for _, k, _ in lines):
        return None
    y, where = to_yaml(lines)
    try:
        cfg = yaml.safe_load(y)
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        n = where[min(mark.line, len(where) - 1)] if mark is not None else 0
        raise IniConfigError("%s, [%s] line %d: %s" % (name, SECTION, n, getattr(e, "problem", e)))
    return cfg


def load(path):
    with open(path) as f:
        cfg = parse(f.read(), path)
    if cfg is None:
        raise IniConfigError("%s has no ecat configuration in [%s]" % (path, SECTION))
    return cfg


# writing

def _value(v):
    """A value as YAML on one line, quoted where a blank would split it."""
    text = yaml.safe_dump(v, default_flow_style=True, width=1 << 30, sort_keys=False,
                          allow_unicode=True).strip()
    if text.endswith("\n..."):
        text = text[:-4].strip()
    elif text.endswith("..."):
        text = text[:-3].strip()
    if isinstance(v, str) and (re.search(r"\s", text) and text[:1] not in "'\""):
        text = "'" + v.replace("'", "''") + "'"
    return text


class _Raw(str):
    """A positional field written as it is (YAML already)."""


def _positional(v):
    """A positional field: a text as it is, when reading gives it back."""
    if isinstance(v, _Raw):
        return str(v)
    text = str(v)
    if not text or re.search(r"[\s'\"{}\[\]=]", text):
        return "'" + text.replace("'", "''") + "'"
    return text


def _line(kind, fields, kv):
    words = [_positional(x) for x in fields] + ["%s=%s" % (k, _value(v)) for k, v in kv]
    out, cur = [], "%s = " % kind
    for w in words:
        if len(cur) + len(w) + 1 > WRAP and cur.strip() and not cur.endswith("= "):
            out.append(cur.rstrip() + " \\")
            cur = "    "
        cur += w + " "
    out.append(cur.rstrip())
    return out


def _rest(d, skip):
    return [(k, v) for k, v in d.items() if k not in skip]


def lines(cfg):
    """The section's lines (no [ETHERCAT] header) for a configuration."""
    out = ["# The EtherCAT bus: read by the ecat component when ecatsetup-load.hal loads it.",
           "# Written by EtherCAT Setup; a line changed by hand applies.",
           "FORMAT = %s" % cfg.get("ecat", FORMAT)]
    if cfg.get("master"):
        out += _line(line_kind("MASTER"), [], list(cfg["master"].items()))
    for s in cfg.get("slaves") or []:
        name = s.get("name")
        out.append("")
        out.append(T_("# slave %s%s") % (s.get("position"), (": " + s["device"]) if s.get("device") else ""))
        out += _line(line_kind("SLAVE"), [s.get("position"), name],
                     [(k, v) for k, v in s.items()
                      if k not in ("position", "name", "process-data") and
                      not (k in SLAVE_LISTS.values() and isinstance(v, list))])
        for short, d in DIRS.items():
            for p in (s.get("process-data") or {}).get(d) or []:
                out += _line("PDO", [name, short, p.get("pdo")], _rest(p, ("pdo", "entries")))
                for e in p.get("entries") or []:
                    fields = [name, p.get("pdo"), e.get("object")]
                    skip = ["object"]
                    if "bits" in e:
                        fields.append(e["bits"])
                        skip.append("bits")
                        if "type" in e:
                            fields.append(e["type"])
                            skip.append("type")
                    out += _line("ENTRY", fields, _rest(e, skip))
        for kind, key in SLAVE_LISTS.items():
            items = s.get(key)
            if not isinstance(items, list):
                continue
            for it in items:
                fields, skip = [name], []
                if kind == "SETTING" and "object" in it:
                    fields.append(it["object"])
                    skip.append("object")
                out += _line(kind, fields, _rest(it, skip))
    lc = cfg.get("linuxcnc") or {}
    if lc:
        out.append("")
        out.append("# in LinuxCNC")
    for j in lc.get("joints") or []:
        out += _line("JOINT", [j.get("joint"), j.get("slave")], _rest(j, ("joint", "slave")))
    for net in lc.get("nets") or []:
        out += _line("NET", [net.get("signal")] + list(net.get("pins") or []),
                     _rest(net, ("signal", "pins")))
    for p in lc.get("params") or []:
        out += _line("PARAM", [p.get("pin"), _Raw(_value(p.get("value")))], _rest(p, ("pin", "value")))
    for o in lc.get("old-pins") or []:
        out += _line("OLD_PIN", [o.get("old")] + ([o["new"]] if o.get("new") else []),
                     _rest(o, ("old", "new")))
    rest = _rest(lc, LINUXCNC_LISTS.values())
    if rest:
        out += _line("LINUXCNC", [], rest)
    return out


def line_kind(key):
    """A line's key as written: with ETG's terms MAINDEVICE and SUBDEVICE."""
    return NEW_NAMES.get(key, key) if i18n.etg() else key


def _config_line(key):
    # CONFIG named ethercat.yaml: the configuration is here now
    return ALIASES.get(key, key) in KINDS or key in OTHER_KEYS


def section_text(text, cfg):
    """The INI text with its [ETHERCAT] section's configuration replaced by
    cfg's lines; other keys of the section (and every other section) stay.
    The section goes at the end of the file (the user, 2026-12-15: it is seldom
    changed by hand, and long), moved there from where it was; only the first
    [ETHERCAT] is the configuration (as LinuxCNC reads a name), others stay."""
    new = [x + "\n" for x in lines(cfg)]
    out, kept = [], []
    section, in_first, seen = None, False, False
    cont = None            # where a line's continuation lines go: out, kept or None (dropped)
    for raw in text.splitlines(keepends=True):
        s = raw.strip()
        if cont != "none" and cont is not None:
            (out if cont == "out" else kept).append(raw)
            cont = cont if s.endswith("\\") else None
            continue
        if cont == "none":
            cont = "none" if s.endswith("\\") else None
            continue
        if s.startswith("[") and "]" in s:
            section = s[1:s.index("]")].strip()
            in_first = section == SECTION and not seen
            seen = seen or in_first
            if not in_first:
                out.append(raw)
            continue
        more = s.endswith("\\")
        if in_first:
            key = s.split("=", 1)[0].strip() if "=" in s else None
            if not s or s.startswith(("#", ";")) or key and _config_line(key):
                cont = "none" if more else None     # the program's lines and comments
                continue
            kept.append(raw)
            cont = "kept" if more else None
            continue
        out.append(raw)
        cont = "out" if more else None
    while out and out[-1].strip() == "":
        out.pop()
    if out and not out[-1].endswith("\n"):
        out[-1] += "\n"
    return "".join(out + (["\n"] if out else []) + ["[%s]\n" % SECTION] + kept + new)


def write(cfg, path, without_check=False):
    """Put the configuration into the INI file's [ETHERCAT] section."""
    from . import config
    if not without_check:
        errors = config.check(cfg)
        if errors:
            raise ValueError("not written, the configuration has errors:\n  " + "\n  ".join(errors))
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        text = ""
    if not bus_only(text):
        # the wiring is the machine's HAL files' (halwiring): not written twice
        from . import halwiring
        cfg = halwiring.without_wiring(cfg)
    if text:
        with open(path + ".bak", "w") as f:
            f.write(text)
    with open(path, "w") as f:
        f.write(section_text(text, cfg))


def sections(text):
    """The names of an INI text's sections, in order."""
    out = []
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("[") and "]" in s:
            out.append(s[1:s.index("]")].strip())
    return out


def bus_only(text):
    """Whether an INI text is the bus alone (no section but [ETHERCAT], or
    empty): a file to load ecat by hand with (halrun), without a machine.
    Its JOINT, NET and PARAM lines are the configuration's, as there are no
    ecat HAL files beside it."""
    return all(n == SECTION for n in sections(text))


def is_bus_only(path):
    try:
        with open(path) as f:
            return bus_only(f.read())
    except FileNotFoundError:
        return True


def is_ini(path):
    return bool(path) and os.path.splitext(path)[1].lower() == ".ini"
