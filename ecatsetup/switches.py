"""Home and limit switches of a CiA 402 drive, as the standard has them.

0x60FD (Digital inputs, ETG.6010 / CiA 402): bit 0 the negative limit switch,
bit 1 the positive, bit 2 the home switch. That much is the same on every
drive, and it is all the program knows of switches, unless the slave names
bits of 0x60FD as pins: the Switches card then follows those (a drive with its
switches elsewhere, as the Lichuan CL3-E57H). Which physical input is
which switch, and its polarity, every maker sets up in objects of its own:
the drive's manual says which, the user sets them under Settings and watches
them on the Workbench (the SDO card's watch list, the pins).

No Qt here: the Workbench's Switches card and the homing card use it.
"""

from collections import namedtuple

from . import config, homing
from .i18n import N_, tr

# 0x60FD bits of the standard, and the homing catalogue's names for them
FUNCTIONS = (("home", 2, N_("home switch")), ("negative", 0, N_("negative limit switch")),
             ("positive", 1, N_("positive limit switch")))
BIT = {kind: bit for kind, bit, _ in FUNCTIONS}
TEXT = {kind: text for kind, _, text in FUNCTIONS}
NEEDS = {text: kind for kind, _, text in FUNCTIONS}


def guide(need):
    """What the homing card says about a method's switches (need: ["home", ...])."""
    what = tr(" and the ").join(tr(TEXT[k]) for k in need)
    bits = ", ".join(tr("%s bit %d") % (tr(TEXT[k]), BIT[k]) for k in need)
    return (tr("Switches: this method needs the %s. The drive must have it as 0x60FD %s: "
            "which input is the %s, and whether it is normally open or closed, is set in "
            "the maker's own objects (the drive's manual, under digital inputs; set them "
            "under Settings). On the Workbench, the Switches card's box lights up while "
            "the drive sees the switch pressed.") % (what, bits, what))


def entry(slave):
    for pdo in ((slave or {}).get("process-data") or {}).get("inputs") or []:
        for e in pdo.get("entries") or []:
            try:
                index, sub = config.parse_obj(e.get("object"))
            except ValueError:
                continue
            if (index, sub) == (0x60FD, 0):
                return e
    return None


def input_pin(slave):
    """The pin of 0x60FD in the slave's process data (as the file names it),
    or None when it is not mapped or has no pin of its own."""
    return (entry(slave) or {}).get("pin")


Box = namedtuple("Box", "bit text pin shift invert kind")


def boxes(slave):
    """The Switches card's boxes, each a Box: its 0x60FD bit, its text, the pin it
    is read from with the bit's place in that pin's value (shift; None for a bit
    pin), whether that pin is inverted, and the standard's switch (kind; None for a
    box of a bit pin). With bit pins on 0x60FD
    the boxes follow them, one per named bit, wherever the drive has its switches
    (the Lichuan CL3-E57H on bits 16 to 18); without, the three bits of the
    standard from the word pin. [] when 0x60FD has neither."""
    e = entry(slave)
    if e is None:
        return []
    word = e.get("pin")
    named = [(bit, p) for bit, p in enumerate(e.get("split") or []) if p]
    if named:
        inv = set(e.get("invert") or []) if isinstance(e.get("invert"), list) else set()
        return [Box(bit, p, word, bit, False, None) if word else Box(bit, p, p, None, p in inv, None)
                for bit, p in named]
    if word:
        return [Box(bit, tr(text)[:1].upper() + tr(text)[1:], word, bit, False, kind)
                for kind, bit, text in FUNCTIONS]
    return []


def read(boxes, v):
    """Each box as the drive sees it, from v (a pin's value as text, or None):
    {bit: bool}; a box whose pin gives nothing is left out."""
    out = {}
    for b in boxes:
        raw = v(b.pin)
        if raw is None:
            continue
        raw = raw.strip()
        if b.shift is None:
            out[b.bit] = (raw.upper() in ("TRUE", "1")) != b.invert
            continue
        try:
            out[b.bit] = bool(int(raw, 0) >> b.shift & 1)
        except ValueError:
            pass
    return out


def needed(slave, axis=0):
    """The switches the chosen homing method needs: ["home", "negative", ...]."""
    chosen = homing.choice(slave, axis)
    if not chosen:
        return []
    m = homing.method(chosen["method"], slave)
    return [NEEDS[n] for n in m.needs if n in NEEDS]


def state(value):
    """What 0x60FD says now: {"home": bool, "negative": ..., "positive": ...}."""
    return {kind: bool(value >> bit & 1) for kind, bit, _ in FUNCTIONS}
