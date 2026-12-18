"""The HAL check: the configuration's HAL files against ethercat.yaml.

Users edit their HAL files by hand, and those drift from the
configuration: a slave renamed, a PDO entry removed, a pin connected in
two places. This reads every HAL file of the INI file (with
ecatsetup-load.hal and ecatsetup.hal, as LinuxCNC would) and finds what HAL
would refuse, or what does not do what it seems to, before LinuxCNC
starts. It reads only.
"""

import difflib
import hashlib
import os
from dataclasses import dataclass

from . import halpins, integrate
from .i18n import tr

CHECKSUM = "# ecatsetup-checksum: "


@dataclass
class Finding:
    severity: str       # "error" (HAL would refuse, or it cannot work) or "warn"
    file: str           # file name
    line: int           # 1-based, 0 if none
    text: str

    def __str__(self):
        where = "%s:%d" % (self.file, self.line) if self.line else self.file
        return "%s: %s: %s" % ("error" if self.severity == "error" else "warning", where, self.text)


@dataclass
class Use:
    file: str
    line: int
    signal: str = None  # None: setp


def checksum(text):
    """The checksum ecatsetup writes into its HAL files' headers: over the
    text without the checksum line."""
    body = "".join(x for x in text.splitlines(keepends=True) if not x.startswith(CHECKSUM))
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def with_checksum(text):
    """A HAL file's text with its checksum line after the first comment block."""
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines) and lines[i].startswith("#"):
        i += 1
    lines.insert(i, "%s%s\n" % (CHECKSUM, checksum(text)))
    return "".join(lines)


def edited(text):
    """True if a file ecatsetup wrote has been changed since; None if it has
    no checksum (not written by this version)."""
    line = next((x for x in text.splitlines() if x.startswith(CHECKSUM)), None)
    if line is None:
        return None
    return line[len(CHECKSUM):].strip() != checksum(text)


def hal_files(ini_path):
    """[(path, postgui)] in the order LinuxCNC reads them."""
    d = os.path.dirname(os.path.abspath(ini_path))
    e = integrate.read_ini(ini_path)
    out = []
    for key, post in (("HALFILE", False), ("POSTGUI_HALFILE", True)):
        for v in integrate.ini_all(e, "HAL", key):
            name = v.split()[0] if v.split() else ""
            if name:
                out.append((integrate.find_hal_file(d, name), post))
    return out


def _statements(ini_path):
    """(file name, 1-based line, tokens) of every statement of the HAL files."""
    for path, _ in hal_files(ini_path):
        lineno = None       # a .tcl file: the HAL it gives, with the Tcl file's lines
        if integrate.is_tcl(path):
            from . import haltcl
            try:
                x = haltcl.expand(path, ini_path)
            except OSError:
                continue
            text, lineno = x.text, x.lines
        elif path.endswith(".hal"):
            try:
                text = integrate.read_text(path)
            except OSError:
                continue
        else:
            continue
        name = os.path.basename(path)
        for i, _, t in integrate.statements(text):
            a = (lineno[i] - 1 if i < len(lineno) else -1) if lineno is not None else i
            yield name, a + 1, t


def uses(ini_path):
    """{pin: [Use]} over all HAL files, and {signal: [pins]}."""
    pins, sigs = {}, {}
    for name, line, t in _statements(ini_path):
        a = line - 1
        if t[0] == "net" and len(t) > 1:
            sig, ps = integrate.net_pins(t)
            sigs.setdefault(sig, [])
            for p in ps:
                pins.setdefault(p, []).append(Use(name, a + 1, sig))
                sigs[sig].append(p)
        elif t[0] in ("linkps", "linksp") and len(t) >= 3:
            p, sig = (t[1], t[2]) if t[0] == "linkps" else (t[2], t[1])
            pins.setdefault(p, []).append(Use(name, a + 1, sig))
            sigs.setdefault(sig, []).append(p)
        elif t[0] == "unlinkp" and len(t) >= 2:
            # the pin leaves its signal; what came before no longer counts
            for u in pins.get(t[1], []):
                if u.signal and t[1] in sigs.get(u.signal, []):
                    sigs[u.signal] = [x for x in sigs[u.signal] if x != t[1]]
            pins[t[1]] = [u for u in pins.get(t[1], []) if u.signal is None]
        elif t[0] == "delsig" and len(t) >= 2:
            for p in sigs.pop(t[1], []):
                pins[p] = [u for u in pins.get(p, []) if u.signal != t[1]]
        elif t[0] == "setp" and len(t) >= 3:
            pins.setdefault(t[1], []).append(Use(name, a + 1))
        elif len(t) == 3 and t[1] == "=" and "." in t[0]:
            pins.setdefault(t[0], []).append(Use(name, a + 1))
    return pins, sigs


