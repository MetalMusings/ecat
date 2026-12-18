"""The symptom guide of the Bus, Diagnose: what users see in LinuxCNC,
what it usually comes from, and where in EtherCAT Setup to look. Learnt
from real machines; the causes are the common ones, not the only ones."""

from .i18n import N_, tr

# (symptom, usually, where to look)
SYMPTOMS = [
    (N_("A following error as soon as a drive is enabled"),
     N_("The scale has the wrong sign (the drive runs away from the command), or FERROR is "
     "smaller than the drive's lag (a long command filter). With lcec it was often a drive "
     "that kept its position from the last run: lcec sends the command to the drive while it "
     "enables, ecat holds the drive's own position until it is enabled."),
     N_("Workbench: the Move card shows the direction of a jog, the Response card measures the "
     "lag and suggests FERROR. Do not write a drive's own Zero Position command.")),
    (N_("A following error while the drive stands still, or when an axis starts on a switch"),
     N_("The drive stops itself on an input it still takes as a limit switch: an input given another "
     "function that the drive does not use yet (some drives take an input's function only after "
     "it is saved in the drive and the drive is switched off and on, though the value written at "
     "start reads back right), or a switch wired to another drive's input. Or a limit inside the "
     "drive (position, speed, torque): on some drives status word bit 11, internal limit active, "
     "shows it, but which limits set it is the maker's choice and some drives set it always."),
     N_("Bus, Run: the Switches card, with the switch pressed and free. The drive's manual, under "
     "digital inputs (which settings take effect only after saving and a power cycle) and under "
     "0x6041 (what its bit 11 means).")),
    (N_("A drive switches itself off, or will not enable"),
     N_("The profile shut it down: the heartbeat (watchdog) stopped, the enable timed out, or the "
     "process data was not valid."),
     N_("The SubDevice's fault-reason pin and drive fault events (Event log); Watch LinuxCNC shows "
        "the CiA 402 state and status word live; its error code (0x603F) is in the diagnosis.")),
    (N_("A drive reaches \"Operation enabled\" and falls back at once; the event log has working "
        "counter zero, or the MainDevice's skipped, unmatched or timed-out datagrams"),
     N_("Frames come back too late: the servo thread running late, or the card (EEE, shared with the LAN, a "
     "Realtek card); seldom the cable. ecat holds a single such cycle (the drives keep running, "
     "LinuxCNC shows a message) and shuts every drive down on two in a row."),
     N_("Event log: the box \"What this means\" above the events judges each cause on this "
     "computer; the Computer tab measures the servo thread.")),
    (N_("SubDevices drop out for a moment (working counter incomplete)"),
     N_("A cable or connector, or a SubDevice losing power; the MainDevice does not see the frames "
        "come back."),
     N_("Event log: working counter, SubDevice states, link; Bus, Diagnose, Examine: the port error "
        "counters (Rx errors and lost links point at the cable between the two SubDevices).")),
    (N_("The cycle jitters, or the servo thread reports late cycles"),
     N_("The turn-around is not steady (3 cycles now and then), or the servo thread is delayed by "
     "other work."),
     N_("Bus, the MainDevice, Run, Synchronisation: turnaround-cycles should be 2 and the "
        "send-offset spread small; sync0-shift-ns: auto places SYNC0 for it. Event log: servo thread "
        "late. The real-time computer's settings (isolated CPUs, latency) matter most.")),
    (N_("A SubDevice stays in PREOP or SAFEOP"),
     N_("The SubDevice refuses the next state: the AL status code says why (a PDO mapping or sync "
        "manager it does not accept, DC settings it does not match)."),
     N_("Bus, Diagnose, Examine: the SubDevice's AL status code and the steps of the state machine; "
        "Bus tab: the SubDevice's process data and Sync settings against its ESI file.")),
    (N_("A SubDevice stops with an error when LinuxCNC ends"),
     N_("It lost the process data while in OP. The component takes the SubDevices to PREOP first; "
        "this goes wrong when the servo thread stops early or LinuxCNC is killed."),
     N_("Event log: the stop guard (did the SubDevices reach PREOP?).")),
    (N_("A pin does nothing in LinuxCNC"),
     N_("Nothing writes its net, it is renamed, or two nets fight over it."),
     N_("LinuxCNC tab, HAL check: the HAL files against the configuration; or Watch "
     "LinuxCNC and look at the pin under Bus, Run.")),
    (N_("LinuxCNC will not start ecat, or says the SubDevices do not match"),
     N_("The start check found other SubDevices on the bus than ethercat.yaml describes."),
     N_("Bus tab, Update the file from the bus: what moved, is new, or is gone, and what depends on it.")),
]


# What to do when a running machine seems to behave wrongly: (step, why)
FLOW = [
    (N_("Save a report now (Save report...)."),
     N_("It holds the event log of this run and the one before, which is what happened while "
     "nobody looked. Only this run and the one before are kept: each start of LinuxCNC "
     "drops the older of the two, so save the report before restarting.")),
    (N_("If the fault is still there or can be repeated, keep LinuxCNC running and press Watch "
     "LinuxCNC (read only)."),
     N_("It shows the EtherCAT pins live, the sync state and each drive's state and status word, and "
     "changes nothing. Repeat what went wrong and watch which value changes first.")),
    (N_("Look the symptom up below, and save a second report afterwards."),
     N_("The event log then also holds what was done while watching. Post the report with a few "
     "words on what LinuxCNC showed; look it through first, it holds paths from this "
     "computer.")),
]


def flow_html():
    """The steps as rich text."""
    return "<ol>%s</ol>" % "".join("<li><b>%s</b><br>%s</li>" % (tr(a), tr(b)) for a, b in FLOW)


def html():
    """The guide as rich text."""
    out = []
    for symptom, usually, look in SYMPTOMS:
        out.append(tr("<p><b>%s</b><br>Usually: %s<br>Look at: %s</p>") % (tr(symptom), tr(usually), tr(look)))
    return "".join(out)
