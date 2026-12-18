"""Who owns the bus, and what the window can do in each case (no Qt).

One master drives the bus at a time, and what the window can do follows
from which one:

- nothing runs: files only; reading the bus needs a master first;
- the idle master (`ethercat-uspace start`, ec_master): the slaves wait in
  PREOP; the bus is read, SDOs read and written, slaves examined;
- the workbench (ecat in halrun, started from this window): the slaves in OP;
  outputs, drives, SDOs, live values;
- LinuxCNC (with ecat): the slaves in OP, owned by the machine; it can be
  watched (read only), its bus read and examined.

The idle master hands the bus over to the workbench or LinuxCNC by itself,
and does not come back when they stop.
"""

from .i18n import tr, N_

NONE, MASTER, WORKBENCH, WATCHING, LINUXCNC = "none", "master", "workbench", "watching", "linuxcnc"
STATES = (NONE, MASTER, WORKBENCH, WATCHING, LINUXCNC)

# the header's words for each state, and its colour (pill kind)
LABELS = {
    NONE: (N_("No MainDevice"), "grey"),
    MASTER: (N_("MainDevice (idle)"), "green"),
    WORKBENCH: (N_("Workbench"), "amber"),
    WATCHING: (N_("Watching LinuxCNC"), "blue"),
    LINUXCNC: (N_("LinuxCNC runs"), "blue"),
}

# one sentence per state: what it means for the user
EXPLAIN = {
    NONE: N_("No MainDevice runs: the files can be edited; reading the bus needs the idle MainDevice "
             "(Start the MainDevice) or LinuxCNC."),
    MASTER: N_("The idle MainDevice runs: the SubDevices wait in PREOP. The bus is read, SubDevices "
               "are examined and SDOs read and written; the workbench takes the bus over from it."),
    WORKBENCH: N_("The workbench runs: this window drives the bus (ecat in halrun, SubDevices in "
                  "OP). Outputs and drives are set in each SubDevice's Run; LinuxCNC cannot start "
                  "meanwhile."),
    WATCHING: N_("LinuxCNC runs and owns the bus; this window shows its pins (each SubDevice's Run), "
                 "sets the EtherCAT inputs LinuxCNC does not connect, and reads and writes SDOs. "
                 "Nothing moves from here."),
    LINUXCNC: N_("LinuxCNC runs and owns the bus. Watch it to see and set its pins; SDOs are read "
                 "and written through its MainDevice. The workbench cannot start while it runs."),
}

# what an action needs: the states it works in, and what to say otherwise
NEEDS = {
    "read": ({MASTER, WORKBENCH, WATCHING, LINUXCNC}, N_("needs a MainDevice: start the idle "
                                                         "MainDevice")),
    "examine": ({MASTER, WORKBENCH, WATCHING, LINUXCNC}, N_("needs a MainDevice: start the idle "
                                                            "MainDevice")),
    # through the master's socket, also LinuxCNC's (the user, 2026-12-14: no reason to stop it)
    "sdo": ({MASTER, WORKBENCH, WATCHING, LINUXCNC},
            N_("needs a MainDevice: start the idle MainDevice, the workbench or LinuxCNC")),
    "workbench": ({NONE, MASTER}, N_("not while LinuxCNC runs: stop LinuxCNC first")),
    "watch": ({LINUXCNC}, {
        NONE: N_("LinuxCNC does not run"), MASTER: N_("LinuxCNC does not run"),
        WORKBENCH: N_("the workbench has the bus")}),
    "start-master": ({NONE}, N_("a MainDevice runs already")),
}


def owner(test=None, master_pid=None, linuxcnc=False):
    """The state from what runs: test is the window's TestRun or WatchRun
    (None), master_pid the idle master's pid (None), linuxcnc whether a
    LinuxCNC process runs."""
    if test is not None and getattr(test, "running", False):
        return WATCHING if getattr(test, "watching", False) else WORKBENCH
    if linuxcnc:
        return LINUXCNC
    if master_pid:
        return MASTER
    return NONE


def why_not(action, state):
    """None when the action works in this state, else why not (one phrase)."""
    ok, say = NEEDS[action]
    if state in ok:
        return None
    if isinstance(say, dict):
        return tr(say.get(state, N_("not now")))
    return tr(say)


def label(state, detail=""):
    """The header's text: "● Master (idle) · 4 slaves"."""
    text, _ = LABELS[state]
    return "● %s%s" % (tr(text), " · " + detail if detail else "")


def kind(state):
    return LABELS[state][1]