def _and(items):
    """'a and b' (a list of names in a finding, 'a, b and c' for more)."""
    return tr("%s and %s") % (", ".join(items[:-1]), items[-1])


def suggest(pin, have):
    """The pin of the configuration a pin it lacks was most likely meant to be:
    a close name, or the same pin under another slave's name; None."""
    close = difflib.get_close_matches(pin, list(have), n=1, cutoff=0.75)
    if close:
        return close[0]
    tail = pin.rsplit(".", 1)[-1]
    same = sorted(p for p in have if p.rsplit(".", 1)[-1] == tail)
    return same[0] if len(same) == 1 else None


def check(ini_path, cfg):
    """[Finding] for the INI file's HAL files against the configuration."""
    out = []
    if not os.path.exists(ini_path):
        return [Finding("error", os.path.basename(ini_path), 0, tr("does not exist"))]
    have = halpins.pins(cfg, old_names=True)
    prefixes = tuple(integrate.own_prefixes(cfg)) + ("ecat.",)
    # the first part of the slaves' names too ("lcec." for lcec.0.X): a pin of
    # a slave renamed or gone still looks like one of ours
    roots = tuple(sorted({x.split(".", 1)[0] + "." for x in prefixes if "." in x[:-1]}))
    prefixes += roots
    pins, sigs = uses(ini_path)

    for path, _ in hal_files(ini_path):
        if (path.endswith(".hal") or integrate.is_tcl(path)) and not os.path.exists(path):
            out.append(Finding("error", os.path.basename(path), 0,
                               tr("is in the INI file but does not exist")))

    # ecatsetup's own files changed by hand
    for path in filter(None, integrate.own_files(ini_path).values()):
        name = os.path.basename(path)
        if os.path.exists(path) and edited(integrate.read_text(path)):
            out.append(Finding("warn", name, 0, tr("was changed by hand since EtherCAT Setup wrote "
                                                     "it; writing again replaces it: move the change into "
                                                     "a HAL file of the machine's own")))

    def known(p):
        return have.get(p) or integrate.known_pin(p)

    for pin, us in sorted(pins.items()):
        if not us:
            continue        # unlinked, and not used again
        first = us[0]
        if pin.startswith(prefixes) and pin not in have:
            close = suggest(pin, have)
            out.append(Finding("error", first.file, first.line,
                               tr("%s is not a pin of the configuration; the nearest pin is %s")
                               % (pin, close) if close else
                               tr("%s is not a pin of the configuration (renamed or removed?)") % pin))
            continue
        on = sorted({u.signal for u in us if u.signal})
        if len(on) > 1:
            u = next(u for u in us if u.signal == on[1])
            out.append(Finding("error", u.file, u.line, tr("%s is on two nets, %s; HAL refuses the second")
                               % (pin, _and(on))))
        info = have.get(pin)
        for u in us:
            if u.signal is None and on:
                out.append(Finding("error", u.file, u.line, tr("setp of %s, which is on net %s; HAL refuses "
                                                        "to set a connected pin") % (pin, on[0])))
            if u.signal is None and info and info[1] == "out":
                out.append(Finding("error", u.file, u.line,
                                   tr("setp of %s, an output of the SubDevice") % pin))

    for sig, ps in sorted(sigs.items()):
        ps = list(dict.fromkeys(ps))
        writers = [p for p in ps if (known(p) or (None, None))[1] == "out"]
        if len(writers) > 1:
            u = pins[writers[1]][0]
            out.append(Finding("error", u.file, u.line, tr("net %s has two writers, %s")
                               % (sig, _and(writers))))
        ours_in = [p for p in ps if p in have and have[p][1] == "in"]
        # a signal with only the slave's pins may be driven at run time (a GUI's
        # Python code, such as QtPlasmaC's): only one with other pins, all known
        if ours_in and not writers and len(ps) > len(ours_in) and all(known(p) for p in ps):
            u = pins[ours_in[0]][0]
            out.append(Finding("warn", u.file, u.line, tr("nothing writes net %s, so %s stays at its "
                                                        "default") % (sig, ", ".join(ours_in))))
    return out + mb2hal_check(ini_path, cfg)


