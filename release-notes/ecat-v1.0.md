## What's new in 1.0

Built against the userspace master **uspace-v1.12**. ecat 1.0 needs IgH's kernel master 1.7 or newer, or the userspace master 1.11 or newer.

- **IgH's kernel master** (1.7 or newer, unmodified) as well as the userspace master, from one package: `master.variant` chooses, else the master that is installed. EtherCAT Setup follows the master in use: its tool, its start command, the kernel log in the report and on the Slave status page. A ladder of checks says why the kernel master does not answer (module not built for the kernel, service failed, version, `/dev/EtherCAT0`, `MASTER0_DEVICE`, the card).
- **EoE with the kernel master**: the computer's address comes from the system, and it is the slave's gateway.
- **ethercat.yaml is no longer read**: the configuration is in the INI file. The component refuses a configuration file; EtherCAT Setup moves it into the INI file.
- **`ecat.0.ready`**: Write connects it to `motion.enable`, so the machine cannot be switched on while the bus is not ready, and one line says why.
- **Times around SYNC0, measured**: `ecat.0.sync0-lead` (the frame's lead on SYNC0) and per slave `inputs-after-sync0-ns` and `outputs-before-sync0-ns`, from the slaves' own ESC event times. Automatic shift uses them for its margins. The Synchronisation card shows them; the Real-time check has a finding for slaves that are slow.
- **SYNC1**: the SYNC1 shift is given apart from the SYNC1 cycle (ETG.2000; the userspace master writes it from 1.12). *From lcec* imports `sync1Cycle` and `sync1Shift`.
- **Leadshine 2CS3E / 2EM3E**: a device file.
- **Refused**: IgH older than 1.7, and the IgH master of linuxcnc-ethercat (another layout under the same library name).
- **The package's EtherCAT Setup** uses the installed LinuxCNC, not a run-in-place tree named in its settings.
- **Docs**: which network card and driver to use with each master, a bus faster than the trajectory planner with `TRAJ_PERIOD`, and all documents rewritten to the documentation rules.

Not yet tried on a bus: the Real-time finding for slow slaves, the Leadshine device file, a slave that uses the SYNC1 shift, EoE on the userspace master with the computer as gateway.
