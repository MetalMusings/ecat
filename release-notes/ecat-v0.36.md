## What's new in 0.36

Built against the userspace master **uspace-v1.11**, as 0.35. The component is unchanged since 0.35.

- **The LinuxCNC page without an INI file** shows the EtherCAT part as it is so far: every pin, a joint per CSP drive in bus order, and both HAL files; *Make a configuration to try...* adds an AXIS part from there.
- **Inputs and outputs lists every pin**, a CiA 402 drive's one by one as its mode gives them and the slave's own, with what each is connected to. It is shown in the simple view too, read only. Status pins are behind *Status pins*. The page opens in under a second (it took 7 s on a large configuration).
- **Drives in PP or PV** get open nets in `ecatsetup.hal`, named for the machine's HAL files to connect. A joint's drive set to another mode leaves its joint instead of stopping Write.
- **Add InitCmd...** on the InitCmds card: an SDO of your own written at PS or IP, before the settings.
- **Add needed** (Settings, Process data) is blue when it puts an error right.
- **The slave's top card** marks where its data comes from (SII, CoE, ESI). *Save as device file...* is in the window *Notes and device data*.
- **Start the master...** sits in the bus list's corner when no master runs.
- **Wording**: *net* for a HAL signal everywhere, *Advanced* for the expert view, *INI file...* on the Joints card, shorter Still to connect and InitCmds texts. EN casual keeps its own words.
- `ecatsetup --gui machine.ini` opens the window with that machine chosen.

Not yet tried on a bus: the open nets of a PP/PV drive in LinuxCNC, Add InitCmd... on a real drive, the LinuxCNC page without an INI file with a real bus.
