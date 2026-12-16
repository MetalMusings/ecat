"""What runs for a real-time measurement (no Qt): the Real-time tab's
measuring state, a ladder of three, each adding one thing, so that two runs
in neighbouring states point at where a cause is (the user, 2026-12-16):

1. NONE  "No master": the computer alone; the threads measured in halrun.
2. NIC   "Master + NIC": a master holds the network card (the free master,
   or the kernel's), no HAL with ecat: its threads and the card's interrupts,
   idle frames only (the free master sends every 4 ms, not every cycle);
   the threads measured in halrun.
3. CYCLE "Master, slaves in OP, servo cycle": ecat in a running HAL (the
   workbench, or LinuxCNC), a frame every cycle: measured beside it, with
   the frames' round trip.

The window detects which holds and offers only to START what a chosen
state lacks, and only what it may start itself (the free master, the
workbench); LinuxCNC is never started from here, the row says so instead.
Nothing is stopped: a lower state while a higher one runs is not chosen,
and a run is marked with the state that held (Run.state).
"""

import os
from dataclasses import dataclass

from . import rtcheck
from .i18n import N_, tr

NONE, NIC, CYCLE = "no-master", "master-nic", "op-cycle"
LEVELS = (NONE, NIC, CYCLE)
TITLES = {NONE: N_("No master"), NIC: N_("Master + NIC"), CYCLE: N_("Master, slaves in OP, servo cycle")}
WHAT = {NONE: N_("the computer alone"),
        NIC: N_("adds the master's threads and the network card's interrupts (idle frames only)"),
        CYCLE: N_("adds ecat's work in the servo thread and a frame every cycle")}
KERNEL_MASTER_DEVICE = "/dev/EtherCAT0"


@dataclass
class State:
    hal: bool = False               # a HAL runs (LinuxCNC, the workbench, halrun)
    ecat: bool = False              # ecat is loaded in it
    linuxcnc: str = None            # the running LinuxCNC's name
    workbench: bool = False         # this window's workbench (or watching) runs the HAL
    free_master: bool = False       # the free master (ec_master) runs
    kernel_master: bool = False     # the IgH kernel master holds a card
    all_op: bool = None             # ecat.all-op (with ecat)
    slaves: int = None              # ecat.slaves-responding

    @property
    def level(self):
        if self.hal and self.ecat:
            return CYCLE
        if self.free_master or self.kernel_master:
            return NIC
        return NONE

    @property
    def way(self):
        """How rtcheck measures in this state: beside the running HAL, or the
        threads alone in halrun (which cannot start beside a HAL)."""
        return "attach" if self.hal else "threads"


def _pin(name, run=None):
    text = (rtcheck.halcmd("-s", "getp", name, check=False, run=run) or "").strip()
    return text or None


def detect(workbench=False, free_master=None, linuxcnc=None, run=None, kernel_device=None):
    """The State of this computer. free_master and linuxcnc as the window
    sees them (None: looked up here); run is halcmd's runner (tests)."""
    s = State()
    s.hal = rtcheck.hal_running(run)
    comps = []
    if s.hal:
        try:
            comps = rtcheck.comps(run)
        except OSError:
            pass
    s.ecat = "ecat" in comps
    if linuxcnc is None:
        lc = rtcheck.running_linuxcnc()
        linuxcnc = lc[0] if lc else None
    s.linuxcnc = linuxcnc or None
    s.workbench = bool(workbench)
    if free_master is None:
        from . import masterlog
        free_master = masterlog.free_master_pid()
    s.free_master = bool(free_master)
    s.kernel_master = os.path.exists(kernel_device or KERNEL_MASTER_DEVICE)
    if s.ecat:
        op = _pin("ecat.all-op", run)
        s.all_op = None if op is None else op.upper() in ("TRUE", "1")
        n = _pin("ecat.slaves-responding", run)
        try:
            s.slaves = int(n) if n is not None else None
        except ValueError:
            s.slaves = None
    return s


def held_text(s):
    """What runs, in the words of the row of its level."""
    if s.level == CYCLE:
        who = tr("the workbench") if s.workbench else (s.linuxcnc or tr("a HAL (halrun)"))
        if s.slaves is not None:
            ops = (tr("%d slaves in OP") % s.slaves) if s.all_op else (tr("%d slaves, not all in OP") % s.slaves)
        else:
            ops = tr("slaves in OP") if s.all_op else tr("not all slaves in OP")
        return tr("ecat in %s, %s") % (who, ops)
    parts = []
    if s.free_master:
        parts.append(tr("free master"))
    if s.kernel_master:
        parts.append(tr("kernel master (%s)") % KERNEL_MASTER_DEVICE)
    if s.hal:
        parts.append(tr("beside %s, no ecat: with its load") % (s.linuxcnc or tr("a HAL (halrun)")))
    return ", ".join(parts) if parts else tr("nothing runs")


@dataclass
class Row:
    level: str
    title: str
    holds: bool             # this state holds now
    selectable: bool        # it can be chosen (not lower than what runs)
    detail: str             # what runs (holds), or what it needs
    action: str = None      # "start-master" or "start-workbench": a button for it
    action_text: str = ""
    warn: str = ""          # holds, but with a caveat


def rows(s, chosen, can_workbench=None):
    """The three rows for State s with `chosen` the level asked for.
    can_workbench: None when the workbench can start, else why not."""
    have = LEVELS.index(s.level)
    out = []
    for i, lv in enumerate(LEVELS):
        r = Row(lv, tr(TITLES[lv]), lv == s.level, i >= have, "")
        if r.holds:
            r.detail = held_text(s)
            if lv == CYCLE and s.all_op is False:
                r.warn = tr("not all slaves in OP: the working counter and the sync are not judged")
        elif i < have:
            r.detail = tr("included in what runs")
        elif lv == NIC:
            r.detail = tr("needs a master (no HAL)")
            r.action, r.action_text = "start-master", tr("Start the master...")
        else:
            if s.kernel_master and not s.free_master:
                r.detail = tr("the kernel master holds the card; ecat needs the free master (stop "
                              "ethercat.service, then Start the master)")
            elif not s.free_master and not s.hal:
                r.detail = tr("needs a master, then ecat in a running HAL (the workbench, or LinuxCNC "
                              "with this configuration)")
                r.action, r.action_text = "start-master", tr("Start the master...")
            elif s.hal and not s.ecat:
                r.detail = tr("%s runs without ecat: close it, then Start the workbench") % (
                    s.linuxcnc or tr("a HAL (halrun)"))
            elif can_workbench is None:
                r.detail = tr("needs ecat in a running HAL: the workbench, or start LinuxCNC with this "
                              "configuration")
                r.action, r.action_text = "start-workbench", tr("Start the workbench")
            else:
                r.detail = tr("needs ecat in a running HAL: start LinuxCNC with this configuration "
                              "(workbench: %s)") % can_workbench
        out.append(r)
    return out


def blocked(s, chosen):
    """Why Measure cannot run for the chosen level now, or None."""
    if chosen == s.level:
        return None
    if LEVELS.index(chosen) < LEVELS.index(s.level):
        return tr("%s runs: measured as %s") % (held_text(s), tr(TITLES[s.level]))
    return tr("%s does not hold: %s") % (tr(TITLES[chosen]), next(
        r.detail for r in rows(s, chosen) if r.level == chosen))
