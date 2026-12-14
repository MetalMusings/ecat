"""The start page's tasks: what people come to EtherCAT Setup to do, with
the steps in order and where each is done. A step's target is a key the
window maps to a page or an action (gui.MainWindow.go), or "help:<topic>"
for the Help tab at a helpdocs.TOPICS key."""

# (title, when, [(step, target or None, button text)])
TASKS = [
    ("Trying the bus in LinuxCNC",
     "No LinuxCNC configuration yet, or one not to touch: a configuration of its own, made from the bus.",
     [("Read the bus: the slaves and what they can do.", "scan", "Read the bus"),
      ("Make a configuration to try: AXIS, an axis per drive in bus order, the scales guessed, "
       "slow and careful limits, the e-stop only in the program.", "tryconfig",
       "Make a configuration to try..."),
      ("Start LinuxCNC with it, home (it does not move) and jog each axis a little: is it the "
       "right axis, the right way, the right distance? Closing AXIS gives the bus back.",
       "startlcnc", "Start LinuxCNC"),
      ("Put right what is not: the order on the Joints card (then Write), the scale in the INI "
       "file's [JOINT_n]SCALE (negative turns the direction). Try a drive on the workbench, "
       "start LinuxCNC again: back and forth as often as needed.", "hal", "LinuxCNC")]),
    ("A new machine, from a simulated configuration",
     "A LinuxCNC sim configuration copied into configs/, its axes to go on real drives.",
     [("Read the bus: the slaves and what they can do.", "scan", "Read the bus"),
      ("Check the slaves' names, modes and pins.", "bus", "Bus"),
      ("Choose the INI file, connect each joint to a drive, and write: the simulation is "
       "replaced, the HAL files checked.", "hal", "LinuxCNC"),
      ("Try the I/O and a drive's first moves without LinuxCNC.", "test", "Run"),
      ("Start LinuxCNC with it: the window watches it, closing its GUI gives the bus back.",
       "startlcnc", "Start LinuxCNC")]),
    ("Moving an lcec configuration to ecat",
     "The machine runs lcec (lcec_conf and an XML file) and is to run on ecat instead. Work in a "
     "copy of its configuration folder: the original is the way back.",
     [("Read the bus: the slaves get ecat's proposal, the drives the cia402 profile.", "scan",
       "Read the bus"),
      ("Choose the machine's INI file (in the copy).", "ini", "Open the INI file..."),
      ("On the From lcec card, choose an ecat pin for every old pin (Use the suggestions), and "
       "add the lcec settings the configuration lacks.", "hal", "LinuxCNC"),
      ("Write: lcec's lines and the cia402 component are commented out, the new pins added.",
       "hal", "LinuxCNC"),
      ("Try the I/O and the drives on the workbench before LinuxCNC.", "test", "Run")]),
    ("Changing a configuration that runs",
     "HAL files edited, or the bus changed (a slave added, moved or replaced).",
     [("Open the machine's INI file.", "open", "Open the INI file..."),
      ("See what changed on the bus and what depends on it.", "update", "Update the file from the bus"),
      ("Check the machine's HAL files against the configuration.", "hal", "LinuxCNC"),
      ("Write the files again; edits by hand are noticed first.", "hal", "LinuxCNC")]),
    ("Bringing up a new slave",
     "A device not used with ecat before.",
     [("Give it ESI files where there are some: they add PDO sets, DC modes and names.", "esi",
       "Choose ESI files..."),
      ("Read the bus, and look at where the proposal comes from.", "scan", "Read the bus"),
      ("Check its process data, pins, sync and settings; for a drive the card Commissioning "
       "says what is known, what is missing and what shows only on the workbench.", "bus", "Bus"),
      ("Run it on the workbench.", "test", "Run"),
      ("Watch the synchronisation and the slaves' state.", "live", "Run"),
      ("Keep the choices and findings in its device file (Save as device file..., Notes).", "bus", "Bus"),
      ("If it does not work, save a capture of the bus for the developer: the device as the "
       "program sees it.", "status", "Diagnose")]),
    ("Using a slave by hand",
     "Reading and setting I/O, moving a drive, trying homing, with no LinuxCNC.",
     [("Read the bus.", "scan", "Read the bus"),
      ("Start the workbench, pick the slave, set outputs or move a drive in small steps.", "test",
       "Workbench")]),
    ("Homing by the drive",
     "A joint that LinuxCNC homes with its own search and latch is to use the drive's homing "
     "method instead. Work in a copy of the configuration folder.",
     [("On the drive's page, tick homing by the drive's own method, choose the method and the "
       "speeds on the homing card, and save.", "bus", "Bus"),
      ("Start the workbench: check the switches on the Switches card, then hold Home (hold) on "
       "the Move card, with the emergency stop within reach.", "test", "Run"),
      ("Write into LinuxCNC; put the homing card's INI lines into the joint's section and its "
       "HAL lines (the guard) into one of the machine's own HAL files.", "hal", "LinuxCNC"),
      ("Home in LinuxCNC and measure HOME_OFFSET: the guide's step 7.", "help:guide:homing",
       "The guide")]),
    ("Tuning a servo drive",
     "A CSP drive lags or overshoots, or FERROR is to be set right: measure what its following "
     "error is made of and change one thing at a time, with no LinuxCNC.",
     [("Open the machine's INI file.", "open", "Open the INI file..."),
      ("Have the drive's own following error (0x60F4) and torque (0x6077) in its process data "
       "(the Response card can add them).", "bus", "Bus"),
      ("Start the workbench, choose the drive on the Move card and write its limits; the machine "
       "must be free to move and someone at it.", "test", "Run"),
      ("Measure on the Response card and read what it points at; try one setting at a time "
       "and keep what helps.", "test", "Run"),
      ("For a drive with 0x60B1 / 0x60B2: try LinuxCNC's feedforward on the same card and "
       "keep it in the configuration.", "test", "Run"),
      ("Write into LinuxCNC, and set FERROR from the card's last line.", "hal",
       "LinuxCNC")]),
    ("Checking the computer's timing",
     "Before trusting a computer with a machine, or when cycles come late: measure how late the "
     "real-time threads start, see what comes with the late ones, and change one thing at a time.",
     [("Choose the machine's INI file (its threads and I/O).", "ini", "Open the INI file..."),
      ("Read the computer and measure twice the same way: beside LinuxCNC while the machine is "
       "used, or the threads alone with load.", "timing", "Computer"),
      ("Read the findings; in Improve mode try one run-time change, measure again, keep or undo "
       "it. Kernel parameters and the BIOS are changed by hand.", "timing", "Computer"),
      ("Save the report: what was seen, done and got.", "timing", "Computer")]),
    ("When something goes wrong in a running machine",
     "Something unexpected happens and a slave may be the cause.",
     [("A red or amber dot on the Bus tab (Diagnose): open it; what is new is in bold in the event "
       "log, and its tooltip names the first.", "status", "Diagnose"),
      ("Watch the pins live without touching anything.", "watch", "Watch LinuxCNC"),
      ("Read the slaves' states and error counters, the event log and the symptom guide.",
       "status", "Diagnose"),
      ("Save a report to attach when asking for help.", "status", "Diagnose")]),
]