# mb2hal's serial settings (its INI file's TRANSACTION_nn sections); a
# transaction without one takes the one before
MB2HAL_SERIAL = ("LINK_TYPE", "SERIAL_PORT", "SERIAL_BAUD", "SERIAL_BITS", "SERIAL_PARITY", "SERIAL_STOP")
MB2HAL_PARITY = {"none": "N", "even": "E", "odd": "O"}


def mb2hal_files(ini_path):
    """[(HAL file name, line, mb2hal's INI path)] of the mb2hal programs
    the HAL files start (loadusr ... mb2hal config=FILE)."""
    d = os.path.dirname(os.path.abspath(ini_path))
    out = []
    for name, line, t in _statements(ini_path):
        if t[0] != "loadusr" or not any(os.path.basename(x) == "mb2hal" for x in t[1:]):
            continue
        for x in t[1:]:
            if x.startswith("config="):
                path = x[len("config="):].strip("\"'")
                out.append((name, line, os.path.join(d, path)))
    return out


def mb2hal_check(ini_path, cfg):
    """[Finding]: mb2hal transactions on a serial channel's port whose data
    bits or parity differ from the channel's frame (a pty does not pass
    them on: the terminal uses the file's), or whose baud rate the
    terminal does not have."""
    from . import config
    channels = {}
    for s in (cfg or {}).get("slaves") or []:
        for ch in s.get("serial") or []:
            if isinstance(ch.get("port"), str):
                channels[os.path.normpath(ch["port"])] = ("%s.%s" % (s.get("name"), ch.get("name")),
                                                          str(ch.get("frame", "8N1")))
    out, said = [], set()
    if not channels:
        return out
    for hal_name, hal_line, path in mb2hal_files(ini_path):
        try:
            entries = integrate.read_ini(path)
        except OSError:
            out.append(Finding("warn", hal_name, hal_line, tr("mb2hal's file %s cannot be read")
                               % os.path.basename(path)))
            continue
        sections = list(dict.fromkeys(sec for sec, _, _ in entries if sec.startswith("TRANSACTION_")))
        last = {}
        for sec in sections:
            for key in MB2HAL_SERIAL:
                v = integrate.ini_get(entries, sec, key)
                if v is not None:
                    last[key] = v
            if (last.get("LINK_TYPE") or "").lower() != "serial":
                continue
            port = os.path.normpath(last.get("SERIAL_PORT") or "")
            if port not in channels:
                continue
            chan, frame = channels[port]
            parity = MB2HAL_PARITY.get((last.get("SERIAL_PARITY") or "").lower())
            bits = (last.get("SERIAL_BITS") or "").strip()
            where = "%s [%s]" % (os.path.basename(path), sec)
            if (parity and parity != frame[1]) or (bits and bits != frame[0]):
                key = (path, port, "frame", bits, parity)
                if key not in said:
                    said.add(key)
                    out.append(Finding("warn", where, 0,
                                       tr("mb2hal uses %s with %s data bits and parity %s, serial channel "
                                          "%s has frame %s: the terminal uses the file's frame (a pty does "
                                          "not pass parity and data bits on); make them the same")
                                       % (port, bits or "?", (last.get("SERIAL_PARITY") or "?").lower(),
                                          chan, frame)))
            try:
                baud = int(last.get("SERIAL_BAUD") or 0)
            except ValueError:
                baud = 0
            if baud and baud not in config.SERIAL_BAUDS:
                key = (path, port, "baud", baud)
                if key not in said:
                    said.add(key)
                    out.append(Finding("warn", where, 0,
                                       tr("mb2hal uses %s at %d baud, which the serial terminals do not "
                                          "have (%s)") % (port, baud, ", ".join(str(b) for b in
                                                                            sorted(config.SERIAL_BAUDS)))))
    return out


def where(ini_path, pin):
    """Where a pin is used: [Use]."""
    return uses(ini_path)[0].get(pin, [])
