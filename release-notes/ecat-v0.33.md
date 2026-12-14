## What's new in 0.33

- **The configuration is in the machine's INI file** (section `[ETHERCAT]`, `loadrt ecat config=$(INI_FILE_NAME)`); the joints and connections are in ecat's two HAL files. An `ethercat.yaml` from an earlier ecat still works and is offered into the INI file when it is opened.
- **Start page**: the way to a running machine in three cards (Bus, Configuration, LinuxCNC), with the next step's button highlighted; shorter, neutral wording throughout the window.
- **Start LinuxCNC** from the window for any machine; what LinuxCNC says about EtherCAT is shown in the window.
- **Make a configuration to try...**: an AXIS configuration made from the bus (a joint per CSP drive, scales guessed), in a folder of your choice.
- **Write while LinuxCNC runs**: changes go into the running HAL where safe, the rest at the next start. *Compare with the files*, and `<pin>-invert` parameters for bit pins.
- Bit-array and untyped PDO entries are proposed as plain unsigned.

Not yet tried on a bus: Write and invert while LinuxCNC runs, and moving the drives with a configuration made to try.
