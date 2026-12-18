"""The start page's tasks: what people come to EtherCAT Setup to do, with
the steps in order and where each is done. A step's target is a key the
window maps to a page or an action (gui.MainWindow.go), or "help:<topic>"
for the Help tab at a helpdocs.TOPICS key."""

from .i18n import N_

# (title, when, [(step, target or None, button text)]): English, translated where shown
TASKS = [
    (N_("Bus trial in LinuxCNC"),
     N_("No LinuxCNC configuration yet, or one not to touch: a configuration of its own, made from the bus."),
     [(N_("Read the bus: the SubDevices and what they can do."), "scan", N_("Read the bus")),
      (N_("Make a configuration to try: AXIS, an axis per drive in bus order, the scales guessed, "
       "slow and careful limits, the e-stop only in the program."), "tryconfig",
       N_("Make a configuration to try...")),
      (N_("Start LinuxCNC with it, home (it does not move) and jog each axis a little: is it the "
       "right axis, the right way, the right distance? Closing AXIS gives the bus back."),
       "startlcnc", N_("Start LinuxCNC")),
      (N_("Put right what is not: the order on the Joints card (then Write), the scale in the INI "
       "file's [JOINT_n]SCALE (negative turns the direction). Try a drive on the workbench, "
       "start LinuxCNC again: back and forth as often as needed."), "hal", N_("LinuxCNC"))]),
    (N_("New machine from a sim configuration"),
     N_("A LinuxCNC sim configuration copied into configs/, its axes to go on real drives."),
     [(N_("Read the bus: the SubDevices and what they can do."), "scan", N_("Read the bus")),
      (N_("Check the SubDevices' names, modes and pins."), "bus", N_("Bus")),
      (N_("Choose the INI file, connect each joint to a drive, and write: the simulation is "
       "replaced, the HAL files checked."), "hal", N_("LinuxCNC")),
      (N_("Try the I/O and a drive's first moves without LinuxCNC."), "test", N_("Run")),
      (N_("Start LinuxCNC with it: the window watches it, closing its GUI gives the bus back."),
       "startlcnc", N_("Start LinuxCNC"))]),
    (N_("Conversion from lcec"),
     N_("The machine runs lcec (lcec_conf and an XML file) and is to run on ecat instead. Work in a "
     "copy of its configuration folder: the original is the way back."),
     [(N_("Read the bus: the SubDevices get EtherCAT Setup's proposal, the drives the cia402 profile."), "scan",
       N_("Read the bus")),
      (N_("Choose the machine's INI file (in the copy)."), "ini", N_("Open the INI file...")),
      (N_("On the From lcec card, choose an EtherCAT pin for every old pin (Use the suggestions), and "
       "add the lcec settings the configuration lacks."), "hal", N_("LinuxCNC")),
      (N_("Write: lcec's lines and the cia402 component are commented out, the new pins added."),
       "hal", N_("LinuxCNC")),
      (N_("Try the I/O and the drives on the workbench before LinuxCNC."), "test", N_("Run"))]),
    (N_("Changes to a running configuration"),
     N_("HAL files edited, or the bus changed (a SubDevice added, moved or replaced)."),
     [(N_("Open the machine's INI file."), "open", N_("Open the INI file...")),
      (N_("See what changed on the bus and what depends on it."), "update", N_("Update the file from the bus")),
      (N_("Check the machine's HAL files against the configuration."), "hal", N_("LinuxCNC")),
      (N_("Write the files again; edits by hand are noticed first."), "hal", N_("LinuxCNC"))]),
    (N_("New SubDevice bring-up"),
     N_("A device not used with ecat before."),
     [(N_("Give it ESI files where there are some: they add PDO sets, DC modes and names."), "esi",
       N_("Choose ESI files...")),
      (N_("Read the bus, and look at where the proposal comes from."), "scan", N_("Read the bus")),
      (N_("Check its process data, pins, sync and settings; for a drive the card Bring-up "
       "says what is known, what is missing and what shows only on the workbench."), "bus", N_("Bus")),
      (N_("Run it on the workbench."), "test", N_("Run")),
      (N_("Watch the synchronisation and the SubDevices' state."), "live", N_("Run")),
      (N_("Keep the choices and findings in its device file (Save as device file..., Notes)."), "bus", N_("Bus")),
      (N_("If it does not work, save a capture of the bus for the developer: the device as the "
       "program sees it."), "status", N_("Diagnose"))]),
    (N_("Manual SubDevice operation"),
     N_("Reading and setting I/O, moving a drive, trying homing, with no LinuxCNC."),
     [(N_("Read the bus."), "scan", N_("Read the bus")),
      (N_("Start the workbench, pick the SubDevice, set outputs or move a drive in small steps."), "test",
       N_("Workbench"))]),
    (N_("Drive homing"),
     N_("A joint that LinuxCNC homes with its own search and latch is to use the drive's homing "
     "method instead. Work in a copy of the configuration folder."),
     [(N_("On the drive's page, tick homing by the drive's own method, choose the method and the "
       "speeds on the homing card, and save."), "bus", N_("Bus")),
      (N_("Start the workbench: check the switches on the Switches card, then hold Home (hold) on "
       "the Move card, with the emergency stop within reach."), "test", N_("Run")),
      (N_("Write into LinuxCNC; put the homing card's INI lines into the joint's section and its "
       "HAL lines (the guard) into one of the machine's own HAL files."), "hal", N_("LinuxCNC")),
      (N_("Home in LinuxCNC and measure HOME_OFFSET: the guide's step 7."), "help:guide:homing",
       N_("The guide"))]),
    (N_("Servo drive tuning"),
     N_("A CSP drive lags or overshoots, or FERROR is to be set right: measure what its following "
     "error is made of and change one thing at a time, with no LinuxCNC."),
     [(N_("Open the machine's INI file."), "open", N_("Open the INI file...")),
      (N_("Have the drive's own following error (0x60F4) and torque (0x6077) in its process data "
       "(the Response card can add them)."), "bus", N_("Bus")),
      (N_("Start the workbench, choose the drive on the Move card and write its limits; the machine "
       "must be free to move and someone at it."), "test", N_("Run")),
      (N_("Measure on the Response card and read what it points at; try one setting at a time "
       "and keep what helps."), "test", N_("Run")),
      (N_("For a drive with 0x60B1 / 0x60B2: try LinuxCNC's feedforward on the same card and "
       "keep it in the configuration."), "test", N_("Run")),
      (N_("Write into LinuxCNC, and set FERROR from the card's last line."), "hal",
       N_("LinuxCNC"))]),
    (N_("Computer timing"),
     N_("Before trusting a computer with a machine, or when cycles come late: measure how late the "
     "real-time threads start, see what comes with the late ones, and change one thing at a time."),
     [(N_("Choose the machine's INI file (its threads and I/O)."), "ini", N_("Open the INI file...")),
      (N_("Read the computer and measure twice the same way: beside LinuxCNC while the machine is "
       "used, or the threads alone with load."), "timing", N_("Real-time")),
      (N_("Read the findings; with Measure and change, try one run-time change, measure again, keep "
       "or undo it. Kernel parameters and the BIOS are changed by hand."), "timing", N_("Real-time")),
      (N_("Save the report: what was seen, done and got."), "timing", N_("Real-time"))]),
    (N_("Faults in a running machine"),
     N_("Something unexpected happens and a SubDevice may be the cause."),
     [(N_("A red or amber dot on the Bus tab (Diagnose): open it; what is new is in bold in the event "
       "log, and its tooltip names the first."), "status", N_("Diagnose")),
      (N_("Watch the pins live without touching anything."), "watch", N_("Watch LinuxCNC")),
      (N_("Read the SubDevices' states and error counters, the event log and the symptom guide."),
       "status", N_("Diagnose")),
      (N_("Save a report to attach when asking for help."), "status", N_("Diagnose"))]),
]
