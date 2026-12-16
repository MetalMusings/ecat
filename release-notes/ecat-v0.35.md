## What's new in 0.35

Built against the userspace master **uspace-v1.11**.

- **The window in four languages**: EN, EN casual (plain words), SV and DE (*Deutsch (ungeprüft)*: not yet reviewed by a native speaker), chosen in the list beside *Expert* and applied at once on the page shown. Everything that leaves the window stays English: the files written into LinuxCNC, the reports, the command line and the Help tab's documentation.
- **Master (idle) and Master (cyclic)** replace "free master": the master with no program using it (IgH's idle phase, slaves in PREOP) and the master exchanging cyclic process data every servo cycle (the workbench, or LinuxCNC).
- **Real-time tab: what runs, beside the title**: three columns, *Computer + LinuxCNC*, *+ NIC* and *+ EtherCAT*, each with its status or the button that starts it (*Start master (idle)*, *Start master (cyclic)*: this configuration in halrun, without LinuxCNC). LinuxCNC is never started from here and nothing is stopped. Every run records its state, and a baseline keeps it: *Measure* is off, with the reason, until the same state holds again (it failed with "no HAL runs" before).
- **Servo period check** needs the master (cyclic) and says so; its *Measure* is off without it instead of failing.
- **Workbench: the mode to move a drive in**: a drive with PP or PV ticked under *Can also switch to* gets a *Mode* choice at the top of the Move card. A CSP drive can so be jogged in PP or run in PV without changing its process data (`opmode-cmd`, switched while the drive is disabled, back at *Done*); changed with the limits written, they are written again for the new mode.
- **Workbench: the mode to move a drive in**: a drive with PP or PV ticked under *Can also switch to* gets a *Mode* choice at the top of the Move card. A CSP drive can so be jogged in PP or run in PV without changing its process data (`opmode-cmd`, switched while the drive is disabled, back at *Done*); changed with the limits written, they are written again for the new mode.
- **A CiA 402 drive with one mode** (CSP only, say): the mode display 0x6061 is wanted, with a warning when the PDOs lack it; a vendor's predefined PDO set without it is kept.
- **LinuxCNC starts sooner after ecat loads**: ecat's start check polls every 10 ms, Write sets `[EMCMOT]COMM_TIMEOUT` to at least 3 s (LinuxCNC's 1 s could run out while ecat loaded: "USRMOT: ERROR: command 33 timeout"), and with uspace-v1.11 each setting written at load takes about 1 ms instead of 16 ms.
- **uspace-v1.11** also no longer asks an unconfigured DC reference clock for OP: an unused drive at position 0 stayed in PREOP with AL 0x001E.
- **INI configuration**: `[ETHERCAT]` is written last in the INI file, and with `[HAL]TWOPASS` ecat's `config=` gets the INI file's name.

Tried on a bus: the languages, the workbench's Mode choice (a CSP drive jogged in PP), the workbench's Mode choice (a CSP drive jogged in PP), the Real-time columns with the master idle and cyclic, and LinuxCNC's start with uspace-v1.11 (ecat loaded in 0.39 s, was 0.70 s). Not yet tried on a bus: the servo period check beside the master (cyclic), and a CiA 402 drive with one mode.
